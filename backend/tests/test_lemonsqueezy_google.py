import hashlib
import hmac
import json
import time
from decimal import Decimal

import pytest
from django.test import Client

from apps.billing.models import CreditPackage
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.providers.lemonsqueezy import CHECKOUTS_URL, LemonSqueezyProvider
from apps.payment.providers.stripe import CHECKOUT_SESSIONS_URL, StripeProvider
from apps.payment.services import PaymentService
from apps.users.models import User


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def signed_lemonsqueezy_body(payload: dict, secret: str = "whsec") -> tuple[bytes, str]:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return raw, hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def signed_stripe_body(payload: dict, secret: str = "whsec") -> tuple[bytes, str]:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, f"t={timestamp},v1={signature}"


def test_lemonsqueezy_provider_creates_hosted_checkout(monkeypatch):
    calls = []

    def fake_post(url, *, headers, json, timeout):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResponse({"data": {"attributes": {"url": "https://checkout.lemonsqueezy.com/123"}}})

    monkeypatch.setattr("apps.payment.providers.lemonsqueezy.httpx.post", fake_post)
    provider = LemonSqueezyProvider(
        api_key="api-key",
        signing_secret="whsec",
        store_id="123",
        variant_id="456",
        test_mode=True,
    )

    result = provider.create_checkout(
        order_no="CR100",
        order_id="order-id",
        user_id="user-id",
        user_email="user@example.com",
        amount="19.90",
        currency="USD",
        description="Starter",
        payway="lemonsqueezy",
        return_url="https://soloapi.example/user/credits",
    )

    assert result.pay_url == "https://checkout.lemonsqueezy.com/123"
    assert calls[0]["url"] == CHECKOUTS_URL
    assert calls[0]["headers"]["Authorization"] == "Bearer api-key"
    attributes = calls[0]["json"]["data"]["attributes"]
    assert attributes["custom_price"] == 1990
    assert attributes["test_mode"] is True
    assert attributes["product_options"]["redirect_url"] == "https://soloapi.example/user/credits"
    assert attributes["checkout_data"]["email"] == "user@example.com"
    assert attributes["checkout_data"]["custom"]["soloapi_order_id"] == "order-id"
    assert calls[0]["json"]["data"]["relationships"]["store"]["data"]["id"] == "123"
    assert calls[0]["json"]["data"]["relationships"]["variant"]["data"]["id"] == "456"


def test_stripe_provider_creates_checkout_session(monkeypatch):
    calls = []

    def fake_post(url, *, data, auth, timeout):
        calls.append({"url": url, "data": data, "auth": auth, "timeout": timeout})
        return FakeResponse({"url": "https://checkout.stripe.com/c/session"})

    monkeypatch.setattr("apps.payment.providers.stripe.httpx.post", fake_post)
    provider = StripeProvider(secret_key="sk_test", webhook_secret="whsec", currency="USD")

    result = provider.create_checkout(
        order_no="CR100",
        order_id="order-id",
        user_id="user-id",
        user_email="user@example.com",
        amount="19.90",
        currency="USD",
        description="Starter",
        payway="stripe",
        return_url="https://soloapi.example/user/credits",
    )

    assert result.pay_url == "https://checkout.stripe.com/c/session"
    assert calls[0]["url"] == CHECKOUT_SESSIONS_URL
    assert calls[0]["auth"] == ("sk_test", "")
    assert calls[0]["data"]["line_items[0][price_data][unit_amount]"] == "1990"
    assert calls[0]["data"]["metadata[soloapi_order_id]"] == "order-id"


@pytest.mark.django_db(transaction=True)
def test_lemonsqueezy_webhook_grants_matching_order():
    settings = PaymentSettings.load()
    settings.lemonsqueezy_enabled = True
    settings.lemonsqueezy_api_key = "api-key"
    settings.lemonsqueezy_signing_secret = "whsec"
    settings.lemonsqueezy_store_id = "123"
    settings.lemonsqueezy_variant_id = "456"
    settings.save()

    user = User.objects.create(username="lemon-user", email="lemon@example.com", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        price_currency="USD",
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    payload = {
        "meta": {
            "event_name": "order_created",
            "custom_data": {"soloapi_order_id": str(order.id), "soloapi_order_no": order.order_no},
        },
        "data": {
            "id": "ls-order-1",
            "attributes": {
                "identifier": "identifier-1",
                "total": 1990,
                "currency": "USD",
            },
        },
    }
    raw, signature = signed_lemonsqueezy_body(payload)

    PaymentService.handle_lemonsqueezy_webhook(
        payload=payload,
        raw_body=raw,
        signature=signature,
        event_name="order_created",
    )

    order.refresh_from_db()
    user.refresh_from_db()
    assert order.status == "granted"
    assert order.payment_provider == "lemonsqueezy"
    assert order.payment_trade_no == "ls-order-1"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
def test_stripe_webhook_grants_matching_order():
    settings = PaymentSettings.load()
    settings.stripe_enabled = True
    settings.stripe_secret_key = "sk_test"
    settings.stripe_webhook_secret = "whsec"
    settings.save()

    user = User.objects.create(username="stripe-user", email="stripe@example.com", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        price_currency="USD",
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    payload = {
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_1",
                "payment_intent": "pi_1",
                "client_reference_id": str(order.id),
                "amount_total": 1990,
                "currency": "usd",
                "metadata": {"soloapi_order_id": str(order.id), "soloapi_order_no": order.order_no},
            },
        },
    }
    raw, signature = signed_stripe_body(payload)

    PaymentService.handle_stripe_webhook(payload=payload, raw_body=raw, signature=signature)

    order.refresh_from_db()
    user.refresh_from_db()
    assert order.status == "granted"
    assert order.payment_provider == "stripe"
    assert order.payment_trade_no == "pi_1"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
