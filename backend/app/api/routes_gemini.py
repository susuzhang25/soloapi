"""Gemini-compatible routes backed by ModelPool.

Exposes ``/v1beta/models`` and ``/v1beta/models/{model}:generateContent``.
The current implementation is non-streaming and forwards directly to a
provider that advertises a ``gemini_url``; bridging to OpenAI is not
supported for Gemini, so providers without a Gemini endpoint are skipped
during failover.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api._failover_runner import AttemptContext, run_sync
from app.api._provider_routing import (
    PROTOCOL_GEMINI,
    UpstreamError,
    build_headers,
    post_json,
)
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.models.request_log import RequestLogCreate
from app.services.metrics_service import get_metrics_service
from app.services.model_pool import get_model_pool

logger = get_logger(__name__)
router = APIRouter(tags=["Gemini"])


@router.get("/v1beta/models")
async def list_gemini_models() -> dict[str, Any]:
    """List models known to the gateway in Gemini ``/v1beta/models`` shape."""
    pool = get_model_pool()
    return {
        "models": [
            {
                "name": f"models/{model}",
                "version": "1.0",
                "displayName": model,
                "description": f"Model {model}",
                "inputTokenLimit": 8192,
                "outputTokenLimit": 4096,
            }
            for model in pool.get_all_models()
        ]
    }


@router.post("/v1beta/models/{model}:generateContent")
async def generate_content(
    model: str,
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    """Handle the Gemini ``generateContent`` endpoint with provider+key failover."""
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)

    body = await request.json()
    platform_model = model.replace("models/", "")
    await rl.check(client_key, is_stream=False)

    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    if not model_pool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model not found: {platform_model}",
        )

    request_id = str(uuid.uuid4())
    start = time.monotonic()
    metrics = get_metrics_service()

    def _failure_metric(ctx: AttemptContext, exc: UpstreamError) -> None:
        metrics.record(
            RequestLogCreate(
                request_id=f"{request_id}-try{ctx.attempt}",
                provider_id=ctx.endpoint.provider_id,
                api_key_id=principal.key_id,
                user_id=principal.user_id,
                app_type="gemini",
                model=platform_model,
                request_model=ctx.endpoint.provider_model,
                is_streaming=False,
                latency_ms=int((time.monotonic() - start) * 1000),
                status_code=exc.status_code,
                client_ip=client_key,
                error_message=exc.message[:200],
            )
        )

    async def runner(ctx: AttemptContext) -> dict:
        payload = body.copy()
        payload["model"] = ctx.endpoint.provider_model
        headers = build_headers(ctx.endpoint, ctx.target.endpoint_protocol, api_key=ctx.api_key)
        response = await post_json(ctx.target.url, headers=headers, payload=payload)
        metrics.record(
            RequestLogCreate(
                request_id=request_id,
                provider_id=ctx.endpoint.provider_id,
                api_key_id=principal.key_id,
                user_id=principal.user_id,
                app_type="gemini",
                model=platform_model,
                request_model=ctx.endpoint.provider_model,
                is_streaming=False,
                latency_ms=int((time.monotonic() - start) * 1000),
                status_code=200,
                client_ip=client_key,
            )
        )
        return response

    return await run_sync(
        pool=model_pool,
        client_protocol=PROTOCOL_GEMINI,
        runner=runner,
        on_attempt_failed=_failure_metric,
    )
