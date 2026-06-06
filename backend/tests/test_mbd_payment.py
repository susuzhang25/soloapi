import json
from decimal import Decimal

import pytest
from django.test import Client, override_settings

from apps.billing.api_common import validate_credit_package_payload
from apps.billing.models import CreditPackage, CreditRechargeOrder
from apps.billing.schemas import CreditPackageIn
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.providers.base import CheckoutResult
from apps.payment.providers.mbd import ALIPAY_URL, WX_JSAPI_URL, MbdPayProvider
from apps.payment.services import PaymentService
from apps.users.models import User


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def signed_mbd_payload(data: dict, app_key: str = "secret") -> dict:
    signed = dict(data)
    signed["sign"] = MbdPayProvider.sign(signed, app_key)
    return signed


def test_mbd_provider_posts_json_and_parses_checkout(monkeypatch):
    calls = []

    def fake_post(url, *, json, timeout):
        calls.append((url, json, timeout))
        if url == WX_JSAPI_URL:
            return FakeResponse(
                {
                    "appId": "wx-app",
                    "timeStamp": "1615441885",
                    "nonceStr": "nonce",
                    "package": "prepay_id=wx123",
                    "signType": "RSA",
                    "paySign": "pay-sign",
                }
            )
        return FakeResponse({"body": "<form>alipay</form>"})

    monkeypatch.setattr("apps.payment.providers.mbd.httpx.post", fake_post)
    provider = MbdPayProvider(app_id="app", app_key="secret")

    wx = provider.create_checkout(
        order_no="CR100",
        amount="12.34",
        currency="CNY",
        description="Starter",
        payway="wx",
        return_url="https://example.com/user/credits",
        openid="openid-1",
    )
    alipay = provider.create_checkout(
        order_no="CR101",
        amount="56.78",
        currency="CNY",
        description="Starter",
        payway="alipay",
        return_url="https://example.com/user/credits",
    )

    assert "WeixinJSBridge.invoke" in wx.pay_html
    assert "prepay_id=wx123" in wx.pay_html
    assert alipay.pay_html == "<form>alipay</form>"
    assert calls[0][0] == WX_JSAPI_URL
    assert calls[0][1]["amount_total"] == 1234
    assert calls[0][1]["openid"] == "openid-1"
    assert calls[0][1]["callback_url"] == "https://example.com/user/credits"
    assert calls[1][0] == ALIPAY_URL
    assert calls[1][1]["url"] == "https://example.com/user/credits"
    assert calls[1][1]["callback_url"] == "https://example.com/user/credits"
    assert all("sign" in call[1] for call in calls)


