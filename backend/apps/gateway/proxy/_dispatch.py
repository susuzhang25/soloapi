from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from collections.abc import AsyncGenerator
from decimal import Decimal

import httpx
from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse, StreamingHttpResponse
from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter
from gateway.models import ApiKey
from gateway.services.error_utils import (
    classify_upstream_error,
    extract_usage_tokens,
)
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.key_pool import KeyPool
from gateway.services.model_availability import ModelAvailabilityService
from gateway.services.model_mapping import ModelMappingService
from gateway.services.model_router import ModelRouteError, ModelRouterService

from apps.billing.calculators import CostService
from apps.products.services import product_enabled_model_ids, product_model_config, product_model_policy_snapshot

GATEWAY = settings.GATEWAY_SETTINGS
logger = logging.getLogger(__name__)
PUBLIC_UPSTREAM_ERROR_MESSAGE = "Upstream provider failed"

from gateway.proxy._routing import _has_configured_provider, _provider_error_message, _select_providers
from gateway.proxy._sse import (
    _encode_sse_event,
    _extract_usage_from_sse,
    _normalize_sse_line,
    _rewrite_anthropic_sse_for_claude_code,
    _rewrite_openai_sse_for_workbuddy,
    _sse_event_has_data,
)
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


def _pkg():
    return sys.modules["gateway.proxy"]


def _run_sync_background(func, *args, **kwargs) -> None:
    task = asyncio.create_task(sync_to_async(func, thread_sensitive=False)(*args, **kwargs))

    def _log_task_error(done):
        try:
            done.result()
        except Exception:
            logger.exception("Background gateway state update failed")

    task.add_done_callback(_log_task_error)


def _full_api_key(api_key) -> ApiKey | None:
    if api_key is None:
        return None
    if isinstance(api_key, ApiKey):
        return api_key
    api_key_id = getattr(api_key, "pk", None)
    if not api_key_id:
        return None
    try:
        return ApiKey.objects.select_related(
            "user",
            "account",
            "product_user",
            "workspace_product",
            "workspace_product__workspace",
            "workspace_product__product_definition",
        ).get(pk=api_key_id, is_active=True)
    except (ApiKey.DoesNotExist, TypeError, ValueError, ValidationError):
        return api_key


def _solo_header(request, name: str) -> str:
    return (request.headers.get(name, "") or "").strip()


def _gateway_request_context(request, api_key: ApiKey | None) -> tuple[dict, JsonResponse | None]:
    idempotency_key = _solo_header(request, "Idempotency-Key")
    if getattr(api_key, "key_type", "") != "internal_product_user":
        return {
            "source": "external",
            "task_id": "",
            "run_id": "",
            "agent_id": "",
            "conversation_id": "",
            "context_trace_id": "",
            "step_id": "",
            "model_selection_source": "",
            "model_purpose": "",
            "fallback_used": False,
            "fallback_reason": "",
            "idempotency_key": idempotency_key,
        }, None

    scopes = set(getattr(api_key, "scopes", None) or [])
    if "model_gateway.invoke" not in scopes:
        return {}, JsonResponse(
            {"error": {"type": "forbidden", "message": "Internal key is missing model_gateway.invoke scope"}},
            status=403,
        )
    header_workspace_product_id = _solo_header(request, "X-SoloAPI-Workspace-Product-Id")
    if header_workspace_product_id and header_workspace_product_id.lower() != str(api_key.workspace_product_id).lower():
        return {}, JsonResponse(
            {"error": {"type": "forbidden", "message": "Workspace product context does not match API key"}},
            status=403,
        )
    header_user_id = _solo_header(request, "X-SoloAPI-User-Id")
    if header_user_id and header_user_id.lower() != str(api_key.user_id).lower():
        return {}, JsonResponse(
            {"error": {"type": "forbidden", "message": "User context does not match API key"}},
            status=403,
        )
    return {
        "source": _solo_header(request, "X-SoloAPI-Source") or "internal",
        "task_id": _solo_header(request, "X-SoloAPI-Task-Id"),
        "run_id": _solo_header(request, "X-SoloAPI-Run-Id"),
        "agent_id": _solo_header(request, "X-SoloAPI-Agent-Id"),
        "conversation_id": _solo_header(request, "X-SoloAPI-Conversation-Id"),
        "context_trace_id": _solo_header(request, "X-SoloAPI-Trace-Id"),
        "step_id": _solo_header(request, "X-SoloAPI-Step-Id"),
        "model_selection_source": _solo_header(request, "X-SoloAPI-Model-Selection-Source"),
        "model_purpose": _solo_header(request, "X-SoloAPI-Model-Purpose"),
        "fallback_used": False,
        "fallback_reason": "",
        "idempotency_key": idempotency_key,
    }, None