def test_lemonsqueezy_callback_rejects_bad_signature():
    settings = PaymentSettings.load()
    settings.lemonsqueezy_enabled = True
    settings.lemonsqueezy_api_key = "api-key"
    settings.lemonsqueezy_signing_secret = "whsec"
    settings.lemonsqueezy_store_id = "123"
    settings.lemonsqueezy_variant_id = "456"
    settings.save()

    response = Client().post(
        "/api/lemonsqueezy/callback",
        data=json.dumps({"meta": {"event_name": "order_created"}}),
        content_type="application/json",
        HTTP_X_SIGNATURE="bad",
        HTTP_X_EVENT_NAME="order_created",
    )

    assert response.status_code == 400


@pytest.mark.django_db(transaction=True)
def test_google_login_settings_and_login(monkeypatch):
    settings = PaymentSettings.load()
    settings.google_login_enabled = True
    settings.google_client_ids = "client-1 client-2"
    settings.save()

    monkeypatch.setattr(
        "gateway.api.auth._decode_google_credential",
        lambda credential, client_ids: {
            "email": "new-google@example.com",
            "email_verified": True,
            "name": "New Google",
            "aud": client_ids[0],
        },
    )

    client = Client()
    public_settings = client.get("/auth/google-settings")
    assert public_settings.status_code == 200
    assert public_settings.json() == {"enabled": True, "client_id": "client-1"}

    response = client.post(
        "/auth/google-login",
        data=json.dumps({"credential": "jwt"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    data = response.json()
    assert data["token"]
    assert data["role"] == "user"
    user = User.objects.get(email="new-google@example.com")
    assert user.has_usable_password() is False
    assert user.display_name == "New Google"


@pytest.mark.django_db(transaction=True)
def test_email_login_uses_unique_email():
    user = User.objects.create_user(username="email-user", email="email-login@example.com", password="pw1234")

    response = Client().post(
        "/auth/login",
        data=json.dumps({"username": "email-login@example.com", "password": "pw1234"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response.json()["role"] == user.role


@pytest.mark.django_db(transaction=True)
def test_email_code_registration_and_login(monkeypatch):
    settings = PaymentSettings.load()
    settings.email_registration_enabled = True
    settings.email_code_login_enabled = True
    settings.smtp_enabled = True
    settings.smtp_host = "smtp.example.com"
    settings.smtp_port = 587
    settings.smtp_from_email = "noreply@example.com"
    settings.save()

    sent = []
    monkeypatch.setattr("apps.users.email_auth.generate_code", lambda: "123456")
    monkeypatch.setattr(
        "gateway.api.auth.send_verification_email",
        lambda email, purpose, code, settings=None: sent.append((email, purpose, code)),
    )

    client = Client()
    public_settings = client.get("/auth/email-settings")
    assert public_settings.status_code == 200
    assert public_settings.json()["smtp_configured"] is True

    code_response = client.post(
        "/auth/email-code",
        data=json.dumps({"email": "Register@Example.com", "purpose": "register"}),
        content_type="application/json",
    )
    assert code_response.status_code == 200
    assert sent[-1] == ("register@example.com", "register", "123456")

    register_response = client.post(
        "/auth/email-register",
        data=json.dumps(
            {
                "email": "Register@Example.com",
                "password": "pw1234",
                "code": "123456",
                "display_name": "Registered User",
            }
        ),
        content_type="application/json",
    )
    assert register_response.status_code == 200
    user = User.objects.get(email="register@example.com")
    assert user.display_name == "Registered User"
    assert user.check_password("pw1234")

    login_code_response = client.post(
        "/auth/email-code",
        data=json.dumps({"email": "register@example.com", "purpose": "login"}),
        content_type="application/json",
    )
    assert login_code_response.status_code == 200

    login_response = client.post(
        "/auth/email-login",
        data=json.dumps({"email": "register@example.com", "code": "123456"}),
        content_type="application/json",
    )
    assert login_response.status_code == 200
    assert login_response.json()["role"] == "user"


@pytest.mark.django_db(transaction=True)
def test_github_login_settings_and_login(monkeypatch):
    settings = PaymentSettings.load()
    settings.github_login_enabled = True
    settings.github_client_id = "github-client"
    settings.github_client_secret = "github-secret"
    settings.save()

    class GithubResponse(FakeResponse):
        def __init__(self, data):
            super().__init__(data)

    def fake_post(url, *, headers, data, timeout):
        assert url == "https://github.com/login/oauth/access_token"
        assert data["client_id"] == "github-client"
        return GithubResponse({"access_token": "gho_token"})

    def fake_get(url, *, headers, timeout):
        if url.endswith("/user/emails"):
            return GithubResponse(
                [{"email": "new-github@example.com", "verified": True, "primary": True}]
            )
        return GithubResponse({"login": "octo", "name": "New GitHub", "email": None})

    monkeypatch.setattr("gateway.api.auth.httpx.post", fake_post)
    monkeypatch.setattr("gateway.api.auth.httpx.get", fake_get)

    client = Client()
    public_settings = client.get("/auth/github-settings")
    assert public_settings.status_code == 200
    assert public_settings.json() == {"enabled": True, "client_id": "github-client"}

    response = client.post(
        "/auth/github-login",
        data=json.dumps({"code": "code"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    user = User.objects.get(email="new-github@example.com")
    assert user.has_usable_password() is False
    assert user.display_name == "New GitHub"
