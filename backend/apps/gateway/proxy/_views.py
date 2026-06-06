from __future__ import annotations

import json
import time
import uuid

import httpx
from asgiref.sync import sync_to_async
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET
from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter
from gateway.models import Provider, VirtualModel
from gateway.proxy._dispatch import (
    _apply_product_fallback_context,
    _dispatch,
    _normalize_client_model,
    _pkg,
    _product_fallback_model,
)
from gateway.proxy._routing import _has_configured_provider, _select_providers
from gateway.proxy._upstream import (
    _attach_request_id,
    _emit_request_trace,
    _retry_after_seconds,
    _trace_id_from_request,
)
from gateway.services.error_utils import extract_usage_tokens
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.key_pool import KeyPool
from gateway.services.model_availability import ModelAvailabilityService
from gateway.services.model_mapping import ModelMappingService
from gateway.services.model_router import ModelRouteError, ModelRouterService

# ── Public endpoint views ─────────────────────────────────────────────────────


@require_GET
def openai_models(request):
    providers = Provider.objects.filter(is_enabled=True)
    enabled_model_ids = ModelAvailabilityService.enabled_model_ids()
    models = []
    seen: set[str] = set()
    for p in providers:
        for m in p.supported_models or []:
            if m.lower() in enabled_model_ids and m not in seen:
                seen.add(m)
                models.append({"id": m, "object": "model", "owned_by": p.provider_type or "soloapi"})
    for vm in VirtualModel.objects.filter(is_active=True, expose_to_users=True).order_by("model_id"):
        if vm.model_id.lower() in enabled_model_ids and vm.model_id not in seen:
            seen.add(vm.model_id)
            models.append({"id": vm.model_id, "object": "model", "owned_by": "soloapi-virtual"})
    return JsonResponse({"object": "list", "data": models})