def test_mbd_provider_requires_openid_for_wx_jsapi():
    provider = MbdPayProvider(app_id="app", app_key="secret")

    with pytest.raises(ValueError, match="requires openid"):
        provider.create_checkout(
            order_no="CR100",
            amount="12.34",
            currency="CNY",
            description="Starter",
            payway="wx",
            return_url="https://example.com/user/credits",
        )


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="http://soloapi.tech:20042")
def test_mbd_wx_checkout_redirects_to_openid_gateway():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="wx-openid-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    token = PaymentService.ensure_checkout_token(order)

    response = Client().get(f"/api/mbd/wx-checkout?order_id={order.id}&token={token}")

    assert response.status_code == 302
    assert response["Location"].startswith("https://p.mbd.pub/openid?")
    assert "app_id=app" in response["Location"]
    assert "target_url=http%3A%2F%2Fsoloapi.tech%3A20042%2Fapi%2Fmbd%2Fwx-checkout" in response["Location"]


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="http://soloapi.tech:20042")
def test_mbd_wx_checkout_renders_jsapi_html(monkeypatch):
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="wx-jsapi-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    token = PaymentService.ensure_checkout_token(order)
    calls = []

    def fake_create_checkout(cls, *, order, payway, return_url="", openid=None):
        calls.append({"order": order.id, "payway": payway, "return_url": return_url, "openid": openid})
        return CheckoutResult(pay_html="<html>wx jsapi</html>")

    monkeypatch.setattr(PaymentService, "create_checkout", classmethod(fake_create_checkout))

    response = Client().get(f"/api/mbd/wx-checkout?order_id={order.id}&token={token}&openid=openid-1")

    assert response.status_code == 200
    assert response.content == b"<html>wx jsapi</html>"
    assert calls == [
        {
            "order": order.id,
            "payway": "wx",
            "return_url": "http://soloapi.tech:20042/user/credits",
            "openid": "openid-1",
        }
    ]


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="http://soloapi.tech:20042")
def test_mbd_checkout_renders_qr_cashier():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="qr-cashier-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    token = PaymentService.ensure_checkout_token(order)

    response = Client().get(f"/api/mbd/checkout?order_id={order.id}&token={token}&payway=alipay")

    assert response.status_code == 200
    body = response.content.decode()
    assert order.order_no in body
    assert "data-payway=\"alipay\"" in body
    assert "data-payway=\"wx\"" in body
    assert "mobile=1" in body
    assert "checkout-qr" in body
    assert "checkout-status" in body
    assert "countdownText" in body
    assert "refreshBtn" in body
    assert "soloapi-payment-complete" in body
    assert "data:image/svg+xml;base64," in body
    assert "qr_svg" not in body


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="http://soloapi.tech:20042")
def test_mbd_checkout_qr_returns_selected_payway_qr():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="qr-refresh-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    token = PaymentService.ensure_checkout_token(order)

    response = Client().get(
        f"/api/mbd/checkout-qr?order_id={order.id}&token={token}&payway=wx&refresh=abc"
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["payway"] == "wx"
    assert payload["expires_in"] == 60
    assert payload["qr_data_url"].startswith("data:image/svg+xml;base64,")
    assert "qr_svg" not in payload
    assert payload["mobile_url"].startswith("https://p.mbd.pub/openid?")
    assert "app_id=app" in payload["mobile_url"]
    assert "%2Fapi%2Fmbd%2Fcheckout%3F" in payload["mobile_url"]
    assert "/api/mbd/checkout?" in payload["target_url"]
    assert "/api/mbd/checkout-qr" not in payload["mobile_url"]
    assert "payway%3Dwx" in payload["mobile_url"]
    assert "mobile%3D1" in payload["mobile_url"]
    assert "qr_refresh%3Dabc" in payload["mobile_url"]


@pytest.mark.django_db(transaction=True)
def test_mbd_checkout_status_reports_paid_order():
    user = User.objects.create(username="checkout-status-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    token = PaymentService.ensure_checkout_token(order)
    order.status = "granted"
    order.save(update_fields=["status", "updated_at"])

    response = Client().get(f"/api/mbd/checkout-status?order_id={order.id}&token={token}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["order_no"] == order.order_no
    assert payload["status"] == "granted"
    assert payload["paid"] is True


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="http://soloapi.tech:20042")
def test_mbd_checkout_mobile_alipay_returns_payment_html(monkeypatch):
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mobile-alipay-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    token = PaymentService.ensure_checkout_token(order)
    calls = []

    def fake_create_checkout(cls, *, order, payway, return_url="", openid=None):
        calls.append({"order": order.id, "payway": payway, "return_url": return_url, "openid": openid})
        return CheckoutResult(pay_html="<form>alipay</form>")

    monkeypatch.setattr(PaymentService, "create_checkout", classmethod(fake_create_checkout))

    response = Client().get(f"/api/mbd/checkout?order_id={order.id}&token={token}&payway=alipay&mobile=1")

    assert response.status_code == 200
    assert response.content == b"<form>alipay</form>"
    assert calls == [
        {
            "order": order.id,
            "payway": "alipay",
            "return_url": "http://soloapi.tech:20042/user/credits",
            "openid": None,
        }
    ]


def test_mbd_provider_surfaces_code_message_errors(monkeypatch):
    def fake_post(url, *, json, timeout):
        return FakeResponse({"code": "PARAM_ERROR", "message": "商户订单号错误，请核实后再试"})

    monkeypatch.setattr("apps.payment.providers.mbd.httpx.post", fake_post)
    provider = MbdPayProvider(app_id="app", app_key="secret")

    with pytest.raises(ValueError, match="商户订单号错误"):
        provider.create_checkout(
            order_no="CR202605281234567890123456789012",
            amount="12.34",
            currency="CNY",
            description="Starter",
            payway="wx",
            openid="openid-1",
        )


def test_mbd_provider_rejects_unsupported_payway():
    provider = MbdPayProvider(app_id="app", app_key="secret")

    with pytest.raises(ValueError, match="Unsupported payment method"):
        provider.create_checkout(
            order_no="CR100",
            amount="12.34",
            currency="CNY",
            description="Starter",
            payway="paypal",
            return_url="https://example.com/user/credits",
        )


def test_mbd_provider_accepts_unsigned_webhook_and_validates_signed_payloads():
    provider = MbdPayProvider(app_id="app", app_key="secret")

    assert provider.verify_webhook({"out_trade_no": "CR100", "amount": 1990}) is True
    assert provider.verify_webhook(signed_mbd_payload({"out_trade_no": "CR100", "amount": 1990})) is True
    assert provider.verify_webhook({"out_trade_no": "CR100", "amount": 1990, "sign": "bad"}) is False


def test_credit_package_validation_rejects_zero_price():
    payload = CreditPackageIn(
        name="Free Credits",
        package_type="credit",
        price_amount="0",
        credit_amount="100",
    )

    with pytest.raises(ValueError, match="price_amount must be positive"):
        validate_credit_package_payload(payload)


@pytest.mark.django_db(transaction=True)
def test_mbd_webhook_grants_matching_signed_payment():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mbd-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)

    PaymentService.handle_webhook(
        signed_mbd_payload(
            {
                "description": "Starter",
                "out_trade_no": order.order_no,
                "amount": 1990,
                "charge_id": "mbd-charge-1",
                "payway": 1,
            }
        )
    )

    order.refresh_from_db()
    user.refresh_from_db()
    assert order.status == "granted"
    assert order.payment_provider == "mbd"
    assert order.payment_trade_no == "mbd-charge-1"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
def test_mbd_webhook_rejects_amount_mismatch():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mbd-mismatch-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)

    with pytest.raises(ValueError, match="Payment amount does not match"):
        PaymentService.handle_webhook(
            signed_mbd_payload(
                {
                    "description": "Starter",
                    "out_trade_no": order.order_no,
                    "amount": 1,
                    "charge_id": "mbd-charge-2",
                    "payway": 1,
                }
            )
        )

    order.refresh_from_db()
    assert CreditRechargeOrder.objects.get(pk=order.pk).status == "pending"


