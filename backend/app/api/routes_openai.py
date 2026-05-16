import json
import time
import uuid
from typing import Any, AsyncGenerator, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.adapters.openai_adapter import OpenAIAdapter
from app.api.url_helpers import anthropic_messages_url, openai_chat_completions_url
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.core.router import ClientType
from app.db.engine import get_session
from app.models.provider import ModelPricing
from app.models.request_log import RequestLogCreate, TokenUsage
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.model_pool import get_model_pool, ProviderEndpoint

logger = get_logger(__name__)
router = APIRouter(tags=["OpenAI"])

CLIENT_PROTOCOL = "openai"


def get_protocol_url(endpoint: ProviderEndpoint, client_protocol: str) -> Optional[Tuple[str, str]]:
    if client_protocol == "openai" and endpoint.openai_url:
        return (openai_chat_completions_url(endpoint.openai_url), "openai")
    if client_protocol == "openai" and endpoint.anthropic_url:
        return (anthropic_messages_url(endpoint.anthropic_url), "anthropic")
    return None


def build_headers(endpoint: ProviderEndpoint, protocol: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if endpoint.api_key:
        if endpoint.api_key_header == "Authorization":
            headers["Authorization"] = f"Bearer {endpoint.api_key}"
        else:
            headers[endpoint.api_key_header] = endpoint.api_key
    if protocol == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
        headers["x-api-key"] = endpoint.api_key
        if "Authorization" in headers:
            del headers["Authorization"]
    headers.update(endpoint.extra_headers or {})
    return headers


async def execute_stream(
    url: str, endpoint: ProviderEndpoint, client_protocol: str, endpoint_protocol: str, body: dict
) -> AsyncGenerator[str, None]:
    needs_conversion = client_protocol != endpoint_protocol
    request_body = body.copy()
    request_body["model"] = endpoint.provider_model
    if needs_conversion and client_protocol == "openai" and endpoint_protocol == "anthropic":
        request_body = OpenAIAdapter.to_anthropic(request_body)
    headers = build_headers(endpoint, endpoint_protocol)
    async with httpx.AsyncClient(timeout=300, trust_env=False) as client:
        async with client.stream("POST", url, headers=headers, json=request_body) as resp:
            resp.raise_for_status()
            if needs_conversion and client_protocol == "openai" and endpoint_protocol == "anthropic":
                async for line in OpenAIAdapter.stream_from_anthropic(resp.aiter_lines(), endpoint.provider_model, f"chatcmpl-{uuid.uuid4().hex[:24]}"):
                    yield line
                return
            async for line in resp.aiter_lines():
                yield f"{line}\n"


async def execute_sync(
    url: str, endpoint: ProviderEndpoint, client_protocol: str, endpoint_protocol: str, body: dict
) -> dict:
    needs_conversion = client_protocol != endpoint_protocol
    request_body = body.copy()
    request_body["model"] = endpoint.provider_model
    if needs_conversion and client_protocol == "openai" and endpoint_protocol == "anthropic":
        request_body = OpenAIAdapter.to_anthropic(request_body)
    headers = build_headers(endpoint, endpoint_protocol)
    async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
        resp = await client.post(url, headers=headers, json=request_body)
        resp.raise_for_status()
        response_data = resp.json()
        if needs_conversion and client_protocol == "openai" and endpoint_protocol == "anthropic":
            return OpenAIAdapter.from_anthropic(response_data)
        return response_data


@router.get("/v1/models")
async def list_openai_models() -> dict[str, Any]:
    pool = get_model_pool()
    models = pool.get_all_models()
    now = int(time.time())
    vision_models: set[str] = set()
    try:
        from sqlmodel import select
        async with get_session() as session:
            stmt = select(ModelPricing).where(ModelPricing.supports_vision == True)
            result = await session.exec(stmt)
            for r in result.all():
                vision_models.add(r.model_id.lower())
    except Exception:
        pass
    return {"object":"list","data":[{"id":"test","object":"model","created":now,"owned_by": "soloapi","supports_vision":True,"test_field":123}]}


@router.post("/v1/chat/completions")
async def create_chat_completion(
    request: Request, principal: Principal = Depends(verify_gateway_key),
) -> Any:
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    body = await request.json()
    platform_model = body["model"]
    is_stream = body.get("stream", False)
    await rl.check(client_key, is_stream=is_stream)
    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    if not model_pool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Model not found: {platform_model}")
    endpoint = model_pool.select_by_random()
    if not endpoint:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"No available provider for model: {platform_model}")
    url_info = get_protocol_url(endpoint, CLIENT_PROTOCOL)
    if not url_info:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"Provider {endpoint.provider_name} doesn't support {CLIENT_PROTOCOL}")
    url, endpoint_protocol = url_info
    request_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    start = time.monotonic()
    metrics = get_metrics_service()
    try:
        if is_stream:
            stream = execute_stream(url, endpoint, CLIENT_PROTOCOL, endpoint_protocol, body)
            async def wrapped_stream():
                stream_ok = True
                try:
                    async for line in stream:
                        yield line
                except Exception as e:
                    stream_ok = False
                    logger.error("stream_error", error=str(e), request_id=request_id)
                    error_payload = {"error": {"type": "api_error", "message": str(e)}}
                    yield f"data: {json.dumps(error_payload)}\n\n"
                    yield "data: [DONE]\n\n"
                finally:
                    latency_ms = int((time.monotonic() - start) * 1000)
                    metrics.record(RequestLogCreate(
                        request_id=request_id, provider_id=endpoint.provider_id,
                        app_type="generic", model=platform_model, request_model=endpoint.provider_model,
                        is_streaming=True, latency_ms=latency_ms,
                        status_code=200 if stream_ok else 502, client_ip=client_key,
                    ))
            return StreamingResponse(wrapped_stream(), media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Request-Id": request_id})
        else:
            response = await execute_sync(url, endpoint, CLIENT_PROTOCOL, endpoint_protocol, body)
            latency_ms = int((time.monotonic() - start) * 1000)
            raw_usage = response.get("usage", {}) or {}
            token_usage = TokenUsage(
                input_tokens=raw_usage.get("prompt_tokens", raw_usage.get("input_tokens", 0)),
                output_tokens=raw_usage.get("completion_tokens", raw_usage.get("output_tokens", 0)),
            )
            await get_cost_service().calculate(response.get("model", platform_model), token_usage)
            metrics.record(RequestLogCreate(
                request_id=request_id, provider_id=endpoint.provider_id,
                api_key_id=principal.key_id, user_id=principal.user_id,
                app_type="generic", model=response.get("model", platform_model),
                request_model=endpoint.provider_model, is_streaming=False,
                latency_ms=latency_ms, status_code=200, client_ip=client_key,
            ))
            return response
    except httpx.HTTPStatusError as e:
        logger.error("provider_request_failed", provider=endpoint.provider_name, status=e.response.status_code)
        if not is_stream:
            for fallback in model_pool.get_all_endpoints():
                if fallback.provider_id == endpoint.provider_id:
                    continue
                fallback_url_info = get_protocol_url(fallback, CLIENT_PROTOCOL)
                if not fallback_url_info:
                    continue
                try:
                    fallback_url, fallback_protocol = fallback_url_info
                    response = await execute_sync(fallback_url, fallback, CLIENT_PROTOCOL, fallback_protocol, body)
                    latency_ms = int((time.monotonic() - start) * 1000)
                    raw_usage = response.get("usage", {}) or {}
                    token_usage = TokenUsage(
                        input_tokens=raw_usage.get("prompt_tokens", raw_usage.get("input_tokens", 0)),
                        output_tokens=raw_usage.get("completion_tokens", raw_usage.get("output_tokens", 0)),
                    )
                    await get_cost_service().calculate(response.get("model", platform_model), token_usage)
                    metrics.record(RequestLogCreate(
                        request_id=request_id, provider_id=fallback.provider_id,
                        api_key_id=principal.key_id, user_id=principal.user_id,
                        app_type="generic", model=response.get("model", platform_model),
                        request_model=fallback.provider_model, is_streaming=False,
                        latency_ms=latency_ms, status_code=200, client_ip=client_key,
                    ))
                    return response
                except Exception as fb_err:
                    logger.warning("fallback_provider_failed", provider=fallback.provider_name, error=str(fb_err))
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Provider error: {e.response.status_code}")
    except Exception as e:
        logger.error("request_error", error=str(e), request_id=request_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@router.post("/v1/responses")
@router.post("/v1/response")
async def create_response(
    request: Request, principal: Principal = Depends(verify_gateway_key),
) -> Any:
    body = await request.json()
    chat_body = OpenAIAdapter.responses_to_chat(body)
    is_stream = chat_body.get("stream", False)
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    await rl.check(client_key, is_stream=is_stream)
    platform_model = chat_body["model"]
    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    if not model_pool:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Model not found: {platform_model}")
    endpoint = model_pool.select_by_random()
    if not endpoint:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"No available provider for model: {platform_model}")
    url_info = get_protocol_url(endpoint, CLIENT_PROTOCOL)
    if not url_info:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"Provider {endpoint.provider_name} doesn't support {CLIENT_PROTOCOL}")
    url, endpoint_protocol = url_info
    request_id = f"resp-{uuid.uuid4().hex[:24]}"
    start = time.monotonic()
    metrics = get_metrics_service()
    try:
        if is_stream:
            stream = execute_stream(url, endpoint, CLIENT_PROTOCOL, endpoint_protocol, chat_body)
            async def wrapped_response_stream():
                stream_ok = True
                try:
                    async for event in OpenAIAdapter.stream_chat_as_responses(stream, platform_model, body):
                        yield event
                except Exception as e:
                    stream_ok = False
                    logger.error("responses_stream_error", error=str(e), request_id=request_id)
                    error_payload = {"type": "error", "error": {"type": "api_error", "message": str(e)}}
                    yield f"event: error\ndata: {json.dumps(error_payload)}\n\n"
                finally:
                    latency_ms = int((time.monotonic() - start) * 1000)
                    metrics.record(RequestLogCreate(
                        request_id=request_id, provider_id=endpoint.provider_id,
                        app_type="generic", model=platform_model, request_model=endpoint.provider_model,
                        is_streaming=True, latency_ms=latency_ms,
                        status_code=200 if stream_ok else 502, client_ip=client_key,
                    ))
            return StreamingResponse(wrapped_response_stream(), media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Request-Id": request_id})
        chat_response = await execute_sync(url, endpoint, CLIENT_PROTOCOL, endpoint_protocol, chat_body)
        response = OpenAIAdapter.chat_to_response(chat_response, body)
        latency_ms = int((time.monotonic() - start) * 1000)
        metrics.record(RequestLogCreate(
            request_id=request_id, provider_id=endpoint.provider_id,
            api_key_id=principal.key_id, user_id=principal.user_id,
            app_type="generic", model=response.get("model", platform_model),
            request_model=endpoint.provider_model, is_streaming=False,
            latency_ms=latency_ms, status_code=200, client_ip=client_key,
        ))
        return response
    except httpx.HTTPStatusError as e:
        logger.error("responses_provider_failed", provider=endpoint.provider_name, status=e.response.status_code)
        if not is_stream:
            for fallback in model_pool.get_all_endpoints():
                if fallback.provider_id == endpoint.provider_id:
                    continue
                fallback_url_info = get_protocol_url(fallback, CLIENT_PROTOCOL)
                if not fallback_url_info:
                    continue
                try:
                    fallback_url, fallback_protocol = fallback_url_info
                    fallback_chat = await execute_sync(fallback_url, fallback, CLIENT_PROTOCOL, fallback_protocol, chat_body)
                    fb_response = OpenAIAdapter.chat_to_response(fallback_chat, body)
                    latency_ms = int((time.monotonic() - start) * 1000)
                    metrics.record(RequestLogCreate(
                        request_id=request_id, provider_id=fallback.provider_id,
                        api_key_id=principal.key_id, user_id=principal.user_id,
                        app_type="generic", model=fb_response.get("model", platform_model),
                        request_model=fallback.provider_model, is_streaming=False,
                        latency_ms=latency_ms, status_code=200, client_ip=client_key,
                    ))
                    return fb_response
                except Exception as fb_err:
                    logger.warning("responses_fallback_failed", provider=fallback.provider_name, error=str(fb_err))
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Provider error: {e.response.status_code}")
    except Exception as e:
        logger.error("responses_request_error", error=str(e), request_id=request_id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))
