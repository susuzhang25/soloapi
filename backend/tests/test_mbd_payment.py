from decimal import Decimal

import pytest
from gateway.models import CreditPackage, CreditRechargeOrder, GatewaySettings, User

from apps.billing.services import PackageGrantService
from apps.payment.providers.mbd import ALIPAY_URL, WX_PREPAY_URL, MbdPayProvider
from apps.payment.services import PaymentService


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def test_mbd_provider_posts_json_and_parses_checkout(monkeypatch):
    calls = []

    def fake_post(url, *, json, timeout):
        calls.append((url, json, timeout))
        if url == WX_PREPAY_URL:
            return FakeResponse({"h5_url": "https://wx.example/pay"})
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
    )
    alipay = provider.create_checkout(
        order_no="CR101",
        amount="56.78",
        currency="CNY",
        description="Starter",
        payway="alipay",
        return_url="https://example.com/user/credits",
    )

    assert wx.pay_url == "https://wx.example/pay"
    assert alipay.pay_html == "<form>alipay</form>"
    assert calls[0][0] == WX_PREPAY_URL
    assert calls[0][1]["amount_total"] == 1234
    assert calls[1][0] == ALIPAY_URL
    assert calls[1][1]["url"] == "https://example.com/user/credits"
    assert all("sign" in call[1] for call in calls)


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


@pytest.mark.django_db(transaction=True)
def test_mbd_webhook_grants_matching_unsigned_payment():
    gs = GatewaySettings.load()
    gs.mbd_enabled = True
    gs.mbd_app_id = "app"
    gs.mbd_app_key = "secret"
    gs.save()

    user = User.objects.create(username="mbd-user", balance=Decimal("0"))
    package = CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("19.90"),
        credit_amount=Decimal("100"),
    )
    order = PackageGrantService.create_order(user=user, package=package)

    PaymentService.handle_webhook(
        {
            "description": "Starter",
            "out_trade_no": order.order_no,
            "amount": 1990,
            "charge_id": "mbd-charge-1",
            "payway": 1,
        }
    )

    order.refresh_from_db()
    user.refresh_from_db()
    assert order.status == "granted"
    assert order.payment_provider == "mbd"
    assert order.payment_trade_no == "mbd-charge-1"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
def test_mbd_webhook_rejects_amount_mismatch():
    gs = GatewaySettings.load()
    gs.mbd_enabled = True
    gs.mbd_app_id = "app"
    gs.mbd_app_key = "secret"
    gs.save()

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
            {
                "description": "Starter",
                "out_trade_no": order.order_no,
                "amount": 1,
                "charge_id": "mbd-charge-2",
                "payway": 1,
            }
        )

    order.refresh_from_db()
    assert CreditRechargeOrder.objects.get(pk=order.pk).status == "pending"