@pytest.mark.django_db(transaction=True)
def test_mbd_webhook_rejects_non_integer_amount():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mbd-string-amount-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)

    with pytest.raises(ValueError, match="Invalid payment amount"):
        PaymentService.handle_webhook(
            signed_mbd_payload(
                {
                    "description": "Starter",
                    "out_trade_no": order.order_no,
                    "amount": "1990",
                    "charge_id": "mbd-charge-string-amount",
                    "payway": 1,
                }
            )
        )

    order.refresh_from_db()
    assert order.status == "pending"


@pytest.mark.django_db(transaction=True)
@override_settings(MBD_WEBHOOK_ALLOWED_IPS=["49.233.5.148"])
def test_mbd_callback_rejects_disallowed_source_ip():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    payload = {
        "type": "charge_succeeded",
        "data": signed_mbd_payload({"out_trade_no": "CR100", "amount": 1990, "charge_id": "mbd-charge-ip"}),
    }

    response = Client().post(
        "/api/mbd/callback",
        data=json.dumps(payload),
        content_type="application/json",
        REMOTE_ADDR="203.0.113.10",
    )

    assert response.status_code == 403


@pytest.mark.django_db(transaction=True)
@override_settings(MBD_WEBHOOK_ALLOWED_IPS=["49.233.5.148"])
def test_mbd_callback_accepts_unsigned_payment_from_allowed_ip():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mbd-callback-unsigned-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    payload = {
        "type": "charge_succeeded",
        "data": {
            "description": "Starter",
            "out_trade_no": order.order_no,
            "amount": 1990,
            "charge_id": "mbd-charge-unsigned",
            "payway": 1,
        },
    }

    response = Client().post(
        "/api/mbd/callback",
        data=json.dumps(payload),
        content_type="application/json",
        REMOTE_ADDR="49.233.5.148",
    )

    assert response.status_code == 200
    order.refresh_from_db()
    user.refresh_from_db()
    assert order.status == "granted"
    assert order.payment_provider == "mbd"
    assert order.payment_trade_no == "mbd-charge-unsigned"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
