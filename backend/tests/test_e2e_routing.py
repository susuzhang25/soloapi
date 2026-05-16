"""End-to-end tests for the gateway routing pipeline.

These tests exercise the full path from FastAPI route handler through:

    middleware → auth → rate limit → ModelPool → failover runner →
    httpx (intercepted by MockTransport) → adapter → response.

The goal is to verify the four headline guarantees:

1. Same provider, multiple keys: a 401 retries the next key, then falls back
   to a different provider.
2. When a provider speaks both protocols natively, the gateway never
   bridges; when only the other protocol exists, it bridges as fallback.
3. A single dead provider does not break the platform — failover always
   reaches a healthy provider when one exists.
4. Streaming requests survive a flaky provider by failing over before the
   first byte is forwarded; once forwarding starts they are never retried
   silently.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import http_client as hc  # noqa: E402
from app.core.failover import get_failover_manager  # noqa: E402
from app.db.engine import get_session  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.api_key import ApiKey  # noqa: E402
from app.models.provider import Provider  # noqa: E402
from app.models.provider_key import ProviderKey  # noqa: E402


# ── Test infrastructure ──────────────────────────────────────────────────────


class MockUpstream:
    """In-memory router used by ``MockTransport``.

    Each test installs handlers keyed by ``(provider_id, url_substring)`` that
    inspect the request and return a pre-baked response. This lets us tweak
    behaviour per-provider without mocking httpx itself.
    """

    def __init__(self) -> None:
        self.handlers: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.calls: list[tuple[str, dict, dict]] = []

    def register(self, host: str, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.handlers[host] = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        try:
            payload = json.loads(request.content.decode()) if request.content else {}
        except Exception:
            payload = {"_raw": request.content.decode("utf-8", errors="replace")}
        self.calls.append((host, dict(request.headers), payload))
        handler = self.handlers.get(host)
        if handler is None:
            return httpx.Response(404, json={"error": f"no handler for {host}"})
        return handler(request)


@pytest.fixture
def mock_upstream():
    """Install a MockTransport into the shared httpx clients.

    The clients are recreated lazily by ``get_sync_client`` / ``get_stream_client``
    so we just close the existing ones and pre-seed our own. We restore the
    state at teardown so other fixtures aren't affected.
    """
    upstream = MockUpstream()
    transport = httpx.MockTransport(upstream)

    saved_sync = hc._sync_client
    saved_stream = hc._stream_client
    if saved_sync is not None and not saved_sync.is_closed:
        asyncio.run(saved_sync.aclose())
    if saved_stream is not None and not saved_stream.is_closed:
        asyncio.run(saved_stream.aclose())

    hc._sync_client = httpx.AsyncClient(transport=transport, timeout=30, trust_env=False)
    hc._stream_client = httpx.AsyncClient(transport=transport, timeout=30, trust_env=False)

    yield upstream

    asyncio.run(hc.close_clients())
    hc._sync_client = None
    hc._stream_client = None


@pytest.fixture
def app_setup(monkeypatch, tmp_path):
    """Bring up the full app with a fresh on-disk SQLite database.

    Uses a per-test ``tmp_path/gateway.db`` rather than ``:memory:`` because
    aiosqlite's ``:memory:`` is bound to a single connection — the FastAPI
    lifespan and the test fixture each open their own connection and would
    see different in-memory databases.

    Returns ``(client, ctx)`` where ``ctx`` exposes helpers to seed providers
    and rebuild the model pool.
    """
    db_path = tmp_path / "gateway.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("REQUIRE_AUTH", "false")
    # Reset cached settings so the env vars above take effect.
    from app.core.config import get_settings
    get_settings.cache_clear()  # type: ignore[attr-defined]

    app = create_app()

    class Ctx:
        async def add_provider(self, **kw) -> Provider:
            provider = Provider(**kw)
            async with get_session() as session:
                session.add(provider)
                await session.commit()
                await session.refresh(provider)
            return provider

        async def add_provider_keys(self, provider_id: str, keys: list[str]) -> list[ProviderKey]:
            from app.services.key_pool_service import get_key_pool_service
            rows: list[ProviderKey] = []
            async with get_session() as session:
                for key in keys:
                    pk = ProviderKey(provider_id=provider_id, name=key, api_key=key)
                    session.add(pk)
                    rows.append(pk)
                await session.commit()
            await get_key_pool_service().reload()
            return rows

        async def issue_api_key(self) -> str:
            from app.services.api_key_service import _generate_raw_key, _hash_key
            raw = _generate_raw_key()
            ak = ApiKey(
                id="test-key",
                key_hash=_hash_key(raw),
                key_value=raw,
                key_prefix=raw[:20] + "...",
                name="test",
                is_active=True,
            )
            async with get_session() as session:
                session.add(ak)
                await session.commit()
            return raw

        async def reload_pool(self) -> None:
            from app.services.model_pool import reload_model_pool
            await reload_model_pool()

    ctx = Ctx()

    with TestClient(app) as client:
        # Reset failover stats accumulated by previous fixtures.
        get_failover_manager()._breakers.clear()  # noqa: SLF001
        api_key = asyncio.run(ctx.issue_api_key())
        client.headers["Authorization"] = f"Bearer {api_key}"
        yield client, ctx

    # Clear all module-level singletons so the next test starts from scratch.
    _reset_global_singletons()


def _reset_global_singletons() -> None:
    """Clear out module-level singletons that could leak between tests."""
    from app.core import config as cfg
    cfg.get_settings.cache_clear()  # type: ignore[attr-defined]

    # Service singletons that hold references to the DB engine.
    from app.services import (
        api_key_service, cost_service, key_pool_service, metrics_service,
        model_mapping_service, model_pool, provider_pool, quota_service,
        session_service, user_service,
    )
    api_key_service._api_key_service = None
    cost_service._cost_service = None
    key_pool_service._instance = None
    metrics_service._metrics_service = None
    model_mapping_service._instance = None
    model_pool._model_pool = None
    provider_pool._pool = None
    quota_service._quota_service = None
    session_service._session_service = None
    user_service._user_service = None

    fm = get_failover_manager()
    fm._breakers.clear()


# ── Helpers ──────────────────────────────────────────────────────────────────


def _openai_chat_completion(model: str, content: str, *, prompt_tokens: int = 5, completion_tokens: int = 7) -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": model,
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"},
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def _anthropic_message(model: str, text: str) -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 5, "output_tokens": 7},
    }


# ── Tests ────────────────────────────────────────────────────────────────────


def test_single_provider_single_key_success(app_setup, mock_upstream):
    """Happy path: one provider serves the model and replies 200."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="prov1",
        name="Provider A",
        provider_type="openai_compatible",
        base_url="https://provider-a.example/v1",
        api_key="sk-A",
        supported_models=["gpt-test"],
        is_enabled=True,
    ))
    asyncio.run(ctx.reload_pool())

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("Authorization") == "Bearer sk-A"
        body = json.loads(req.content)
        return httpx.Response(200, json=_openai_chat_completion(body["model"], "hello"))

    mock_upstream.register("provider-a.example", handler)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["choices"][0]["message"]["content"] == "hello"
    assert len(mock_upstream.calls) == 1


