"""Anthropic-compatible routes backed by ModelPool.

Exposes ``/v1/messages`` and ``/v1/models`` for clients that speak Anthropic's
Messages API (Claude Code, Claude SDK and similar). The actual upstream call
may target an Anthropic-native endpoint or be transparently translated to an
OpenAI chat completions endpoint depending on the selected provider.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.adapters.anthropic_adapter import AnthropicAdapter
from app.api._failover_runner import AttemptContext, run_stream, run_sync
from app.api._provider_routing import (
    PROTOCOL_ANTHROPIC,
    PROTOCOL_OPENAI,
    UpstreamError,
    build_headers,
    post_json,
    stream_lines,
)
from app.core.auth import Principal, verify_gateway_key
from app.core.logger import get_logger
from app.core.rate_limit import get_client_key, get_rate_limit_manager
from app.models.request_log import RequestLogCreate, TokenUsage
from app.services.cost_service import get_cost_service
from app.services.metrics_service import get_metrics_service
from app.services.model_pool import get_model_pool

logger = get_logger(__name__)
router = APIRouter(tags=["Anthropic"])


# ── Request / response shaping ───────────────────────────────────────────────


def _normalize_anthropic_response(response_data: dict) -> dict:
    """Strip ``thinking`` content blocks for clients that cannot render them."""
    content = response_data.get("content")
    if not isinstance(content, list):
        return response_data
    filtered = [
        block for block in content
        if not (isinstance(block, dict) and block.get("type") == "thinking")
    ]
    if filtered == content:
        return response_data
    response_data = response_data.copy()
    response_data["content"] = filtered
    return response_data


def _build_request_body(ctx: AttemptContext, body: dict) -> dict:
    """Build the upstream payload for an Anthropic-style client request."""
    request_body = AnthropicAdapter.normalize_request(body)
    request_body["model"] = ctx.endpoint.provider_model
    if ctx.target.endpoint_protocol == PROTOCOL_OPENAI:
        request_body = AnthropicAdapter.to_openai(request_body)
    return request_body


def _adapt_response(response_data: dict, endpoint_protocol: str) -> dict:
    """Convert raw upstream JSON into Anthropic-shaped JSON."""
    # Some Anthropic-compatible providers return OpenAI-style ``choices`` even
    # when called via the Messages endpoint, so we treat the response shape as
    # the source of truth and convert defensively.
    if endpoint_protocol == PROTOCOL_OPENAI or "choices" in response_data:
        # Promote reasoning to content before converting so the Anthropic
        # response carries the actual text (handles kimi-k2.5 etc.).
        _merge_reasoning_into_content(response_data)
        return AnthropicAdapter.from_openai(response_data)
    return _normalize_anthropic_response(response_data)


def _merge_reasoning_into_content(data: dict) -> None:
    """Promote reasoning text to content when content is null/empty."""
    for choice in data.get("choices") or []:
        msg = choice.get("message") or {}
        content = msg.get("content")
        reasoning = msg.get("reasoning") or msg.get("reasoning_content") or ""
        if not content and reasoning:
            msg["content"] = reasoning


# ── Endpoints ────────────────────────────────────────────────────────────────


@router.get("/v1/models")
async def list_anthropic_models() -> dict[str, Any]:
    """List models known to the gateway in Anthropic-compatible shape."""
    pool = get_model_pool()
    now = int(time.time())
    return {
        "object": "list",
        "data": [
            {"id": model, "object": "model", "created": now, "owned_by": "soloapi"}
            for model in pool.get_all_models()
        ],
    }


@router.post("/v1/messages")
async def create_message(
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    """Handle ``POST /v1/messages`` with provider+key failover."""
    rl = get_rate_limit_manager()
    client_key = get_client_key(request)

    body = await request.json()
    if "model" not in body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required field: 'model'",
        )

    platform_model = body["model"]
    is_stream = bool(body.get("stream", False))
    await rl.check(client_key, is_stream=is_stream)

    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    if not model_pool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model not found: {platform_model}",
        )

    request_id = f"msg-{uuid.uuid4().hex[:24]}"
    start = time.monotonic()
    metrics = get_metrics_service()

    def _failure_metric(ctx: AttemptContext, exc: UpstreamError) -> None:
        metrics.record(
            RequestLogCreate(
                request_id=f"{request_id}-try{ctx.attempt}",
                provider_id=ctx.endpoint.provider_id,
                api_key_id=principal.key_id,
                user_id=principal.user_id,
                app_type="claude",
                model=platform_model,
                request_model=ctx.endpoint.provider_model,
                is_streaming=is_stream,
                latency_ms=int((time.monotonic() - start) * 1000),
                status_code=exc.status_code,
                client_ip=client_key,
                error_message=exc.message[:200],
            )
        )

    if is_stream:
        async def starter(ctx: AttemptContext) -> AsyncGenerator[str, None]:
            payload = _build_request_body(ctx, body)
            headers = build_headers(ctx.endpoint, ctx.target.endpoint_protocol, api_key=ctx.api_key)
            upstream = stream_lines(ctx.target.url, headers=headers, payload=payload)

            # Pull the first line so pre-stream errors (4xx/5xx, JSON decode)
            # surface as UpstreamError before we commit to forwarding. An
            # empty body counts as a failure too — empty SSE means the
            # upstream returned 200 with no content, which we should retry.
            try:
                first_line = await upstream.__anext__()
            except StopAsyncIteration:
                raise UpstreamError(502, "Upstream returned an empty response body")

            return _forward_stream(
                first_line=first_line,
                upstream=upstream,
                ctx=ctx,
                request_id=request_id,
            )

        def _stream_end(ctx: AttemptContext, ok: bool, error: str | None) -> None:
            metrics.record(
                RequestLogCreate(
                    request_id=request_id,
                    provider_id=ctx.endpoint.provider_id,
                    api_key_id=principal.key_id,
                    user_id=principal.user_id,
                    app_type="claude",
                    model=platform_model,
                    request_model=ctx.endpoint.provider_model,
                    is_streaming=True,
                    latency_ms=int((time.monotonic() - start) * 1000),
                    status_code=200 if ok else 502,
                    client_ip=client_key,
                    error_message=(error or "")[:200] if error else None,
                )
            )

        return await run_stream(
            pool=model_pool,
            client_protocol=PROTOCOL_ANTHROPIC,
            starter=starter,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Request-Id": request_id},
            on_attempt_failed=_failure_metric,
            on_stream_end=_stream_end,
        )

    # Non-streaming path.
    async def runner(ctx: AttemptContext) -> dict:
        payload = _build_request_body(ctx, body)
        headers = build_headers(ctx.endpoint, ctx.target.endpoint_protocol, api_key=ctx.api_key)
        raw = await post_json(ctx.target.url, headers=headers, payload=payload)
        adapted = _adapt_response(raw, ctx.target.endpoint_protocol)
        await _record_success(
            request_id=request_id,
            ctx=ctx,
            principal=principal,
            platform_model=platform_model,
            response=adapted,
            start=start,
            client_key=client_key,
        )
        return adapted

    return await run_sync(
        pool=model_pool,
        client_protocol=PROTOCOL_ANTHROPIC,
        runner=runner,
        on_attempt_failed=_failure_metric,
    )


# ── Streaming forwarder ──────────────────────────────────────────────────────


async def _forward_stream(
    *,
    first_line: str | None,
    upstream: AsyncGenerator[str, None],
    ctx: AttemptContext,
    request_id: str,
) -> AsyncGenerator[str, None]:
    """Adapt the upstream SSE stream into Anthropic-shaped SSE.

    For native Anthropic upstream we forward raw lines (preserving SSE
    blank-line framing). For OpenAI upstream we delegate to the adapter's
    ``stream_from_openai`` translator.
    """
    needs_conversion = ctx.target.endpoint_protocol == PROTOCOL_OPENAI

    async def replay() -> AsyncGenerator[str, None]:
        if first_line is not None:
            yield first_line
        async for line in upstream:
            yield line

    if needs_conversion:
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
        async for event in AnthropicAdapter.stream_from_openai(
            replay(), ctx.endpoint.provider_model, completion_id
        ):
            yield event
        return

    async for line in replay():
        if line.startswith("data: "):
            try:
                payload_obj = json.loads(line[6:])
            except json.JSONDecodeError:
                payload_obj = None
            if isinstance(payload_obj, dict) and payload_obj.get("type") == "error":
                logger.warning(
                    "upstream_in_stream_error",
                    request_id=request_id,
                    provider=ctx.endpoint.provider_name,
                    error=(payload_obj.get("error") or {}).get("message"),
                )
        # Preserve the SSE blank line framing the client needs.
        yield f"{line}\n"


# ── Metrics helpers ──────────────────────────────────────────────────────────


async def _record_success(
    *,
    request_id: str,
    ctx: AttemptContext,
    principal: Principal,
    platform_model: str,
    response: dict,
    start: float,
    client_key: str,
) -> None:
    metrics = get_metrics_service()
    usage = response.get("usage", {}) or {}
    token_usage = TokenUsage(
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        cache_read_tokens=usage.get("cache_read_input_tokens", 0),
        cache_creation_tokens=usage.get("cache_creation_input_tokens", 0),
    )
    costs = await get_cost_service().calculate(platform_model, token_usage)
    metrics.record(
        RequestLogCreate(
            request_id=request_id,
            provider_id=ctx.endpoint.provider_id,
            api_key_id=principal.key_id,
            user_id=principal.user_id,
            app_type="claude",
            model=platform_model,
            request_model=ctx.endpoint.provider_model,
            input_tokens=token_usage.input_tokens,
            output_tokens=token_usage.output_tokens,
            cache_read_tokens=token_usage.cache_read_tokens,
            cache_creation_tokens=token_usage.cache_creation_tokens,
            input_cost_usd=costs.get("input_cost_usd", "0"),
            output_cost_usd=costs.get("output_cost_usd", "0"),
            cache_read_cost_usd=costs.get("cache_read_cost_usd", "0"),
            cache_creation_cost_usd=costs.get("cache_creation_cost_usd", "0"),
            total_cost_usd=costs.get("total_cost_usd", "0"),
            is_streaming=False,
            latency_ms=int((time.monotonic() - start) * 1000),
            status_code=200,
            client_ip=client_key,
        )
    )
    # Update in-memory quota counters so the next request sees the new spend
    # without waiting for the 60-second refresh window.
    try:
        from app.services.quota_service import get_quota_service
        await get_quota_service().add_cost(
            ctx.endpoint.provider_id, costs.get("total_cost_usd", "0"),
        )
    except RuntimeError:
        pass
