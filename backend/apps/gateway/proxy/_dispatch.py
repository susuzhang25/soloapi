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
from datetime import UTC, timedelta
from decimal import Decimal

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

from gateway.proxy._routing import _has_configured_provider, _provider_error_message, _select_providers
from gateway.proxy._upstream import (
    _attach_request_id,
    _build_headers,
    _client_header,
    _detect_client_app,
    _emit_request_trace,
    _prepare_upstream_body,
    _provider_looks_like_qianfan,
    _retry_after_from_headers,
    _retry_after_seconds,
    _select_protocol_and_url,
    _trace_id_from_request,
)
from gateway.proxy._sse import (
    _encode_sse_event,
    _extract_usage_from_sse,
    _normalize_sse_line,
    _rewrite_anthropic_sse_for_claude_code,
    _sse_event_has_data,
)

def _pkg():
    return sys.modules["gateway.proxy"]

def _normalize_client_model(model: str) -> str:
    """Strip client-local prefixes that are not real upstream model IDs."""
    prefix = "custom-local:"
    if isinstance(model, str) and model.startswith(prefix):
        return model[len(prefix) :]
    return model


def _stream_error_chunk(error_type: str, message: str) -> bytes:
    payload = json.dumps({"error": {"type": error_type, "message": message}}, ensure_ascii=False)
    return f"data: {payload}\n\ndata: [DONE]\n\n".encode()

