"""Integration tests for gateway proxy routing (non-streaming only).

Uses unittest.mock to stub _post_json, _authenticate, and _record_and_bill
so tests are fast and focus on routing / protocol-bridge logic.
"""
import json
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from django.test import AsyncClient

from tests.conftest import openai_chat_response, anthropic_response


# ── Shared helpers ─────────────────────────────────────────────────────────────

def _fake_api_key():
    """Build a minimal mock ApiKey + User."""
    user = MagicMock()
    user.balance = Decimal("100.00")
    key = MagicMock()
    key.id = "fake-key-id"
    key.user = user
    key.daily_limit_usd = None
    key.rate_limit_per_minute = 0
    return key


def _auth_ok(fake_key=None):
    """Patch _authenticate to return a valid key (bypasses DB lookup)."""
    if fake_key is None:
        fake_key = _fake_api_key()

    def _mock_auth(request):
        return fake_key, None

    return patch("gateway.api.proxy._authenticate", side_effect=_mock_auth)


def _post_mock(response_dict, status=200):
    """Return an async callable that returns (status, response_dict)."""
    async def _mock(url, headers, body, timeout):
        return status, response_dict
    return _mock


def _no_billing():
    """Suppress background billing thread during tests."""
    return patch("gateway.api.proxy._record_and_bill", return_value=None)


# ── Provider fixtures ─────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def provider_openai(transactional_db):
    """A single enabled OpenAI-format provider supporting 'test-model'."""
    from gateway.models import Provider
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
    with _auth_ok(), patch("gateway.api.proxy._post_json", side_effect=_post_mock(openai_chat_response())), _no_billing():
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
async def test_missing_model_returns_404():
    """Request for a model with no provider -> 404."""
    client = AsyncClient()
    with _auth_ok():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "no-such-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 404


@pytest.mark.django_db(transaction=True)
async def test_invalid_key_returns_401(provider_openai):
    """No/bad API key -> 401 (real auth path, no mock)."""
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
    with _auth_ok(), patch("gateway.api.proxy._post_json", side_effect=_post_mock({"error": "err"}, 500)), _no_billing():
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

    client = AsyncClient()
    with _auth_ok(), patch("gateway.api.proxy._post_json", side_effect=_mixed), _no_billing():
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
    with _auth_ok(), patch("gateway.api.proxy._post_json", side_effect=_retry_mock), _no_billing():
        resp = await client.post(
            "/v1/chat/completions",
            data=json.dumps({"model": "test-model", "messages": [{"role": "user", "content": "hi"}]}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 200
    assert call_count == 2


@pytest.mark.django_db(transaction=True)
async def test_anthropic_direct_passthrough(provider_anthropic):
    """Anthropic client -> Anthropic upstream: response passes through as-is."""
    client = AsyncClient()
    upstream_resp = anthropic_response(model="claude-test")
    with _auth_ok(), patch("gateway.api.proxy._post_json", side_effect=_post_mock(upstream_resp)), _no_billing():
        resp = await client.post(
            "/v1/messages",
            data=json.dumps({
                "model": "claude-test",
                "max_tokens": 100,
                "messages": [{"role": "user", "content": "Hello"}],
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer sk-test",
        )
    assert resp.status_code == 200
    body = json.loads(resp.content)
    assert body.get("type") == "message"
    assert body["content"][0]["text"] == "hello from upstream"


@pytest.mark.django_db(transaction=True)
async def test_anthropic_client_openai_upstream_bridge(transactional_db):
    """Anthropic client /v1/messages -> OpenAI upstream -> protocol bridge applied.

    Upstream receives OpenAI-format body (system promoted to message),
    response is bridged back to Anthropic format.
    """
    from gateway.models import Provider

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
    with _auth_ok(), patch("gateway.api.proxy._post_json", side_effect=_capture), _no_billing():
        resp = await client.post(
            "/v1/messages",
            data=json.dumps({
                "model": "claude-bridge",
                "max_tokens": 100,
                "system": "You are helpful.",
                "messages": [{"role": "user", "content": "Hello"}],
            }),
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
    from gateway.api.proxy import _select_protocol_and_url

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
    from gateway.api.proxy import _select_protocol_and_url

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
    from gateway.api.proxy import _select_protocol_and_url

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
    assert "openai" != effective_protocol


@pytest.mark.django_db(transaction=True)
async def test_dual_url_anthropic_client_bridges_via_openai_url(transactional_db):
    """Provider has only openai_url; Anthropic client → falls back to openai_url with bridge."""
    from gateway.models import Provider
    from gateway.api.proxy import _select_protocol_and_url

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
    assert "anthropic" != effective_protocol
