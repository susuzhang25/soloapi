import json
from decimal import Decimal
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from django.test import Client, override_settings

from apps.billing.models import CreditPackage, CreditRechargeOrder, Plan
from apps.payment.models import PaymentSettings
from apps.products.services import ProductInstallationService, set_product_capability_config
from apps.users.models import User


@pytest.mark.django_db(transaction=True)
def test_user_can_create_recharge_order_via_api():
    user = User.objects.create_user(username="api-order-user", password="pw1234", balance=Decimal("0"))
    ProductInstallationService.bootstrap_account(user)
    package = CreditPackage.objects.create(
        name="Daily",
        package_type="mixed",
        price_amount=Decimal("2.00"),
        price_currency="CNY",
        credit_amount=Decimal("30"),
        request_count=30,
        valid_days=1,
        is_active=True,
    )

    client = Client()
    login = client.post(
        "/auth/login",
        data=json.dumps({"username": "api-order-user", "password": "pw1234"}),
        content_type="application/json",
    )

    assert login.status_code == 200
    token = login.json()["token"]

    response = client.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": str(package.id)}),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending"
    assert body["package_id"] == str(package.id)
    assert CreditRechargeOrder.objects.filter(pk=body["id"], user=user).exists()


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="")
def test_user_billing_api_lists_packages_orders_payment_methods_and_cancels():
    user = User.objects.create_user(username="billing-user-api", password="pw1234", balance=Decimal("0"))
    ProductInstallationService.bootstrap_account(user)
    active_package = CreditPackage.objects.create(
        name="Visible",
        package_type="credit",
        price_amount=Decimal("3.00"),
        price_currency="CNY",
        credit_amount=Decimal("30"),
        is_active=True,
    )
    CreditPackage.objects.create(
        name="Hidden",
        package_type="credit",
        price_amount=Decimal("4.00"),
        price_currency="CNY",
        credit_amount=Decimal("40"),
        is_active=False,
    )
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "secret"
    settings.save()

    client = Client()
    token = _login_token(client, username=user.username, password="pw1234")
    authed = Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    packages_response = authed.get("/api/user/credit-packages")
    assert packages_response.status_code == 200
    assert [package["name"] for package in packages_response.json()] == ["Visible"]

    create_response = authed.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": str(active_package.id)}),
        content_type="application/json",
    )
    assert create_response.status_code == 200
    order_id = create_response.json()["id"]

    methods_response = authed.get("/api/user/payment/methods")
    assert methods_response.status_code == 200
    assert methods_response.json()["methods"] == ["wx", "alipay"]

    pay_response = authed.post(
        f"/api/user/recharge-orders/{order_id}/pay",
        data=json.dumps({"payway": "wx"}),
        content_type="application/json",
    )
    assert pay_response.status_code == 200
    pay_body = pay_response.json()
    pay_url = pay_body["pay_url"]
    parsed_pay_url = urlparse(pay_url)
    pay_params = parse_qs(parsed_pay_url.query)
    assert pay_body["pay_html"] == ""
    assert parsed_pay_url.path == "/api/mbd/checkout"
    assert pay_params["order_id"] == [order_id]
    assert pay_params["payway"] == ["wx"]
    assert pay_params["return_url"] == ["http://testserver/user/credits"]
    assert pay_params["token"][0]

    orders_response = authed.get("/api/user/recharge-orders")
    assert orders_response.status_code == 200
    assert orders_response.json()[0]["id"] == order_id

    cancel_response = authed.post(f"/api/user/recharge-orders/{order_id}/cancel")
    assert cancel_response.status_code == 200
    assert cancel_response.json()["status"] == "cancelled"
    assert CreditRechargeOrder.objects.get(pk=order_id).status == "cancelled"


