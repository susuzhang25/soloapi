from __future__ import annotations

import hashlib
import json
import logging
import random
import sys
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import timedelta, timezone
from decimal import Decimal

# Python 3.10 兼容性
UTC = timezone.utc

import httpx
from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import Sum
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter
from apps.billing.calculators import CostService
from apps.wallet.cache import AccountStateService
from gateway.models import ApiKey, Provider, ProviderKey, ProviderModelHealth, RequestLog
from gateway.services.auth_state import AuthStateService
from gateway.services.error_utils import (
    classify_upstream_error,
    extract_usage_tokens,
)
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.health import HealthService
from gateway.services.http_client import get_async_client
from gateway.services.key_pool import KeyPool
from gateway.services.model_mapping import ModelMappingService
from gateway.services.provider_state import ProviderStateManager
from gateway.services.quota import has_usable_request_quota
from gateway.services.quota_state import QuotaStateService

GATEWAY = settings.GATEWAY_SETTINGS
logger = logging.getLogger(__name__)


def _pkg():
    return sys.modules["gateway.proxy"]


@dataclass(slots=True)
class UpstreamResult:
    status_code: int
    data: dict
    headers: dict[str, str]

    def __iter__(self):
        yield self.status_code
        yield self.data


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

    def _ensure_suffix(url: str, suffix: str) -> str:
        """Append *suffix* unless the URL already ends with a matching path segment.

        Handles cases where users include /v1 or /v4 in base_url by detecting
        the version prefix and only appending the remaining path.
        """
        import re as _re

        stripped = url.rstrip("/")
        # Already contains the full suffix (e.g. /v1/chat/completions)
        if suffix in stripped:
            return stripped
        # Split suffix into version + path, e.g. "/v1/chat/completions" → ("/v1", "/chat/completions")
        m = _re.match(r"(/v\d+)(/.+)", suffix)
        if m:
            _, path = m.group(1), m.group(2)
            # URL already ends with any version prefix (/v1, /v4, etc.) – append just the path
            if _re.search(r"/v\d+$", stripped.split("://", 1)[-1]):
                return stripped + path
        return f"{stripped}{suffix}"

    if client_protocol == "openai":
        if oai:
            u = _ensure_suffix(oai, "/v1/chat/completions")
            return "openai", u
        if ant:
            u = _ensure_suffix(ant, "/v1/messages")
            return "anthropic", u

    elif client_protocol == "anthropic":
        if ant:
            u = _ensure_suffix(ant, "/v1/messages")
            return "anthropic", u
        if oai:
            u = _ensure_suffix(oai, "/v1/chat/completions")
            return "openai", u

    # Gemini + base_url fallback (covers gemini client and legacy providers with only base_url)
    base = (provider.base_url or "").rstrip("/")
    if not base:
        return "", ""
    base_lower = base.lower()
    provider_type = (getattr(provider, "provider_type", "") or "").lower()
    if client_protocol == "gemini" or "gemini" in base_lower or "/v1beta" in base_lower:
        u = _ensure_suffix(base, "/v1beta/models") if "gemini" in base_lower or client_protocol == "gemini" else base
        return "gemini", u
    if provider_type == "anthropic" or "anthropic" in base_lower or "/v1/messages" in base_lower:
        u = _ensure_suffix(base, "/v1/messages")
        return "anthropic", u
    u = _ensure_suffix(base, "/v1/chat/completions")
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


def _provider_looks_like_kimi(provider: Provider, url: str, model: str) -> bool:
    text = " ".join(
        [
            getattr(provider, "name", "") or "",
            getattr(provider, "base_url", "") or "",
            getattr(provider, "openai_url", "") or "",
            getattr(provider, "anthropic_url", "") or "",
            url or "",
            model or "",
        ]
    ).lower()
    return any(marker in text for marker in ("kimi", "moonshot"))


def _normalize_kimi_reasoning_tool_messages(body: dict) -> dict:
    """Kimi thinking mode requires reasoning_content on prior assistant tool calls."""
    messages = body.get("messages")
    if not isinstance(messages, list):
        return body

    changed = False
    normalized_messages = []
    for message in messages:
        if not isinstance(message, dict):
            normalized_messages.append(message)
            continue
        if message.get("role") == "assistant" and message.get("tool_calls") and "reasoning_content" not in message:
            normalized_messages.append({**message, "reasoning_content": ""})
            changed = True
        else:
            normalized_messages.append(message)

    if not changed:
        return body
    return {**body, "messages": normalized_messages}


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
    elif protocol == "openai" and _provider_looks_like_kimi(provider, url, model):
        send_body = _normalize_kimi_reasoning_tool_messages(send_body)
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
        ("workbuddy", ("workbuddy",)),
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
    client = _pkg().get_async_client(protocol="json", timeout=timeout)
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
    client = _pkg().get_async_client(protocol="stream", timeout=timeout, streaming=True)
    async with client.stream("POST", url, json=body, headers=headers) as resp:
        if resp.status_code >= 400:
            await resp.aread()
            raise httpx.HTTPStatusError(
                f"Provider error {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        async for chunk in resp.aiter_bytes():
            yield chunk