def test_401_retries_with_next_key_on_same_provider(app_setup, mock_upstream):
    """A provider with two keys: first key 401s, second key succeeds. The
    request must succeed without escalating to another provider."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="prov1",
        name="Provider A",
        provider_type="openai_compatible",
        base_url="https://provider-a.example/v1",
        supported_models=["gpt-test"],
        is_enabled=True,
    ))
    asyncio.run(ctx.add_provider_keys("prov1", ["k-bad", "k-good"]))
    asyncio.run(ctx.reload_pool())

    def handler(req: httpx.Request) -> httpx.Response:
        if req.headers.get("Authorization") == "Bearer k-good":
            body = json.loads(req.content)
            return httpx.Response(200, json=_openai_chat_completion(body["model"], "rotated"))
        return httpx.Response(401, json={"error": "bad key"})

    mock_upstream.register("provider-a.example", handler)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 200
    assert resp.json()["choices"][0]["message"]["content"] == "rotated"
    # Two attempts: the bad key, then the good key — both on the same provider.
    assert len(mock_upstream.calls) == 2
    assert all(call[0] == "provider-a.example" for call in mock_upstream.calls)


def test_500_fails_over_to_different_provider(app_setup, mock_upstream):
    """One provider permanently 500s; the other succeeds. The request must
    succeed via the second provider."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="dead", name="Dead", provider_type="openai_compatible",
        base_url="https://dead.example/v1", api_key="sk-dead",
        supported_models=["gpt-test"], is_enabled=True, weight=100,
    ))
    asyncio.run(ctx.add_provider(
        id="alive", name="Alive", provider_type="openai_compatible",
        base_url="https://alive.example/v1", api_key="sk-alive",
        supported_models=["gpt-test"], is_enabled=True, weight=100,
    ))
    asyncio.run(ctx.reload_pool())

    mock_upstream.register("dead.example", lambda r: httpx.Response(500, json={"error": "boom"}))
    mock_upstream.register("alive.example",
                            lambda r: httpx.Response(200, json=_openai_chat_completion(
                                json.loads(r.content)["model"], "from-alive")))

    # Run a few requests so weight randomness eventually picks the dead one
    # first; we just need to verify failover *can* recover.
    saw_failover = False
    for _ in range(10):
        mock_upstream.calls.clear()
        resp = client.post(
            "/v1/chat/completions",
            json={"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert resp.status_code == 200
        assert resp.json()["choices"][0]["message"]["content"] == "from-alive"
        hosts = [c[0] for c in mock_upstream.calls]
        if "dead.example" in hosts and "alive.example" in hosts:
            saw_failover = True
            break
    assert saw_failover, "expected at least one request to exercise the failover path"


def test_503_when_every_provider_fails(app_setup, mock_upstream):
    """If every provider returns 5xx, the gateway returns 503 with the last
    error message attached."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="p1", name="P1", provider_type="openai_compatible",
        base_url="https://p1.example/v1", api_key="sk-1",
        supported_models=["gpt-test"], is_enabled=True,
    ))
    asyncio.run(ctx.add_provider(
        id="p2", name="P2", provider_type="openai_compatible",
        base_url="https://p2.example/v1", api_key="sk-2",
        supported_models=["gpt-test"], is_enabled=True,
    ))
    asyncio.run(ctx.reload_pool())

    mock_upstream.register("p1.example", lambda r: httpx.Response(500, json={"e": 1}))
    mock_upstream.register("p2.example", lambda r: httpx.Response(500, json={"e": 2}))

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "gpt-test", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 503
    assert "All providers failed" in resp.json()["detail"]


def test_native_protocol_preferred_over_bridge(app_setup, mock_upstream):
    """A model is served by both an Anthropic-only provider and an OpenAI-
    native provider. An OpenAI client request must always pick the native
    one — we never burn a bridge attempt when a native option exists."""
    client, ctx = app_setup

    # Provider that only speaks Anthropic.
    asyncio.run(ctx.add_provider(
        id="anth-only", name="AnthOnly", provider_type="anthropic",
        base_url="https://anthropic-only.example", api_key="sk-anth",
        supported_models=["shared-model"], is_enabled=True, weight=10000,
    ))
    # Provider that speaks OpenAI natively (lower weight to make it less likely
    # to be picked at random — but native preference must override weights).
    asyncio.run(ctx.add_provider(
        id="oa-native", name="OANative", provider_type="openai_compatible",
        base_url="https://openai-native.example/v1", api_key="sk-oa",
        supported_models=["shared-model"], is_enabled=True, weight=1,
    ))
    asyncio.run(ctx.reload_pool())

    mock_upstream.register("openai-native.example",
        lambda r: httpx.Response(200, json=_openai_chat_completion(
            json.loads(r.content)["model"], "native!")))
    mock_upstream.register("anthropic-only.example",
        lambda r: httpx.Response(200, json=_anthropic_message("any", "bridged!")))

    # Run several requests; every one must hit the native upstream.
    for _ in range(5):
        resp = client.post(
            "/v1/chat/completions",
            json={"model": "shared-model", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert resp.status_code == 200
        assert resp.json()["choices"][0]["message"]["content"] == "native!"

    hosts = [c[0] for c in mock_upstream.calls]
    assert hosts.count("openai-native.example") == 5
    assert hosts.count("anthropic-only.example") == 0


def test_bridge_fallback_when_native_unavailable(app_setup, mock_upstream):
    """When the only provider speaks the *other* protocol, we bridge."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="anth-only", name="AnthOnly", provider_type="anthropic",
        base_url="https://anthropic-only.example", api_key="sk-anth",
        supported_models=["shared-model"], is_enabled=True,
    ))
    asyncio.run(ctx.reload_pool())

    def handler(req: httpx.Request) -> httpx.Response:
        # Bridged → upstream sees x-api-key, not Authorization Bearer.
        assert req.headers.get("x-api-key") == "sk-anth"
        return httpx.Response(200, json=_anthropic_message("shared-model", "from-anthropic"))

    mock_upstream.register("anthropic-only.example", handler)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "shared-model", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 200
    # Adapter converted Anthropic response into OpenAI chat-completion shape.
    body = resp.json()
    assert "choices" in body
    assert body["choices"][0]["message"]["content"] == "from-anthropic"


