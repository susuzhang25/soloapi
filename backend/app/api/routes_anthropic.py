"""Anthropic-compatible routes."""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.adapters.anthropic_adapter import AnthropicAdapter
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.core.router import ClientType
from app.models.request_log import RequestLogCreate
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.provider_pool import get_pool
from app.services.session_service import get_session_service

logger = get_logger(__name__)
router = APIRouter(tags=["Anthropic"])

ANTHROPIC_MODELS = [
    {"id": "claude-opus-4-5", "object": "model", "created": 1714608000, "owned_by": "anthropic"},
    {"id": "claude-sonnet-4-5", "object": "model", "created": 1714608000, "owned_by": "anthropic"},
    {"id": "claude-haiku-3-5", "object": "model", "created": 1714608000, "owned_by": "anthropic"},
    {"id": "claude-3-5-sonnet-20241022", "object": "model", "created": 1729555200, "owned_by": "anthropic"},
    {"id": "claude-3-5-haiku-20241022", "object": "model", "created": 1729555200, "owned_by": "anthropic"},
    {"id": "claude-3-opus-20240229", "object": "model", "created": 1709164800, "owned_by": "anthropic"},
    # Anthropic-compatible routes.
    {"id": "qwen3.6-plus", "object": "model", "created": 1714608000, "owned_by": "alibaba"},
    {"id": "kimi-k2.5", "object": "model", "created": 1714608000, "owned_by": "moonshot"},
    {"id": "glm-5", "object": "model", "created": 1714608000, "owned_by": "zhipu"},
]


@router.get("/v1/models")
async def list_anthropic_models() -> dict[str, Any]:
    return {"object": "list", "data": ANTHROPIC_MODELS}


@router.post("/v1/messages")
async def create_message(
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)

    body = await request.json()
    is_stream = body.get("stream", False)

    await rl.check(client_key, is_stream=is_stream)

    # Anthropic-compatible routes.
    unified_req = AnthropicAdapter.to_unified(body, client_type=ClientType.ANTHROPIC)

    pool = get_pool()
    metrics = get_metrics_service()
    start = time.monotonic()

    if is_stream:
        provider_id, stream_gen = await pool.execute_stream(
            unified_req, app_type="claude"
        )

        async def sse_generator():
            stream_ok = True
            try:
                async for chunk in stream_gen:
                    yield chunk
            except Exception as e:
                stream_ok = False
                logger.error("stream_error", error=str(e), request_id=unified_req.request_id)
                import json
                error_payload = {
                    "type": "error",
                    "error": {
                        "type": "api_error",
                        "message": str(e),
                    },
                }
                yield f"data: {json.dumps(error_payload)}\n\n"
            finally:
                latency_ms = int((time.monotonic() - start) * 1000)
                metrics.record(RequestLogCreate(
                    request_id=unified_req.request_id,
                    provider_id=provider_id,
                    app_type="claude",
                    model=unified_req.model,
                    request_model=unified_req.original_model,
                    is_streaming=True,
                    latency_ms=latency_ms,
                    status_code=200 if stream_ok else 502,
                    client_ip=get_client_key(request),
                ))

        return StreamingResponse(
            sse_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Request-Id": unified_req.request_id,
            },
        )

    # Anthropic-compatible routes.
    try:
        resp = await pool.execute(unified_req, app_type="claude")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("request_error", error=str(e), request_id=unified_req.request_id)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))

    latency_ms = int((time.monotonic() - start) * 1000)
    costs = await get_cost_service().calculate(resp.model, resp.usage)
    metrics.record(RequestLogCreate(
        request_id=unified_req.request_id,
        provider_id=resp.provider_id,
        api_key_id=principal.key_id,
        user_id=principal.user_id,
        app_type="claude",
        model=resp.model,
        request_model=unified_req.original_model,
        input_tokens=resp.usage.input_tokens,
        output_tokens=resp.usage.output_tokens,
        cache_read_tokens=resp.usage.cache_read_tokens,
        cache_creation_tokens=resp.usage.cache_creation_tokens,
        input_cost_usd=costs["input_cost_usd"],
        output_cost_usd=costs["output_cost_usd"],
        cache_read_cost_usd=costs["cache_read_cost_usd"],
        cache_creation_cost_usd=costs["cache_creation_cost_usd"],
        total_cost_usd=costs["total_cost_usd"],
        latency_ms=latency_ms,
        status_code=200,
        client_ip=get_client_key(request),
    ))

    # Anthropic-compatible routes.
    if principal.user_id and costs["total_cost_usd"] != "0":
        try:
            from app.services.user_service import get_user_service
            await get_user_service().deduct_balance(
                user_id=principal.user_id,
                amount=costs["total_cost_usd"],
                description=f"Anthropic {resp.model}",
                reference_type="request_log",
                reference_id=unified_req.request_id,
            )
        except Exception as e:
            logger.warning("balance_deduct_failed", user_id=principal.user_id, error=str(e))

    return AnthropicAdapter.from_unified(resp)
