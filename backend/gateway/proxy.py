"""Async gateway proxy views.

All upstream HTTP calls use httpx.AsyncClient so Django ASGI workers are
never blocked waiting for AI provider responses.

Run with:
    uvicorn soloapi.asgi:application --host 0.0.0.0 --port 8000 --workers 4
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass
from asgiref.sync import sync_to_async
from decimal import Decimal
from typing import AsyncGenerator, Optional

import httpx
from django.conf import settings
from django.db.models import Sum
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter
from gateway.models import ApiKey, Provider, ProviderHealth, ProviderKey, RequestLog
from gateway.services.account_state import AccountStateService
from gateway.services.auth_state import AuthStateService
from gateway.services.cost import CostService
from gateway.services.health import HealthService
from gateway.services.http_client import get_async_client
from gateway.services.key_pool import KeyPool
from gateway.services.model_mapping import ModelMappingService
from gateway.services.provider_state import ProviderStateManager
from gateway.services.quota import has_usable_request_quota
from gateway.services.quota_state import QuotaStateService
from gateway.services.gateway_config import GatewayConfigService

GATEWAY = settings.GATEWAY_SETTINGS  # kept for backward compat – prefer GatewayConfigService
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AuthenticatedUserRef:
    id: str | None
    balance: Decimal | None = None


@dataclass(slots=True)
class AuthenticatedApiKeyRef:
    pk: str
    user: AuthenticatedUserRef | None


@dataclass(slots=True)
class UpstreamResult:
    status_code: int
    data: dict
    headers: dict[str, str]

    def __iter__(self):
        yield self.status_code
        yield self.data


@dataclass(slots=True)
class UpstreamErrorDecision:
    action: str
    last_error: str
    cooldown_seconds: int = 0
    key_error: str = ""
    provider_error: str = ""
    mark_provider_failed: bool = False
    mark_provider_failed_on_exhausted: bool = False


def _is_pool_key(key) -> bool:
    return isinstance(key, ProviderKey)


def _key_success(key):
    if _is_pool_key(key):
        KeyPool.mark_success(key)

def _key_cooldown(key, seconds=60):
    if _is_pool_key(key):
        KeyPool.mark_cooldown(key, seconds)

def _key_error(key, error=""):
    if _is_pool_key(key):
        KeyPool.mark_error(key, error)

def _is_provider_over_quota(provider: Provider) -> bool:
    return QuotaStateService.is_over_quota(provider)


def _authenticate(request) -> tuple[Optional[ApiKey], Optional[JsonResponse]]:
    """Verify the bearer / x-api-key token using shared auth state."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
    else:
        token = (
            request.headers.get("X-Api-Key", "")
            or request.headers.get("Api-Key", "")
        )

    if not token:
        return None, JsonResponse(
            {"error": {"type": "auth_error", "message": "Missing API key"}}, status=401
        )

    key_hash = hashlib.sha256(token.encode()).hexdigest()

    cached = AuthStateService.get(key_hash)
    if cached is not None:
        if not cached.get("valid", False):
            return None, JsonResponse(
                {"error": {"type": "auth_error", "message": "Invalid API key"}},
                status=401,
            )
        return AuthenticatedApiKeyRef(
            pk=cached["api_key_id"],
            user=AuthenticatedUserRef(id=cached.get("user_id")),
        ), None

    try:
        api_key = ApiKey.objects.select_related("user").get(
            key_hash=key_hash, is_active=True
        )
        AuthStateService.set_valid(
            key_hash,
            api_key_id=str(api_key.pk),
            user_id=str(api_key.user_id) if api_key.user_id else None,
        )
        return AuthenticatedApiKeyRef(
            pk=str(api_key.pk),
            user=AuthenticatedUserRef(
                id=str(api_key.user_id) if api_key.user_id else None,
                balance=api_key.user.balance if api_key.user else None,
            ),
        ), None
    except ApiKey.DoesNotExist:
        AuthStateService.set_invalid(key_hash)
        return None, JsonResponse(
            {"error": {"type": "auth_error", "message": "Invalid API key"}}, status=401
        )


def _invalidate_auth_cache(key_hash: str) -> None:
    AuthStateService.invalidate(key_hash)


def invalidate_auth_cache(key_hash: str | None = None) -> None:
    if key_hash is not None:
        _invalidate_auth_cache(key_hash)


def invalidate_provider_caches(provider_id: str | None = None) -> None:
    ProviderStateManager.invalidate(provider_id)
    if provider_id is not None:
        QuotaStateService.invalidate(provider_id)


# ── Provider selection with circuit-breaker ───────────────────────────────────


def _select_providers(model: str) -> list[Provider]:
    """Return enabled providers that support *model*, skipping open circuits and over-quota ones."""
    ProviderStateManager.configure(max(1, int(GatewayConfigService.get("provider_cache_ttl", 30))))
    candidates = list(ProviderStateManager.get_enabled_providers())
    candidates = [p for p in candidates if not getattr(getattr(p, "health", None), "is_healthy", True) is False]
    # Skip providers that have exceeded their daily/monthly spend limits
    candidates = [p for p in candidates if not _is_provider_over_quota(p)]

    providers = [p for p in candidates if model in (p.supported_models or [])]

    # Legacy fallback only applies to generic providers that do not declare any
    # supported_models. Do not route to unrelated providers when a model-specific
    # provider is unavailable or unhealthy.
    if not providers:
        providers = [p for p in candidates if not (p.supported_models or [])]

    return _order_providers_for_request(providers, model)


def _compute_dynamic_weights(providers: list[Provider], model: str) -> dict[str, float]:
    """Compute per-provider dynamic weights based on model-level latency.

    Weight = base_weight × (min_latency / provider_latency).
    Providers with no latency history use their static weight as base_weight.
    """
    latencies = ProviderStateManager.get_model_latencies(model)
    if not latencies:
        return {}

    # Find the minimum latency among candidates as the baseline
    candidate_latencies = []
    for p in providers:
        lat = latencies.get(str(getattr(p, "id", "") or ""))
        if lat and lat > 0:
            candidate_latencies.append(lat)
    if not candidate_latencies:
        return {}

    min_latency = min(candidate_latencies)

    weights = {}
    for p in providers:
        pid = str(getattr(p, "id", "") or "")
        lat = latencies.get(pid)
        if lat and lat > 0:
            # Latency-inverse weight: faster → higher weight
            base = int(getattr(p, "weight", 0) or 100)
            dynamic = base * (min_latency / lat)
            # Floor at 1 so even slow providers get a tiny chance in load_balance
            weights[pid] = max(1.0, dynamic)
    return weights


def _provider_sort_key(provider: Provider) -> tuple[int, int, str]:
    sort_index = getattr(provider, "sort_index", None)
    return (
        -int(getattr(provider, "weight", 0) or 0),
        int(sort_index) if sort_index is not None else 0,
        str(getattr(provider, "name", "") or ""),
    )


def _provider_selection_mode() -> str:
    mode = str(GatewayConfigService.get("provider_selection_mode", "load_balance") or "load_balance").strip().lower()
    if mode in {"load_balance", "speed_priority", "performance_priority"}:
        if mode == "performance_priority":
            mode = "speed_priority"
        return mode
    return "load_balance"


def _model_latency_sort_key(provider: Provider, model: str, dynamic_weights: dict[str, float]) -> tuple:
    """Sort key that prioritizes providers by model-level latency (ascending).

    Providers with dynamic weights (known latency) sort first by latency.
    Providers without data sort after, using their static weight.
    """
    pid = str(getattr(provider, "id", "") or "")
    if pid in dynamic_weights:
        # Higher dynamic weight = lower latency = sort first
        return (0, -dynamic_weights[pid], str(getattr(provider, "name", "")))
    else:
        # No latency data: fall back to static weight
        return (1, -int(getattr(provider, "weight", 0) or 0), str(getattr(provider, "name", "")))