def test_anthropic_client_with_openai_provider_bridges(app_setup, mock_upstream):
    """Reverse direction: Anthropic /v1/messages over an OpenAI-only provider."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="oa", name="OA", provider_type="openai_compatible",
        base_url="https://openai-only.example/v1", api_key="sk-oa",
        supported_models=["shared-model"], is_enabled=True,
    ))
    asyncio.run(ctx.reload_pool())

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("Authorization") == "Bearer sk-oa"
        body = json.loads(req.content)
        return httpx.Response(200, json=_openai_chat_completion(body["model"], "from-oa"))

    mock_upstream.register("openai-only.example", handler)

    resp = client.post(
        "/v1/messages",
        json={
            "model": "shared-model",
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert resp.status_code == 200
    # Adapter converts the OpenAI response back into Anthropic shape.
    body = resp.json()
    assert body["type"] == "message"
    assert body["content"][0]["text"] == "from-oa"


def test_streaming_failover_before_first_byte(app_setup, mock_upstream):
    """A stream upstream that 500s should fail over to a healthy stream
    upstream — the client never sees an aborted SSE."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="dead", name="Dead", provider_type="openai_compatible",
        base_url="https://dead.example/v1", api_key="sk-dead",
        supported_models=["gpt-stream"], is_enabled=True,
    ))
    asyncio.run(ctx.add_provider(
        id="alive", name="Alive", provider_type="openai_compatible",
        base_url="https://alive.example/v1", api_key="sk-alive",
        supported_models=["gpt-stream"], is_enabled=True,
    ))
    asyncio.run(ctx.reload_pool())

    sse_chunks = [
        'data: {"id":"x","object":"chat.completion.chunk","model":"gpt-stream","choices":[{"index":0,"delta":{"content":"hi"},"finish_reason":null}]}',
        '',
        'data: {"id":"x","object":"chat.completion.chunk","model":"gpt-stream","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
        '',
        'data: [DONE]',
        '',
    ]
    sse_body = ("\n".join(sse_chunks) + "\n").encode()

    mock_upstream.register("dead.example", lambda r: httpx.Response(500, json={"error": "down"}))
    mock_upstream.register(
        "alive.example",
        lambda r: httpx.Response(
            200, content=sse_body,
            headers={"Content-Type": "text/event-stream"},
        ),
    )

    with client.stream(
        "POST", "/v1/chat/completions",
        json={"model": "gpt-stream", "messages": [{"role": "user", "content": "hi"}], "stream": True},
    ) as resp:
        assert resp.status_code == 200
        body = b"".join(resp.iter_bytes())
        text = body.decode()
        assert "hi" in text
        assert "[DONE]" in text


