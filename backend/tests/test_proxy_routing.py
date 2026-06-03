"""Integration tests for gateway proxy routing.

Uses unittest.mock to stub _post_json, _authenticate, and _record_and_bill
so tests are fast and focus on routing / protocol-bridge logic.
"""

import json
import time
import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import httpx
import pytest
import pytest_asyncio
from django.test import AsyncClient
from gateway.services.gateway_config import GatewayConfigService

from tests.conftest import anthropic_response, openai_chat_response
from tests.helpers.proxy import auth_ok, ensure_pricing, no_billing, post_mock


class _DetailedResult:
    def __init__(self, status_code, body, headers=None):
        self.status_code = status_code
        self.data = body
        self.headers = headers or {}

    def __iter__(self):
        yield self.status_code
        yield self.data


class _FakeStreamResponse:
    def __init__(self, lines, status_code=200, error_body=None, headers=None):
        self._lines = lines
        self.status_code = status_code
        self.request = MagicMock()
        self.headers = headers or {}
        self._error_body = error_body

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def aread(self):
        if self._error_body is not None:
            return self._error_body
        return b"".join((line + "\n\n").encode() for line in self._lines)

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class _InterruptedStreamResponse(_FakeStreamResponse):
    async def aiter_lines(self):
        for line in self._lines:
            yield line
        raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")


class _FakeStreamClient:
    def __init__(self, lines, status_code=200, error_body=None, headers=None):
        self._lines = lines
        self._status_code = status_code
        self._error_body = error_body
        self._headers = headers or {}

    def stream(self, method, url, json, headers):
        return _FakeStreamResponse(self._lines, self._status_code, self._error_body, self._headers)


class _InterruptedStreamClient(_FakeStreamClient):
    def stream(self, method, url, json, headers):
        return _InterruptedStreamResponse(
            self._lines,
            self._status_code,
            self._error_body,
            self._headers,
        )


class _SequencedStreamClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def stream(self, method, url, json, headers):
        self.calls.append({"method": method, "url": url, "body": json, "headers": headers})
        lines, status_code, error_body, response_headers = self._responses.pop(0)
        return _FakeStreamResponse(lines, status_code, error_body, response_headers)


# ── Provider fixtures ─────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def provider_openai(transactional_db):
    """A single enabled OpenAI-format provider supporting 'test-model'."""
    from gateway.models import Provider

    await ensure_pricing("test-model")
    return await Provider.objects.acreate(
        name="Test OpenAI",
        base_url="https://openai.test/v1/chat/completions",
        provider_type="openai",
        api_key="sk-upstream-test",
        is_enabled=True,
        supported_models=["test-model"],
        weight=100,
    )


@pytest_asyncio.fixture
async def provider_anthropic(transactional_db):
    """A single enabled Anthropic-format provider supporting 'claude-test'."""
    from gateway.models import Provider

    await ensure_pricing("claude-test")
    return await Provider.objects.acreate(
        name="Test Anthropic",
        base_url="https://anthropic.test/v1/messages",
        provider_type="anthropic",
        api_key="sk-ant-upstream-test",
        is_enabled=True,
        supported_models=["claude-test"],
        weight=100,
    )


# ── Tests ─────────────────────────────────────────────────────────────────────


@pytest.mark.django_db(transaction=True)
async def test_openai_success(provider_openai):
    """Happy path: OpenAI client -> OpenAI upstream -> 200 with content."""
    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=post_mock(openai_chat_response())), no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 200
    body = json.loads(resp.content)
    assert body["choices"][0]["message"]["content"] == "hello from upstream"


@pytest.mark.django_db(transaction=True)
async def test_openai_accepts_workbuddy_custom_local_model(provider_openai):
    """WorkBuddy sends custom-local:<id> for user-defined OpenAI endpoints."""
    client = AsyncClient()
    upstream_bodies = []

    async def _capture_post(url, headers, body, timeout):
        upstream_bodies.append(body)
        return 200, openai_chat_response()

    with auth_ok(), patch("gateway.proxy._post_json", side_effect=_capture_post), no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "custom-local:test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )

    assert resp.status_code == 200
    assert upstream_bodies[0]["model"] == "test-model"


@pytest.mark.django_db(transaction=True)
async def test_openai_success_propagates_trace_id(provider_openai):
    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=post_mock(openai_chat_response())), no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
            headers={"X-Trace-ID": "trace-test-123"},
        )

    assert resp.status_code == 200
    assert resp.headers["X-Trace-ID"] == "trace-test-123"


@pytest.mark.django_db(transaction=True)
async def test_missing_model_returns_404():
    """Request for a model with no provider -> 404."""
    client = AsyncClient()
    with auth_ok():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "no-such-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 404


