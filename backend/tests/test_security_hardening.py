import time

import pytest
from django.test import RequestFactory
from gateway.api.deps import _TOKEN_TTL, AuthError, _fallback_store, _get_user_from_store, _store_token
from gateway.services.request_origin import request_host, request_origin

from apps.payment.views import _client_ip, _mbd_webhook_ip_allowed
from apps.users.models import User


@pytest.mark.django_db
def test_fallback_session_respects_ttl(monkeypatch):
    user = User.objects.create_user(username="ttl-user", password="pw1234")
    token = "ttl-token"

    monkeypatch.setattr("gateway.services.redis_client.safe_set", lambda *args, **kwargs: False)
    monkeypatch.setattr("gateway.services.redis_client.safe_get", lambda *args, **kwargs: None)
    monkeypatch.setattr("gateway.services.redis_client.safe_delete", lambda *args, **kwargs: None)

    _fallback_store.clear()
    _store_token(token, str(user.id))

    assert _get_user_from_store(token).id == user.id

    stored_user_id, _ = _fallback_store[token]
    _fallback_store[token] = (stored_user_id, time.monotonic() - 1)

    with pytest.raises(AuthError):
        _get_user_from_store(token)

    assert token not in _fallback_store


@pytest.mark.django_db
def test_fallback_session_ttl_window_matches_config(monkeypatch):
    user = User.objects.create_user(username="ttl-window-user", password="pw1234")
    token = "ttl-window-token"

    monkeypatch.setattr("gateway.services.redis_client.safe_set", lambda *args, **kwargs: False)
    _fallback_store.clear()
    started = time.monotonic()
    _store_token(token, str(user.id))

    _, expires_at = _fallback_store[token]
    assert expires_at == pytest.approx(started + _TOKEN_TTL, rel=0, abs=2)


def test_client_ip_uses_forwarded_for_only_for_explicit_trusted_proxy(settings):
    settings.MBD_WEBHOOK_TRUSTED_PROXY_IPS = ["127.0.0.1"]

    request = RequestFactory().post(
        "/api/mbd/callback",
        REMOTE_ADDR="10.0.0.12",
        HTTP_X_FORWARDED_FOR="49.233.5.148",
    )

    assert _client_ip(request) == "10.0.0.12"


def test_webhook_ip_allowlist_honors_explicit_trusted_proxy(settings):
    settings.MBD_WEBHOOK_ALLOWED_IPS = ["49.233.5.148"]
    settings.MBD_WEBHOOK_TRUSTED_PROXY_IPS = ["127.0.0.1"]

    proxied_request = RequestFactory().post(
        "/api/mbd/callback",
        REMOTE_ADDR="127.0.0.1",
        HTTP_X_FORWARDED_FOR="49.233.5.148, 127.0.0.1",
    )
    direct_request = RequestFactory().post(
        "/api/mbd/callback",
        REMOTE_ADDR="10.0.0.12",
        HTTP_X_FORWARDED_FOR="49.233.5.148",
    )

    assert _mbd_webhook_ip_allowed(proxied_request) is True
    assert _mbd_webhook_ip_allowed(direct_request) is False


def test_request_origin_ignores_entry_host_from_untrusted_client(settings):
    settings.TRUSTED_PROXY_IPS = ["127.0.0.1"]
    request = RequestFactory().get(
        "/auth/google-settings",
        HTTP_HOST="api.soloapi.local",
        HTTP_X_FORWARDED_PROTO="https",
        HTTP_X_SOLOAPI_ENTRY_HOST="evil.example.com",
        REMOTE_ADDR="10.0.0.12",
    )

    assert request_host(request) == "api.soloapi.local"
    assert request_origin(request) == "http://api.soloapi.local"


def test_request_origin_uses_entry_host_from_trusted_proxy(settings):
    settings.TRUSTED_PROXY_IPS = ["127.0.0.1"]
    request = RequestFactory().get(
        "/auth/google-settings",
        HTTP_HOST="api.internal",
        HTTP_X_FORWARDED_PROTO="https",
        HTTP_X_SOLOAPI_ENTRY_HOST="tokenrouter.soloapi.cloud",
        REMOTE_ADDR="127.0.0.1",
    )

    assert request_host(request) == "tokenrouter.soloapi.cloud"
    assert request_origin(request) == "https://tokenrouter.soloapi.cloud"
