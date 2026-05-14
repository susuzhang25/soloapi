"""Gemini-compatible routes."""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.adapters.gemini_adapter import GeminiAdapter
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.core.router import ClientType, extract_model_from_path
from app.models.request_log import RequestLogCreate
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.provider_pool import get_pool

logger = get_logger(__name__)
router = APIRouter(tags=["Gemini"])

GEMINI_MODELS = [
    {"name": "models/gemini-2.0-flash", "displayName": "Gemini 2.0 Flash", "supportedGenerationMethods": ["generateContent", "streamGenerateContent"]},
    {"name": "models/gemini-2.0-flash-lite", "displayName": "Gemini 2.0 Flash Lite", "supportedGenerationMethods": ["generateContent", "streamGenerateContent"]},
    {"name": "models/gemini-1.5-pro", "displayName": "Gemini 1.5 Pro", "supportedGenerationMethods": ["generateContent", "streamGenerateContent"]},
    {"name": "models/gemini-1.5-flash", "displayName": "Gemini 1.5 Flash", "supportedGenerationMethods": ["generateContent", "streamGenerateContent"]},
]


@router.get("/v1beta/models")
async def list_gemini_models() -> dict[str, Any]:
    return {"models": GEMINI_MODELS}


@router.get("/v1beta/models/{model_id}")
async def get_model(model_id: str) -> dict[str, Any]:
    for m in GEMINI_MODELS:
        if m["name"] == f"models/{model_id}" or m["name"] == model_id:
            return m
    raise HTTPException(status_code=404, detail=f"Model {model_id} not found")


@router.post("/v1beta/models/{model_id}:generateContent")
async def generate_content(
    model_id: str,
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    await rl.check(client_key, is_stream=False)

    body = await request.json()
    unified_req = GeminiAdapter.to_unified(body, model=model_id, client_type=ClientType.GEMINI)

    pool = get_pool()
    metrics = get_metrics_service()
    start = time.monotonic()

    try:
        resp = await pool.execute(unified_req, app_type="gemini")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("gemini_request_error", error=str(e), request_id=unified_req.request_id)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

    latency_ms = int((time.monotonic() - start) * 1000)
    costs = await get_cost_service().calculate(resp.model, resp.usage)
    metrics.record(RequestLogCreate(
        request_id=unified_req.request_id,
        provider_id=resp.provider_id,
        api_key_id=principal.key_id,
        user_id=principal.user_id,
        app_type="gemini",
        model=resp.model,
        request_model=unified_req.original_model,
        input_tokens=resp.usage.input_tokens,
        output_tokens=resp.usage.output_tokens,
        input_cost_usd=costs["input_cost_usd"],
        output_cost_usd=costs["output_cost_usd"],
        cache_read_cost_usd=costs["cache_read_cost_usd"],
        cache_creation_cost_usd=costs["cache_creation_cost_usd"],
        total_cost_usd=costs["total_cost_usd"],
        latency_ms=latency_ms,
        status_code=200,
        client_ip=client_key,
    ))

    # Gemini-compatible routes.
    if principal.user_id and costs["total_cost_usd"] != "0":
        try:
            from app.services.user_service import get_user_service
            await get_user_service().deduct_balance(
                user_id=principal.user_id,
                amount=costs["total_cost_usd"],
                description=f"Gemini {resp.model}",
                reference_type="request_log",
                reference_id=unified_req.request_id,
            )
        except Exception as e:
            logger.warning("balance_deduct_failed", user_id=principal.user_id, error=str(e))

    return GeminiAdapter.from_unified(resp)


@router.post("/v1beta/models/{model_id}:streamGenerateContent")
async def stream_generate_content(
    model_id: str,
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    await rl.check(client_key, is_stream=True)

    body = await request.json()
    unified_req = GeminiAdapter.to_unified(body, model=model_id, client_type=ClientType.GEMINI)
    unified_req.stream = True

    pool = get_pool()
    metrics = get_metrics_service()
    start = time.monotonic()

    provider_id, stream_gen = await pool.execute_stream(unified_req, app_type="gemini")

    async def sse_generator():
        try:
            async for chunk in stream_gen:
                yield chunk
        except Exception as e:
            logger.error("gemini_stream_error", error=str(e))
        finally:
            latency_ms = int((time.monotonic() - start) * 1000)
            metrics.record(RequestLogCreate(
                request_id=unified_req.request_id,
                provider_id=provider_id,
                app_type="gemini",
                model=unified_req.model,
                is_streaming=True,
                latency_ms=latency_ms,
                status_code=200,
                client_ip=client_key,
            ))

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Request-Id": unified_req.request_id},
    )