@pytest.mark.django_db(transaction=True)
async def test_unavailable_model_does_not_fallback_to_unrelated_provider(transactional_db):
    """If a model only exists on an unhealthy provider, do not route to unrelated healthy providers."""
    from gateway.models import Provider, ProviderHealth

    await ensure_pricing("kimi-k2.5")
    unrelated = await Provider.objects.acreate(
        name="Healthy Unrelated",
        base_url="https://healthy.test/v1/messages",
        provider_type="anthropic",
        api_key="sk-healthy",
        is_enabled=True,
        supported_models=["other-model"],
        weight=200,
    )
    target = await Provider.objects.acreate(
        name="Unhealthy Target",
        base_url="https://target.test/v1/messages",
        provider_type="anthropic",
        api_key="sk-target",
        is_enabled=True,
        supported_models=["kimi-k2.5"],
        weight=100,
    )
    await ProviderHealth.objects.acreate(
        provider=target,
        is_healthy=False,
        status="unhealthy",
        consecutive_failures=5,
    )
    await ProviderHealth.objects.acreate(
        provider=unrelated,
        is_healthy=True,
        status="healthy",
        consecutive_failures=0,
    )

    called = False

    async def _should_not_run(url, headers, body, timeout):
        nonlocal called
        called = True
        return 200, anthropic_response(model="other-model")

    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=_should_not_run), no_billing():
        resp = await client.post(
            "/v1/messages",
            data=json.dumps(
                {
                    "model": "kimi-k2.5",
                    "max_tokens": 100,
                    "messages": [{"role": "user", "content": "Hello"}],
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
            HTTP_X_API_KEY="sk-test",
        )

    assert resp.status_code == 503
    assert not called


@pytest.mark.django_db(transaction=True)
async def test_invalid_key_returns_401(provider_openai, monkeypatch):
    """No/bad API key -> 401 (real auth path, no mock)."""
    from gateway.proxy import _authenticate

    monkeypatch.setitem(_authenticate.__globals__["GATEWAY"], "require_auth", True)
    client = AsyncClient()
    resp = await client.post(
        "/v1/chat/completions",
        data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer sk-this-does-not-exist",
    )
    assert resp.status_code == 401


@pytest.mark.django_db(transaction=True)
async def test_all_providers_fail_returns_503(provider_openai):
    """All providers return 5xx -> 503."""
    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=post_mock({"error": "err"}, 500)), no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 503


@pytest.mark.django_db(transaction=True)
async def test_5xx_failover_to_second_provider(transactional_db):
    """Dead provider 5xx -> alive second provider succeeds -> 200."""
    from gateway.models import Provider

    await ensure_pricing("test-model")
    await Provider.objects.acreate(
        name="Dead Provider",
        base_url="https://dead.test/v1/chat/completions",
        provider_type="openai",
        api_key="sk-dead",
        is_enabled=True,
        supported_models=["test-model"],
        weight=200,
    )
    await Provider.objects.acreate(
        name="Alive Provider",
        base_url="https://alive.test/v1/chat/completions",
        provider_type="openai",
        api_key="sk-alive",
        is_enabled=True,
        supported_models=["test-model"],
        weight=100,
    )

    call_count = 0

    async def _mixed(url, headers, body, timeout):
        nonlocal call_count
        call_count += 1
        if "dead" in url:
            return 500, {"error": "server error"}
        return 200, openai_chat_response()

    orig_get = GatewayConfigService.get

    def _mock_get(key, default=None):
        if key == "provider_selection_mode":
            return "performance_priority"
        return orig_get(key, default)

    client = AsyncClient()
    with (
        patch.object(GatewayConfigService, "get", side_effect=_mock_get),
        auth_ok(),
        patch("gateway.proxy._post_json", side_effect=_mixed),
        no_billing(),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 200
    assert call_count == 2


@pytest.mark.django_db(transaction=True)
async def test_401_retries_next_key(provider_openai, transactional_db):
    """First pool key returns 401 -> second key succeeds."""
    from gateway.models import ProviderKey

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-bad",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-good",
        is_active=True,
        weight=100,
    )

    call_count = 0

    async def _retry_mock(url, headers, body, timeout):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return 401, {"error": "unauthorized"}
        return 200, openai_chat_response()

    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=_retry_mock), no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 200
    assert call_count == 2


@pytest.mark.django_db(transaction=True)
async def test_500_retries_next_key_before_marking_provider_failed(provider_openai, transactional_db):
    """A single key-level 5xx should try the next key before giving up on the provider."""
    from gateway.models import ProviderKey

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-500-bad",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-500-good",
        is_active=True,
        weight=100,
    )

    call_count = 0

    async def _retry_mock(url, headers, body, timeout):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return 500, {"error": "server error"}
        return 200, openai_chat_response()

    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=_retry_mock), no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )

    assert resp.status_code == 200
    assert call_count == 2


@pytest.mark.django_db(transaction=True)
async def test_404_retries_next_key_before_marking_provider_failed(provider_openai, transactional_db):
    """Some upstreams return 404 for a bad deployment/key; try another key before failing."""
    from gateway.models import ProviderKey

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-404-bad",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-404-good",
        is_active=True,
        weight=100,
    )

    call_count = 0
    provider_failures = []

    async def _retry_mock(url, headers, body, timeout):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return 404, {"error": {"message": "deployment not found"}}
        return 200, openai_chat_response()

    def _capture_provider_failure(provider_id, error=""):
        provider_failures.append((provider_id, error))

    client = AsyncClient()
    with (
        auth_ok(),
        patch("gateway.proxy._post_json", side_effect=_retry_mock),
        patch("gateway.proxy.HealthService.record_failure", side_effect=_capture_provider_failure),
        no_billing(),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )

    assert resp.status_code == 200
    assert call_count == 2
    assert provider_failures == []