def _with_gateway_metadata(routing_metadata: dict | None, api_key: ApiKey | None, context: dict) -> dict:
    metadata = dict(routing_metadata or {})
    if context.get("idempotency_key"):
        metadata["idempotency_key"] = context["idempotency_key"]
    if context.get("product_model_policy"):
        metadata["product_model_policy"] = context["product_model_policy"]
    if context.get("source") and context.get("source") != "external":
        metadata["gateway_context"] = {
            key: context.get(key, "")
            for key in (
                "source",
                "task_id",
                "run_id",
                "agent_id",
                "conversation_id",
                "context_trace_id",
                "step_id",
                "model_selection_source",
                "model_purpose",
            )
            if context.get(key)
        }
    if context.get("fallback_used"):
        metadata["fallback_used"] = True
        metadata["fallback_reason"] = context.get("fallback_reason", "")
        metadata["fallback_from_model"] = context.get("fallback_from_model", "")
        metadata["fallback_to_model"] = context.get("fallback_to_model", "")
    return metadata


def _product_fallback_model(api_key: ApiKey | None, failed_model: str, context: dict, reason: str) -> str:
    if not isinstance(api_key, ApiKey):
        return ""
    if getattr(api_key, "key_type", "") != "internal_product_user":
        return ""
    workspace_product = getattr(api_key, "workspace_product", None)
    if not workspace_product:
        return ""
    config = product_model_config(workspace_product)
    if not config["allow_fallback"]:
        return ""
    if context.get("model_selection_source") == "user" and config["user_selection_strictness"] == "strict":
        return ""
    fallback_model = (config["fallback_model_id"] or "").strip().lower()
    failed_model = (failed_model or "").strip().lower()
    if not fallback_model or fallback_model == failed_model:
        return ""
    if fallback_model not in product_enabled_model_ids(workspace_product):
        return ""
    if context.get("fallback_used"):
        return ""
    return fallback_model


def _apply_product_fallback_context(context: dict, *, failed_model: str, fallback_model: str, reason: str) -> None:
    context["fallback_used"] = True
    context["fallback_reason"] = (reason or "product_fallback")[:100]
    context["fallback_from_model"] = failed_model
    context["fallback_to_model"] = fallback_model


def _product_model_policy_error(api_key: ApiKey | None, requested_model: str, context: dict) -> JsonResponse | None:
    if not isinstance(api_key, ApiKey):
        return None
    workspace_product = getattr(api_key, "workspace_product", None)
    if not workspace_product:
        return None
    model_id = (requested_model or "").strip().lower()
    allowed_model_ids = product_enabled_model_ids(workspace_product)
    if model_id not in allowed_model_ids:
        return JsonResponse(
            {"error": {"type": "model_disabled", "message": f"Model is disabled for product: {requested_model}"}},
            status=403,
        )
    config = product_model_config(workspace_product)
    user_selectable = set(config["user_selectable_model_ids"])
    if context.get("model_selection_source") == "user" and user_selectable and model_id not in user_selectable:
        return JsonResponse(
            {"error": {"type": "model_not_allowed", "message": f"User cannot select model: {requested_model}"}},
            status=403,
        )
    return None


def _max_credits_per_call_error(api_key: ApiKey | None, model: str, body: dict) -> JsonResponse | None:
    if not isinstance(api_key, ApiKey):
        return None
    workspace_product = getattr(api_key, "workspace_product", None)
    if not workspace_product:
        return None
    raw_limit = product_model_config(workspace_product).get("max_credits_per_call")
    if raw_limit in (None, ""):
        return None
    try:
        limit = Decimal(str(raw_limit))
    except Exception:
        return None
    if limit <= 0:
        return None
    input_tokens = _pkg()._estimate_input_tokens(body)
    costs = CostService.calculate(model, input_tokens=input_tokens)
    estimated_credits = costs.get("charged_credits", Decimal("0"))
    if estimated_credits > limit:
        return JsonResponse(
            {
                "error": {
                    "type": "budget_exceeded",
                    "message": "Estimated request credits exceed product max_credits_per_call",
                    "estimated_credits": str(estimated_credits),
                    "max_credits_per_call": str(limit),
                }
            },
            status=402,
        )
    return None


