"""Async gateway proxy views.

All upstream HTTP calls use httpx.AsyncClient so Django ASGI workers are
never blocked waiting for AI provider responses.

Run with:
    uvicorn soloapi.asgi:application --host 0.0.0.0 --port 8000 --workers 4
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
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
from gateway.services.cost import CostService
from gateway.services.health import HealthService
from gateway.services.http_client import get_async_client
from gateway.services.key_pool import KeyPool
from gateway.services.metrics import MetricsService
from gateway.services.model_mapping import ModelMappingService

GATEWAY = settings.GATEWAY_SETTINGS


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

# ── In-process caches ────────────────────────────────────────────────────────

# Auth cache: 60s TTL
_auth_cache: dict[str, tuple[Optional[ApiKey], float]] = {}
_AUTH_CACHE_TTL = 60  # seconds

# Provider selector cache: 30s TTL (model -> (providers list, timestamp))
_provider_cache: dict[str, tuple[list, float]] = {}
_PROVIDER_CACHE_TTL = 30  # seconds

# Quota check cache: 5 min TTL (provider_id -> (is_over_quota, timestamp))
_quota_cache: dict[str, tuple[bool, float]] = {}
_QUOTA_CACHE_TTL = 300  # 5 minutes


def _is_provider_over_quota(provider: Provider) -> bool:
    """Return True if provider has exceeded its daily or monthly USD spend limit.

    Results are cached for 5 minutes to avoid per-request aggregation queries.
    """
    if not provider.limit_daily_usd and not provider.limit_monthly_usd:
        return False

    cache_key = str(provider.id)
    now = time.monotonic()
    cached = _quota_cache.get(cache_key)
    if cached is not None:
        over, cached_at = cached
        if now - cached_at < _QUOTA_CACHE_TTL:
            return over

    now_dt = timezone.now()

    if provider.limit_daily_usd:
        day_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        daily_spend = (
            RequestLog.objects.filter(
                provider=provider,
                created_at__gte=day_start,
                status_code__lt=500,
            ).aggregate(total=Sum("total_cost_usd"))["total"]
            or Decimal("0")
        )
        if daily_spend >= provider.limit_daily_usd:
            _quota_cache[cache_key] = (True, now)
            return True

    if provider.limit_monthly_usd:
        month_start = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        monthly_spend = (
            RequestLog.objects.filter(
                provider=provider,
                created_at__gte=month_start,
                status_code__lt=500,
            ).aggregate(total=Sum("total_cost_usd"))["total"]
            or Decimal("0")
        )
        if monthly_spend >= provider.limit_monthly_usd:
            _quota_cache[cache_key] = (True, now)
            return True

    _quota_cache[cache_key] = (False, now)
    return False


def _authenticate(request) -> tuple[Optional[ApiKey], Optional[JsonResponse]]:
    """Verify the bearer / x-api-key token.  Results are cached for 60 s."""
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
    now = time.monotonic()

    cached = _auth_cache.get(key_hash)
    if cached is not None:
        api_key, cached_at = cached
        if now - cached_at < _AUTH_CACHE_TTL:
            if api_key is None:
                return None, JsonResponse(
                    {"error": {"type": "auth_error", "message": "Invalid API key"}},
                    status=401,
                )
            return api_key, None

    try:
        api_key = ApiKey.objects.select_related("user").get(
            key_hash=key_hash, is_active=True
        )
        _auth_cache[key_hash] = (api_key, now)
        return api_key, None
    except ApiKey.DoesNotExist:
        _auth_cache[key_hash] = (None, now)
        return None, JsonResponse(
            {"error": {"type": "auth_error", "message": "Invalid API key"}}, status=401
        )


def _invalidate_auth_cache(key_hash: str) -> None:
    _auth_cache.pop(key_hash, None)


def invalidate_auth_cache(key_hash: str | None = None) -> None:
    if key_hash is None:
        _auth_cache.clear()
        return
    _invalidate_auth_cache(key_hash)


def invalidate_provider_caches(provider_id: str | None = None) -> None:
    if provider_id is None:
        _provider_cache.clear()
        _quota_cache.clear()
        return

    _quota_cache.pop(provider_id, None)
    for model, cached in list(_provider_cache.items()):
        providers, _cached_at = cached
        if any(str(provider.id) == provider_id for provider in providers):
            _provider_cache.pop(model, None)


# ── Provider selection with circuit-breaker ───────────────────────────────────


def _select_providers(model: str) -> list[Provider]:
    """Return enabled providers that support *model*, skipping open circuits and over-quota ones."""
    # Collect provider IDs whose circuit breaker is open
    open_circuit_ids = set(
        ProviderHealth.objects.filter(is_healthy=False).values_list(
            "provider_id", flat=True
        )
    )

    # SQLite doesn't support JSONField __contains, so filter in Python
    candidates = list(
        Provider.objects.filter(is_enabled=True)
        .exclude(id__in=open_circuit_ids)
        .order_by("-weight", "sort_index")
    )
    # Skip providers that have exceeded their daily/monthly spend limits
    candidates = [p for p in candidates if not _is_provider_over_quota(p)]

    providers = [p for p in candidates if model in (p.supported_models or [])]

    # Fallback: if no model-specific match, use all candidates
    if not providers:
        providers = candidates

    return providers


# ── URL / header helpers ──────────────────────────────────────────────────────


def _select_protocol_and_url(provider: Provider, client_protocol: str) -> tuple[str, str]:
    """Pick (effective_protocol, url) for *provider* given the client's protocol.

    Priority:
      1. Direct match  – if the provider has a URL for client_protocol, use it (no bridge).
      2. Cross-protocol – if only the other URL is available, use it (bridge applied by caller).
      3. base_url fallback – backward-compat: classify + resolve as before.

    Returns ("", "") when no usable URL is found.
    """
    oai = (provider.openai_url or "").rstrip("/")
    ant = (provider.anthropic_url or "").rstrip("/")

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
    if client_protocol == "gemini" or "gemini" in base_lower or "/v1beta" in base_lower:
        u = base if "/v1beta" in base else f"{base}/v1beta/models"
        return "gemini", u
    if "anthropic" in base_lower or "/v1/messages" in base_lower:
        u = base if "/v1/messages" in base else f"{base}/v1/messages"
        return "anthropic", u
    u = base if "/v1/chat/completions" in base else f"{base}/v1/chat/completions"
    return "openai", u


# Keep old functions as thin wrappers so any external call sites still work.
def _classify_provider(provider: Provider) -> str:
    base = (provider.base_url or "").lower()
    if "anthropic" in base or "/v1/messages" in base:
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


def _build_headers(provider: Provider, key: object, protocol: str = "openai") -> dict:
    api_key_value = getattr(key, "api_key", "") or provider.api_key or ""
    header_name = provider.api_key_header or "Authorization"

    if protocol == "anthropic":
        return {
            "Content-Type": "application/json",
            "x-api-key": api_key_value,
            "anthropic-version": "2023-06-01",
        }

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
) -> tuple[int, dict]:
    """POST JSON and return (status_code, response_dict)."""
    client = get_async_client(protocol="json", timeout=timeout)
    resp = await client.post(url, json=body, headers=headers)
    try:
        data = resp.json()
    except Exception:
        data = {"error": {"message": resp.text[:500]}}
    return resp.status_code, data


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
) -> tuple[int, int]:
    """Best-effort extraction of (input_tokens, output_tokens) from SSE lines."""
    input_tokens = output_tokens = 0
    for line in lines:
        if not line.startswith("data: "):
            continue
        payload = line[6:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue

        if protocol == "openai":
            usage = obj.get("usage") or {}
            if usage:
                input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", input_tokens))
                output_tokens = usage.get("completion_tokens", usage.get("output_tokens", output_tokens))

        elif protocol == "anthropic":
            if obj.get("type") == "message_start":
                u = (obj.get("message") or {}).get("usage") or {}
                input_tokens = u.get("input_tokens", input_tokens)
            elif obj.get("type") == "message_delta":
                u = obj.get("usage") or {}
                output_tokens = u.get("output_tokens", output_tokens)

    return input_tokens, output_tokens


# ── Balance / billing helpers ─────────────────────────────────────────────────


def _check_balance(api_key: Optional[ApiKey]) -> Optional[JsonResponse]:
    """Return 402 if the user has no balance (or no user attached)."""
    user = getattr(api_key, "user", None)
    if user is None:
        return None
    if user.balance <= Decimal("0"):
        return JsonResponse(
            {"error": {"type": "insufficient_balance", "message": "Insufficient balance"}},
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
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    status_code: int,
    is_streaming: bool,
    client_ip: str,
    error_message: str = "",
) -> None:
    """Enqueue billing via Django's async task backend integration."""
    from gateway.tasks import record_and_bill as _billing_task

    provider_id = str(provider.id) if provider else None
    api_key_id = str(api_key.pk) if api_key else None

    await _billing_task.aenqueue(
        **dict(
            request_id=request_id,
            provider_id=provider_id,
            api_key_id=api_key_id,
            model=model,
            provider_model=provider_model,
            app_type=app_type,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            status_code=status_code,
            is_streaming=is_streaming,
            client_ip=client_ip,
            error_message=error_message,
        )
    )