def test_quota_blocks_provider_when_daily_limit_hit(app_setup, mock_upstream):
    """A provider with daily_usd_limit=0.0001 must be skipped after the first
    successful call drives it past the limit."""
    client, ctx = app_setup

    asyncio.run(ctx.add_provider(
        id="capped", name="Capped", provider_type="openai_compatible",
        base_url="https://capped.example/v1", api_key="sk-capped",
        supported_models=["gpt-q"], is_enabled=True,
        limit_daily_usd="0.0000001",  # essentially zero
    ))
    asyncio.run(ctx.add_provider(
        id="open", name="Open", provider_type="openai_compatible",
        base_url="https://open.example/v1", api_key="sk-open",
        supported_models=["gpt-q"], is_enabled=True, weight=1,
    ))
    asyncio.run(ctx.reload_pool())

    # Seed pricing so the cost calculator yields > 0.
    async def seed_pricing():
        import time as _time
        from sqlalchemy import text as sql
        async with get_session() as session:
            await session.execute(sql(
                "INSERT INTO model_pricing (model_id, display_name, "
                "input_cost_per_million, output_cost_per_million, "
                "cache_read_cost_per_million, cache_creation_cost_per_million, "
                "supports_streaming, supports_vision, supports_function_calling, "
                "supports_json_mode, is_active, updated_at) "
                "VALUES ('gpt-q', 'gpt-q', '1.0', '1.0', '0', '0', 1, 0, 0, 0, 1, :ts)"
            ), {"ts": int(_time.time())})
            await session.commit()
    asyncio.run(seed_pricing())
    # cost_service caches pricing; refresh.
    from app.services.cost_service import get_cost_service
    asyncio.run(get_cost_service().refresh())

    mock_upstream.register("capped.example",
        lambda r: httpx.Response(200, json=_openai_chat_completion(
            json.loads(r.content)["model"], "first")))
    mock_upstream.register("open.example",
        lambda r: httpx.Response(200, json=_openai_chat_completion(
            json.loads(r.content)["model"], "open")))

    # First call may go to either provider; whichever one charges immediately
    # locks the capped one out for the next call.
    r1 = client.post("/v1/chat/completions",
        json={"model": "gpt-q", "messages": [{"role": "user", "content": "hi"}]})
    assert r1.status_code == 200

    # Second call must NOT reach the capped provider.
    mock_upstream.calls.clear()
    r2 = client.post("/v1/chat/completions",
        json={"model": "gpt-q", "messages": [{"role": "user", "content": "hi"}]})
    assert r2.status_code == 200
    hosts = [c[0] for c in mock_upstream.calls]
    assert "capped.example" not in hosts
    assert "open.example" in hosts


def test_unknown_model_returns_404(app_setup, mock_upstream):
    client, _ = app_setup
    resp = client.post(
        "/v1/chat/completions",
        json={"model": "does-not-exist", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 404
    assert "Model not found" in resp.json()["detail"]


def test_missing_model_field_returns_400(app_setup, mock_upstream):
    client, _ = app_setup
    resp = client.post("/v1/chat/completions", json={"messages": []})
    assert resp.status_code == 400