@pytest.mark.django_db(transaction=True)
async def test_5xx_insufficient_quota_retries_next_key_without_provider_failure(provider_openai, transactional_db):
    from gateway.models import ProviderKey

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-quota-bad",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-pool-quota-good",
        is_active=True,
        weight=100,
    )

    cooldowns = []
    provider_failures = []
    call_count = 0

    async def _retry_mock(url, headers, body, timeout):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return 503, {"error": {"message": "insufficient_quota"}}
        return 200, openai_chat_response()

    def _capture_cooldown(key, seconds=60):
        cooldowns.append(seconds)

    def _capture_provider_failure(provider_id, error=""):
        provider_failures.append((provider_id, error))

    client = AsyncClient()
    with (
        auth_ok(),
        patch("gateway.proxy._post_json", side_effect=_retry_mock),
        patch("gateway.proxy._key_cooldown", side_effect=_capture_cooldown),
        patch("gateway.proxy.HealthService.record_failure", side_effect=_capture_provider_failure),
        no_billing(),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )

    assert resp.status_code == 200
    assert call_count == 2
    assert cooldowns[0] == 3600
    assert provider_failures == []


@pytest.mark.django_db(transaction=True)
async def test_429_respects_retry_after(provider_openai):
    """429 cooldown should use the upstream Retry-After header when available."""
    from gateway.models import ProviderKey

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-rate-limit-a",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-rate-limit-b",
        is_active=True,
        weight=100,
    )

    client = AsyncClient()
    cooldowns = []

    async def _rate_limit_then_success(url, headers, body, timeout):
        if not cooldowns:
            return _DetailedResult(429, {"error": {"message": "rate limited"}}, {"Retry-After": "17"})
        return _DetailedResult(200, openai_chat_response())

    def _capture_cooldown(key, seconds=60):
        cooldowns.append(seconds)

    with (
        auth_ok(),
        patch("gateway.proxy._post_json", side_effect=_rate_limit_then_success),
        patch("gateway.proxy._key_cooldown", side_effect=_capture_cooldown),
        no_billing(),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )

    assert resp.status_code == 200
    assert cooldowns[0] == 17


