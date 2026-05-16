"""Per-request failover runner shared by the three protocol routes.

The runner implements two nested loops:

  for endpoint in pool.candidates_native_first(...):
      for key in provider.keys:
          try upstream call
          on success: return
          on failure: cool down key, try next key
      cool down provider in circuit breaker
      try next endpoint

This keeps the protocol routes thin — they just describe how to build
payloads, parse responses and stream events — while the runner owns the
"never give up while options remain" policy.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Awaitable, Callable, Optional

from fastapi import HTTPException, status
from fastapi.responses import StreamingResponse

from app.api._provider_routing import (
    KEY_COOLDOWN_AUTH_FAILURE,
    UpstreamError,
    UpstreamTarget,
    acquire_key,
    cooldown_for_status,
    report_key_outcome,
    select_candidates,
)
from app.core.config import get_settings
from app.core.failover import get_failover_manager
from app.core.logger import get_logger
from app.services.model_pool import ModelPoolEntry, ProviderEndpoint
from app.services.quota_service import get_quota_service

logger = get_logger(__name__)


@dataclass
class AttemptContext:
    """Information passed to per-attempt callbacks."""
    endpoint: ProviderEndpoint
    target: UpstreamTarget
    api_key: str
    attempt: int  # 1-based attempt counter across all endpoint+key tries


SyncRunner = Callable[[AttemptContext], Awaitable[Any]]
"""Coroutine: takes an AttemptContext, returns the parsed client-shaped JSON."""


StreamStarter = Callable[[AttemptContext], Awaitable[AsyncGenerator[str, None]]]
"""Coroutine: takes an AttemptContext, returns an async generator that yields
SSE lines. Pre-stream errors must raise ``UpstreamError``; post-first-byte
errors should be surfaced as SSE events instead."""


async def run_sync(
    *,
    pool: ModelPoolEntry,
    client_protocol: str,
    runner: SyncRunner,
    on_attempt_failed: Optional[Callable[[AttemptContext, UpstreamError], None]] = None,
) -> Any:
    """Execute a non-streaming request with provider+key failover.

    ``runner(ctx)`` performs the actual upstream POST and adapts the response.
    It must raise :class:`UpstreamError` for any failure that should trigger
    failover.
    """
    settings = get_settings()
    failover = get_failover_manager()

    candidates = await select_candidates(
        pool,
        client_protocol,
        excluded=[],
        max_attempts=settings.max_provider_attempts,
    )
    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"No provider available for protocol={client_protocol}",
        )

    last_error: Optional[str] = None
    last_status = status.HTTP_503_SERVICE_UNAVAILABLE
    attempt_no = 0

    for endpoint, target in candidates:
        tried_keys: list[str] = []
        provider_failed_all_keys = True

        for key_attempt in range(settings.max_key_attempts_per_provider):
            api_key = await acquire_key(endpoint, excluded=tried_keys)
            if api_key is None:
                # No key available for this provider this round.
                break
            tried_keys.append(api_key)
            attempt_no += 1

            ctx = AttemptContext(
                endpoint=endpoint,
                target=target,
                api_key=api_key,
                attempt=attempt_no,
            )
            logger.info(
                "upstream_attempt",
                attempt=attempt_no,
                provider=endpoint.provider_name,
                provider_model=endpoint.provider_model,
                endpoint_protocol=target.endpoint_protocol,
                key_attempt=key_attempt + 1,
            )

            try:
                result = await runner(ctx)
            except UpstreamError as exc:
                last_error = exc.message
                last_status = exc.status_code
                cooldown = cooldown_for_status(exc.status_code)
                await report_key_outcome(
                    endpoint, api_key,
                    success=False, error=exc.message, cooldown_seconds=cooldown,
                )
                if on_attempt_failed is not None:
                    on_attempt_failed(ctx, exc)
                # 4xx auth-shaped failures are usually a bad key, not a bad
                # provider — keep trying other keys before giving up on the
                # provider.
                if cooldown == KEY_COOLDOWN_AUTH_FAILURE:
                    continue
                # 429 / 5xx / network: still try another key once before
                # escalating to circuit-breaker level.
                continue

            # Success: reset failover stats for the provider and tell the
            # key pool everything is fine.
            await failover.record_success(endpoint.provider_id)
            await report_key_outcome(endpoint, api_key, success=True)
            provider_failed_all_keys = False
            return result

        if provider_failed_all_keys:
            await failover.record_failure(endpoint.provider_id)

    # All providers + keys failed.
    logger.error(
        "all_providers_failed",
        attempts=attempt_no,
        last_error=last_error,
        last_status=last_status,
    )
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"All providers failed. Last error: {last_error}",
    )


async def run_stream(
    *,
    pool: ModelPoolEntry,
    client_protocol: str,
    starter: StreamStarter,
    media_type: str,
    headers: Optional[dict[str, str]] = None,
    on_attempt_failed: Optional[Callable[[AttemptContext, UpstreamError], None]] = None,
    on_stream_end: Optional[Callable[[AttemptContext, bool, Optional[str]], None]] = None,
) -> StreamingResponse:
    """Execute a streaming request with pre-first-byte failover.

    ``starter(ctx)`` opens the upstream stream and *must* return an
    ``AsyncGenerator`` whose first chunk has already been validated — i.e.
    if the upstream rejected the request, ``starter`` raises ``UpstreamError``
    *before* returning the generator. Once we have a generator we commit to
    forwarding it; mid-stream failures are converted to in-band SSE events
    by the route, not retried.
    """
    settings = get_settings()
    failover = get_failover_manager()

    candidates = await select_candidates(
        pool,
        client_protocol,
        excluded=[],
        max_attempts=settings.max_provider_attempts,
    )
    if not candidates:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"No provider available for protocol={client_protocol}",
        )

    last_error: Optional[str] = None
    last_status = status.HTTP_503_SERVICE_UNAVAILABLE
    attempt_no = 0

    for endpoint, target in candidates:
        tried_keys: list[str] = []
        provider_failed_all_keys = True

        for key_attempt in range(settings.max_key_attempts_per_provider):
            api_key = await acquire_key(endpoint, excluded=tried_keys)
            if api_key is None:
                break
            tried_keys.append(api_key)
            attempt_no += 1

            ctx = AttemptContext(
                endpoint=endpoint,
                target=target,
                api_key=api_key,
                attempt=attempt_no,
            )
            logger.info(
                "upstream_stream_attempt",
                attempt=attempt_no,
                provider=endpoint.provider_name,
                provider_model=endpoint.provider_model,
                endpoint_protocol=target.endpoint_protocol,
                key_attempt=key_attempt + 1,
            )

            try:
                generator = await starter(ctx)
            except UpstreamError as exc:
                last_error = exc.message
                last_status = exc.status_code
                cooldown = cooldown_for_status(exc.status_code)
                await report_key_outcome(
                    endpoint, api_key,
                    success=False, error=exc.message, cooldown_seconds=cooldown,
                )
                if on_attempt_failed is not None:
                    on_attempt_failed(ctx, exc)
                continue

            # We have an open stream; mark the provider healthy for picking
            # purposes. The key won't be confirmed-good until the stream
            # finishes without a fatal error, but rotating it now keeps
            # subsequent requests round-robining as expected.
            await failover.record_success(endpoint.provider_id)
            provider_failed_all_keys = False

            wrapped = _wrap_stream(
                generator,
                ctx=ctx,
                on_stream_end=on_stream_end,
            )
            response = StreamingResponse(
                wrapped,
                media_type=media_type,
                headers=headers or {},
            )
            return response

        if provider_failed_all_keys:
            await failover.record_failure(endpoint.provider_id)

    logger.error(
        "all_providers_failed_stream",
        attempts=attempt_no,
        last_error=last_error,
        last_status=last_status,
    )
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"All providers failed. Last error: {last_error}",
    )


async def _wrap_stream(
    inner: AsyncGenerator[str, None],
    *,
    ctx: AttemptContext,
    on_stream_end: Optional[Callable[[AttemptContext, bool, Optional[str]], None]],
) -> AsyncGenerator[str, None]:
    """Forward the upstream stream and report key outcome at the end."""
    stream_ok = True
    last_error: Optional[str] = None
    try:
        async for chunk in inner:
            yield chunk
    except asyncio.CancelledError:
        # Client disconnected — let the cancellation propagate so the upstream
        # connection is also closed promptly.
        last_error = "client disconnected"
        # We don't penalise the key for client-side cancellations.
        if on_stream_end is not None:
            on_stream_end(ctx, True, last_error)
        raise
    except Exception as exc:  # pragma: no cover - defensive
        stream_ok = False
        last_error = str(exc)
        logger.error("stream_forward_failed", error=str(exc), provider=ctx.endpoint.provider_name)
        raise
    finally:
        try:
            await report_key_outcome(
                ctx.endpoint,
                ctx.api_key,
                success=stream_ok,
                error=last_error,
                cooldown_seconds=cooldown_for_status(502) if not stream_ok else 0,
            )
        except Exception:
            pass
        if on_stream_end is not None and last_error != "client disconnected":
            try:
                on_stream_end(ctx, stream_ok, last_error)
            except Exception:
                pass