def _first_product_disabled(api_key: ApiKey | None, models: list[str]) -> str:
    if not isinstance(api_key, ApiKey):
        return ""
    workspace_product = getattr(api_key, "workspace_product", None)
    if not workspace_product:
        return ""
    enabled_model_ids = product_enabled_model_ids(workspace_product)
    seen: set[str] = set()
    for model in models:
        model_id = (model or "").strip()
        key = model_id.lower()
        if not model_id or key in seen:
            continue
        seen.add(key)
        if key not in enabled_model_ids:
            return model_id
    return ""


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
    billing_model: str | None = None,
    requested_model: str = "",
    routing_mode: str = "",
    routing_metadata: dict | None = None,
    client_protocol: str,
    api_key: ApiKey | None,
    app_type: str,
    user_agent: str = "",
    request_id: str,
    request=None,
    trace_id: str = "",
    gateway_context: dict | None = None,
    auth_ms: int = 0,
    select_ms: int = 0,
    request_started: float | None = None,
    start: float,
    client_ip: str,
    max_attempts: int,
    max_key_attempts: int,
    timeout: int,
    suppress_final_error: bool = False,
) -> AsyncGenerator[bytes, None]:
    """Async generator: iterate providers + keys with pre-first-byte failover.

    Yields SSE-formatted bytes.  Billing happens inside the generator so tokens
    are counted even if the stream terminates mid-flight.
    """
    # Import AsyncHealthService at function scope to avoid circular imports
    from gateway.services.health_async import AsyncHealthService

    last_error = "All providers failed"
    request_started = request_started or start
    billing_model = billing_model or model
    trace_model = requested_model or model
    routing_metadata = routing_metadata or {}
    gateway_context = gateway_context or {}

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
                            await AsyncHealthService.record_failure(
                                str(provider.id),
                                decision.provider_error or last_error,
                                force_circuit_break=decision.force_circuit_break,
                            )
                            await AsyncHealthService.record_model_failure(
                                str(provider.id), model, decision.provider_error or last_error
                            )
                        if decision.mark_provider_failed_on_exhausted and key_attempt + 1 >= max_key_attempts:
                            await AsyncHealthService.record_failure(
                                str(provider.id),
                                decision.provider_error or last_error,
                                force_circuit_break=decision.force_circuit_break,
                            )
                            await AsyncHealthService.record_model_failure(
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
                                    await AsyncHealthService.record_success(str(provider.id), first_token_ms)
                                    await AsyncHealthService.record_model_success(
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
                                    await AsyncHealthService.record_success(str(provider.id), first_token_ms)
                                    await AsyncHealthService.record_model_success(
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
                            rewrite_openai_for_workbuddy = client_protocol == "openai" and app_type == "workbuddy"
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
                                        event_lines = []
                                        continue
                                elif rewrite_openai_for_workbuddy:
                                    event_lines = _rewrite_openai_sse_for_workbuddy(event_lines)
                                    if not event_lines:
                                        event_lines = []
                                        continue

                                encoded = _encode_sse_event(event_lines)
                                yield encoded
                                event_lines = []
                                if not success_recorded:
                                    await sync_to_async(_pkg()._key_success)(key)
                                    await AsyncHealthService.record_success(str(provider.id), first_token_ms)
                                    await AsyncHealthService.record_model_success(
                                        str(provider.id), model, first_token_ms
                                    )
                                    success_recorded = True

                            if event_lines and _sse_event_has_data(event_lines):
                                if rewrite_anthropic_for_claude:
                                    event_lines = _rewrite_anthropic_sse_for_claude_code(event_lines, rewrite_state)
                                elif rewrite_openai_for_workbuddy:
                                    event_lines = _rewrite_openai_sse_for_workbuddy(event_lines)
                                if event_lines:
                                    yield _encode_sse_event(event_lines)
                                    if not success_recorded:
                                        await sync_to_async(_pkg()._key_success)(key)
                                        await AsyncHealthService.record_success(str(provider.id), first_token_ms)
                                        await AsyncHealthService.record_model_success(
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
                            await AsyncHealthService.record_success(str(provider.id), latency)
                            await AsyncHealthService.record_model_success(str(provider.id), model, latency)
                            success_recorded = True
                        if not stream_ok:
                            await sync_to_async(_pkg()._key_error)(key, stream_error)
                            await AsyncHealthService.record_failure(str(provider.id), stream_error)
                            await AsyncHealthService.record_model_failure(str(provider.id), model, stream_error)
                        # Always record billing for what was received
                        input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = _extract_usage_from_sse(
                            collected_lines, effective_protocol
                        )
                        latency_ms = int((time.monotonic() - start) * 1000)
                        await _pkg()._record_and_bill(
                            request_id=request_id,
                            provider=provider,
                            api_key=api_key,
                            model=billing_model,
                            provider_model=provider_model,
                            requested_model=requested_model or model,
                            resolved_model=model,
                            routing_mode=routing_mode,
                            routing_metadata=_with_gateway_metadata(routing_metadata, api_key, gateway_context),
                            app_type=app_type,
                            user_agent=user_agent,
                            trace_id=trace_id,
                            source=gateway_context.get("source", ""),
                            task_id=gateway_context.get("task_id", ""),
                            run_id=gateway_context.get("run_id", ""),
                            agent_id=gateway_context.get("agent_id", ""),
                            conversation_id=gateway_context.get("conversation_id", ""),
                            context_trace_id=gateway_context.get("context_trace_id", ""),
                            step_id=gateway_context.get("step_id", ""),
                            model_selection_source=gateway_context.get("model_selection_source", ""),
                            model_purpose=gateway_context.get("model_purpose", ""),
                            fallback_used=bool(gateway_context.get("fallback_used", False)),
                            fallback_reason=gateway_context.get("fallback_reason", ""),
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
                            model=trace_model,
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
                await AsyncHealthService.record_failure(str(provider.id), "timeout")
                await AsyncHealthService.record_model_failure(str(provider.id), model, "timeout")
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
                await AsyncHealthService.record_failure(str(provider.id), last_error)
                await AsyncHealthService.record_model_failure(str(provider.id), model, last_error)
                # Try next key

        # All keys for this provider exhausted without success – CB already updated per error

    if suppress_final_error:
        return

    # All providers failed
    logger.warning("All streaming upstream providers failed: request_id=%s error=%s", request_id, last_error)
    yield _stream_error_chunk("upstream_error", PUBLIC_UPSTREAM_ERROR_MESSAGE)
    _emit_request_trace(
        trace_id=trace_id,
        request_id=request_id,
        model=trace_model,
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


async def _stream_route_attempts_with_failover(
    *,
    route_attempts: list,
    request,
    body: dict,
    protocol: str,
    api_key: ApiKey | None,
    app_type: str,
    user_agent: str,
    request_id: str,
    trace_id: str,
    gateway_context: dict | None,
    auth_ms: int,
    request_started: float,
    start: float,
    client_ip: str,
    max_attempts: int,
    max_key_attempts: int,
    timeout: int,
) -> AsyncGenerator[bytes, None]:
    # Import AsyncHealthService at function scope to avoid circular imports

    last_error = "All virtual model candidates failed"
    last_index = len(route_attempts) - 1
    gateway_context = gateway_context or {}

    for index, route_decision in enumerate(route_attempts):
        requested_model = route_decision.requested_model or body.get("model", "")
        route_model = route_decision.route_model or requested_model
        billing_model = route_decision.billing_model or route_model

        select_started = time.monotonic()
        providers = await sync_to_async(_select_providers, thread_sensitive=False)(
            route_model,
            route_decision.provider_id,
        )
        select_ms = int((time.monotonic() - select_started) * 1000)
        if not providers:
            last_error = f"No available provider for model: {requested_model}"
            continue

        availability_models = [route_model]
        if route_decision.is_virtual:
            availability_models.extend([requested_model, billing_model])
        disabled_model = await sync_to_async(ModelAvailabilityService.first_disabled, thread_sensitive=False)(
            availability_models
        )
        if disabled_model:
            last_error = f"Model is disabled: {disabled_model}"
            continue
        product_disabled_model = await sync_to_async(_first_product_disabled, thread_sensitive=False)(
            api_key,
            [requested_model],
        )
        if product_disabled_model:
            last_error = f"Model is disabled for product: {product_disabled_model}"
            continue

        balance_err = await sync_to_async(_pkg()._check_balance, thread_sensitive=False)(api_key, billing_model)
        if balance_err:
            yield _stream_error_chunk("billing_error", "Insufficient balance")
            return

        # ── Credit reservation (prevents race conditions) ──────────────────────
        reserved_amount, reservation_err = await sync_to_async(
            _pkg()._reserve_credits_for_request, thread_sensitive=False
        )(api_key, billing_model, body, request_id)
        if reservation_err:
            yield _stream_error_chunk("billing_error", "Insufficient balance for reservation")
            return

        yielded = False
        async for chunk in _stream_with_failover(
            providers=providers,
            body=body,
            model=route_model,
            billing_model=billing_model,
            requested_model=requested_model,
            routing_mode=route_decision.routing_mode,
            routing_metadata=route_decision.routing_metadata,
            client_protocol=protocol,
            api_key=api_key,
            app_type=app_type,
            user_agent=user_agent,
            request_id=request_id,
            request=request,
            trace_id=trace_id,
            gateway_context=gateway_context,
            auth_ms=auth_ms,
            select_ms=select_ms,
            request_started=request_started,
            start=start,
            client_ip=client_ip,
            max_attempts=max_attempts,
            max_key_attempts=max_key_attempts,
            timeout=timeout,
            suppress_final_error=index < last_index,
        ):
            yielded = True
            yield chunk

        if yielded:
            return

    logger.warning("All virtual streaming route attempts failed: request_id=%s error=%s", request_id, last_error)
    yield _stream_error_chunk("upstream_error", PUBLIC_UPSTREAM_ERROR_MESSAGE)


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
    client_ip = request.META.get("REMOTE_ADDR", "")

    # Import AsyncHealthService at function scope to avoid circular imports
    from gateway.services.health_async import AsyncHealthService

    # ── Rate limiting (before authentication) ──────────────────────────────
    from gateway.services.rate_limiter import RateLimiterService

    # IP-based rate limiting (first line of defense)
    ip_limit_result = await sync_to_async(RateLimiterService.check_ip_rate_limit, thread_sensitive=False)(
        client_ip, limit=1000, window_seconds=60
    )
    if not ip_limit_result.allowed:
        response = JsonResponse(
            {
                "error": {
                    "type": "rate_limit_exceeded",
                    "message": f"Rate limit exceeded. Try again in {ip_limit_result.retry_after} seconds.",
                }
            },
            status=429,
        )
        response["X-RateLimit-Limit"] = str(ip_limit_result.limit)
        response["X-RateLimit-Remaining"] = str(ip_limit_result.remaining)
        response["X-RateLimit-Reset"] = str(ip_limit_result.reset_at)
        response["Retry-After"] = str(ip_limit_result.retry_after)
        return _attach_request_id(response, request_id)

    # ── Authentication ──────────────────────────────────────────────────────
    auth_started = request_started
    api_key, err = await sync_to_async(_pkg()._authenticate, thread_sensitive=False)(request)
    auth_ms = int((time.monotonic() - auth_started) * 1000)
    if err:
        return _attach_request_id(err, request_id)
    api_key = await sync_to_async(_full_api_key, thread_sensitive=False)(api_key)
    gateway_context, context_err = await sync_to_async(_gateway_request_context, thread_sensitive=False)(
        request,
        api_key,
    )
    if context_err:
        return _attach_request_id(context_err, request_id)
    if isinstance(api_key, ApiKey) and getattr(api_key, "workspace_product_id", None):
        gateway_context["product_model_policy"] = await sync_to_async(
            product_model_policy_snapshot,
            thread_sensitive=False,
        )(api_key.workspace_product)
    policy_err = await sync_to_async(_product_model_policy_error, thread_sensitive=False)(
        api_key,
        model,
        gateway_context,
    )
    if policy_err:
        return _attach_request_id(policy_err, request_id)

    # ── User/API key rate limiting (after authentication) ──────────────────
    if api_key:
        api_key_limit_result = await sync_to_async(RateLimiterService.check_api_key_rate_limit, thread_sensitive=False)(
            str(api_key.pk), limit=100, window_seconds=60
        )
        if not api_key_limit_result.allowed:
            response = JsonResponse(
                {
                    "error": {
                        "type": "rate_limit_exceeded",
                        "message": f"API key rate limit exceeded. Try again in {api_key_limit_result.retry_after} seconds.",
                    }
                },
                status=429,
            )
            response["X-RateLimit-Limit"] = str(api_key_limit_result.limit)
            response["X-RateLimit-Remaining"] = str(api_key_limit_result.remaining)
            response["X-RateLimit-Reset"] = str(api_key_limit_result.reset_at)
            response["Retry-After"] = str(api_key_limit_result.retry_after)
            return _attach_request_id(response, request_id)

        user = getattr(api_key, "user", None)
        if user:
            user_limit_result = await sync_to_async(RateLimiterService.check_user_rate_limit, thread_sensitive=False)(
                str(user.pk), limit=200, window_seconds=60
            )
            if not user_limit_result.allowed:
                response = JsonResponse(
                    {
                        "error": {
                            "type": "rate_limit_exceeded",
                            "message": f"User rate limit exceeded. Try again in {user_limit_result.retry_after} seconds.",
                        }
                    },
                    status=429,
                )
                response["X-RateLimit-Limit"] = str(user_limit_result.limit)
                response["X-RateLimit-Remaining"] = str(user_limit_result.remaining)
                response["X-RateLimit-Reset"] = str(user_limit_result.reset_at)
                response["Retry-After"] = str(user_limit_result.retry_after)
                return _attach_request_id(response, request_id)

    user_agent = _client_header(request, "User-Agent")
    detected_app_type = _detect_client_app(request, app_type)

    try:
        route_attempts = await sync_to_async(ModelRouterService.resolve_attempts, thread_sensitive=False)(
            model,
            body=body,
            protocol=protocol,
        )
    except ModelRouteError as exc:
        fallback_model = await sync_to_async(_product_fallback_model, thread_sensitive=False)(
            api_key,
            model,
            gateway_context,
            exc.error_type,
        )
        if fallback_model:
            try:
                route_attempts = await sync_to_async(ModelRouterService.resolve_attempts, thread_sensitive=False)(
                    fallback_model,
                    body=body,
                    protocol=protocol,
                )
                _apply_product_fallback_context(
                    gateway_context,
                    failed_model=model,
                    fallback_model=fallback_model,
                    reason=exc.error_type,
                )
            except ModelRouteError:
                return _attach_request_id(
                    JsonResponse({"error": {"type": exc.error_type, "message": exc.message}}, status=exc.status_code),
                    request_id,
                )
        else:
            return _attach_request_id(
                JsonResponse({"error": {"type": exc.error_type, "message": exc.message}}, status=exc.status_code),
                request_id,
            )
    route_decision = route_attempts[0]

    max_attempts = GatewayConfigService.get("max_provider_attempts", 4)
    max_key_attempts = GatewayConfigService.get("max_key_attempts_per_provider", 3)
    timeout = GatewayConfigService.get("request_timeout", 120)
    stream_timeout = GatewayConfigService.get("stream_timeout", 300)
    start = time.monotonic()
    client_ip = request.META.get("REMOTE_ADDR", "")

    if is_stream and route_decision.is_virtual and len(route_attempts) > 1:
        gen = _stream_route_attempts_with_failover(
            route_attempts=route_attempts,
            request=request,
            body=body,
            protocol=protocol,
            api_key=api_key,
            app_type=detected_app_type,
            user_agent=user_agent,
            request_id=request_id,
            trace_id=trace_id,
            auth_ms=auth_ms,
            request_started=request_started,
            start=start,
            client_ip=client_ip,
            max_attempts=max_attempts,
            max_key_attempts=max_key_attempts,
            timeout=stream_timeout,
            gateway_context=gateway_context,
        )
        response = StreamingHttpResponse(gen, content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        response["X-Request-Id"] = request_id
        return response

    requested_model = route_decision.requested_model or model
    route_model = route_decision.route_model or model
    billing_model = route_decision.billing_model or route_model
    trace_model = requested_model if route_decision.is_virtual else route_model

    select_started = time.monotonic()
    providers = await sync_to_async(_select_providers, thread_sensitive=False)(route_model, route_decision.provider_id)
    select_ms = int((time.monotonic() - select_started) * 1000)
    if not providers:
        fallback_model = await sync_to_async(_product_fallback_model, thread_sensitive=False)(
            api_key,
            requested_model,
            gateway_context,
            "provider_unavailable",
        )
        if fallback_model:
            try:
                route_attempts = await sync_to_async(ModelRouterService.resolve_attempts, thread_sensitive=False)(
                    fallback_model,
                    body=body,
                    protocol=protocol,
                )
                route_decision = route_attempts[0]
                requested_model = route_decision.requested_model or fallback_model
                route_model = route_decision.route_model or fallback_model
                billing_model = route_decision.billing_model or route_model
                trace_model = requested_model if route_decision.is_virtual else route_model
                providers = await sync_to_async(_select_providers, thread_sensitive=False)(
                    route_model, route_decision.provider_id
                )
                _apply_product_fallback_context(
                    gateway_context,
                    failed_model=model,
                    fallback_model=fallback_model,
                    reason="provider_unavailable",
                )
            except ModelRouteError:
                providers = []
        if providers:
            disabled_model = await sync_to_async(ModelAvailabilityService.first_disabled, thread_sensitive=False)(
                [route_model, requested_model, billing_model] if route_decision.is_virtual else [route_model]
            )
            if disabled_model:
                providers = []
        if providers:
            pass
        elif await sync_to_async(_has_configured_provider, thread_sensitive=False)(
            route_model, route_decision.provider_id
        ):
            return _attach_request_id(
                JsonResponse(
                    {
                        "error": {
                            "type": "provider_unavailable",
                            "message": f"No available provider for model: {requested_model}",
                        }
                    },
                    status=503,
                ),
                request_id,
            )
        else:
            return _attach_request_id(
                JsonResponse(
                    {"error": {"type": "model_not_found", "message": f"No provider for model: {requested_model}"}},
                    status=404,
                ),
                request_id,
            )
    if not providers:
        if await sync_to_async(_has_configured_provider, thread_sensitive=False)(
            route_model, route_decision.provider_id
        ):
            return _attach_request_id(
                JsonResponse(
                    {
                        "error": {
                            "type": "provider_unavailable",
                            "message": f"No available provider for model: {requested_model}",
                        }
                    },
                    status=503,
                ),
                request_id,
            )
        return _attach_request_id(
            JsonResponse(
                {"error": {"type": "model_not_found", "message": f"No provider for model: {requested_model}"}},
                status=404,
            ),
            request_id,
        )

    availability_models = [route_model]
    if route_decision.is_virtual:
        availability_models.extend([requested_model, billing_model])
    disabled_model = await sync_to_async(ModelAvailabilityService.first_disabled, thread_sensitive=False)(
        availability_models
    )
    if disabled_model:
        return _attach_request_id(
            JsonResponse(
                {"error": {"type": "model_disabled", "message": f"Model is disabled: {disabled_model}"}},
                status=403,
            ),
            request_id,
        )
    product_disabled_model = await sync_to_async(_first_product_disabled, thread_sensitive=False)(
        api_key,
        [requested_model],
    )
    if product_disabled_model:
        return _attach_request_id(
            JsonResponse(
                {
                    "error": {
                        "type": "model_disabled",
                        "message": f"Model is disabled for product: {product_disabled_model}",
                    }
                },
                status=403,
            ),
            request_id,
        )

    balance_err = await sync_to_async(_pkg()._check_balance, thread_sensitive=False)(api_key, billing_model)
    if balance_err:
        return _attach_request_id(balance_err, request_id)

    budget_err = await sync_to_async(_max_credits_per_call_error, thread_sensitive=False)(api_key, billing_model, body)
    if budget_err:
        return _attach_request_id(budget_err, request_id)

    # ── Credit reservation (prevents race conditions) ──────────────────────
    reserved_amount, reservation_err = await sync_to_async(_pkg()._reserve_credits_for_request, thread_sensitive=False)(
        api_key, billing_model, body, request_id
    )
    if reservation_err:
        return _attach_request_id(reservation_err, request_id)

    last_error = "All providers failed"

    # ── Streaming path: delegate entirely to failover generator ──────────────
    if is_stream:
        gen = _stream_with_failover(
            providers=providers,
            body=body,
            model=route_model,
            billing_model=billing_model,
            requested_model=requested_model,
            routing_mode=route_decision.routing_mode,
            routing_metadata=route_decision.routing_metadata,
            client_protocol=protocol,
            api_key=api_key,
            app_type=detected_app_type,
            user_agent=user_agent,
            request_id=request_id,
            request=request,
            trace_id=trace_id,
            gateway_context=gateway_context,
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
                route_model, str(provider.id)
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
                        await AsyncHealthService.record_failure(
                            str(provider.id),
                            decision.provider_error or decision.last_error,
                            force_circuit_break=decision.force_circuit_break,
                        )
                        await AsyncHealthService.record_model_failure(
                            str(provider.id), route_model, decision.provider_error or decision.last_error
                        )
                    if decision.mark_provider_failed_on_exhausted and key_attempt + 1 >= max_key_attempts:
                        await AsyncHealthService.record_failure(
                            str(provider.id),
                            decision.provider_error or decision.last_error,
                            force_circuit_break=decision.force_circuit_break,
                        )
                        await AsyncHealthService.record_model_failure(
                            str(provider.id), route_model, decision.provider_error or decision.last_error
                        )
                        break
                    if decision.action == "skip_provider":
                        break
                    continue

                # 2xx / 3xx → success
                provider_succeeded = True
                _run_sync_background(_pkg()._key_success, key)
                asyncio.create_task(AsyncHealthService.record_success(str(provider.id), latency))
                asyncio.create_task(AsyncHealthService.record_model_success(str(provider.id), route_model, upstream_ms))

                input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = extract_usage_tokens(
                    resp_data, effective_protocol
                )

                await _pkg()._record_and_bill(
                    request_id=request_id,
                    provider=provider,
                    api_key=api_key,
                    model=billing_model,
                    provider_model=provider_model,
                    requested_model=requested_model,
                    resolved_model=route_model,
                    routing_mode=route_decision.routing_mode,
                    routing_metadata=_with_gateway_metadata(route_decision.routing_metadata, api_key, gateway_context),
                    app_type=detected_app_type,
                    user_agent=user_agent,
                    trace_id=trace_id,
                    source=gateway_context.get("source", ""),
                    task_id=gateway_context.get("task_id", ""),
                    run_id=gateway_context.get("run_id", ""),
                    agent_id=gateway_context.get("agent_id", ""),
                    conversation_id=gateway_context.get("conversation_id", ""),
                    context_trace_id=gateway_context.get("context_trace_id", ""),
                    step_id=gateway_context.get("step_id", ""),
                    model_selection_source=gateway_context.get("model_selection_source", ""),
                    model_purpose=gateway_context.get("model_purpose", ""),
                    fallback_used=bool(gateway_context.get("fallback_used", False)),
                    fallback_reason=gateway_context.get("fallback_reason", ""),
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
                    model=trace_model,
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
                logger.warning(
                    "Upstream timeout (non-stream): provider=%s url=%s model=%s", provider.name, url, route_model
                )
                await sync_to_async(_pkg()._key_cooldown)(key, GatewayConfigService.get("cooldown_timeout", 60))
                await sync_to_async(_pkg()._key_error)(key, "timeout")
                if key_attempt + 1 >= max_key_attempts:
                    await AsyncHealthService.record_failure(str(provider.id), "timeout")
                    await AsyncHealthService.record_model_failure(str(provider.id), route_model, "timeout")
                    break
                continue
            except Exception as exc:
                last_error = str(exc)[:200]
                logger.error(
                    "Upstream connection error (non-stream): provider=%s url=%s model=%s error=%s",
                    provider.name,
                    url,
                    route_model,
                    last_error,
                )
                await sync_to_async(_pkg()._key_error)(key, last_error)
                if key_attempt + 1 >= max_key_attempts:
                    await AsyncHealthService.record_failure(str(provider.id), last_error)
                    await AsyncHealthService.record_model_failure(str(provider.id), route_model, last_error)
                    break
                continue

        # All keys for this provider exhausted; if no success, update CB one final time
        # (ensures CB state is updated even when errors were purely key-level, e.g. all 401s)
        if not provider_succeeded and tried_key_ids:
            await AsyncHealthService.record_failure(str(provider.id), last_error)
            await AsyncHealthService.record_model_failure(str(provider.id), route_model, last_error)

    logger.warning("All upstream providers failed: request_id=%s error=%s", request_id, last_error)
    response = JsonResponse({"error": {"type": "upstream_error", "message": PUBLIC_UPSTREAM_ERROR_MESSAGE}}, status=503)
    _emit_request_trace(
        trace_id=trace_id,
        request_id=request_id,
        model=trace_model,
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