async def _stream_with_failover(
    *,
    providers: list,
    body: dict,
    model: str,
    client_protocol: str,
    api_key: ApiKey | None,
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
            provider_model = await sync_to_async(ModelMappingService.resolve, thread_sensitive=False)(
                model, str(provider.id)
            )
            if needs_bridge and client_protocol == "anthropic" and effective_protocol == "openai":
                send_body = AnthropicAdapter.to_openai({**body, "model": provider_model})
            elif needs_bridge and client_protocol == "openai" and effective_protocol == "anthropic":
                send_body = OpenAIAdapter.to_anthropic({**body, "model": provider_model})
            else:
                send_body = _prepare_upstream_body(body, provider, url, effective_protocol, provider_model)
            collected_lines: list[str] = []

            try:
                client = _pkg().get_async_client(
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
                        decision = classify_upstream_error(
                            resp.status_code,
                            error_body,
                            retry_after=_retry_after_from_headers(dict(resp.headers), 30),
                        )
                        last_error = _provider_error_message(provider, provider_model, decision.last_error)
                        if decision.cooldown_seconds > 0:
                            await sync_to_async(_pkg()._key_cooldown)(key, decision.cooldown_seconds)
                        if decision.key_error:
                            await sync_to_async(_pkg()._key_error)(key, decision.key_error)
                        if decision.mark_provider_failed:
                            await sync_to_async(_pkg().HealthService.record_failure)(
                                str(provider.id),
                                decision.provider_error or last_error,
                                force_circuit_break=decision.force_circuit_break,
                            )
                            await sync_to_async(_pkg().HealthService.record_model_failure)(
                                str(provider.id), model, decision.provider_error or last_error
                            )
                        if decision.mark_provider_failed_on_exhausted and key_attempt + 1 >= max_key_attempts:
                            await sync_to_async(_pkg().HealthService.record_failure)(
                                str(provider.id),
                                decision.provider_error or last_error,
                                force_circuit_break=decision.force_circuit_break,
                            )
                            await sync_to_async(_pkg().HealthService.record_model_failure)(
                                str(provider.id), model, decision.provider_error or last_error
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
                            _collected = collected_lines

                            async def _raw_lines():
                                async for line in resp.aiter_lines():
                                    if line:
                                        _collected.append(line)
                                        yield line

                            async for evt in AnthropicAdapter.stream_from_openai(
                                _raw_lines(), model=model, message_id=request_id
                            ):
                                if first_token_ms is None:
                                    first_token_ms = int((time.monotonic() - start) * 1000)
                                yield evt.encode("utf-8")
                                if not success_recorded:
                                    await sync_to_async(_pkg()._key_success)(key)
                                    await sync_to_async(_pkg().HealthService.record_success)(str(provider.id), first_token_ms)
                                    await sync_to_async(_pkg().HealthService.record_model_success)(
                                        str(provider.id), model, first_token_ms
                                    )
                                    success_recorded = True
                        elif needs_bridge and client_protocol == "openai" and effective_protocol == "anthropic":
                            # Bridge: collect raw Anthropic SSE lines, convert to OpenAI SSE
                            _collected = collected_lines

                            async def _raw_lines():
                                async for line in resp.aiter_lines():
                                    if line:
                                        _collected.append(line)
                                        yield line

                            async for evt in OpenAIAdapter.stream_from_anthropic(
                                _raw_lines(), model=model, completion_id=request_id
                            ):
                                if first_token_ms is None:
                                    first_token_ms = int((time.monotonic() - start) * 1000)
                                yield evt.encode("utf-8")
                                if not success_recorded:
                                    await sync_to_async(_pkg()._key_success)(key)
                                    await sync_to_async(_pkg().HealthService.record_success)(str(provider.id), first_token_ms)
                                    await sync_to_async(_pkg().HealthService.record_model_success)(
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
                                    event_lines = _rewrite_anthropic_sse_for_claude_code(event_lines, rewrite_state)
                                    if not event_lines:
                                        continue

                                encoded = _encode_sse_event(event_lines)
                                yield encoded
                                event_lines = []
                                if not success_recorded:
                                    await sync_to_async(_pkg()._key_success)(key)
                                    await sync_to_async(_pkg().HealthService.record_success)(str(provider.id), first_token_ms)
                                    await sync_to_async(_pkg().HealthService.record_model_success)(
                                        str(provider.id), model, first_token_ms
                                    )
                                    success_recorded = True

                            if event_lines and _sse_event_has_data(event_lines):
                                if rewrite_anthropic_for_claude:
                                    event_lines = _rewrite_anthropic_sse_for_claude_code(event_lines, rewrite_state)
                                if event_lines:
                                    yield _encode_sse_event(event_lines)
                                    if not success_recorded:
                                        await sync_to_async(_pkg()._key_success)(key)
                                        await sync_to_async(_pkg().HealthService.record_success)(
                                            str(provider.id), first_token_ms
                                        )
                                        await sync_to_async(_pkg().HealthService.record_model_success)(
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
                            await sync_to_async(_pkg()._key_success)(key)
                            await sync_to_async(_pkg().HealthService.record_success)(str(provider.id), latency)
                            await sync_to_async(_pkg().HealthService.record_model_success)(str(provider.id), model, latency)
                            success_recorded = True
                        if not stream_ok:
                            await sync_to_async(_pkg()._key_error)(key, stream_error)
                            await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), stream_error)
                            await sync_to_async(_pkg().HealthService.record_model_failure)(
                                str(provider.id), model, stream_error
                            )
                        # Always record billing for what was received
                        input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = _extract_usage_from_sse(
                            collected_lines, effective_protocol
                        )
                        latency_ms = int((time.monotonic() - start) * 1000)
                        await _pkg()._record_and_bill(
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
                await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), "timeout")
                await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, "timeout")
                await sync_to_async(_pkg()._key_cooldown)(key, GatewayConfigService.get("cooldown_timeout", 60))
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
                await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), last_error)
                await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, last_error)
                # Try next key

        # All keys for this provider exhausted without success – CB already updated per error

    # All providers failed
    yield _stream_error_chunk("upstream_error", last_error)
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
    api_key, err = await sync_to_async(_pkg()._authenticate, thread_sensitive=False)(request)
    auth_ms = int((time.monotonic() - auth_started) * 1000)
    if err:
        return _attach_request_id(err, request_id)

    user_agent = _client_header(request, "User-Agent")
    detected_app_type = _detect_client_app(request, app_type)

    balance_err = await sync_to_async(_pkg()._check_balance, thread_sensitive=False)(api_key, model)
    if balance_err:
        return _attach_request_id(balance_err, request_id)

    estimated_cost_err = await sync_to_async(_pkg()._check_estimated_input_cost, thread_sensitive=False)(api_key, model, body)
    if estimated_cost_err:
        return _attach_request_id(estimated_cost_err, request_id)

    select_started = time.monotonic()
    providers = await sync_to_async(_select_providers, thread_sensitive=False)(model)
    select_ms = int((time.monotonic() - select_started) * 1000)
    if not providers:
        if await sync_to_async(_has_configured_provider, thread_sensitive=False)(model):
            return _attach_request_id(
                JsonResponse(
                    {
                        "error": {
                            "type": "provider_unavailable",
                            "message": f"No available provider for model: {model}",
                        }
                    },
                    status=503,
                ),
                request_id,
            )
        return _attach_request_id(
            JsonResponse(
                {"error": {"type": "model_not_found", "message": f"No provider for model: {model}"}},
                status=404,
            ),
            request_id,
        )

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
            provider_model = await sync_to_async(ModelMappingService.resolve, thread_sensitive=False)(
                model, str(provider.id)
            )
            if needs_bridge and protocol == "anthropic" and effective_protocol == "openai":
                send_body = AnthropicAdapter.to_openai({**body, "model": provider_model})
            elif needs_bridge and protocol == "openai" and effective_protocol == "anthropic":
                send_body = OpenAIAdapter.to_anthropic({**body, "model": provider_model})
            else:
                send_body = _prepare_upstream_body(body, provider, url, effective_protocol, provider_model)

            try:
                upstream_started = time.monotonic()
                result = await _pkg()._post_json(url, headers, send_body, timeout)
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
                    decision = classify_upstream_error(
                        status_code,
                        resp_data,
                        retry_after=_retry_after_seconds(result, 30),
                    )
                    last_error = decision.last_error
                    if decision.cooldown_seconds > 0:
                        await sync_to_async(_pkg()._key_cooldown)(key, decision.cooldown_seconds)
                    if decision.key_error:
                        await sync_to_async(_pkg()._key_error)(key, decision.key_error)
                    if decision.mark_provider_failed:
                        await sync_to_async(_pkg().HealthService.record_failure)(
                            str(provider.id),
                            decision.provider_error or decision.last_error,
                            force_circuit_break=decision.force_circuit_break,
                        )
                        await sync_to_async(_pkg().HealthService.record_model_failure)(
                            str(provider.id), model, decision.provider_error or decision.last_error
                        )
                    if decision.mark_provider_failed_on_exhausted and key_attempt + 1 >= max_key_attempts:
                        await sync_to_async(_pkg().HealthService.record_failure)(
                            str(provider.id),
                            decision.provider_error or decision.last_error,
                            force_circuit_break=decision.force_circuit_break,
                        )
                        await sync_to_async(_pkg().HealthService.record_model_failure)(
                            str(provider.id), model, decision.provider_error or decision.last_error
                        )
                        break
                    if decision.action == "skip_provider":
                        break
                    continue

                # 2xx / 3xx → success
                provider_succeeded = True
                await sync_to_async(_pkg()._key_success)(key)
                await sync_to_async(_pkg().HealthService.record_success)(str(provider.id), latency)
                await sync_to_async(_pkg().HealthService.record_model_success)(str(provider.id), model, upstream_ms)

                input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = extract_usage_tokens(
                    resp_data, effective_protocol
                )

                await _pkg()._record_and_bill(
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
                await sync_to_async(_pkg()._key_cooldown)(key, GatewayConfigService.get("cooldown_timeout", 60))
                await sync_to_async(_pkg()._key_error)(key, "timeout")
                if key_attempt + 1 >= max_key_attempts:
                    await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), "timeout")
                    await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, "timeout")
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
                await sync_to_async(_pkg()._key_error)(key, last_error)
                if key_attempt + 1 >= max_key_attempts:
                    await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), last_error)
                    await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, last_error)
                    break
                continue

        # All keys for this provider exhausted; if no success, update CB one final time
        # (ensures CB state is updated even when errors were purely key-level, e.g. all 401s)
        if not provider_succeeded and tried_key_ids:
            await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), last_error)
            await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, last_error)

    response = JsonResponse({"error": {"type": "upstream_error", "message": last_error}}, status=503)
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
                models.append({"id": m, "object": "model", "owned_by": p.provider_type or "soloapi"})
    return JsonResponse({"object": "list", "data": models})


