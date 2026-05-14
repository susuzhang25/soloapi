"""OpenAI-compatible routes."""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.adapters.openai_adapter import OpenAIAdapter
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.core.router import ClientType
from app.models.request_log import RequestLogCreate
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.provider_pool import get_pool

logger = get_logger(__name__)
router = APIRouter(tags=["OpenAI"])

OPENAI_MODELS = [
    {"id": "gpt-4o", "object": "model", "created": 1715367049, "owned_by": "openai"},
    {"id": "gpt-4o-mini", "object": "model", "created": 1721172717, "owned_by": "openai"},
    {"id": "gpt-4-turbo", "object": "model", "created": 1712361441, "owned_by": "openai"},
    {"id": "o1", "object": "model", "created": 1726686979, "owned_by": "openai"},
    {"id": "o3-mini", "object": "model", "created": 1740000000, "owned_by": "openai"},
    # Anthropic via proxy
    {"id": "claude-opus-4-5", "object": "model", "created": 1714608000, "owned_by": "anthropic"},
    {"id": "claude-sonnet-4-5", "object": "model", "created": 1714608000, "owned_by": "anthropic"},
    # OpenAI-compatible routes.
    {"id": "qwen3.6-plus", "object": "model", "created": 1714608000, "owned_by": "alibaba"},
    {"id": "kimi-k2.5", "object": "model", "created": 1714608000, "owned_by": "moonshot"},
    {"id": "glm-5", "object": "model", "created": 1714608000, "owned_by": "zhipu"},
]



@router.get("/v1/models")
async def list_openai_models() -> dict[str, Any]:
    """list models helper."""
    pool = get_pool()
    providers = await pool.get_all_providers()
    model_set = {}
    now = int(time.time())
    for p in providers:
        if not p.is_enabled:
            continue
        for m in (p.supported_models or []):
            mid = m.lower()
            # OpenAI-compatible routes.
            if mid not in model_set:
                model_set[mid] = {
                    "id": m,
                    "object": "model",
                    "created": now,
                    "owned_by": p.name if hasattr(p, "name") else "unknown"
                }
    # OpenAI-compatible routes.
    models = sorted(model_set.values(), key=lambda x: x["id"])
    return {"object": "list", "data": models}


@router.post("/v1/chat/completions")
async def create_chat_completion(
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)

    body = await request.json()
    is_stream = body.get("stream", False)

    await rl.check(client_key, is_stream=is_stream)

    unified_req = OpenAIAdapter.to_unified(body, client_type=ClientType.OPENAI)
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"

    pool = get_pool()
    metrics = get_metrics_service()
    start = time.monotonic()

    if is_stream:
        provider_id, stream_gen = await pool.execute_stream(
            unified_req, app_type=None
        )

        async def sse_generator():
            stream_ok = True
            try:
                async for chunk in stream_gen:
                    yield chunk
            except Exception as e:
                stream_ok = False
                logger.error("stream_error", error=str(e), request_id=unified_req.request_id)
                error_payload = {
                    "error": {
                        "type": "api_error",
                        "message": str(e),
                    }
                }
                import json
                yield f"data: {json.dumps(error_payload)}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                latency_ms = int((time.monotonic() - start) * 1000)
                metrics.record(RequestLogCreate(
                    request_id=unified_req.request_id,
                    provider_id=provider_id,
                    app_type="generic",
                    model=unified_req.model,
                    request_model=unified_req.original_model,
                    is_streaming=True,
                    latency_ms=latency_ms,
                    status_code=200 if stream_ok else 502,
                    client_ip=client_key,
                ))

        return StreamingResponse(
            sse_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Request-Id": unified_req.request_id,
            },
        )

    # OpenAI-compatible routes.
    try:
        resp = await pool.execute(unified_req, app_type=None)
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
        app_type="generic",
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

    # OpenAI-compatible routes.
    if principal.user_id and costs["total_cost_usd"] != "0":
        try:
            from app.services.user_service import get_user_service
            await get_user_service().deduct_balance(
                user_id=principal.user_id,
                amount=costs["total_cost_usd"],
                description=f"OpenAI {resp.model}",
                reference_type="request_log",
                reference_id=unified_req.request_id,
            )
        except Exception as e:
            logger.warning("balance_deduct_failed", user_id=principal.user_id, error=str(e))

    return OpenAIAdapter.from_unified(resp)
