"""OpenAI-compatible routes backed by ModelPool.

Exposes ``/v1/chat/completions``, ``/v1/responses`` (alias ``/v1/response``)
and ``/v1/models``. The actual upstream call may target an OpenAI-native
endpoint or be transparently translated to Anthropic ``/v1/messages``
depending on the selected provider.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncGenerator, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.adapters.openai_adapter import OpenAIAdapter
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
router = APIRouter(tags=["OpenAI"])


# ── Request / response shaping ───────────────────────────────────────────────


def _build_request_body(ctx: AttemptContext, body: dict) -> dict:
    request_body = body.copy()
    request_body["model"] = ctx.endpoint.provider_model
    if ctx.target.endpoint_protocol == PROTOCOL_ANTHROPIC:
        request_body = OpenAIAdapter.to_anthropic(request_body)
    return request_body


def _adapt_response(response_data: dict, endpoint_protocol: str) -> dict:
    if endpoint_protocol == PROTOCOL_ANTHROPIC:
        return OpenAIAdapter.from_anthropic(response_data)
    # Some reasoning models (e.g. kimi-k2.5) return content=null with a
    # separate "reasoning" / "reasoning_content" field. Clients that only
    # read "content" would see an empty response. Merge reasoning into
    # content so standard OpenAI clients work correctly.
    _merge_reasoning_into_content(response_data)
    return response_data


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
async def list_openai_models() -> dict[str, Any]:
    """List models known to the gateway in OpenAI ``/v1/models`` shape."""
    pool = get_model_pool()
    now = int(time.time())
    return {
        "object": "list",
        "data": [
            {"id": model, "object": "model", "created": now, "owned_by": "soloapi"}
            for model in pool.get_all_models()
        ],
    }


@router.post("/v1/chat/completions")
async def create_chat_completion(
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    """Handle ``POST /v1/chat/completions`` with provider+key failover."""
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

    return await _dispatch(
        platform_model=platform_model,
        body=body,
        is_stream=is_stream,
        client_key=client_key,
        principal=principal,
        request_id=f"chatcmpl-{uuid.uuid4().hex[:24]}",
        responses_original=None,
    )


@router.post("/v1/responses")
@router.post("/v1/response")
async def create_response(
    request: Request,
    principal: Principal = Depends(verify_gateway_key),
) -> Any:
    """Handle the OpenAI Responses API by translating to chat completions."""
    body = await request.json()
    chat_body = OpenAIAdapter.responses_to_chat(body)
    is_stream = bool(chat_body.get("stream", False))

    rl = get_rate_limit_manager()
    client_key = get_client_key(request)
    await rl.check(client_key, is_stream=is_stream)

    if "model" not in chat_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required field: 'model'",
        )

    return await _dispatch(
        platform_model=chat_body["model"],
        body=chat_body,
        is_stream=is_stream,
        client_key=client_key,
        principal=principal,
        request_id=f"resp-{uuid.uuid4().hex[:24]}",
        responses_original=body,
    )


# ── Core dispatcher with failover ────────────────────────────────────────────


async def _dispatch(
    *,
    platform_model: str,
    body: dict,
    is_stream: bool,
    client_key: str,
    principal: Principal,
    request_id: str,
    responses_original: Optional[dict],
) -> Any:
    pool = get_model_pool()
    model_pool = pool.get_pool(platform_model)
    if not model_pool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model not found: {platform_model}",
        )

    start = time.monotonic()
    metrics = get_metrics_service()

    def _failure_metric(ctx: AttemptContext, exc: UpstreamError) -> None:
        metrics.record(
            RequestLogCreate(
                request_id=f"{request_id}-try{ctx.attempt}",
                provider_id=ctx.endpoint.provider_id,
                api_key_id=principal.key_id,
                user_id=principal.user_id,
                app_type="generic",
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
            try:
                first_line = await upstream.__anext__()
            except StopAsyncIteration:
                raise UpstreamError(502, "Upstream returned an empty response body")
            return _forward_stream(
                first_line=first_line,
                upstream=upstream,
                ctx=ctx,
                platform_model=platform_model,
                responses_original=responses_original,
            )

        def _stream_end(ctx: AttemptContext, ok: bool, error: str | None) -> None:
            metrics.record(
                RequestLogCreate(
                    request_id=request_id,
                    provider_id=ctx.endpoint.provider_id,
                    api_key_id=principal.key_id,
                    user_id=principal.user_id,
                    app_type="generic",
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
            client_protocol=PROTOCOL_OPENAI,
            starter=starter,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Request-Id": request_id},
            on_attempt_failed=_failure_metric,
            on_stream_end=_stream_end,
        )

    async def runner(ctx: AttemptContext) -> dict:
        payload = _build_request_body(ctx, body)
        headers = build_headers(ctx.endpoint, ctx.target.endpoint_protocol, api_key=ctx.api_key)
        raw = await post_json(ctx.target.url, headers=headers, payload=payload)
        chat_response = _adapt_response(raw, ctx.target.endpoint_protocol)

        client_response = (
            OpenAIAdapter.chat_to_response(chat_response, responses_original)
            if responses_original is not None
            else chat_response
        )
        await _record_success(
            request_id=request_id,
            ctx=ctx,
            principal=principal,
            platform_model=platform_model,
            chat_response=chat_response,
            start=start,
            client_key=client_key,
        )
        return client_response

    return await run_sync(
        pool=model_pool,
        client_protocol=PROTOCOL_OPENAI,
        runner=runner,
        on_attempt_failed=_failure_metric,
    )


# ── Streaming forwarder ──────────────────────────────────────────────────────


async def _forward_stream(
    *,
    first_line: str | None,
    upstream: AsyncGenerator[str, None],
    ctx: AttemptContext,
    platform_model: str,
    responses_original: Optional[dict],
) -> AsyncGenerator[str, None]:
    """Adapt the upstream stream into the client-facing SSE format."""
    needs_anthropic_conversion = ctx.target.endpoint_protocol == PROTOCOL_ANTHROPIC

    async def relay() -> AsyncGenerator[str, None]:
        if first_line is not None:
            yield first_line
        async for line in upstream:
            yield line

    async def chat_completion_stream() -> AsyncGenerator[str, None]:
        if needs_anthropic_conversion:
            completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
            async for chunk in OpenAIAdapter.stream_from_anthropic(
                relay(), ctx.endpoint.provider_model, completion_id
            ):
                yield chunk
        else:
            async for line in relay():
                # For reasoning models (e.g. kimi-k2.5), the delta may carry
                # "reasoning" instead of "content". Promote it so standard
                # clients that only read delta.content see the output.
                if line.startswith("data: ") and line[6:].strip() not in ("", "[DONE]"):
                    try:
                        chunk = json.loads(line[6:])
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if not delta.get("content") and (
                                delta.get("reasoning") or delta.get("reasoning_content")
                            ):
                                delta["content"] = delta.get("reasoning") or delta.get("reasoning_content")
                        yield f"data: {json.dumps(chunk)}\n"
                        continue
                    except (json.JSONDecodeError, Exception):
                        pass
                yield f"{line}\n"

    if responses_original is not None:
        async for event in OpenAIAdapter.stream_chat_as_responses(
            chat_completion_stream(), platform_model, responses_original
        ):
            yield event
    else:
        async for chunk in chat_completion_stream():
            yield chunk


# ── Metrics helpers ──────────────────────────────────────────────────────────


async def _record_success(
    *,
    request_id: str,
    ctx: AttemptContext,
    principal: Principal,
    platform_model: str,
    chat_response: dict,
    start: float,
    client_key: str,
) -> None:
    metrics = get_metrics_service()
    usage = chat_response.get("usage", {}) or {}
    token_usage = TokenUsage(
        input_tokens=usage.get("prompt_tokens", usage.get("input_tokens", 0)),
        output_tokens=usage.get("completion_tokens", usage.get("output_tokens", 0)),
    )
    costs = await get_cost_service().calculate(platform_model, token_usage)
    metrics.record(
        RequestLogCreate(
            request_id=request_id,
            provider_id=ctx.endpoint.provider_id,
            api_key_id=principal.key_id,
            user_id=principal.user_id,
            app_type="generic",
            model=chat_response.get("model", platform_model),
            request_model=ctx.endpoint.provider_model,
            input_tokens=token_usage.input_tokens,
            output_tokens=token_usage.output_tokens,
            input_cost_usd=costs.get("input_cost_usd", "0"),
            output_cost_usd=costs.get("output_cost_usd", "0"),
            total_cost_usd=costs.get("total_cost_usd", "0"),
            is_streaming=False,
            latency_ms=int((time.monotonic() - start) * 1000),
            status_code=200,
            client_ip=client_key,
        )
    )
    try:
        from app.services.quota_service import get_quota_service
        await get_quota_service().add_cost(
            ctx.endpoint.provider_id, costs.get("total_cost_usd", "0"),
        )
    except RuntimeError:
        pass