@require_GET
def model_detail(request, model: str):
    enabled_model_ids = ModelAvailabilityService.enabled_model_ids()
    model_ids = set()
    owner = "soloapi"
    for provider in Provider.objects.filter(is_enabled=True):
        for item in provider.supported_models or []:
            if item.lower() in enabled_model_ids:
                model_ids.add(item)
                if item == model:
                    owner = provider.provider_type or "soloapi"
    for vm in VirtualModel.objects.filter(is_active=True, expose_to_users=True):
        if vm.model_id.lower() in enabled_model_ids:
            model_ids.add(vm.model_id)
            if vm.model_id == model:
                owner = "soloapi-virtual"
    if model not in model_ids:
        return JsonResponse({"error": {"type": "model_not_found", "message": f"Model not found: {model}"}}, status=404)
    return JsonResponse(
        {
            "id": model,
            "object": "model",
            "type": "model",
            "display_name": model,
            "created_at": "2026-01-01T00:00:00Z",
            "owned_by": owner,
        }
    )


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
    api_key = await sync_to_async(_pkg()._full_api_key, thread_sensitive=False)(api_key)
    gateway_context, context_err = await sync_to_async(_pkg()._gateway_request_context, thread_sensitive=False)(
        request,
        api_key,
    )
    if context_err:
        return _attach_request_id(context_err, request_id)
    from gateway.models import ApiKey

    if isinstance(api_key, ApiKey) and getattr(api_key, "workspace_product_id", None):
        from apps.products.services import product_model_policy_snapshot

        gateway_context["product_model_policy"] = await sync_to_async(
            product_model_policy_snapshot,
            thread_sensitive=False,
        )(api_key.workspace_product)
    policy_err = await sync_to_async(_pkg()._product_model_policy_error, thread_sensitive=False)(
        api_key,
        model,
        gateway_context,
    )
    if policy_err:
        return _attach_request_id(policy_err, request_id)

    try:
        route_decision = await sync_to_async(ModelRouterService.resolve, thread_sensitive=False)(
            model,
            body=body,
            protocol="gemini",
        )
    except ModelRouteError as exc:
        fallback_model = await sync_to_async(_product_fallback_model, thread_sensitive=False)(
            api_key,
            model,
            gateway_context,
            exc.error_type,
        )
        if not fallback_model:
            return _attach_request_id(
                JsonResponse({"error": {"type": exc.error_type, "message": exc.message}}, status=exc.status_code),
                request_id,
            )
        try:
            route_decision = await sync_to_async(ModelRouterService.resolve, thread_sensitive=False)(
                fallback_model,
                body=body,
                protocol="gemini",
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

    requested_model = route_decision.requested_model or model
    route_model = route_decision.route_model or model
    billing_model = route_decision.billing_model or route_model
    trace_model = requested_model if route_decision.is_virtual else route_model

    balance_err = await sync_to_async(_pkg()._check_balance, thread_sensitive=False)(api_key, billing_model)
    if balance_err:
        return _attach_request_id(balance_err, request_id)
    budget_err = await sync_to_async(_pkg()._max_credits_per_call_error, thread_sensitive=False)(
        api_key,
        billing_model,
        body,
    )
    if budget_err:
        return _attach_request_id(budget_err, request_id)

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
                route_decision = await sync_to_async(ModelRouterService.resolve, thread_sensitive=False)(
                    fallback_model,
                    body=body,
                    protocol="gemini",
                )
                requested_model = route_decision.requested_model or fallback_model
                route_model = route_decision.route_model or fallback_model
                billing_model = route_decision.billing_model or route_model
                trace_model = requested_model if route_decision.is_virtual else route_model
                providers = await sync_to_async(_select_providers, thread_sensitive=False)(
                    route_model,
                    route_decision.provider_id,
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
            pass
        elif await sync_to_async(_has_configured_provider, thread_sensitive=False)(
            route_model,
            route_decision.provider_id,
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

            provider_model = await sync_to_async(ModelMappingService.resolve, thread_sensitive=False)(
                route_model, str(provider.id)
            )
            url = f"{base}/v1beta/models/{provider_model}:generateContent?key={key.api_key}"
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
                await sync_to_async(_pkg().HealthService.record_model_success)(
                    str(provider.id), route_model, upstream_ms
                )

                input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = extract_usage_tokens(
                    resp_data, "gemini"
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
                    routing_metadata=_pkg()._with_gateway_metadata(
                        route_decision.routing_metadata,
                        api_key,
                        gateway_context,
                    ),
                    app_type="gemini",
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

                response = JsonResponse(resp_data, status=status_code, safe=False)
                _emit_request_trace(
                    trace_id=trace_id,
                    request_id=request_id,
                    model=trace_model,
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
                await sync_to_async(_pkg().HealthService.record_model_failure)(str(provider.id), route_model, "timeout")
            except Exception as exc:
                last_error = str(exc)[:200]
                await sync_to_async(_pkg().HealthService.record_failure)(str(provider.id), last_error)
                await sync_to_async(_pkg().HealthService.record_model_failure)(
                    str(provider.id), route_model, last_error
                )

    response = JsonResponse({"error": {"type": "upstream_error", "message": "Upstream provider failed"}}, status=503)
    _emit_request_trace(
        trace_id=trace_id,
        request_id=request_id,
        model=trace_model,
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
    enabled_model_ids = ModelAvailabilityService.enabled_model_ids()
    models = []
    seen: set[str] = set()
    for p in providers:
        for m in p.supported_models or []:
            if m.lower() in enabled_model_ids and m not in seen:
                seen.add(m)
                models.append(
                    {
                        "name": f"models/{m}",
                        "displayName": m,
                        "supportedGenerationMethods": ["generateContent"],
                    }
                )
    for vm in VirtualModel.objects.filter(is_active=True, expose_to_users=True).order_by("model_id"):
        if vm.model_id.lower() in enabled_model_ids and vm.model_id not in seen:
            seen.add(vm.model_id)
            models.append(
                {
                    "name": f"models/{vm.model_id}",
                    "displayName": vm.display_name or vm.model_id,
                    "supportedGenerationMethods": ["generateContent"],
                }
            )
    return JsonResponse({"models": models})