@override_settings(MBD_WEBHOOK_ALLOWED_IPS=["49.233.5.148"])
def test_mbd_callback_accepts_signed_payment_from_allowed_ip():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mbd-callback-signed-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    payload = {
        "type": "charge_succeeded",
        "data": signed_mbd_payload(
            {
                "description": "Starter",
                "out_trade_no": order.order_no,
                "amount": 1990,
                "charge_id": "mbd-charge-signed",
                "payway": 1,
            }
        ),
    }

    response = Client().post(
        "/api/mbd/callback",
        data=json.dumps(payload),
        content_type="application/json",
        REMOTE_ADDR="49.233.5.148",
    )

    assert response.status_code == 200
    order.refresh_from_db()
    user.refresh_from_db()
    assert order.status == "granted"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
def test_payment_service_create_checkout_uses_payment_settings_and_order(monkeypatch):
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()
    user = User.objects.create(username="checkout-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Checkout Starter",
        package_type="credit",
        price_amount=Decimal("9.90"),
        price_currency="CNY",
        credit_amount=Decimal("50"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    calls = []

    def fake_create_checkout(self, *, order_no, amount, currency, description, payway, return_url="", openid=None):
        calls.append(
            {
                "app_id": self.app_id,
                "app_key": self.app_key,
                "order_no": order_no,
                "amount": amount,
                "currency": currency,
                "description": description,
                "payway": payway,
                "return_url": return_url,
                "openid": openid,
            }
        )
        return CheckoutResult(pay_url="https://pay.example/checkout")

    monkeypatch.setattr(MbdPayProvider, "create_checkout", fake_create_checkout)

    assert PaymentService.available_methods() == ["wx", "alipay"]
    result = PaymentService.create_checkout(order=order, payway="wx", return_url="https://example.com/return")

    assert result.pay_url == "https://pay.example/checkout"
    order.refresh_from_db()
    assert len(order.order_no) <= 32
    assert order.metadata["mbd_out_trade_no"] == order.order_no
    assert calls == [
        {
            "app_id": "app",
            "app_key": "secret",
            "order_no": order.order_no,
            "amount": "9.90",
            "currency": "CNY",
            "description": "Checkout Starter",
            "payway": "wx",
            "return_url": "https://example.com/return",
            "openid": None,
        }
    ]


@pytest.mark.django_db(transaction=True)
def test_mbd_webhook_finds_order_by_metadata_out_trade_no():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    user = User.objects.create(username="mbd-metadata-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)
    order.metadata = {"mbd_out_trade_no": order.id.hex}
    order.save(update_fields=["metadata", "updated_at"])

    PaymentService.handle_webhook(
        signed_mbd_payload(
            {
                "description": "Starter",
                "out_trade_no": order.id.hex,
                "amount": 1990,
                "charge_id": "mbd-charge-metadata",
                "payway": 1,
            }
        )
    )

    order.refresh_from_db()
    assert order.status == "granted"
    assert order.payment_trade_no == "mbd-charge-metadata"