# ── Streaming response wrapper ────────────────────────────────────────────────


async def _stream_with_failover(
    *,
    providers: list,
    body: dict,
    model: str,
    client_protocol: str,
    api_key: Optional[ApiKey],
    app_type: str,
    request_id: str,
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

    for provider in providers[:max_attempts]:
        effective_protocol, url = _select_protocol_and_url(provider, client_protocol)
        needs_bridge = client_protocol != effective_protocol
        if not url:
            continue

        tried_key_ids: list = []
        committed = False  # True once we've sent the first byte to the client

        for key_attempt in range(max_key_attempts):
            # Acquire key: pool round-robin first, fall back to provider.api_key
            key = await sync_to_async(KeyPool.get_key, thread_sensitive=True)(str(provider.id))
            if not key:
                if key_attempt == 0 and provider.api_key:
                    key = provider  # single inline-key fallback
                else:
                    break  # no more keys for this provider

            key_id = getattr(key, "id", "provider")
            if key_id in tried_key_ids:
                break  # pool returned same key twice – no more options
            tried_key_ids.append(key_id)

            headers = _build_headers(provider, key, effective_protocol)
            provider_model = await sync_to_async(
                ModelMappingService.resolve, thread_sensitive=True
            )(model, str(provider.id))
            if needs_bridge and client_protocol == "anthropic" and effective_protocol == "openai":
                send_body = AnthropicAdapter.to_openai({**body, "model": provider_model})
            else:
                send_body = {**body, "model": provider_model}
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
                            sc = resp.status_code
                            last_error = f"HTTP {sc}"
                            if sc in (401, 403):
                                await sync_to_async(_key_cooldown)(key, 600)
                                await sync_to_async(_key_error)(key, f"Auth {sc}")
                                # Key-level error – try next key for this provider
                            elif sc == 429:
                                await sync_to_async(_key_cooldown)(key, 30)
                                # Rate-limited – try next key
                            elif sc == 404:
                                await sync_to_async(_key_cooldown)(key, 60)
                                last_error = "Not found (404)"
                                await sync_to_async(HealthService.record_failure)(
                                    str(provider.id), last_error
                                )
                                break  # config error – skip remaining keys for this provider
                            else:
                                # 5xx or other – provider-level issue
                                await sync_to_async(_key_cooldown)(key, 60)
                                await sync_to_async(HealthService.record_failure)(
                                    str(provider.id), last_error
                                )
                                break  # skip remaining keys for this provider
                            continue  # try next key

                        # ── First byte OK: commit to this stream ───────────
                        committed = True
                        await sync_to_async(_key_success)(key)
                        latency = int((time.monotonic() - start) * 1000)
                        await sync_to_async(HealthService.record_success)(
                            str(provider.id), latency
                        )

                        stream_ok = True
                        stream_error = ""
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
                                    yield evt.encode()
                            else:
                                async for line in resp.aiter_lines():
                                    if line:
                                        collected_lines.append(line)
                                        yield (line + "\n\n").encode()
                        except Exception as exc:
                            stream_ok = False
                            stream_error = str(exc)[:200]
                        finally:
                            # Always record billing for what was received
                            input_tokens, output_tokens = _extract_usage_from_sse(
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
                                input_tokens=input_tokens,
                                output_tokens=output_tokens,
                                latency_ms=latency_ms,
                                status_code=200 if stream_ok else 502,
                                is_streaming=True,
                                client_ip=client_ip,
                                error_message=stream_error,
                            )
                        return  # Stream done (success or mid-flight error) – exit generator

            except httpx.TimeoutException:
                last_error = "Upstream timeout"
                await sync_to_async(HealthService.record_failure)(str(provider.id), "timeout")
                await sync_to_async(_key_cooldown)(key, 60)
                # Try next key
            except Exception as exc:
                if committed:
                    # Stream died after first byte was sent – nothing more to do
                    return
                last_error = str(exc)[:200]
                await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                # Try next key

        # All keys for this provider exhausted without success – CB already updated per error

    # All providers failed
    yield (
        f'data: {{"error": {{"type": "upstream_error", "message": "{last_error}"}}}}\n\n'
        f"data: [DONE]\n\n"
    ).encode()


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
    api_key, err = await sync_to_async(_authenticate, thread_sensitive=True)(request)
    if err:
        return err

    balance_err = await sync_to_async(_check_balance, thread_sensitive=True)(api_key)
    if balance_err:
        return balance_err

    providers = await sync_to_async(_select_providers, thread_sensitive=True)(model)
    if not providers:
        return JsonResponse(
            {"error": {"type": "model_not_found", "message": f"No provider for model: {model}"}},
            status=404,
        )

    max_attempts = GATEWAY.get("max_provider_attempts", 4)
    max_key_attempts = GATEWAY.get("max_key_attempts_per_provider", 3)
    timeout = GATEWAY.get("request_timeout", 120)
    stream_timeout = GATEWAY.get("stream_timeout", 300)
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
            app_type=app_type,
            request_id=request_id,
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
            key = await sync_to_async(KeyPool.get_key, thread_sensitive=True)(str(provider.id))
            if not key:
                if key_attempt == 0 and provider.api_key:
                    key = provider  # single inline-key fallback
                else:
                    break

            key_id = getattr(key, "id", "provider")
            if key_id in tried_key_ids:
                break  # pool returned same key twice – no more options
            tried_key_ids.append(key_id)

            headers = _build_headers(provider, key, effective_protocol)
            provider_model = await sync_to_async(
                ModelMappingService.resolve, thread_sensitive=True
            )(model, str(provider.id))
            if needs_bridge and protocol == "anthropic" and effective_protocol == "openai":
                send_body = AnthropicAdapter.to_openai({**body, "model": provider_model})
            else:
                send_body = {**body, "model": provider_model}

            try:
                status_code, resp_data = await _post_json(url, headers, send_body, timeout)
                latency = int((time.monotonic() - start) * 1000)

                if status_code >= 500:
                    last_error = f"Provider error: {status_code}"
                    await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                    await sync_to_async(_key_cooldown)(key, 60)
                    break  # 5xx is provider-level – skip remaining keys

                if status_code in (401, 403):
                    last_error = f"Auth error: {status_code}"
                    await sync_to_async(_key_cooldown)(key, 600)
                    await sync_to_async(_key_error)(key, last_error)
                    continue  # try next key for this provider

                if status_code == 429:
                    last_error = "Rate limited (429)"
                    await sync_to_async(_key_cooldown)(key, 30)
                    continue  # try next key

                if status_code == 404:
                    last_error = "Not found (404)"
                    await sync_to_async(_key_cooldown)(key, 60)
                    await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                    break  # config error – skip remaining keys

                # 2xx / 3xx → success
                provider_succeeded = True
                await sync_to_async(_key_success)(key)
                await sync_to_async(HealthService.record_success)(str(provider.id), latency)

                usage = resp_data.get("usage") or {}
                input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0))
                output_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0))

                await _record_and_bill(
                    request_id=request_id,
                    provider=provider,
                    api_key=api_key,
                    model=model,
                    provider_model=provider_model,
                    app_type=app_type,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    latency_ms=latency,
                    status_code=status_code,
                    is_streaming=False,
                    client_ip=client_ip,
                )
                if needs_bridge and protocol == "anthropic" and effective_protocol == "openai":
                    resp_data = AnthropicAdapter.from_openai(resp_data)
                return JsonResponse(resp_data, status=status_code, safe=False)

            except httpx.TimeoutException:
                last_error = "Upstream timeout"
                await sync_to_async(HealthService.record_failure)(str(provider.id), "timeout")
                await sync_to_async(_key_cooldown)(key, 60)
                # Timeout is provider-level – skip remaining keys
                break
            except Exception as exc:
                last_error = str(exc)[:200]
                await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)
                break

        # All keys for this provider exhausted; if no success, update CB one final time
        # (ensures CB state is updated even when errors were purely key-level, e.g. all 401s)
        if not provider_succeeded and tried_key_ids:
            await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)

    return JsonResponse(
        {"error": {"type": "upstream_error", "message": last_error}}, status=503
    )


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

    api_key, err = await sync_to_async(_authenticate, thread_sensitive=True)(request)
    if err:
        return err

    balance_err = await sync_to_async(_check_balance, thread_sensitive=True)(api_key)
    if balance_err:
        return balance_err

    providers = await sync_to_async(_select_providers, thread_sensitive=True)(model)
    if not providers:
        return JsonResponse(
            {"error": {"type": "model_not_found", "message": f"No provider for model: {model}"}},
            status=404,
        )

    max_attempts = GATEWAY.get("max_provider_attempts", 4)
    max_key_attempts = GATEWAY.get("max_key_attempts_per_provider", 3)
    timeout = GATEWAY.get("request_timeout", 120)
    start = time.monotonic()
    client_ip = request.META.get("REMOTE_ADDR", "")
    request_id = f"gem-{uuid.uuid4().hex[:24]}"
    last_error = "All providers failed"

    for provider in providers[:max_attempts]:
        base = (provider.base_url or "").rstrip("/")
        if not base:
            continue

        # Try provider key pool first, fall back to provider.api_key
        pool_key = await sync_to_async(KeyPool.get_key, thread_sensitive=True)(str(provider.id))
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
                key = await sync_to_async(KeyPool.get_key, thread_sensitive=True)(str(provider.id))
                if not key:
                    break

            url = f"{base}/v1beta/models/{model}:generateContent?key={key.api_key}"
            try:
                status_code, resp_data = await _post_json(
                    url, {"Content-Type": "application/json"}, body, timeout
                )
                latency = int((time.monotonic() - start) * 1000)

                if status_code >= 400:
                    await sync_to_async(_key_cooldown)(key, 60)
                    last_error = f"Provider error: {status_code}"
                    continue

                await sync_to_async(_key_success)(key)
                await sync_to_async(HealthService.record_success)(str(provider.id), latency)

                usage_meta = (resp_data.get("usageMetadata") or {})
                input_tokens = usage_meta.get("promptTokenCount", 0)
                output_tokens = usage_meta.get("candidatesTokenCount", 0)

                await _record_and_bill(
                    request_id=request_id,
                    provider=provider,
                    api_key=api_key,
                    model=model,
                    provider_model=model,
                    app_type="gemini",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    latency_ms=latency,
                    status_code=status_code,
                    is_streaming=False,
                    client_ip=client_ip,
                )

                return JsonResponse(resp_data, status=status_code, safe=False)

            except httpx.TimeoutException:
                last_error = "Upstream timeout"
                await sync_to_async(HealthService.record_failure)(str(provider.id), "timeout")
            except Exception as exc:
                last_error = str(exc)[:200]
                await sync_to_async(HealthService.record_failure)(str(provider.id), last_error)

    return JsonResponse(
        {"error": {"type": "upstream_error", "message": last_error}}, status=503
    )


@require_GET
def anthropic_models(request):
    providers = Provider.objects.filter(is_enabled=True)
    models = []
    seen: set[str] = set()
    for p in providers:
        for m in p.supported_models or []:
            if m not in seen:
                seen.add(m)
                models.append(
                    {
                        "id": m,
                        "object": "model",
                        "created_at": 0,
                        "display_name": m,
                        "type": "model",
                    }
                )
    return JsonResponse({"object": "list", "data": models})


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
