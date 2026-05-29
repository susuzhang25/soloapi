import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from django.test import Client

from apps.billing.models import CreditPackage
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.providers.lemonsqueezy import CHECKOUTS_URL, LemonSqueezyProvider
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