@csrf_exempt
async def openai_chat_completions(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400)
    from gateway.adapters.anthropic_adapter import AnthropicAdapter

    for msg in body.get("messages", []):
        msg["content"] = AnthropicAdapter._normalize_content(msg.get("content", ""))
    model = body.get("model", "")
    if not model:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Missing 'model' field"}},
            status=400,
        )
    model = _normalize_client_model(model)
    body["model"] = model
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
        return JsonResponse({"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400)
    chat_body = OpenAIAdapter.responses_to_chat(body)
    model = chat_body.get("model", "")
    if not model:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Missing 'model' field"}},
            status=400,
        )
    model = _normalize_client_model(model)
    chat_body["model"] = model

    request_id = f"resp-{uuid.uuid4().hex[:24]}"
    result = await _dispatch(
        request=request,
        body=chat_body,
        model=model,
        protocol="openai",
        app_type="codex",
        is_stream=bool(chat_body.get("stream", False)),
        request_id=request_id,
    )

    # Convert chat response back to Responses API format for non-streaming
    if isinstance(result, JsonResponse) and result.status_code == 200:
        chat_resp = json.loads(result.content)
        resp_data = OpenAIAdapter.chat_to_response(chat_resp, body)
        return JsonResponse(resp_data, safe=False)

    if isinstance(result, StreamingHttpResponse) and bool(chat_body.get("stream", False)):
        async def _chat_lines():
            async for chunk in result.streaming_content:
                text = chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)
                for line in text.splitlines():
                    yield line

        response = StreamingHttpResponse(
            OpenAIAdapter.stream_chat_to_response(_chat_lines(), model=model, response_id=request_id),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        return _attach_request_id(response, request_id)

    return result


@csrf_exempt
async def anthropic_messages(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400)
    body = AnthropicAdapter.normalize_request(body)
    model = body.get("model", "")
    if not model:
        return JsonResponse(
            {"error": {"type": "invalid_request", "message": "Missing 'model' field"}},
            status=400,
        )
    model = _normalize_client_model(model)
    body["model"] = model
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
    model = _normalize_client_model(model)
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": {"type": "invalid_request", "message": "Invalid JSON"}}, status=400)

    request_started = time.monotonic()
    request_id = f"gem-{uuid.uuid4().hex[:24]}"
    trace_id = _trace_id_from_request(request, request_id)
    auth_started = request_started
    api_key, err = await sync_to_async(_pkg()._authenticate, thread_sensitive=False)(request)
    auth_ms = int((time.monotonic() - auth_started) * 1000)
    if err:
        return _attach_request_id(err, request_id)

    balance_err = await sync_to_async(_pkg()._check_balance, thread_sensitive=False)(api_key, model)
    if balance_err:
        return _attach_request_id(balance_err, request_id)

    select_started = time.monotonic()
    providers = await sync_to_async(_select_providers, thread_sensitive=False)(model)
    select_ms = int((time.monotonic() - select_started) * 1000)
    if not providers:
        if await sync_to_async(_has_configured_provider, thread_sensitive=False)(model):
            return _attach_request_id(
                JsonResponse(
                    {
                        "error": {
                            "type": "provider_unavailable",
                            "message": f"No available provider for model: {model}",
                        }
                    },
                    status=503,
                ),
                request_id,
            )
        return _attach_request_id(
            JsonResponse(
                {"error": {"type": "model_not_found", "message": f"No provider for model: {model}"}},
                status=404,
            ),
            request_id,
        )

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
                result = await _pkg()._post_json(url, {"Content-Type": "application/json"}, body, timeout)
                status_code, resp_data = result
                latency = int((time.monotonic() - start) * 1000)
                upstream_ms = int((time.monotonic() - upstream_started) * 1000)

                if status_code >= 400:
                    cooldown_seconds = 60 if status_code != 429 else _retry_after_seconds(result, 30)
                    await sync_to_async(_pkg()._key_cooldown)(key, cooldown_seconds)
                    last_error = f"Provider error: {status_code}"
                    await sync_to_async(_pkg()._key_error)(key, last_error)
                    continue

                await sync_to_async(_pkg()._key_success)(key)
                await sync_to_async(_pkg().HealthService.record_success)(str(provider.id), latency)
                await sync_to_async(_pkg().HealthService.record_model_success)(str(provider.id), model, upstream_ms)

                input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = extract_usage_tokens(
                    resp_data, "gemini"
                )

                await _pkg()._record_and_bill(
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
                await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), "timeout")
                await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, "timeout")
            except Exception as exc:
                last_error = str(exc)[:200]
                await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), last_error)
                await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), model, last_error)

    response = JsonResponse({"error": {"type": "upstream_error", "message": last_error}}, status=503)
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
