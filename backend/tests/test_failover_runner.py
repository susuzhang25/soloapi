"""Behaviour tests for the failover runner.

These tests don't hit any real upstream — they mock the runner callback to
verify the order of attempts: native-first, key rotation, provider rotation,
circuit breaker, etc.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, AsyncGenerator

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api._failover_runner import AttemptContext, run_sync, run_stream  # noqa: E402
from app.api._provider_routing import (  # noqa: E402
    PROTOCOL_OPENAI,
    UpstreamError,
)
from app.core.failover import get_failover_manager  # noqa: E402
from app.services.model_pool import ModelPoolEntry, ProviderEndpoint  # noqa: E402
from app.services.quota_service import init_quota_service  # noqa: E402


def _ep(pid: str, **kw) -> ProviderEndpoint:
    defaults = dict(
        provider_id=pid,
        provider_name=f"Provider-{pid}",
        provider_model="m",
        anthropic_url=None,
        openai_url=f"https://{pid}.example/v1",
        gemini_url=None,
        weight=100,
        api_key=f"key-{pid}",
        api_key_header="Authorization",
        extra_headers={},
    )
    defaults.update(kw)
    return ProviderEndpoint(**defaults)


@pytest.fixture(autouse=True)
def _reset_circuit_breakers():
    """Clear circuit-breaker state and ensure quota service is initialised."""
    init_quota_service()  # idempotent — replaces global singleton.
    fm = get_failover_manager()
    fm._breakers.clear()  # noqa: SLF001
    yield
    fm._breakers.clear()  # noqa: SLF001


def _run(coro):
    return asyncio.run(coro)


# ── Sync runner ──────────────────────────────────────────────────────────────


def test_sync_runner_returns_first_success():
    pool = ModelPoolEntry("m")
    pool.add_endpoint(_ep("a"))

    calls: list[str] = []

    async def runner(ctx: AttemptContext) -> dict:
        calls.append(ctx.endpoint.provider_id)
        return {"ok": True}

    result = _run(run_sync(pool=pool, client_protocol=PROTOCOL_OPENAI, runner=runner))
    assert result == {"ok": True}
    assert calls == ["a"]


def test_sync_runner_failover_to_next_provider():
    pool = ModelPoolEntry("m")
    pool.add_endpoint(_ep("a"))
    pool.add_endpoint(_ep("b"))

    calls: list[str] = []

    async def runner(ctx: AttemptContext) -> dict:
        calls.append(ctx.endpoint.provider_id)
        # First attempt always fails; second attempt succeeds. This works
        # regardless of which provider is randomly picked first.
        if len(calls) == 1:
            raise UpstreamError(500, "boom")
        return {"ok": True, "from": ctx.endpoint.provider_id}

    result = _run(run_sync(pool=pool, client_protocol=PROTOCOL_OPENAI, runner=runner))
    assert result["ok"]
    # We hit two distinct providers — one failed, one succeeded.
    assert len(calls) == 2
    assert set(calls) == {"a", "b"}


def test_sync_runner_503_when_all_fail():
    pool = ModelPoolEntry("m")
    pool.add_endpoint(_ep("a"))
    pool.add_endpoint(_ep("b"))

    async def runner(ctx: AttemptContext) -> dict:
        raise UpstreamError(500, f"boom {ctx.endpoint.provider_id}")

    with pytest.raises(HTTPException) as exc_info:
        _run(run_sync(pool=pool, client_protocol=PROTOCOL_OPENAI, runner=runner))
    assert exc_info.value.status_code == 503
    assert "All providers failed" in str(exc_info.value.detail)


def test_sync_runner_key_rotation_on_auth_failure(monkeypatch):
    """A 401 should retry with another key on the same provider before
    moving on to the next provider."""
    pool = ModelPoolEntry("m")
    # Heavily weight 'a' so the runner essentially always picks it first.
    pool.add_endpoint(_ep("a", weight=10000))
    pool.add_endpoint(_ep("b", weight=1))

    keys_for_provider = {"a": ["k1-a", "k2-a"], "b": ["k1-b"]}

    async def fake_acquire(endpoint, *, excluded):
        for k in keys_for_provider[endpoint.provider_id]:
            if k not in excluded:
                return k
        return None

    async def fake_report(endpoint, key, *, success, error=None, cooldown_seconds=60):
        return None

    monkeypatch.setattr("app.api._failover_runner.acquire_key", fake_acquire)
    monkeypatch.setattr("app.api._failover_runner.report_key_outcome", fake_report)

    attempts: list[tuple[str, str]] = []

    async def runner(ctx: AttemptContext) -> dict:
        attempts.append((ctx.endpoint.provider_id, ctx.api_key))
        if ctx.endpoint.provider_id == "a":
            raise UpstreamError(401, "bad key")
        return {"ok": True}

    result = _run(run_sync(pool=pool, client_protocol=PROTOCOL_OPENAI, runner=runner))
    assert result["ok"]

    # Both 'a' keys tried before escalating to 'b'.
    assert ("a", "k1-a") in attempts
    assert ("a", "k2-a") in attempts
    assert ("b", "k1-b") in attempts
    a_indices = [i for i, x in enumerate(attempts) if x[0] == "a"]
    b_indices = [i for i, x in enumerate(attempts) if x[0] == "b"]
    assert max(a_indices) < min(b_indices), (
        f"expected provider 'a' fully exhausted before 'b': {attempts}"
    )


def test_sync_runner_invokes_failure_callback():
    pool = ModelPoolEntry("m")
    pool.add_endpoint(_ep("a"))
    pool.add_endpoint(_ep("b"))

    failures: list[tuple[str, int]] = []

    def on_fail(ctx: AttemptContext, exc: UpstreamError) -> None:
        failures.append((ctx.endpoint.provider_id, exc.status_code))

    call_count = [0]

    async def runner(ctx: AttemptContext) -> dict:
        call_count[0] += 1
        if call_count[0] == 1:
            raise UpstreamError(500, "boom")
        return {"ok": True}

    _run(run_sync(pool=pool, client_protocol=PROTOCOL_OPENAI, runner=runner, on_attempt_failed=on_fail))
    # First attempt failed → callback fired exactly once with status 500.
    assert len(failures) == 1
    assert failures[0][1] == 500


# ── Stream runner ────────────────────────────────────────────────────────────


def test_stream_runner_returns_streaming_response_on_first_success():
    pool = ModelPoolEntry("m")
    pool.add_endpoint(_ep("a"))

    async def starter(ctx: AttemptContext) -> AsyncGenerator[str, None]:
        async def gen():
            yield "data: hello\n\n"
            yield "data: [DONE]\n\n"
        return gen()

    response = _run(
        run_stream(
            pool=pool,
            client_protocol=PROTOCOL_OPENAI,
            starter=starter,
            media_type="text/event-stream",
        )
    )
    assert response.media_type == "text/event-stream"
    # Drain the body to assert content arrived.
    body = b""
    async def collect():
        nonlocal body
        async for chunk in response.body_iterator:
            body += chunk if isinstance(chunk, bytes) else chunk.encode()
    _run(collect())
    assert b"hello" in body


def test_stream_runner_failover_when_starter_raises():
    pool = ModelPoolEntry("m")
    pool.add_endpoint(_ep("a"))
    pool.add_endpoint(_ep("b"))

    async def starter(ctx: AttemptContext) -> AsyncGenerator[str, None]:
        if ctx.endpoint.provider_id == "a":
            raise UpstreamError(500, "boom")
        async def gen():
            yield "data: hi\n\n"
        return gen()

    response = _run(
        run_stream(
            pool=pool,
            client_protocol=PROTOCOL_OPENAI,
            starter=starter,
            media_type="text/event-stream",
        )
    )
    body = b""
    async def collect():
        nonlocal body
        async for chunk in response.body_iterator:
            body += chunk if isinstance(chunk, bytes) else chunk.encode()
    _run(collect())
    assert b"hi" in body
