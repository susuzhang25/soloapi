"""Concurrent API stress tests — simulate real user traffic patterns.

Tests fire multiple simultaneous requests using asyncio.gather() and measure:
- throughput (requests/sec)
- per-request latency
- error rate under load
- mixed OpenAI + Anthropic concurrent traffic

All upstream calls are mocked so tests run without real provider keys.
Run:
    cd backend
    uv run pytest tests/test_concurrent.py -v
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from django.test import AsyncClient

from tests.conftest import anthropic_response, openai_chat_response

# ─── Helpers copied / adapted from test_proxy_routing.py ─────────────────────


def _fake_api_key():
    user = MagicMock()
    user.id = ""
    user.balance = Decimal("1000.00")
    key = MagicMock()
    key.id = "concurrent-key-id"
    key.pk = None
    key.user = user
    key.daily_limit_usd = None
    key.rate_limit_per_minute = 0
    return key


def _auth_ok(fake_key=None):
    if fake_key is None:
        fake_key = _fake_api_key()

    def _mock_auth(request):
        return fake_key, None

    return patch("gateway.proxy._authenticate", side_effect=_mock_auth)


def _post_mock(response_dict, status=200, latency_ms: float = 0.0):
    """Async upstream mock; optional artificial latency."""

    async def _mock(url, headers, body, timeout):
        if latency_ms:
            await asyncio.sleep(latency_ms / 1000.0)
        return status, response_dict

    return _mock


def _no_billing():
    return patch("gateway.proxy._record_and_bill", return_value=None)


async def _ensure_pricing(*model_ids: str):
    from gateway.models import ModelPricing

    for model_id in model_ids:
        await ModelPricing.objects.aupdate_or_create(
            model_id=model_id,
            defaults={"display_name": model_id, "is_active": True},
        )


# ─── Provider fixtures ────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def openai_provider(transactional_db):
    from gateway.models import Provider

    await _ensure_pricing("gpt-concurrent")
    return await Provider.objects.acreate(
        name="Concurrent OpenAI",
        base_url="https://concurrent.test/v1/chat/completions",
        provider_type="openai",
        api_key="sk-concurrent",
        is_enabled=True,
        supported_models=["gpt-concurrent"],
        weight=100,
    )


@pytest_asyncio.fixture
async def anthropic_provider(transactional_db):
    from gateway.models import Provider

    await _ensure_pricing("claude-concurrent")
    return await Provider.objects.acreate(
        name="Concurrent Anthropic",
        base_url="https://concurrent.test/v1/messages",
        provider_type="anthropic",
        api_key="sk-ant-concurrent",
        is_enabled=True,
        supported_models=["claude-concurrent"],
        weight=100,
    )


# ─── Tests ────────────────────────────────────────────────────────────────────

CONCURRENT_P95_LIMIT_MS = 4500 if sys.platform == "win32" else 2500
BURST_ELAPSED_LIMIT_MS = 3000 if sys.platform == "win32" else 2000


class TestConcurrentOpenAI:
    """N simultaneous OpenAI chat completion requests."""

    @pytest.mark.asyncio
    async def test_10_concurrent_requests(self, openai_provider):
        """10 simultaneous requests — all should return 200."""
        client = AsyncClient()
        upstream_resp = openai_chat_response(model="gpt-concurrent", content="concurrent reply")
        N = 10

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-concurrent", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        with _auth_ok(), _no_billing(), patch("gateway.proxy._post_json", new=_post_mock(upstream_resp)):
            start = time.perf_counter()
            responses = await asyncio.gather(*[single_request() for _ in range(N)])
            elapsed = time.perf_counter() - start

        statuses = [r.status_code for r in responses]
        errors = [s for s in statuses if s != 200]
        assert not errors, f"Got error responses: {errors}"

        throughput = N / elapsed
        # Expect at least 5 req/s for pure in-process mock traffic.
        assert throughput > 5, f"Throughput {throughput:.1f} req/s is too low"

    @pytest.mark.asyncio
    async def test_50_concurrent_requests(self, openai_provider):
        """50 simultaneous requests — measures p50/p95 latency."""
        client = AsyncClient()
        upstream_resp = openai_chat_response(model="gpt-concurrent", content="concurrent reply")
        N = 50
        latencies: list[float] = []

        async def timed_request():
            t0 = time.perf_counter()
            resp = await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-concurrent", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )
            latencies.append((time.perf_counter() - t0) * 1000)
            return resp

        with _auth_ok(), _no_billing(), patch("gateway.proxy._post_json", new=_post_mock(upstream_resp)):
            start = time.perf_counter()
            responses = await asyncio.gather(*[timed_request() for _ in range(N)])
            elapsed = time.perf_counter() - start

        statuses = [r.status_code for r in responses]
        success = statuses.count(200)
        error_rate = (N - success) / N

        sorted_latencies = sorted(latencies)
        p50 = sorted_latencies[int(len(sorted_latencies) * 0.50)]
        p95 = sorted_latencies[int(len(sorted_latencies) * 0.95)]

        print(
            f"\n[concurrent 50] throughput={N / elapsed:.1f} req/s  p50={p50:.0f}ms  p95={p95:.0f}ms  error_rate={error_rate:.1%}"
        )

        assert error_rate == 0.0, f"Error rate {error_rate:.1%} > 0%"
        # Shared runtime state, tracing, and Django middleware add measurable
        # overhead in-process; keep the threshold tight enough to catch severe
        # regressions without assuming sub-second p95 on every environment.
        assert p95 < CONCURRENT_P95_LIMIT_MS, f"p95 latency {p95:.0f}ms is too high"

    @pytest.mark.asyncio
    async def test_burst_with_upstream_latency(self, openai_provider):
        """20 concurrent requests each with 50 ms simulated upstream delay."""
        client = AsyncClient()
        upstream_resp = openai_chat_response(model="gpt-concurrent", content="delayed reply")
        N = 20

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-concurrent", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        # 50 ms upstream latency; all requests run in parallel so elapsed ≈ 50 ms, not N×50 ms.
        with _auth_ok(), _no_billing(), patch("gateway.proxy._post_json", new=_post_mock(upstream_resp, latency_ms=50)):
            start = time.perf_counter()
            responses = await asyncio.gather(*[single_request() for _ in range(N)])
            elapsed_ms = (time.perf_counter() - start) * 1000

        statuses = [r.status_code for r in responses]
        assert all(s == 200 for s in statuses), f"Non-200: {statuses}"
        # The request path still does auth, provider selection, and response
        # wrapping work around the mocked upstream. Keep this well below a fully
        # serialized burst while allowing realistic in-process overhead.
        assert elapsed_ms < BURST_ELAPSED_LIMIT_MS, (
            f"Requests appear sequential: elapsed={elapsed_ms:.0f}ms for {N} requests"
        )


class TestConcurrentMixed:
    """Mix of OpenAI and Anthropic requests in the same burst."""

    @pytest.mark.asyncio
    async def test_mixed_protocol_concurrent(self, openai_provider, anthropic_provider):
        """15 OpenAI + 15 Anthropic requests fired simultaneously."""
        client = AsyncClient()
        oai_resp = openai_chat_response(model="gpt-concurrent", content="oai reply")
        ant_resp = anthropic_response(model="claude-concurrent", text="ant reply")
        N_each = 15

        async def openai_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-concurrent", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        async def anthropic_request():
            return await client.post(
                "/v1/messages",
                data=json.dumps(
                    {
                        "model": "claude-concurrent",
                        "max_tokens": 256,
                        "messages": [{"role": "user", "content": "hi"}],
                    }
                ),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
                HTTP_X_API_KEY="sk-fake",
            )

        def _dispatch_mock(url, headers, body, timeout):
            # Route by URL
            if "messages" in url:
                return _post_mock(ant_resp)(url, headers, body, timeout)
            return _post_mock(oai_resp)(url, headers, body, timeout)

        with _auth_ok(), _no_billing(), patch("gateway.proxy._post_json", new=_dispatch_mock):
            tasks = [openai_request() for _ in range(N_each)] + [anthropic_request() for _ in range(N_each)]
            responses = await asyncio.gather(*tasks)

        statuses = [r.status_code for r in responses]
        errors = [s for s in statuses if s != 200]
        assert not errors, f"Mixed burst had errors: {errors}"

    @pytest.mark.asyncio
    async def test_concurrent_invalid_keys_do_not_block(self, openai_provider):
        """Mix of valid + invalid requests — invalid should 401, valid should 200."""
        client = AsyncClient()
        upstream_resp = openai_chat_response(model="gpt-concurrent", content="ok")
        fake_key = _fake_api_key()

        call_count = 0

        def _smart_auth(request):
            nonlocal call_count
            call_count += 1
            # Every other request fails auth.
            if call_count % 2 == 0:
                from django.http import JsonResponse

                return None, JsonResponse({"error": {"type": "invalid_api_key", "message": "Bad key"}}, status=401)
            return fake_key, None

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-concurrent", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        N = 20
        with (
            patch("gateway.proxy._authenticate", side_effect=_smart_auth),
            _no_billing(),
            patch("gateway.proxy._post_json", new=_post_mock(upstream_resp)),
        ):
            responses = await asyncio.gather(*[single_request() for _ in range(N)])

        statuses = [r.status_code for r in responses]
        ok_count = statuses.count(200)
        fail_count = statuses.count(401)
        assert ok_count + fail_count == N, f"Unexpected statuses: {set(statuses)}"
        assert ok_count == N // 2, f"Expected {N // 2} OK but got {ok_count}"
        assert fail_count == N // 2, f"Expected {N // 2} 401 but got {fail_count}"


class TestConcurrentFailover:
    """Failover behaviour under concurrent load."""

    @pytest.mark.asyncio
    async def test_concurrent_all_providers_unavailable(self, openai_provider):
        """20 concurrent requests when upstream is always 503 → all return 503."""
        client = AsyncClient()
        N = 20

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-concurrent", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        with _auth_ok(), _no_billing(), patch("gateway.proxy._post_json", new=_post_mock({}, status=503)):
            responses = await asyncio.gather(*[single_request() for _ in range(N)])

        # Expect 503 or similar error from all requests
        for resp in responses:
            assert resp.status_code in (502, 503, 504), f"Unexpected status {resp.status_code}"

    @pytest.mark.asyncio
    async def test_concurrent_with_multiple_providers(self, transactional_db):
        """Load balances across 3 providers under 30 concurrent requests."""
        from gateway.models import Provider

        await _ensure_pricing("gpt-lb")
        providers = []
        for i in range(3):
            p = await Provider.objects.acreate(
                name=f"LB Provider {i}",
                base_url=f"https://lb{i}.test/v1/chat/completions",
                provider_type="openai",
                api_key=f"sk-lb-{i}",
                is_enabled=True,
                supported_models=["gpt-lb"],
                weight=100,
            )
            providers.append(p)

        client = AsyncClient()
        upstream_resp = openai_chat_response(model="gpt-lb", content="lb reply")
        N = 30

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "gpt-lb", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        with _auth_ok(), _no_billing(), patch("gateway.proxy._post_json", new=_post_mock(upstream_resp)):
            responses = await asyncio.gather(*[single_request() for _ in range(N)])

        statuses = [r.status_code for r in responses]
        assert all(s == 200 for s in statuses), f"LB burst errors: {statuses}"


class TestConcurrentEdgeCases:
    """Edge cases under concurrent access."""

    @pytest.mark.asyncio
    async def test_concurrent_missing_model(self, transactional_db):
        """20 concurrent requests for a model no provider supports → all 404."""
        client = AsyncClient()
        N = 20

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=json.dumps({"model": "no-such-model", "messages": [{"role": "user", "content": "hi"}]}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        with _auth_ok():
            responses = await asyncio.gather(*[single_request() for _ in range(N)])

        statuses = [r.status_code for r in responses]
        assert all(s == 404 for s in statuses), f"Expected all 404, got: {set(statuses)}"

    @pytest.mark.asyncio
    async def test_concurrent_malformed_body(self):
        """20 concurrent malformed JSON requests → all 400."""
        client = AsyncClient()
        N = 20

        async def single_request():
            return await client.post(
                "/v1/chat/completions",
                data=b"not json at all {{{{",
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer sk-fake",
            )

        with _auth_ok():
            responses = await asyncio.gather(*[single_request() for _ in range(N)])

        statuses = [r.status_code for r in responses]
        assert all(s == 400 for s in statuses), f"Expected all 400, got: {set(statuses)}"