@pytest.mark.django_db(transaction=True)
def test_user_billing_api_is_blocked_when_product_payment_capability_disabled():
    user = User.objects.create_user(username="billing-disabled-user", password="pw1234", balance=Decimal("0"))
    context = ProductInstallationService.bootstrap_account(user)
    capabilities = dict(context.workspace_product.enabled_capabilities or {})
    capabilities["payment"] = False
    context.workspace_product.enabled_capabilities = capabilities
    context.workspace_product.save(update_fields=["enabled_capabilities", "updated_at"])
    CreditPackage.objects.create(
        name="Hidden Package",
        package_type="credit",
        price_amount=Decimal("3.00"),
        price_currency="CNY",
        credit_amount=Decimal("30"),
        is_active=True,
    )

    client = Client()
    token = _login_token(client, username=user.username, password="pw1234")
    authed = Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    me_response = authed.get("/api/user/me")
    catalog_response = authed.get("/api/billing/catalog")
    packages_response = authed.get("/api/user/credit-packages")
    orders_response = authed.get("/api/user/recharge-orders")
    methods_response = authed.get("/api/user/payment/methods")

    assert me_response.status_code == 200
    assert me_response.json()["commerce_enabled"] is False
    assert catalog_response.status_code == 403
    assert packages_response.status_code == 403
    assert orders_response.status_code == 403
    assert methods_response.status_code == 403


@pytest.mark.django_db(transaction=True)
def test_user_recharge_order_requires_authentication():
    client = Client()

    response = client.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": str(uuid4())}),
        content_type="application/json",
    )

    assert response.status_code == 401


@pytest.mark.django_db(transaction=True)
def test_user_recharge_order_rejects_missing_disabled_and_invalid_packages():
    user = User.objects.create_user(username="billing-errors-user", password="pw1234", balance=Decimal("0"))
    ProductInstallationService.bootstrap_account(user)
    disabled_package = CreditPackage.objects.create(
        name="Disabled",
        package_type="credit",
        price_amount=Decimal("3.00"),
        price_currency="CNY",
        credit_amount=Decimal("30"),
        is_active=False,
    )
    client = Client()
    token = _login_token(client, username=user.username, password="pw1234")
    authed = Client(HTTP_AUTHORIZATION=f"Bearer {token}")

    missing_response = authed.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": str(uuid4())}),
        content_type="application/json",
    )
    disabled_response = authed.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": str(disabled_package.id)}),
        content_type="application/json",
    )
    invalid_response = authed.post(
        "/api/user/recharge-orders",
        data=json.dumps({"package_id": "not-a-uuid"}),
        content_type="application/json",
    )

    assert missing_response.status_code == 404
    assert disabled_response.status_code == 404
    assert invalid_response.status_code in {400, 422}
    assert not CreditRechargeOrder.objects.filter(user=user).exists()


@pytest.mark.django_db(transaction=True)
def test_user_billing_catalog_scales_inherited_subscription_credits_by_product_multiplier():
    user = User.objects.create_user(username="billing-plan-user", password="pw1234", balance=Decimal("0"))
    context = ProductInstallationService.bootstrap_account(user)
    set_product_capability_config(
        context.workspace_product,
        "billing",
        {
            "inherit_platform_plans": True,
            "subscription_credit_multiplier": "0.5",
            "disabled_platform_plan_codes": ["plus"],
            "inherit_platform_packages": True,
        },
    )
    Plan.objects.create(
        slug="go-monthly",
        name="Go",
        plan_code="go",
        monthly_credits=Decimal("100"),
        billing_interval="month",
        metadata={"price_amount": "3.00", "price_currency": "USD"},
    )
    Plan.objects.create(
        slug="plus-monthly",
        name="Plus",
        plan_code="plus",
        monthly_credits=Decimal("200"),
        billing_interval="month",
        metadata={"price_amount": "8.00", "price_currency": "USD"},
    )

    client = Client()
    token = _login_token(client, username=user.username, password="pw1234")
    response = Client(HTTP_AUTHORIZATION=f"Bearer {token}").get("/api/billing/catalog")

    assert response.status_code == 200
    plans = response.json()["plans"]
    assert [plan["plan_code"] for plan in plans] == ["go"]
    assert plans[0]["base_monthly_credits"] == "100.000000"
    assert plans[0]["monthly_credits"] == "50.000000"
    assert plans[0]["credit_multiplier"] == "0.5"


def _login_token(client: Client, *, username: str, password: str) -> str:
    response = client.post(
        "/auth/login",
        data=json.dumps({"username": username, "password": password}),
        content_type="application/json",
    )
    assert response.status_code == 200
    return response.json()["token"]