@pytest.mark.django_db(transaction=True)
async def test_anthropic_direct_passthrough(provider_anthropic):
    """Anthropic client -> Anthropic upstream: response passes through as-is."""
    client = AsyncClient()
    upstream_resp = anthropic_response(model="claude-test")
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=post_mock(upstream_resp)), no_billing():
        resp = await client.post(
            "/v1/messages",
            data=json.dumps(
                {
                    "model": "claude-test",
                    "max_tokens": 100,
                    "messages": [{"role": "user", "content": "Hello"}],
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 200
    body = json.loads(resp.content)
    assert body.get("type") == "message"
    assert body["content"][0]["text"] == "hello from upstream"
    assert resp.headers["X-Request-Id"].startswith("msg-")


@pytest.mark.django_db(transaction=True)
async def test_billing_enqueue_failure_falls_back_to_sync_persistence(provider_openai, api_key_user):
    """If task enqueue fails, billing/logging should still be persisted synchronously."""
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _record_and_bill

    raw_token, api_key_obj = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    before = await RequestLog.objects.acount()
    with patch("gateway.tasks.record_and_bill", new=_TaskFailure()):
        await _record_and_bill(
            request_id="req-sync-fallback",
            provider=provider_openai,
            api_key=MagicMock(pk=str(api_key.pk), user=MagicMock(id=str(api_key.user_id))),
            model="test-model",
            provider_model="test-model",
            app_type="codex",
            input_tokens=5,
            output_tokens=7,
            latency_ms=123,
            status_code=200,
            is_streaming=False,
            client_ip="127.0.0.1",
        )

    after = await RequestLog.objects.acount()
    assert after == before + 1
    log = await RequestLog.objects.aget(request_id="req-sync-fallback")
    assert log.status_code == 200


@pytest.mark.django_db(transaction=True)
async def test_record_and_bill_persists_trace_id_in_session_id(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _record_and_bill

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    _, api_key_obj = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)

    with patch("gateway.tasks.record_and_bill", new=_TaskFailure()):
        await _record_and_bill(
            request_id="req-trace-persist",
            provider=provider_openai,
            api_key=MagicMock(pk=str(api_key.pk), user=MagicMock(id=str(api_key.user_id))),
            model="test-model",
            provider_model="test-model",
            app_type="codex",
            trace_id="trace-persist-456",
            input_tokens=5,
            output_tokens=7,
            latency_ms=123,
            status_code=200,
            is_streaming=False,
            client_ip="127.0.0.1",
        )

    log = await RequestLog.objects.aget(request_id="req-trace-persist")
    assert log.session_id == "trace-persist-456"


@pytest.mark.django_db(transaction=True)
async def test_record_and_bill_includes_cache_token_costs(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _record_and_bill
    from gateway.services.cost import CostService

    from apps.products.models import ModelPricing

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    _, api_key_obj = api_key_user
    await ModelPricing.objects.aupdate_or_create(
        model_id="test-model",
        defaults={
            "input_cost_per_million": Decimal("2.000000"),
            "output_cost_per_million": Decimal("8.000000"),
            "cache_read_cost_per_million": Decimal("0.500000"),
            "cache_creation_cost_per_million": Decimal("1.500000"),
            "is_active": True,
        },
    )
    CostService._loaded = False

    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    before_balance = api_key.user.balance

    with patch("gateway.tasks.record_and_bill", new=_TaskFailure()):
        await _record_and_bill(
            request_id="req-cache-cost",
            provider=provider_openai,
            api_key=MagicMock(pk=str(api_key.pk), user=MagicMock(id=str(api_key.user_id))),
            model="test-model",
            provider_model="test-model",
            app_type="codex",
            input_tokens=100,
            output_tokens=50,
            cache_read_tokens=40,
            cache_creation_tokens=10,
            latency_ms=123,
            status_code=200,
            is_streaming=False,
            client_ip="127.0.0.1",
        )

    log = await RequestLog.objects.aget(request_id="req-cache-cost")
    assert log.input_tokens == 100
    assert log.output_tokens == 50
    assert log.cache_read_tokens == 40
    assert log.cache_creation_tokens == 10
    assert log.input_cost_usd == Decimal("0.000200")
    assert log.output_cost_usd == Decimal("0.000400")
    assert log.cache_read_cost_usd == Decimal("0.000020")
    assert log.cache_creation_cost_usd == Decimal("0.000015")
    assert log.total_cost_usd == Decimal("0.000635")
    assert log.charge_mode == "credit"
    assert log.charged_credits == Decimal("1.097280")

    refreshed = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    assert refreshed.user.balance == before_balance - Decimal("1.097280")


@pytest.mark.django_db(transaction=True)
async def test_record_and_bill_uses_request_quota_before_credits(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _record_and_bill
    from gateway.services.cost import CostService

    from apps.billing.models import UserRequestQuota
    from apps.products.models import ModelPricing

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    _, api_key_obj = api_key_user
    await ModelPricing.objects.acreate(
        model_id="quota-model",
        input_cost_per_million=Decimal("2.000000"),
        output_cost_per_million=Decimal("8.000000"),
        request_quota_supported=True,
        is_active=True,
    )
    CostService._loaded = False
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    before_balance = api_key.user.balance
    quota = await UserRequestQuota.objects.acreate(
        user=api_key.user,
        model_scope="quota-*",
        total_count=2,
        used_count=0,
        remaining_count=2,
        status="active",
    )

    with patch("gateway.tasks.record_and_bill", new=_TaskFailure()):
        await _record_and_bill(
            request_id="req-quota-cost",
            provider=provider_openai,
            api_key=MagicMock(pk=str(api_key.pk), user=MagicMock(id=str(api_key.user_id))),
            model="quota-model",
            provider_model="quota-model",
            app_type="codex",
            input_tokens=100,
            output_tokens=50,
            latency_ms=123,
            status_code=200,
            is_streaming=False,
            client_ip="127.0.0.1",
        )

    log = await RequestLog.objects.aget(request_id="req-quota-cost")
    refreshed_quota = await UserRequestQuota.objects.aget(pk=quota.pk)
    refreshed_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)

    assert log.charge_mode == "request_quota"
    assert log.charged_credits == Decimal("0.000000")
    assert log.charged_quota_id == quota.pk
    assert log.quota_count_before == 2
    assert log.quota_count_after == 1
    assert refreshed_quota.used_count == 1
    assert refreshed_quota.remaining_count == 1
    assert refreshed_key.user.balance == before_balance


@pytest.mark.django_db(transaction=True)
async def test_record_and_bill_does_not_overdraw_credit_balance(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _record_and_bill
    from gateway.services.cost import CostService

    from apps.products.models import ModelPricing

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    _, api_key_obj = api_key_user
    user = api_key_obj.user
    user.balance = Decimal("0.500000")
    await user.asave(update_fields=["balance"])
    await ModelPricing.objects.acreate(
        model_id="expensive-model",
        input_cost_per_million=Decimal("2.000000"),
        output_cost_per_million=Decimal("8.000000"),
        is_active=True,
    )
    CostService._loaded = False
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)

    with patch("gateway.tasks.record_and_bill", new=_TaskFailure()):
        await _record_and_bill(
            request_id="req-no-overdraw",
            provider=provider_openai,
            api_key=MagicMock(pk=str(api_key.pk), user=MagicMock(id=str(api_key.user_id))),
            model="expensive-model",
            provider_model="expensive-model",
            app_type="codex",
            input_tokens=100,
            output_tokens=50,
            latency_ms=123,
            status_code=200,
            is_streaming=False,
            client_ip="127.0.0.1",
        )

    log = await RequestLog.objects.aget(request_id="req-no-overdraw")
    refreshed = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    assert log.charge_mode == "insufficient_balance"
    assert log.charged_credits == Decimal("0.000000")
    assert refreshed.user.balance == Decimal("0.500000")


@pytest.mark.django_db(transaction=True)
async def test_record_and_bill_does_not_charge_failed_requests(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _record_and_bill
    from gateway.services.cost import CostService

    from apps.products.models import ModelPricing

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    _, api_key_obj = api_key_user
    await ModelPricing.objects.acreate(
        model_id="failed-model",
        input_cost_per_million=Decimal("2.000000"),
        output_cost_per_million=Decimal("8.000000"),
        fixed_request_cost_usd=Decimal("0.01000000"),
        is_active=True,
    )
    CostService._loaded = False
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    before_balance = api_key.user.balance

    with patch("gateway.tasks.record_and_bill", new=_TaskFailure()):
        await _record_and_bill(
            request_id="req-failed-free",
            provider=provider_openai,
            api_key=MagicMock(pk=str(api_key.pk), user=MagicMock(id=str(api_key.user_id))),
            model="failed-model",
            provider_model="failed-model",
            app_type="codex",
            input_tokens=100,
            output_tokens=50,
            latency_ms=123,
            status_code=500,
            is_streaming=False,
            client_ip="127.0.0.1",
        )

    log = await RequestLog.objects.aget(request_id="req-failed-free")
    refreshed = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    assert log.total_cost_usd > Decimal("0")
    assert log.charge_mode == "free"
    assert log.charged_credits == Decimal("0.000000")
    assert refreshed.user.balance == before_balance


@pytest.mark.django_db(transaction=True)
async def test_openai_streaming_records_output_and_costs(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _stream_with_failover
    from gateway.services.cost import CostService

    from apps.products.models import ModelPricing

    class _TaskFailure:
        async def aenqueue(self, **kwargs):
            raise RuntimeError("queue unavailable")

    _, api_key_obj = api_key_user
    await ModelPricing.objects.aupdate_or_create(
        model_id="test-model",
        defaults={
            "input_cost_per_million": Decimal("1.000000"),
            "output_cost_per_million": Decimal("2.000000"),
            "cache_read_cost_per_million": Decimal("0.250000"),
            "is_active": True,
        },
    )
    CostService._loaded = False
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)

    lines = [
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"role":"assistant","content":"hello"},"finish_reason":null}],"usage":null}',
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":14,"completion_tokens":6,"total_tokens":20,"prompt_tokens_details":{"cached_tokens":4}}}',
        "data: [DONE]",
    ]
    with (
        patch("gateway.proxy.get_async_client", return_value=_FakeStreamClient(lines)),
        patch("gateway.tasks.record_and_bill", new=_TaskFailure()),
    ):
        chunks = []
        async for chunk in _stream_with_failover(
            providers=[provider_openai],
            body={"model": "test-model", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            model="test-model",
            client_protocol="openai",
            api_key=api_key,
            app_type="codex",
            request_id="req-stream-cost",
            start=time.monotonic(),
            client_ip="127.0.0.1",
            max_attempts=1,
            max_key_attempts=1,
            timeout=30,
        ):
            chunks.append(chunk.decode())

    body = "".join(chunks)
    assert "hello" in body
    assert "[DONE]" in body

    log = await RequestLog.objects.aget(request_id="req-stream-cost")
    assert log.is_streaming is True
    assert log.input_tokens == 10
    assert log.output_tokens == 6
    assert log.cache_read_tokens == 4
    assert log.cache_creation_tokens == 0
    assert log.total_cost_usd == Decimal("0.000023")
    assert log.charge_mode == "credit"
    assert log.charged_credits == Decimal("0.039744")


@pytest.mark.django_db(transaction=True)
async def test_workbuddy_streaming_drops_reasoning_only_chunks(provider_openai, api_key_user):
    from gateway.models import ApiKey, RequestLog
    from gateway.proxy import _stream_with_failover

    _, api_key_obj = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    lines = [
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"role":"assistant","content":null,"reasoning_content":""},"finish_reason":null}],"usage":null}',
        "",
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"reasoning_content":"hidden"},"finish_reason":null}],"usage":null}',
        "",
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"content":"hello"},"finish_reason":null}],"usage":null}',
        "",
        "data: [DONE]",
        "",
    ]
    billing_payloads = []

    async def _capture_billing(**kwargs):
        billing_payloads.append(kwargs)

    with (
        patch("gateway.proxy.get_async_client", return_value=_FakeStreamClient(lines)),
        patch("gateway.proxy._record_and_bill", side_effect=_capture_billing),
    ):
        chunks = []
        async for chunk in _stream_with_failover(
            providers=[provider_openai],
            body={"model": "test-model", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            model="test-model",
            client_protocol="openai",
            api_key=api_key,
            app_type="workbuddy",
            request_id="req-workbuddy-reasoning",
            start=time.monotonic(),
            client_ip="127.0.0.1",
            max_attempts=1,
            max_key_attempts=1,
            timeout=30,
        ):
            chunks.append(chunk.decode())

    body = "".join(chunks)
    assert "hello" in body
    assert "reasoning_content" not in body
    assert '"content":null' not in body
    assert billing_payloads[0]["status_code"] == 200
    assert await RequestLog.objects.filter(request_id="req-workbuddy-reasoning").acount() == 0


@pytest.mark.django_db(transaction=True)
async def test_virtual_streaming_tries_next_candidate_after_preflight_failure(api_key_user):
    from gateway.models import ApiKey, Provider, VirtualModel, VirtualModelCandidate

    raw_token, api_key_obj = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    await ensure_pricing("random", "model-a", "model-b")
    await Provider.objects.acreate(
        name="Provider A",
        provider_type="openai_compatible",
        base_url="https://a.test/v1/chat/completions",
        api_key="sk-a",
        supported_models=["model-a"],
    )
    await Provider.objects.acreate(
        name="Provider B",
        provider_type="openai_compatible",
        base_url="https://b.test/v1/chat/completions",
        api_key="sk-b",
        supported_models=["model-b"],
    )
    virtual_model = await VirtualModel.objects.acreate(
        model_id="random",
        mode="random",
        pricing_policy="alias",
    )
    await VirtualModelCandidate.objects.acreate(virtual_model=virtual_model, target_model="model-a", weight=1)
    await VirtualModelCandidate.objects.acreate(virtual_model=virtual_model, target_model="model-b", weight=1)

    stream_client = _SequencedStreamClient(
        [
            (
                [],
                500,
                b'{"error":{"message":"first candidate failed"}}',
                {},
            ),
            (
                [
                    'data: {"id":"chatcmpl-2","choices":[{"index":0,"delta":{"content":"fallback-ok"},"finish_reason":null}],"usage":null}',
                    "",
                    "data: [DONE]",
                    "",
                ],
                200,
                None,
                {},
            ),
        ]
    )
    billing_payloads = []

    async def _capture_billing(**kwargs):
        billing_payloads.append(kwargs)

    client = AsyncClient()
    with (
        patch("gateway.proxy._authenticate", return_value=(api_key, None)),
        patch("gateway.services.model_router.random.uniform", return_value=0.5),
        patch("gateway.proxy.get_async_client", return_value=stream_client),
        patch("gateway.proxy._record_and_bill", side_effect=_capture_billing),
    ):
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "random", "stream": True, "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )
        chunks = []
        async for chunk in resp.streaming_content:
            chunks.append(chunk.decode())

    body = "".join(chunks)
    assert resp.status_code == 200
    assert "fallback-ok" in body
    assert "first candidate failed" not in body
    assert [call["body"]["model"] for call in stream_client.calls] == ["model-a", "model-b"]
    assert billing_payloads[-1]["requested_model"] == "random"
    assert billing_payloads[-1]["resolved_model"] == "model-b"
    assert billing_payloads[-1]["status_code"] == 200


@pytest.mark.django_db(transaction=True)
async def test_stream_interruption_records_failed_status(provider_openai, api_key_user):
    from gateway.models import ApiKey
    from gateway.proxy import _stream_with_failover

    _, api_key_obj = api_key_user
    api_key = await ApiKey.objects.select_related("user").aget(pk=api_key_obj.pk)
    billing_payloads = []
    provider_failures = []

    async def _capture_billing(**kwargs):
        billing_payloads.append(kwargs)

    def _capture_provider_failure(provider_id, error=""):
        provider_failures.append((provider_id, error))

    lines = [
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"role":"assistant","content":"hello"},"finish_reason":null}],"usage":null}',
    ]

    with (
        patch("gateway.proxy.get_async_client", return_value=_InterruptedStreamClient(lines)),
        patch("gateway.proxy._record_and_bill", side_effect=_capture_billing),
        patch("gateway.services.health_async.AsyncHealthService.record_failure", side_effect=_capture_provider_failure),
    ):
        chunks = []
        async for chunk in _stream_with_failover(
            providers=[provider_openai],
            body={"model": "test-model", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            model="test-model",
            client_protocol="openai",
            api_key=api_key,
            app_type="codex",
            request_id="req-stream-interrupted",
            start=time.monotonic(),
            client_ip="127.0.0.1",
            max_attempts=1,
            max_key_attempts=1,
            timeout=30,
        ):
            chunks.append(chunk.decode())

    assert chunks == []
    assert billing_payloads[0]["status_code"] == 502
    assert "peer closed connection" in billing_payloads[0]["error_message"]
    assert provider_failures


@pytest.mark.django_db(transaction=True)
def test_estimated_input_cost_blocks_obvious_insufficient_balance(db):
    from gateway.proxy import _check_estimated_input_cost
    from gateway.services.cost import CostService

    from apps.products.models import ModelPricing

    ModelPricing.objects.create(
        model_id="expensive-input-model",
        input_cost_per_million=Decimal("1000.000000"),
        output_cost_per_million=Decimal("0.000000"),
        is_active=True,
    )
    CostService._loaded = False
    user = MagicMock()
    user.id = str(uuid.uuid4())
    user.balance = Decimal("1.000000")
    api_key = MagicMock()
    api_key.user = user
    body = {"messages": [{"role": "user", "content": "x" * 10000}]}

    response = _check_estimated_input_cost(api_key, "expensive-input-model", body)

    assert response is not None
    assert response.status_code == 402


@pytest.mark.django_db(transaction=True)
async def test_stream_preflight_insufficient_quota_retries_next_key(provider_openai, transactional_db):
    from gateway.models import ProviderKey
    from gateway.proxy import _stream_with_failover

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-stream-quota-bad",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-stream-quota-good",
        is_active=True,
        weight=100,
    )

    cooldowns = []
    provider_failures = []
    client = _SequencedStreamClient(
        [
            ([], 503, b'{"error":{"message":"insufficient_quota"}}', {}),
            (
                [
                    'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"role":"assistant","content":"hello"},"finish_reason":null}],"usage":null}',
                    "data: [DONE]",
                ],
                200,
                None,
                {},
            ),
        ]
    )

    def _capture_cooldown(key, seconds=60):
        cooldowns.append(seconds)

    def _capture_provider_failure(provider_id, error=""):
        provider_failures.append((provider_id, error))

    with (
        patch("gateway.proxy.get_async_client", return_value=client),
        patch("gateway.proxy._key_cooldown", side_effect=_capture_cooldown),
        patch("gateway.proxy.HealthService.record_failure", side_effect=_capture_provider_failure),
        no_billing(),
    ):
        chunks = []
        async for chunk in _stream_with_failover(
            providers=[provider_openai],
            body={"model": "test-model", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            model="test-model",
            client_protocol="openai",
            api_key=None,
            app_type="codex",
            request_id="req-stream-insufficient-quota",
            start=time.monotonic(),
            client_ip="127.0.0.1",
            max_attempts=1,
            max_key_attempts=2,
            timeout=30,
        ):
            chunks.append(chunk.decode())

    assert "hello" in "".join(chunks)
    assert cooldowns[0] == 3600
    assert provider_failures == []


@pytest.mark.django_db(transaction=True)
async def test_stream_preflight_404_retries_next_key(provider_openai, transactional_db):
    from gateway.models import ProviderKey
    from gateway.proxy import _stream_with_failover

    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-stream-404-bad",
        is_active=True,
        weight=200,
    )
    await ProviderKey.objects.acreate(
        provider=provider_openai,
        api_key="sk-stream-404-good",
        is_active=True,
        weight=100,
    )

    provider_failures = []
    client = _SequencedStreamClient(
        [
            ([], 404, b'{"error":{"message":"deployment not found"}}', {}),
            (
                [
                    'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"role":"assistant","content":"hello"},"finish_reason":null}],"usage":null}',
                    "data: [DONE]",
                ],
                200,
                None,
                {},
            ),
        ]
    )

    def _capture_provider_failure(provider_id, error=""):
        provider_failures.append((provider_id, error))

    with (
        patch("gateway.proxy.get_async_client", return_value=client),
        patch("gateway.proxy.HealthService.record_failure", side_effect=_capture_provider_failure),
        no_billing(),
    ):
        chunks = []
        async for chunk in _stream_with_failover(
            providers=[provider_openai],
            body={"model": "test-model", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            model="test-model",
            client_protocol="openai",
            api_key=None,
            app_type="codex",
            request_id="req-stream-404-retry",
            start=time.monotonic(),
            client_ip="127.0.0.1",
            max_attempts=1,
            max_key_attempts=2,
            timeout=30,
        ):
            chunks.append(chunk.decode())

    assert "hello" in "".join(chunks)
    assert provider_failures == []


@pytest.mark.django_db(transaction=True)
async def test_stream_terminal_error_escapes_json_message(provider_openai):
    from gateway.proxy import _stream_with_failover

    client = _FakeStreamClient(
        [],
        status_code=400,
        error_body=b'{"error":{"message":"Expected \',\' or \'}\' after property value"}}',
    )

    with patch("gateway.proxy.get_async_client", return_value=client):
        chunks = []
        async for chunk in _stream_with_failover(
            providers=[provider_openai],
            body={"model": "test-model", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
            model="test-model",
            client_protocol="openai",
            api_key=None,
            app_type="codex",
            request_id="req-stream-json-error",
            start=time.monotonic(),
            client_ip="127.0.0.1",
            max_attempts=1,
            max_key_attempts=1,
            timeout=30,
        ):
            chunks.append(chunk.decode())

    error_line = next(line for line in "".join(chunks).splitlines() if line.startswith("data: {"))
    payload = json.loads(error_line.removeprefix("data: "))
    assert payload["error"]["message"] == "Test OpenAI/test-model: Expected ',' or '}' after property value"


@pytest.mark.django_db(transaction=True)
async def test_anthropic_client_openai_upstream_bridge(transactional_db):
    """Anthropic client /v1/messages -> OpenAI upstream -> protocol bridge applied.

    Upstream receives OpenAI-format body (system promoted to message),
    response is bridged back to Anthropic format.
    """
    from gateway.models import Provider

    await ensure_pricing("claude-bridge")
    await Provider.objects.acreate(
        name="Bridge OpenAI Provider",
        base_url="https://openai-upstream.test/v1/chat/completions",
        provider_type="openai",
        api_key="sk-bridge-test",
        is_enabled=True,
        supported_models=["claude-bridge"],
        weight=100,
    )

    captured_bodies = []

    async def _capture(url, headers, body, timeout):
        captured_bodies.append(body)
        return 200, openai_chat_response(model="claude-bridge", content="bridged response")

    client = AsyncClient()
    with auth_ok(), patch("gateway.proxy._post_json", side_effect=_capture), no_billing():
        resp = await client.post(
            "/v1/messages",
            data=json.dumps(
                {
                    "model": "claude-bridge",
                    "max_tokens": 100,
                    "system": "You are helpful.",
                    "messages": [{"role": "user", "content": "Hello"}],
                }
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )

    assert resp.status_code == 200
    body = json.loads(resp.content)

    # Response must be in Anthropic format
    assert body.get("type") == "message", f"Expected Anthropic format, got: {body}"
    assert body["content"][0]["type"] == "text"
    assert body["content"][0]["text"] == "bridged response"
    assert body["stop_reason"] == "end_turn"

    # Upstream must have received OpenAI-format body
    assert captured_bodies, "No request was sent to upstream"
    upstream_body = captured_bodies[0]
    msg_roles = [m["role"] for m in upstream_body.get("messages", [])]
    assert "system" in msg_roles, f"Expected system message, got: {upstream_body}"
    system_msg = next(m for m in upstream_body["messages"] if m["role"] == "system")
    assert system_msg["content"] == "You are helpful."


# ── Dual-URL routing tests ────────────────────────────────────────────────────


@pytest.mark.django_db(transaction=True)
async def test_dual_url_openai_client_uses_openai_url_directly(transactional_db):
    """Provider has both openai_url and anthropic_url; OpenAI client → openai_url, no bridge."""
    from gateway.models import Provider
    from gateway.proxy import _select_protocol_and_url

    provider = await Provider.objects.acreate(
        name="Dual URL Provider",
        base_url="",
        openai_url="https://oai.test",
        anthropic_url="https://ant.test",
        provider_type="openai",
        api_key="sk-test",
        is_enabled=True,
        supported_models=["dual-model"],
        weight=100,
    )
    effective_protocol, url = _select_protocol_and_url(provider, "openai")
    assert effective_protocol == "openai"
    assert "oai.test" in url
    # No bridge needed
    assert effective_protocol == "openai"


@pytest.mark.django_db(transaction=True)
async def test_dual_url_anthropic_client_uses_anthropic_url_directly(transactional_db):
    """Provider has both openai_url and anthropic_url; Anthropic client → anthropic_url, no bridge."""
    from gateway.models import Provider
    from gateway.proxy import _select_protocol_and_url

    provider = await Provider.objects.acreate(
        name="Dual URL Provider 2",
        base_url="",
        openai_url="https://oai2.test",
        anthropic_url="https://ant2.test",
        provider_type="openai",
        api_key="sk-test",
        is_enabled=True,
        supported_models=["dual-model-2"],
        weight=100,
    )
    effective_protocol, url = _select_protocol_and_url(provider, "anthropic")
    assert effective_protocol == "anthropic"
    assert "ant2.test" in url
    # No bridge needed when client_protocol matches effective_protocol
    assert effective_protocol == "anthropic"


@pytest.mark.django_db(transaction=True)
async def test_dual_url_openai_client_bridges_via_anthropic_url(transactional_db):
    """Provider has only anthropic_url; OpenAI client → falls back to anthropic_url with bridge."""
    from gateway.models import Provider
    from gateway.proxy import _select_protocol_and_url

    provider = await Provider.objects.acreate(
        name="Anthropic Only Provider",
        base_url="",
        openai_url="",
        anthropic_url="https://ant3.test",
        provider_type="anthropic",
        api_key="sk-test",
        is_enabled=True,
        supported_models=["bridge-model"],
        weight=100,
    )
    effective_protocol, url = _select_protocol_and_url(provider, "openai")
    assert effective_protocol == "anthropic"
    assert "ant3.test" in url
    # Bridge is needed: client=openai, upstream=anthropic
    assert effective_protocol != "openai"


@pytest.mark.django_db(transaction=True)
async def test_dual_url_anthropic_client_bridges_via_openai_url(transactional_db):
    """Provider has only openai_url; Anthropic client → falls back to openai_url with bridge."""
    from gateway.models import Provider
    from gateway.proxy import _select_protocol_and_url

    provider = await Provider.objects.acreate(
        name="OpenAI Only Provider",
        base_url="",
        openai_url="https://oai4.test",
        anthropic_url="",
        provider_type="openai",
        api_key="sk-test",
        is_enabled=True,
        supported_models=["bridge-model-2"],
        weight=100,
    )
    effective_protocol, url = _select_protocol_and_url(provider, "anthropic")
    assert effective_protocol == "openai"
    assert "oai4.test" in url
    # Bridge is needed: client=anthropic, upstream=openai
    assert effective_protocol != "anthropic"