def _weighted_provider_order(providers: list[Provider], dynamic_weights: dict[str, float] | None = None) -> list[Provider]:
    """Weighted random ordering of providers.

    When dynamic_weights are provided (from model-level latency), use them
    instead of the static provider.weight. Providers without dynamic data
    fall back to their static weight.
    """
    dw = dynamic_weights or {}
    has_dynamic = any(str(getattr(p, "id", "") or "") in dw for p in providers)

    if has_dynamic:
        # Use dynamic weights for providers that have latency data,
        # static weight for the rest
        weighted = []
        fallback = []
        for p in providers:
            pid = str(getattr(p, "id", "") or "")
            if pid in dw and dw[pid] > 0:
                weighted.append(p)
            else:
                fallback.append(p)
    else:
        # No dynamic data at all: use static weights
        weighted = [p for p in providers if int(getattr(p, "weight", 0) or 0) > 0]
        fallback = sorted(
            [p for p in providers if int(getattr(p, "weight", 0) or 0) <= 0],
            key=_provider_sort_key,
        )

    ordered: list[Provider] = []
    remaining = list(weighted)

    while remaining:
        # Compute total weight for the remaining pool
        total_weight = 0.0
        for p in remaining:
            pid = str(getattr(p, "id", "") or "")
            total_weight += dw.get(pid, int(getattr(p, "weight", 0) or 100))
        if total_weight <= 0:
            break

        pick = random.uniform(0, total_weight)
        cumulative = 0.0

        for index, provider in enumerate(remaining):
            pid = str(provider.id)
            w = dw.get(pid, int(getattr(provider, "weight", 0) or 100))
            cumulative += w
            if pick <= cumulative:
                ordered.append(provider)
                remaining.pop(index)
                break

    if remaining:
        ordered.extend(sorted(remaining, key=_provider_sort_key))

    ordered.extend(sorted(fallback, key=_provider_sort_key))
    return ordered


def _order_providers_for_request(providers: list[Provider], model: str = "") -> list[Provider]:
    """Order providers for a request based on the selection mode.

    - load_balance: dynamic-weight random (faster providers get higher probability)
    - speed_priority: sort by model-level latency (fastest first)
    """
    if len(providers) < 2:
        return providers

    mode = _provider_selection_mode()
    dynamic_weights = _compute_dynamic_weights(providers, model) if model else {}

    if mode == "speed_priority":
        return sorted(providers, key=lambda p: _model_latency_sort_key(p, model, dynamic_weights))
    else:
        # load_balance (default)
        return _weighted_provider_order(providers, dynamic_weights)


def _has_configured_provider(model: str) -> bool:
    """Return True when any enabled provider explicitly declares support for model."""
    return any(
        model in (provider.supported_models or [])
        for provider in ProviderStateManager.get_enabled_providers()
    )


def _retry_after_seconds(result, default: int) -> int:
    headers = getattr(result, "headers", {}) or {}
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return default


def _retry_after_from_headers(headers: dict[str, str] | None, default: int) -> int:
    raw_headers = headers or {}
    raw = raw_headers.get("Retry-After") or raw_headers.get("retry-after")
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return default


def _safe_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _extract_error_message(payload: object) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            for key in ("message", "detail", "type", "code"):
                value = error.get(key)
                if value:
                    return str(value)[:200]
        if isinstance(error, str) and error:
            return error[:200]
        for key in ("message", "detail", "error_message"):
            value = payload.get(key)
            if value:
                return str(value)[:200]
        try:
            return json.dumps(payload, ensure_ascii=True)[:200]
        except Exception:
            return ""

    if isinstance(payload, bytes):
        try:
            return payload.decode("utf-8", errors="ignore")[:200]
        except Exception:
            return ""

    if payload is None:
        return ""
    return str(payload)[:200]


def _client_error_payload(protocol: str, error_type: str, message: str) -> dict:
    if protocol == "anthropic":
        anthropic_type_map = {
            "auth_error": "authentication_error",
            "invalid_request": "invalid_request_error",
            "model_not_found": "not_found_error",
            "provider_unavailable": "api_error",
            "insufficient_balance": "permission_error",
            "upstream_error": "api_error",
        }
        return {
            "type": "error",
            "error": {
                "type": anthropic_type_map.get(error_type, "api_error"),
                "message": message,
            },
        }
    return {"error": {"type": error_type, "message": message}}


def _error_json_response(protocol: str, error_type: str, message: str, status: int) -> JsonResponse:
    return JsonResponse(_client_error_payload(protocol, error_type, message), status=status)

    if isinstance(payload, bytes):
        try:
            return payload.decode("utf-8", errors="ignore")[:200]
        except Exception:
            return ""

    if payload is None:
        return ""
    return str(payload)[:200]


def _classify_upstream_error(
    status_code: int,
    payload: object = None,
    *,
    retry_after: int | None = None,
) -> UpstreamErrorDecision:
    detail = _extract_error_message(payload)
    detail_lower = detail.lower()

    if status_code in (401, 403):
        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error=f"Auth error: {status_code}",
            cooldown_seconds=GatewayConfigService.get("cooldown_auth_error", 600),
            key_error=detail or f"Auth {status_code}",
        )

    if status_code == 429:
        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error="Rate limited (429)",
            cooldown_seconds=retry_after or GatewayConfigService.get("cooldown_rate_limit", 30),
            key_error=detail or "Rate limited (429)",
        )

    if status_code == 404:
        return UpstreamErrorDecision(
            action="skip_provider",
            last_error="Not found (404)",
            cooldown_seconds=60,
            key_error=detail or "Not found (404)",
            provider_error=detail or "Not found (404)",
            mark_provider_failed=True,
        )

    if status_code >= 500:
        if "insufficient_quota" in detail_lower or "quota exceeded" in detail_lower:
            return UpstreamErrorDecision(
                action="retry_next_key",
                last_error="Provider key quota exhausted",
                cooldown_seconds=GatewayConfigService.get("cooldown_quota_exhausted", 3600),
                key_error=detail or f"Provider error: {status_code}",
            )

        if "rate_limit" in detail_lower or "rate limit" in detail_lower:
            return UpstreamErrorDecision(
                action="retry_next_key",
                last_error="Provider rate limited",
                cooldown_seconds=retry_after or GatewayConfigService.get("cooldown_server_error", 120),
                key_error=detail or f"Provider error: {status_code}",
            )

        return UpstreamErrorDecision(
            action="retry_next_key",
            last_error=f"Provider error: {status_code}",
            cooldown_seconds=GatewayConfigService.get("cooldown_timeout", 60),
            key_error=detail or f"Provider error: {status_code}",
            provider_error=detail or f"Provider error: {status_code}",
            mark_provider_failed_on_exhausted=True,
        )

    return UpstreamErrorDecision(
        action="skip_provider",
        last_error=detail or f"Upstream error: {status_code}",
        key_error=detail or f"Upstream error: {status_code}",
    )


def _extract_usage_tokens(payload: dict, protocol: str) -> tuple[int, int, int, int]:
    if protocol == "gemini":
        usage = payload.get("usageMetadata") or {}
        prompt_tokens = _safe_int(usage.get("promptTokenCount", 0))
        output_tokens = _safe_int(usage.get("candidatesTokenCount", 0))
        cache_read_tokens = _safe_int(usage.get("cachedContentTokenCount", 0))
        input_tokens = max(0, prompt_tokens - cache_read_tokens)
        return input_tokens, output_tokens, cache_read_tokens, 0

    usage = payload.get("usage") or {}
    if protocol == "anthropic":
        input_tokens = _safe_int(usage.get("input_tokens", usage.get("prompt_tokens", 0)))
        output_tokens = _safe_int(usage.get("output_tokens", usage.get("completion_tokens", 0)))
        cache_read_tokens = _safe_int(
            usage.get("cache_read_input_tokens", usage.get("cache_read_tokens", 0))
        )
        cache_creation_tokens = _safe_int(
            usage.get("cache_creation_input_tokens", usage.get("cache_creation_tokens", 0))
        )
        return input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens

    prompt_tokens = _safe_int(usage.get("prompt_tokens", usage.get("input_tokens", 0)))
    output_tokens = _safe_int(usage.get("completion_tokens", usage.get("output_tokens", 0)))
    token_details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    cache_read_tokens = _safe_int(
        token_details.get("cached_tokens", usage.get("cache_read_input_tokens", 0))
    )
    cache_creation_tokens = _safe_int(
        token_details.get("cache_creation_tokens", usage.get("cache_creation_input_tokens", 0))
    )
    input_tokens = max(0, prompt_tokens - cache_read_tokens - cache_creation_tokens)
    return input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens


def _attach_request_id(response: JsonResponse | StreamingHttpResponse, request_id: str):
    response["X-Request-Id"] = request_id
    return response


def _trace_id_from_request(request, fallback: str) -> str:
    return getattr(request, "trace_id", "") or fallback


def _emit_request_trace(
    *,
    trace_id: str,
    request_id: str,
    model: str,
    protocol: str,
    provider_name: str,
    status_code: int,
    auth_ms: int,
    select_ms: int,
    upstream_ms: int,
    total_ms: int,
    first_token_ms: int | None = None,
) -> None:
    logger.info(
        "gateway_request trace_id=%s request_id=%s model=%s protocol=%s provider=%s status=%s auth_ms=%s select_ms=%s upstream_ms=%s total_ms=%s first_token_ms=%s",
        trace_id,
        request_id,
        model,
        protocol,
        provider_name,
        status_code,
        auth_ms,
        select_ms,
        upstream_ms,
        total_ms,
        first_token_ms,
    )


# ── URL / header helpers ──────────────────────────────────────────────────────


def _select_protocol_and_url(provider: Provider, client_protocol: str) -> tuple[str, str]:
    """Pick (effective_protocol, url) for *provider* given the client's protocol.

    Priority:
      1. Direct match  – if the provider has a URL for client_protocol, use it (no bridge).
      2. Cross-protocol – if only the other URL is available, use it (bridge applied by caller).
      3. base_url fallback – backward-compat: classify + resolve as before.

    Returns ("", "") when no usable URL is found.
    """
    config = provider.config or {}
    oai = (provider.openai_url or config.get("openai_url") or "").rstrip("/")
    ant = (provider.anthropic_url or config.get("anthropic_url") or "").rstrip("/")

    if client_protocol == "openai":
        if oai:
            u = oai if "/v1/chat/completions" in oai else f"{oai}/v1/chat/completions"
            return "openai", u
        if ant:
            u = ant if "/v1/messages" in ant else f"{ant}/v1/messages"
            return "anthropic", u

    elif client_protocol == "anthropic":
        if ant:
            u = ant if "/v1/messages" in ant else f"{ant}/v1/messages"
            return "anthropic", u
        if oai:
            u = oai if "/v1/chat/completions" in oai else f"{oai}/v1/chat/completions"
            return "openai", u

    # Gemini + base_url fallback (covers gemini client and legacy providers with only base_url)
    base = (provider.base_url or "").rstrip("/")
    if not base:
        return "", ""
    base_lower = base.lower()
    provider_type = (getattr(provider, "provider_type", "") or "").lower()
    if client_protocol == "gemini" or "gemini" in base_lower or "/v1beta" in base_lower:
        u = base if "/v1beta" in base else f"{base}/v1beta/models"
        return "gemini", u
    if provider_type == "anthropic" or "anthropic" in base_lower or "/v1/messages" in base_lower:
        u = base if "/v1/messages" in base else f"{base}/v1/messages"
        return "anthropic", u
    u = base if "/v1/chat/completions" in base else f"{base}/v1/chat/completions"
    return "openai", u


# Keep old functions as thin wrappers so any external call sites still work.
def _classify_provider(provider: Provider) -> str:
    base = (provider.base_url or "").lower()
    provider_type = (getattr(provider, "provider_type", "") or "").lower()
    if provider_type == "anthropic" or "anthropic" in base or "/v1/messages" in base:
        return "anthropic"
    if "gemini" in base or "/v1beta" in base:
        return "gemini"
    return "openai"


def _resolve_url(provider: Provider, protocol: str) -> str:
    base = (provider.base_url or "").rstrip("/")
    if not base:
        return ""
    if protocol == "anthropic":
        return base if "/v1/messages" in base else f"{base}/v1/messages"
    if protocol == "gemini":
        return base if "/v1beta" in base else f"{base}/v1beta/models"
    return base if "/v1/chat/completions" in base else f"{base}/v1/chat/completions"


def _provider_looks_like_qianfan(provider: Provider, url: str) -> bool:
    text = " ".join(
        [
            getattr(provider, "name", "") or "",
            getattr(provider, "base_url", "") or "",
            getattr(provider, "openai_url", "") or "",
            getattr(provider, "anthropic_url", "") or "",
            url or "",
        ]
    ).lower()
    return any(marker in text for marker in ("qianfan", "baidu", "baidubce", "百度"))


def _prepare_upstream_body(
    body: dict,
    provider: Provider,
    url: str,
    protocol: str,
    model: str,
) -> dict:
    send_body = {**body, "model": model}
    if protocol == "anthropic" and "thinking" not in send_body:
        # Respect the admin-configured thinking mode.
        # force_disable (default): gateway injects disabled for all requests.
        # force_enable / user_choice: leave it to the caller or provider.
        thinking_mode = GatewayConfigService.get_thinking_mode()
        if thinking_mode == "force_disable":
            send_body["thinking"] = {"type": "disabled"}
    return send_body


def _client_header(request, name: str) -> str:
    if request is None:
        return ""
    return (request.headers.get(name, "") or "").strip()


def _detect_client_app(request, fallback: str) -> str:
    user_agent = _client_header(request, "User-Agent").lower()
    anthropic_beta = _client_header(request, "anthropic-beta").lower()

    for app_name, markers in (
        ("claude-code", ("claude-code", "claude-cli", "sdk-cli")),
        ("claude-desktop", ("claude-desktop", "claude desktop")),
        ("cline", ("cline",)),
        ("roo", ("roo", "roo-code")),
        ("cursor", ("cursor",)),
        ("windsurf", ("windsurf", "codeium")),
        ("opencode", ("opencode",)),
        ("cherry-studio", ("cherry-studio", "cherry studio")),
        ("openwebui", ("openwebui", "open-webui")),
    ):
        if any(marker in user_agent for marker in markers):
            return app_name

    if "fine-grained-tool-streaming" in anthropic_beta:
        return "claude-code"

    return fallback


def _build_headers(
    provider: Provider,
    key: object,
    protocol: str = "openai",
    request=None,
) -> dict:
    api_key_value = getattr(key, "api_key", "") or provider.api_key or ""
    header_name = provider.api_key_header or "Authorization"

    if protocol == "anthropic":
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key_value,
            "anthropic-version": _client_header(request, "anthropic-version") or "2023-06-01",
        }
        # Keep legitimate client identity/capability hints for Claude Code-style
        # traffic without forwarding auth, Host, or connection-level headers.
        for incoming, outgoing in (
            ("anthropic-beta", "anthropic-beta"),
            ("User-Agent", "User-Agent"),
            ("X-Stainless-Lang", "X-Stainless-Lang"),
            ("X-Stainless-Package-Version", "X-Stainless-Package-Version"),
            ("X-Stainless-OS", "X-Stainless-OS"),
            ("X-Stainless-Arch", "X-Stainless-Arch"),
            ("X-Stainless-Runtime", "X-Stainless-Runtime"),
            ("X-Stainless-Runtime-Version", "X-Stainless-Runtime-Version"),
        ):
            value = _client_header(request, incoming)
            if value:
                headers[outgoing] = value
        return headers

    if header_name.lower() == "authorization":
        return {
            "Authorization": f"Bearer {api_key_value}",
            "Content-Type": "application/json",
        }
    return {"Content-Type": "application/json", header_name: api_key_value}


# ── Shared async HTTP helpers ─────────────────────────────────────────────────


async def _post_json(
    url: str,
    headers: dict,
    body: dict,
    timeout: int,
) -> UpstreamResult:
    """POST JSON and return (status_code, response_dict)."""
    client = get_async_client(protocol="json", timeout=timeout)
    resp = await client.post(url, json=body, headers=headers)
    try:
        data = resp.json()
    except Exception:
        data = {"error": {"message": resp.text[:500]}}
    return UpstreamResult(resp.status_code, data, dict(resp.headers))


async def _stream_upstream(
    url: str,
    headers: dict,
    body: dict,
    timeout: int,
) -> AsyncGenerator[bytes, None]:
    """Yield raw SSE bytes from the upstream provider."""
    client = get_async_client(protocol="stream", timeout=timeout, streaming=True)
    async with client.stream("POST", url, json=body, headers=headers) as resp:
        if resp.status_code >= 400:
            error_body = await resp.aread()
            raise httpx.HTTPStatusError(
                f"Provider error {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        async for chunk in resp.aiter_bytes():
            yield chunk


# ── SSE token extraction ──────────────────────────────────────────────────────


def _extract_usage_from_sse(
    lines: list[str], protocol: str
) -> tuple[int, int, int, int]:
    """Best-effort extraction of usage tokens from SSE lines."""
    input_tokens = output_tokens = cache_read_tokens = cache_creation_tokens = 0
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue

        if protocol == "anthropic" and obj.get("type") == "message_start":
            usage_payload = {"usage": (obj.get("message") or {}).get("usage") or {}}
        else:
            usage_payload = obj

        cur_input, cur_output, cur_cache_read, cur_cache_creation = _extract_usage_tokens(
            usage_payload, protocol
        )
        input_tokens = cur_input or input_tokens
        output_tokens = cur_output or output_tokens
        cache_read_tokens = cur_cache_read or cache_read_tokens
        cache_creation_tokens = cur_cache_creation or cache_creation_tokens

    return input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens


# ── Balance / billing helpers ─────────────────────────────────────────────────


def _write_dead_letter(payload: dict) -> None:
    import json
    import os
    from datetime import datetime, timezone as tz

    dead_letter_dir = os.environ.get("BILLING_DEAD_LETTER_DIR", "")
    if not dead_letter_dir:
        return
    try:
        os.makedirs(dead_letter_dir, exist_ok=True)
        filepath = os.path.join(dead_letter_dir, "billing_dead_letter.jsonl")
        entry = {
            "written_at": datetime.now(tz.utc).isoformat(),
            "payload": payload,
        }
        with open(filepath, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _normalize_sse_line(line: str) -> str:
    """Normalize SSE field formatting while preserving the event payload."""
    if line.startswith("event:") and not line.startswith("event: "):
        return f"event: {line[6:].lstrip()}"
    if line.startswith("data:") and not line.startswith("data: "):
        return f"data: {line[5:].lstrip()}"
    return line


def _encode_sse_event(lines: list[str]) -> bytes:
    """Encode one SSE event block without splitting event/data fields."""
    return ("\n".join(lines) + "\n\n").encode()


def _sse_event_has_data(lines: list[str]) -> bool:
    """Claude Code expects named SSE events to include a data field."""
    return any(line.startswith("data:") for line in lines)


def _rewrite_anthropic_sse_for_claude_code(
    lines: list[str],
    state: dict,
) -> list[str] | None:
    """Drop provider-injected thinking blocks and keep Anthropic indexes valid."""
    data_pos = next((i for i, line in enumerate(lines) if line.startswith("data:")), None)
    if data_pos is None:
        return lines

    payload = lines[data_pos][5:].strip()
    if not payload or payload == "[DONE]":
        return lines

    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return lines

    event_type = obj.get("type")
    if event_type == "message_start":
        state["index_map"] = {}
        state["skipped_indexes"] = set()
        state["next_index"] = 0
        return lines

    index = obj.get("index")
    if index is None:
        return lines

    index_map = state.setdefault("index_map", {})
    skipped_indexes = state.setdefault("skipped_indexes", set())

    if event_type == "content_block_start":
        content_block = obj.get("content_block") or {}
        if content_block.get("type") == "thinking":
            skipped_indexes.add(index)
            return None
        if index not in index_map:
            next_index = state.get("next_index", 0)
            index_map[index] = next_index
            state["next_index"] = next_index + 1
        obj["index"] = index_map[index]
    elif event_type in {"content_block_delta", "content_block_stop"}:
        if index in skipped_indexes:
            return None
        if index in index_map:
            obj["index"] = index_map[index]
        else:
            return lines
    else:
        return lines

    rewritten = list(lines)
    rewritten[data_pos] = f"data: {json.dumps(obj, ensure_ascii=False)}"
    return rewritten


def _valid_uuid(value) -> str:
    if value in (None, ""):
        return ""
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return ""


def _check_balance(api_key: Optional[ApiKey], model: str = "") -> Optional[JsonResponse]:
    """Return 402 when the key has exhausted its spending controls."""
    api_key_id = _valid_uuid(getattr(api_key, "pk", None))
    if api_key_id:
        try:
            key_limits = ApiKey.objects.only("daily_limit_usd").get(pk=api_key_id)
        except ApiKey.DoesNotExist:
            return JsonResponse(
                {"error": {"type": "auth_error", "message": "Invalid API key"}},
                status=401,
            )
        if key_limits.daily_limit_usd:
            today = timezone.now()
            today_start = today.replace(hour=0, minute=0, second=0, microsecond=0)
            today_cost = (
                RequestLog.objects.filter(
                    api_key_id=api_key_id,
                    created_at__gte=today_start,
                ).aggregate(total=Sum("total_cost_usd"))["total"]
                or Decimal("0")
            )
            if today_cost >= key_limits.daily_limit_usd:
                return JsonResponse(
                    {
                        "error": {
                            "type": "daily_limit_exceeded",
                            "message": "API key daily spending limit exceeded",
                        }
                    },
                    status=429,
                )

    user = getattr(api_key, "user", None)
    if user is None:
        return None
    balance = getattr(user, "balance", None)
    if balance is None and getattr(user, "id", None):
        balance = AccountStateService.get_balance(user.id)
    if balance is None:
        return None
    if balance <= Decimal("0"):
        user_id = _valid_uuid(getattr(user, "id", None))
        if user_id and has_usable_request_quota(user_id, model):
            return None
        return JsonResponse(
            {"error": {"type": "insufficient_balance", "message": "Insufficient balance"}},
            status=402,
        )
    return None


def _iter_text_for_token_estimate(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        parts: list[str] = []
        for key in ("text", "content", "partial_json"):
            parts.extend(_iter_text_for_token_estimate(value.get(key)))
        return parts
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            parts.extend(_iter_text_for_token_estimate(item))
        return parts
    return [str(value)]


def _estimate_input_tokens(body: dict) -> int:
    """Cheap lower-bound token estimate for preflight credit checks."""
    text_parts: list[str] = []
    text_parts.extend(_iter_text_for_token_estimate(body.get("system")))
    for message in body.get("messages", []) or []:
        if isinstance(message, dict):
            text_parts.extend(_iter_text_for_token_estimate(message.get("content")))
    for item in body.get("input", []) or []:
        text_parts.extend(_iter_text_for_token_estimate(item))
    text = "\n".join(part for part in text_parts if part)
    if not text:
        text = json.dumps(body, ensure_ascii=False, default=str)
    return max(1, (len(text) + 3) // 4)


def _check_estimated_input_cost(
    api_key: Optional[ApiKey],
    model: str,
    body: dict,
) -> Optional[JsonResponse]:
    user = getattr(api_key, "user", None) if api_key else None
    if user is None:
        return None
    user_id = _valid_uuid(getattr(user, "id", None))
    if not user_id:
        return None
    if user_id and has_usable_request_quota(user_id, model):
        return None

    balance = getattr(user, "balance", None)
    if balance is None and user_id:
        balance = AccountStateService.get_balance(user_id)
    if balance is None:
        return None

    input_tokens = _estimate_input_tokens(body)
    costs = CostService.calculate(model, input_tokens=input_tokens)
    estimated_credits = costs.get("charged_credits", Decimal("0"))
    if estimated_credits > balance:
        return JsonResponse(
            {
                "error": {
                    "type": "insufficient_balance",
                    "message": "Insufficient balance for estimated input cost",
                    "estimated_input_tokens": input_tokens,
                    "estimated_credits": str(estimated_credits),
                    "balance": str(balance),
                }
            },
            status=402,
        )
    return None


async def _record_and_bill(
    *,
    request_id: str,
    provider: Provider,
    api_key: Optional[ApiKey],
    model: str,
    provider_model: str,
    app_type: str,
    user_agent: str = "",
    trace_id: str = "",
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    latency_ms: int,
    first_token_ms: int | None = None,
    status_code: int,
    is_streaming: bool,
    client_ip: str,
    error_message: str = "",
) -> None:
    """Enqueue billing asynchronously via Django task backend."""
    import logging

    _logger = logging.getLogger(__name__)
    from gateway.tasks import record_and_bill as _billing_task

    provider_id = str(provider.id) if provider else None
    api_key_id = str(api_key.pk) if api_key else None
    precomputed_costs = None

    if provider_id:
        costs = await sync_to_async(CostService.calculate, thread_sensitive=True)(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
            multiplier=provider.cost_multiplier,
        )
        QuotaStateService.record_usage(provider_id, costs["total_cost_usd"])
        precomputed_costs = {
            "input_cost_usd": str(costs["input_cost_usd"]),
            "output_cost_usd": str(costs["output_cost_usd"]),
            "cache_read_cost_usd": str(costs["cache_read_cost_usd"]),
            "cache_creation_cost_usd": str(costs["cache_creation_cost_usd"]),
            "total_cost_usd": str(costs["total_cost_usd"]),
            "charged_credits": str(costs["charged_credits"]),
            "request_quota_supported": costs["request_quota_supported"],
        }

    payload = dict(
        request_id=request_id,
        provider_id=provider_id,
        api_key_id=api_key_id,
        model=model,
        provider_model=provider_model,
        app_type=app_type,
        user_agent=user_agent,
        trace_id=trace_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_creation_tokens=cache_creation_tokens,
        latency_ms=latency_ms,
        first_token_ms=first_token_ms,
        status_code=status_code,
        is_streaming=is_streaming,
        client_ip=client_ip,
        error_message=error_message,
        precomputed_costs=precomputed_costs,
    )

    try:
        await _billing_task.aenqueue(**payload)
    except Exception as exc:
        _logger.warning(
            "billing aenqueue failed, falling back to sync: request_id=%s model=%s error=%s",
            request_id, model, exc,
        )
        try:
            from gateway.tasks import process_record_and_bill
            await sync_to_async(process_record_and_bill, thread_sensitive=True)(**payload)
        except Exception as fallback_exc:
            _logger.error(
                "billing sync fallback also failed: request_id=%s model=%s error=%s",
                request_id, model, fallback_exc,
                exc_info=True,
            )
            _write_dead_letter(payload)


# ── Streaming response wrapper ────────────────────────────────────────────────


async def _stream_with_failover(
    *,
    providers: list,
    body: dict,
    model: str,
    client_protocol: str,
    api_key: Optional[ApiKey],
    app_type: str,
    user_agent: str = "",
    request_id: str,
    request=None,
    trace_id: str = "",
    auth_ms: int = 0,
    select_ms: int = 0,
    request_started: float | None = None,
    start: float,
    client_ip: str,
    max_attempts: int,
    max_key_attempts: int,
    timeout: int,
) -> AsyncGenerator[bytes, None]:
    """Async generator: iterate providers + keys with pre-first-byte failover.

    Yields SSE-formatted bytes.  Billing happens inside the generator so tokens
    are counted even if the stream terminates mid-flight.
    """
    last_error = "All providers failed"
    request_started = request_started or start

    for provider in providers[:max_attempts]:
        effective_protocol, url = _select_protocol_and_url(provider, client_protocol)
        needs_bridge = client_protocol != effective_protocol
        if not url:
            continue

        tried_key_ids: list = []
        committed = False  # True once we've sent the first byte to the client

        for key_attempt in range(max_key_attempts):
            # Acquire key: pool round-robin first, fall back to provider.api_key
            key = await sync_to_async(KeyPool.get_key, thread_sensitive=False)(str(provider.id))
            if not key:
                if key_attempt == 0 and provider.api_key:
                    key = provider  # single inline-key fallback
                else:
                    break  # no more keys for this provider

            key_id = getattr(key, "id", "provider")
            if key_id in tried_key_ids:
                break  # pool returned same key twice – no more options
            tried_key_ids.append(key_id)

            headers = _build_headers(provider, key, effective_protocol, request)
            provider_model = await sync_to_async(
                ModelMappingService.resolve, thread_sensitive=False
            )(model, str(provider.id))
            if needs_bridge and client_protocol == "anthropic" and effective_protocol == "openai":
                send_body = AnthropicAdapter.to_openai({**body, "model": provider_model})
            elif needs_bridge and client_protocol == "openai" and effective_protocol == "anthropic":
                send_body = OpenAIAdapter.to_anthropic({**body, "model": provider_model})
            else:
                send_body = _prepare_upstream_body(
                    body, provider, url, effective_protocol, provider_model
                )
            collected_lines: list[str] = []

            try:
                client = get_async_client(
                    protocol=effective_protocol or client_protocol,
                    timeout=timeout,
                    streaming=True,
                )
                async with client.stream("POST", url, json=send_body, headers=headers) as resp:
                    # ── Pre-first-byte validation ──────────────────────
                    if resp.status_code >= 400:
                        error_body = await resp.aread()
                        logger.warning(
                            "Upstream error: provider=%s url=%s status=%s body=%s",
                            provider.name,
                            url,
                            resp.status_code,
                            error_body[:500] if error_body else "",
                        )
                        decision = _classify_upstream_error(
                            resp.status_code,
                            error_body,
                            retry_after=_retry_after_from_headers(dict(resp.headers), 30),
                        )
                        last_error = decision.last_error
                        if decision.cooldown_seconds > 0:
                            await sync_to_async(_key_cooldown)(key, decision.cooldown_seconds)
                        if decision.key_error:
                            await sync_to_async(_key_error)(key, decision.key_error)
                        if decision.mark_provider_failed:
                            await sync_to_async(HealthService.record_failure)(
                                str(provider.id), decision.provider_error or decision.last_error
                            )
                            await sync_to_async(HealthService.record_model_failure)(
                                str(provider.id), model, decision.provider_error or decision.last_error
                            )
                        if decision.mark_provider_failed_on_exhausted and key_attempt + 1 >= max_key_attempts:
                            await sync_to_async(HealthService.record_failure)(
                                str(provider.id), decision.provider_error or decision.last_error
                            )
                            await sync_to_async(HealthService.record_model_failure)(
                                str(provider.id), model, decision.provider_error or decision.last_error
                            )
                            break
                        if decision.action == "skip_provider":
                            break
                        continue

                    # ── First byte OK: commit to this stream ───────────
                    committed = True
                    stream_ok = True
                    stream_error = ""
                    first_token_ms: int | None = None
                    success_recorded = False
                    try:
                        if needs_bridge and client_protocol == "anthropic" and effective_protocol == "openai":
                            # Bridge: collect raw OpenAI SSE lines, convert to Anthropic SSE
                            async def _raw_lines():
                                async for line in resp.aiter_lines():
                                    if line:
                                        collected_lines.append(line)
                                        yield line
                            async for evt in AnthropicAdapter.stream_from_openai(
                                _raw_lines(), model=model, message_id=request_id
                            ):
                                if first_token_ms is None:
                                    first_token_ms = int((time.monotonic() - start) * 1000)
                                yield evt.encode()
                                if not success_recorded:
                                    await sync_to_async(_key_success)(key)
                                    await sync_to_async(HealthService.record_success)(
                                        str(provider.id), first_token_ms
                                    )
                                    await sync_to_async(HealthService.record_model_success)(
                                        str(provider.id), model, first_token_ms
                                    )
                                    success_recorded = True
                        elif needs_bridge and client_protocol == "openai" and effective_protocol == "anthropic":
                            # Bridge: collect raw Anthropic SSE lines, convert to OpenAI SSE
                            async def _raw_lines():
                                async for line in resp.aiter_lines():
                                    if line:
                                        collected_lines.append(line)
                                        yield line
                            async for evt in OpenAIAdapter.stream_from_anthropic(
                                _raw_lines(), model=model, completion_id=request_id
                            ):
                                if first_token_ms is None:
                                    first_token_ms = int((time.monotonic() - start) * 1000)
                                yield evt.encode()
                                if not success_recorded:
                                    await sync_to_async(_key_success)(key)
                                    await sync_to_async(HealthService.record_success)(
                                        str(provider.id), first_token_ms
                                    )
                                    await sync_to_async(HealthService.record_model_success)(
                                        str(provider.id), model, first_token_ms
                                    )
                                    success_recorded = True
                        else:
                            event_lines: list[str] = []
                            rewrite_anthropic_for_claude = (
                                client_protocol == "anthropic"
                                and effective_protocol == "anthropic"
                                and app_type == "claude-code"
                                and _provider_looks_like_qianfan(provider, url)
                            )
                            rewrite_state: dict = {}
                            async for line in resp.aiter_lines():
                                if line:
                                    line = _normalize_sse_line(line)
                                    event_lines.append(line)
                                    collected_lines.append(line)
                                    if first_token_ms is None:
                                        first_token_ms = int((time.monotonic() - start) * 1000)
                                    continue

                                if not event_lines:
                                    continue

                                if not _sse_event_has_data(event_lines):
                                    continue

                                if rewrite_anthropic_for_claude:
                                    event_lines = _rewrite_anthropic_sse_for_claude_code(
                                        event_lines, rewrite_state
                                    )
                                    if not event_lines:
                                        continue

                                yield _encode_sse_event(event_lines)
                                event_lines = []
                                if not success_recorded:
                                    await sync_to_async(_key_success)(key)
                                    await sync_to_async(HealthService.record_success)(
                                        str(provider.id), first_token_ms
                                    )
                                    await sync_to_async(HealthService.record_model_success)(
                                        str(provider.id), model, first_token_ms
                                    )
                                    success_recorded = True

                            if event_lines:
                                if _sse_event_has_data(event_lines):
                                    if rewrite_anthropic_for_claude:
                                        event_lines = _rewrite_anthropic_sse_for_claude_code(
                                            event_lines, rewrite_state
                                        )
                                    if event_lines:
                                        yield _encode_sse_event(event_lines)
                                        if not success_recorded:
                                            await sync_to_async(_key_success)(key)
                                            await sync_to_async(HealthService.record_success)(
                                                str(provider.id), first_token_ms
                                            )
                                            await sync_to_async(HealthService.record_model_success)(
                                                str(provider.id), model, first_token_ms
                                            )
                                            success_recorded = True
                    except Exception as exc:
                        stream_ok = False
                        stream_error = str(exc)[:200]
                        logger.warning(
                            "Upstream stream interrupted: provider=%s url=%s model=%s error=%s",
                            provider.name,
                            url,
                            model,
                            stream_error,
                        )
                    finally:
                        if stream_ok and committed and not success_recorded:
                            latency = int((time.monotonic() - start) * 1000)
                            await sync_to_async(_key_success)(key)
                            await sync_to_async(HealthService.record_success)(
                                str(provider.id), latency
                            )
                            await sync_to_async(HealthService.record_model_success)(
                                str(provider.id), model, latency
                            )
                            success_recorded = True
                        if not stream_ok:
                            await sync_to_async(_key_error)(key, stream_error)
                            await sync_to_async(HealthService.record_failure)(
                                str(provider.id), stream_error
                            )
                            await sync_to_async(HealthService.record_model_failure)(
                                str(provider.id), model, stream_error
                            )
                        # Always record billing for what was received
                        input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = _extract_usage_from_sse(
                            collected_lines, effective_protocol
                        )
                        latency_ms = int((time.monotonic() - start) * 1000)
                        await _record_and_bill(
                            request_id=request_id,
                            provider=provider,
                            api_key=api_key,
                            model=model,
                            provider_model=provider_model,
                            app_type=app_type,
                            user_agent=user_agent,
                            trace_id=trace_id,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                            cache_read_tokens=cache_read_tokens,
                            cache_creation_tokens=cache_creation_tokens,
                            latency_ms=latency_ms,
                            first_token_ms=first_token_ms,
                            status_code=200 if stream_ok else 502,
                            is_streaming=True,
                            client_ip=client_ip,
                            error_message=stream_error,
                        )
                        _emit_request_trace(
                            trace_id=trace_id,
                            request_id=request_id,
                            model=model,
                            protocol=client_protocol,
                            provider_name=provider.name,
                            status_code=200 if stream_ok else 502,
                            auth_ms=auth_ms,
                            select_ms=select_ms,
                            upstream_ms=latency_ms,
                            total_ms=int((time.monotonic() - request_started) * 1000),
                            first_token_ms=first_token_ms,
                        )
                    return  # Stream done (success or mid-flight error) – exit generator

            except httpx.TimeoutException:
                last_error = "Upstream timeout"
                logger.warning("Upstream timeout: provider=%s url=%s model=%s", provider.name, url, model)
                await sync_to_async(HealthService.record_failure)(str(provider.id), "timeout")
                await sync_to_async(HealthService.record_model_failure)(
                    str(provider.id), model, "timeout"
                )
                await sync_to_async(_key_cooldown)(key, GatewayConfigService.get("cooldown_timeout", 60))
                # Try next key
            except Exception as exc:
                if committed:
                    # Stream died after first byte was sent – nothing more to do
                    return
                last_error = str(exc)[:200]
                logger.error(
                    "Upstream connection error: provider=%s url=%s model=%s error=%s",
                    provider.name,
                    url,
                    model,
                    last_error,
                )
                await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                await sync_to_async(HealthService.record_model_failure)(
                    str(provider.id), model, last_error
                )
                # Try next key

        # All keys for this provider exhausted without success – CB already updated per error

    # All providers failed
    yield (
        f'data: {{"error": {{"type": "upstream_error", "message": "{last_error}"}}}}\n\n'
        f"data: [DONE]\n\n"
    ).encode()
    _emit_request_trace(
        trace_id=trace_id,
        request_id=request_id,
        model=model,
        protocol=client_protocol,
        provider_name="",
        status_code=503,
        auth_ms=auth_ms,
        select_ms=select_ms,
        upstream_ms=0,
        total_ms=int((time.monotonic() - request_started) * 1000),
        first_token_ms=None,
    )


# ── Core failover dispatcher ──────────────────────────────────────────────────


async def _dispatch(
    *,
    request,
    body: dict,
    model: str,
    protocol: str,  # "openai" | "anthropic" | "gemini"
    app_type: str,
    is_stream: bool,
    request_id: str,
) -> JsonResponse | StreamingHttpResponse:
    """Authenticate, check balance, then attempt providers with key failover."""
    request_started = time.monotonic()
    trace_id = _trace_id_from_request(request, request_id)
    auth_started = request_started
    api_key, err = await sync_to_async(_authenticate, thread_sensitive=False)(request)
    auth_ms = int((time.monotonic() - auth_started) * 1000)
    if err:
        return _attach_request_id(err, request_id)

    user_agent = _client_header(request, "User-Agent")
    detected_app_type = _detect_client_app(request, app_type)

    balance_err = await sync_to_async(_check_balance, thread_sensitive=False)(api_key, model)
    if balance_err:
        return _attach_request_id(balance_err, request_id)

    estimated_cost_err = await sync_to_async(_check_estimated_input_cost, thread_sensitive=False)(
        api_key, model, body
    )
    if estimated_cost_err:
        return _attach_request_id(estimated_cost_err, request_id)

    select_started = time.monotonic()
    providers = await sync_to_async(_select_providers, thread_sensitive=False)(model)
    select_ms = int((time.monotonic() - select_started) * 1000)
    if not providers:
        if await sync_to_async(_has_configured_provider, thread_sensitive=False)(model):
            return _attach_request_id(JsonResponse(
                {
                    "error": {
                        "type": "provider_unavailable",
                        "message": f"No available provider for model: {model}",
                    }
                },
                status=503,
            ), request_id)
        return _attach_request_id(JsonResponse(
            {"error": {"type": "model_not_found", "message": f"No provider for model: {model}"}},
            status=404,
        ), request_id)

    max_attempts = GatewayConfigService.get("max_provider_attempts", 4)
    max_key_attempts = GatewayConfigService.get("max_key_attempts_per_provider", 3)
    timeout = GatewayConfigService.get("request_timeout", 120)
    stream_timeout = GatewayConfigService.get("stream_timeout", 300)
    start = time.monotonic()
    client_ip = request.META.get("REMOTE_ADDR", "")
    last_error = "All providers failed"

    # ── Streaming path: delegate entirely to failover generator ──────────────
    if is_stream:
        gen = _stream_with_failover(
            providers=providers,
            body=body,
            model=model,
            client_protocol=protocol,
            api_key=api_key,
            app_type=detected_app_type,
            user_agent=user_agent,
            request_id=request_id,
            request=request,
            trace_id=trace_id,
            auth_ms=auth_ms,
            select_ms=select_ms,
            request_started=request_started,
            start=start,
            client_ip=client_ip,
            max_attempts=max_attempts,
            max_key_attempts=max_key_attempts,
            timeout=stream_timeout,
        )
        response = StreamingHttpResponse(gen, content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        response["X-Request-Id"] = request_id
        return response

    # ── Non-streaming path: two-level failover (provider → key) ──────────────
    for provider in providers[:max_attempts]:
        effective_protocol, url = _select_protocol_and_url(provider, protocol)
        needs_bridge = protocol != effective_protocol
        if not url:
            continue

        tried_key_ids: list = []
        provider_succeeded = False

        for key_attempt in range(max_key_attempts):
            # Acquire key
            key = await sync_to_async(KeyPool.get_key, thread_sensitive=False)(str(provider.id))
            if not key:
                if key_attempt == 0 and provider.api_key:
                    key = provider  # single inline-key fallback
                else:
                    break

            key_id = getattr(key, "id", "provider")
            if key_id in tried_key_ids:
                break  # pool returned same key twice – no more options
            tried_key_ids.append(key_id)

            headers = _build_headers(provider, key, effective_protocol, request)
            provider_model = await sync_to_async(
                ModelMappingService.resolve, thread_sensitive=False
            )(model, str(provider.id))
            if needs_bridge and protocol == "anthropic" and effective_protocol == "openai":
                send_body = AnthropicAdapter.to_openai({**body, "model": provider_model})
            elif needs_bridge and protocol == "openai" and effective_protocol == "anthropic":
                send_body = OpenAIAdapter.to_anthropic({**body, "model": provider_model})
            else:
                send_body = _prepare_upstream_body(
                    body, provider, url, effective_protocol, provider_model
                )

            try:
                upstream_started = time.monotonic()
                result = await _post_json(url, headers, send_body, timeout)
                status_code, resp_data = result
                latency = int((time.monotonic() - start) * 1000)
                upstream_ms = int((time.monotonic() - upstream_started) * 1000)

                if status_code >= 400:
                    logger.warning(
                        "Upstream error (non-stream): provider=%s url=%s status=%s body=%s",
                        provider.name,
                        url,
                        status_code,
                        str(resp_data)[:500],
                    )
                    decision = _classify_upstream_error(
                        status_code,
                        resp_data,
                        retry_after=_retry_after_seconds(result, 30),
                    )
                    last_error = decision.last_error
                    if decision.cooldown_seconds > 0:
                        await sync_to_async(_key_cooldown)(key, decision.cooldown_seconds)
                    if decision.key_error:
                        await sync_to_async(_key_error)(key, decision.key_error)
                    if decision.mark_provider_failed:
                        await sync_to_async(HealthService.record_failure)(
                            str(provider.id), decision.provider_error or decision.last_error
                        )
                        await sync_to_async(HealthService.record_model_failure)(
                            str(provider.id), model, decision.provider_error or decision.last_error
                        )
                    if decision.mark_provider_failed_on_exhausted and key_attempt + 1 >= max_key_attempts:
                        await sync_to_async(HealthService.record_failure)(
                            str(provider.id), decision.provider_error or decision.last_error
                        )
                        await sync_to_async(HealthService.record_model_failure)(
                            str(provider.id), model, decision.provider_error or decision.last_error
                        )
                        break
                    if decision.action == "skip_provider":
                        break
                    continue

                # 2xx / 3xx → success
                provider_succeeded = True
                await sync_to_async(_key_success)(key)
                await sync_to_async(HealthService.record_success)(str(provider.id), latency)
                await sync_to_async(HealthService.record_model_success)(
                    str(provider.id), model, upstream_ms
                )

                input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = _extract_usage_tokens(
                    resp_data, effective_protocol
                )

                await _record_and_bill(
                    request_id=request_id,
                    provider=provider,
                    api_key=api_key,
                    model=model,
                    provider_model=provider_model,
                    app_type=detected_app_type,
                    user_agent=user_agent,
                    trace_id=trace_id,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cache_read_tokens=cache_read_tokens,
                    cache_creation_tokens=cache_creation_tokens,
                    latency_ms=latency,
                    status_code=status_code,
                    is_streaming=False,
                    client_ip=client_ip,
                )
                if needs_bridge and protocol == "anthropic" and effective_protocol == "openai":
                    resp_data = AnthropicAdapter.from_openai(resp_data)
                elif needs_bridge and protocol == "openai" and effective_protocol == "anthropic":
                    resp_data = OpenAIAdapter.from_anthropic(resp_data)
                response = JsonResponse(resp_data, status=status_code, safe=False)
                _emit_request_trace(
                    trace_id=trace_id,
                    request_id=request_id,
                    model=model,
                    protocol=protocol,
                    provider_name=provider.name,
                    status_code=status_code,
                    auth_ms=auth_ms,
                    select_ms=select_ms,
                    upstream_ms=upstream_ms,
                    total_ms=int((time.monotonic() - request_started) * 1000),
                    first_token_ms=None,
                )
                return _attach_request_id(response, request_id)

            except httpx.TimeoutException:
                last_error = "Upstream timeout"
                logger.warning("Upstream timeout (non-stream): provider=%s url=%s model=%s", provider.name, url, model)
                await sync_to_async(_key_cooldown)(key, GatewayConfigService.get("cooldown_timeout", 60))
                await sync_to_async(_key_error)(key, "timeout")
                if key_attempt + 1 >= max_key_attempts:
                    await sync_to_async(HealthService.record_failure)(str(provider.id), "timeout")
                    await sync_to_async(HealthService.record_model_failure)(
                        str(provider.id), model, "timeout"
                    )
                    break
                continue
            except Exception as exc:
                last_error = str(exc)[:200]
                logger.error(
                    "Upstream connection error (non-stream): provider=%s url=%s model=%s error=%s",
                    provider.name,
                    url,
                    model,
                    last_error,
                )
                await sync_to_async(_key_error)(key, last_error)
                if key_attempt + 1 >= max_key_attempts:
                    await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                    await sync_to_async(HealthService.record_model_failure)(
                        str(provider.id), model, last_error
                    )
                    break
                continue

        # All keys for this provider exhausted; if no success, update CB one final time
        # (ensures CB state is updated even when errors were purely key-level, e.g. all 401s)
        if not provider_succeeded and tried_key_ids:
            await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
            await sync_to_async(HealthService.record_model_failure)(
                str(provider.id), model, last_error
            )

    response = JsonResponse(
        {"error": {"type": "upstream_error", "message": last_error}}, status=503
    )
    _emit_request_trace(
        trace_id=trace_id,
        request_id=request_id,
        model=model,
        protocol=protocol,
        provider_name="",
        status_code=503,
        auth_ms=auth_ms,
        select_ms=select_ms,
        upstream_ms=0,
        total_ms=int((time.monotonic() - request_started) * 1000),
        first_token_ms=None,
    )
    return _attach_request_id(response, request_id)


# ── Public endpoint views ─────────────────────────────────────────────────────


@require_GET
def openai_models(request):
    providers = Provider.objects.filter(is_enabled=True)
    models = []
    seen: set[str] = set()
    for p in providers:
        for m in p.supported_models or []:
            if m not in seen:
                seen.add(m)
                models.append(
                    {"id": m, "object": "model", "owned_by": p.provider_type or "soloapi"}
                )
    return JsonResponse({"object": "list", "data": models})


@csrf_exempt
async def openai_chat_completions(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400
        )
    from gateway.adapters.anthropic_adapter import AnthropicAdapter
    for msg in body.get("messages", []):
        msg["content"] = AnthropicAdapter._normalize_content(msg.get("content", ""))
    model = body.get("model", "")
    if not model:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Missing 'model' field"}},
            status=400,
        )
    return await _dispatch(
        request=request,
        body=body,
        model=model,
        protocol="openai",
        app_type="codex",
        is_stream=bool(body.get("stream", False)),
        request_id=f"chatcmpl-{uuid.uuid4().hex[:24]}",
    )


@csrf_exempt
async def openai_responses(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400
        )
    chat_body = OpenAIAdapter.responses_to_chat(body)
    model = chat_body.get("model", "")
    if not model:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Missing 'model' field"}},
            status=400,
        )

    result = await _dispatch(
        request=request,
        body=chat_body,
        model=model,
        protocol="openai",
        app_type="codex",
        is_stream=bool(chat_body.get("stream", False)),
        request_id=f"resp-{uuid.uuid4().hex[:24]}",
    )

    # Convert chat response back to Responses API format for non-streaming
    if isinstance(result, JsonResponse) and result.status_code == 200:
        chat_resp = json.loads(result.content)
        resp_data = OpenAIAdapter.chat_to_response(chat_resp, body)
        return JsonResponse(resp_data, safe=False)

    return result


@csrf_exempt
async def anthropic_messages(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400
        )
    body = AnthropicAdapter.normalize_request(body)
    model = body.get("model", "")
    if not model:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Missing 'model' field"}},
            status=400,
        )
    return await _dispatch(
        request=request,
        body=body,
        model=model,
        protocol="anthropic",
        app_type="claude",
        is_stream=bool(body.get("stream", False)),
        request_id=f"msg-{uuid.uuid4().hex[:24]}",
    )


@csrf_exempt
async def gemini_generate(request, model: str):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400
        )

    request_started = time.monotonic()
    request_id = f"gem-{uuid.uuid4().hex[:24]}"
    trace_id = _trace_id_from_request(request, request_id)
    auth_started = request_started
    api_key, err = await sync_to_async(_authenticate, thread_sensitive=False)(request)
    auth_ms = int((time.monotonic() - auth_started) * 1000)
    if err:
        return _attach_request_id(err, request_id)

    balance_err = await sync_to_async(_check_balance, thread_sensitive=False)(api_key, model)
    if balance_err:
        return _attach_request_id(balance_err, request_id)

    select_started = time.monotonic()
    providers = await sync_to_async(_select_providers, thread_sensitive=False)(model)
    select_ms = int((time.monotonic() - select_started) * 1000)
    if not providers:
        if await sync_to_async(_has_configured_provider, thread_sensitive=False)(model):
            return _attach_request_id(JsonResponse(
                {
                    "error": {
                        "type": "provider_unavailable",
                        "message": f"No available provider for model: {model}",
                    }
                },
                status=503,
            ), request_id)
        return _attach_request_id(JsonResponse(
            {"error": {"type": "model_not_found", "message": f"No provider for model: {model}"}},
            status=404,
        ), request_id)

    max_attempts = GatewayConfigService.get("max_provider_attempts", 4)
    max_key_attempts = GatewayConfigService.get("max_key_attempts_per_provider", 3)
    timeout = GatewayConfigService.get("request_timeout", 120)
    start = time.monotonic()
    client_ip = request.META.get("REMOTE_ADDR", "")
    last_error = "All providers failed"

    for provider in providers[:max_attempts]:
        base = (provider.base_url or "").rstrip("/")
        if not base:
            continue

        # Try provider key pool first, fall back to provider.api_key
        pool_key = await sync_to_async(KeyPool.get_key, thread_sensitive=False)(str(provider.id))
        if pool_key:
            key = pool_key
            key_attempts = max_key_attempts
        elif provider.api_key:
            key = provider
            key_attempts = 1
        else:
            continue

        for _ in range(key_attempts):
            if pool_key:
                key = await sync_to_async(KeyPool.get_key, thread_sensitive=False)(str(provider.id))
                if not key:
                    break

            url = f"{base}/v1beta/models/{model}:generateContent?key={key.api_key}"
            try:
                upstream_started = time.monotonic()
                result = await _post_json(
                    url, {"Content-Type": "application/json"}, body, timeout
                )
                status_code, resp_data = result
                latency = int((time.monotonic() - start) * 1000)
                upstream_ms = int((time.monotonic() - upstream_started) * 1000)

                if status_code >= 400:
                    cooldown_seconds = 60 if status_code != 429 else _retry_after_seconds(result, 30)
                    await sync_to_async(_key_cooldown)(key, cooldown_seconds)
                    last_error = f"Provider error: {status_code}"
                    await sync_to_async(_key_error)(key, last_error)
                    continue

                await sync_to_async(_key_success)(key)
                await sync_to_async(HealthService.record_success)(str(provider.id), latency)
                await sync_to_async(HealthService.record_model_success)(
                    str(provider.id), model, upstream_ms
                )

                input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = _extract_usage_tokens(
                    resp_data, "gemini"
                )

                await _record_and_bill(
                    request_id=request_id,
                    provider=provider,
                    api_key=api_key,
                    model=model,
                    provider_model=model,
                    app_type="gemini",
                    trace_id=trace_id,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cache_read_tokens=cache_read_tokens,
                    cache_creation_tokens=cache_creation_tokens,
                    latency_ms=latency,
                    status_code=status_code,
                    is_streaming=False,
                    client_ip=client_ip,
                )

                response = JsonResponse(resp_data, status=status_code, safe=False)
                _emit_request_trace(
                    trace_id=trace_id,
                    request_id=request_id,
                    model=model,
                    protocol="gemini",
                    provider_name=provider.name,
                    status_code=status_code,
                    auth_ms=auth_ms,
                    select_ms=select_ms,
                    upstream_ms=upstream_ms,
                    total_ms=int((time.monotonic() - request_started) * 1000),
                    first_token_ms=None,
                )
                return _attach_request_id(response, request_id)

            except httpx.TimeoutException:
                last_error = "Upstream timeout"
                await sync_to_async(HealthService.record_failure)(str(provider.id), "timeout")
                await sync_to_async(HealthService.record_model_failure)(
                    str(provider.id), model, "timeout"
                )
            except Exception as exc:
                last_error = str(exc)[:200]
                await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                await sync_to_async(HealthService.record_model_failure)(
                    str(provider.id), model, last_error
                )

    response = JsonResponse(
        {"error": {"type": "upstream_error", "message": last_error}}, status=503
    )
    _emit_request_trace(
        trace_id=trace_id,
        request_id=request_id,
        model=model,
        protocol="gemini",
        provider_name="",
        status_code=503,
        auth_ms=auth_ms,
        select_ms=select_ms,
        upstream_ms=0,
        total_ms=int((time.monotonic() - request_started) * 1000),
        first_token_ms=None,
    )
    return _attach_request_id(response, request_id)


@require_GET
def gemini_models(request):
    providers = Provider.objects.filter(is_enabled=True)
    models = []
    seen: set[str] = set()
    for p in providers:
        for m in p.supported_models or []:
            if m not in seen:
                seen.add(m)
                models.append(
                    {
                        "name": f"models/{m}",
                        "displayName": m,
                        "supportedGenerationMethods": ["generateContent"],
                    }
                )
    return JsonResponse({"models": models})
