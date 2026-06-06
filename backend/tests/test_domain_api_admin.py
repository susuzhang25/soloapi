import json
from decimal import Decimal

import pytest
from django.test import Client
from gateway.models import ApiKey, GatewaySettings, RequestLog, VirtualModel

from apps.billing.models import CreditPackage, CreditRechargeOrder
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.products.models import ModelPricing
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.wallet.models import Transaction


def _login_token(client: Client, *, username: str, password: str) -> str:
    response = client.post(
        "/auth/login",
        data=json.dumps({"username": username, "password": password}),
        content_type="application/json",
    )
    assert response.status_code == 200
    return response.json()["token"]


@pytest.fixture
def admin_token(transactional_db):
    admin = User.objects.create_user(username="domain-admin", password="pw1234", role="admin")
    client = Client()
    return _login_token(client, username=admin.username, password="pw1234")


@pytest.mark.django_db(transaction=True)
def test_admin_can_manage_credit_package_and_mark_recharge_order_paid(admin_token):
    user = User.objects.create_user(username="billing-domain-user", password="pw1234", balance=Decimal("0"))
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    create_response = client.post(
        "/api/admin/credit-packages",
        data=json.dumps(
            {
                "name": "Admin Daily",
                "package_type": "mixed",
                "price_amount": "12.50",
                "price_currency": "CNY",
                "credit_amount": "100",
                "request_count": 20,
                "model_scope": "glm-*",
                "valid_days": 7,
                "is_active": True,
            }
        ),
        content_type="application/json",
    )
    assert create_response.status_code == 200
    package = CreditPackage.objects.get(pk=create_response.json()["id"])
    order = PackageGrantService.create_order(user=user, package=package)

    paid_response = client.post(
        f"/api/admin/recharge-orders/{order.id}/mark-paid",
        data=json.dumps({"payment_provider": "manual", "payment_trade_no": "MANUAL-1"}),
        content_type="application/json",
    )

    assert paid_response.status_code == 200
    assert paid_response.json()["status"] == "granted"
    order.refresh_from_db()
    user.refresh_from_db()
    assert order.payment_provider == "manual"
    assert user.balance == Decimal("100.000000")
    assert CreditRechargeOrder.objects.filter(pk=order.pk, status="granted").exists()


@pytest.mark.django_db(transaction=True)
def test_admin_payment_settings_use_payment_domain_model(admin_token):
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    response = client.put(
        "/api/admin/payment-settings",
        data=json.dumps({"mbd_enabled": True, "mbd_app_id": "app-123", "mbd_app_key": "secret-key"}),
        content_type="application/json",
    )

    assert response.status_code == 200
    body = response.json()
    settings = PaymentSettings.load()
    assert settings.mbd_enabled is True
    assert settings.mbd_app_id == "app-123"
    assert settings.mbd_app_key == "secret-key"
    assert body["mbd_app_key"] == "****-key"


@pytest.mark.django_db(transaction=True)
def test_admin_user_create_and_balance_adjustment_use_user_and_wallet_domains(admin_token):
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    create_response = client.post(
        "/api/admin/users",
        data=json.dumps({"username": "managed-user", "password": "pw1234", "role": "user"}),
        content_type="application/json",
    )
    assert create_response.status_code == 200
    user_id = create_response.json()["id"]

    balance_response = client.post(
        f"/api/admin/users/{user_id}/balance",
        data=json.dumps({"amount": "42.5", "description": "domain API grant", "reference_id": "grant-1"}),
        content_type="application/json",
    )

    assert balance_response.status_code == 200
    assert balance_response.json()["balance"] == "42.500000"
    user = User.objects.get(pk=user_id)
    assert user.balance == Decimal("42.500000")
    assert Transaction.objects.filter(user=user, type="admin_adjustment", reference_id="grant-1").exists()


@pytest.mark.django_db(transaction=True)
def test_admin_model_pricing_update_uses_products_domain(admin_token):
    ModelPricing.objects.create(model_id="glm-domain-test", display_name="Old name")
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    response = client.put(
        "/api/admin/model-pricing/glm-domain-test",
        data=json.dumps(
            {
                "display_name": "Domain Test",
                "input_cost_per_million": "1.25",
                "request_quota_supported": False,
                "is_active": True,
            }
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    pricing = ModelPricing.objects.get(pk="glm-domain-test")
    assert pricing.display_name == "Domain Test"
    assert pricing.input_cost_per_million == Decimal("1.25")
    assert pricing.request_quota_supported is False
    assert pricing.is_active is True


@pytest.mark.django_db(transaction=True)
def test_virtual_model_pricing_lists_soloapi_provider_for_admin_and_user(admin_token):
    user = User.objects.create_user(username="model-list-user", password="pw1234", role="user")
    ProductInstallationService.bootstrap_account(user)
    ModelPricing.objects.create(model_id="auto", display_name="Auto", is_active=True)
    ModelPricing.objects.create(model_id="random", display_name="Random", is_active=True)
    VirtualModel.objects.create(model_id="auto", display_name="Auto", mode="auto", is_active=True, expose_to_users=True)
    VirtualModel.objects.create(
        model_id="random",
        display_name="Random",
        mode="random",
        is_active=True,
        expose_to_users=True,
    )

    admin_client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")
    admin_response = admin_client.get("/api/admin/model-pricing")
    assert admin_response.status_code == 200
    admin_models = {item["model_id"]: item for item in admin_response.json()}
    assert admin_models["auto"]["providers"] == [{"id": "__soloapi__", "name": "SoloAPI"}]
    assert admin_models["random"]["providers"] == [{"id": "__soloapi__", "name": "SoloAPI"}]

    user_token = _login_token(Client(), username=user.username, password="pw1234")
    user_client = Client(HTTP_AUTHORIZATION=f"Bearer {user_token}")
    user_response = user_client.get("/api/user/models")
    assert user_response.status_code == 200
    user_models = {item["model_id"]: item for item in user_response.json()}
    assert user_models["auto"]["providers"] == [{"id": "__soloapi__", "name": "SoloAPI"}]
    assert user_models["random"]["providers"] == [{"id": "__soloapi__", "name": "SoloAPI"}]


@pytest.mark.django_db(transaction=True)
def test_auth_setup_status_login_and_register_admin_flow():
    client = Client()

    setup_response = client.get("/auth/setup-status")
    assert setup_response.status_code == 200
    assert setup_response.json()["needs_setup"] is True

    register_response = client.post(
        "/auth/register-admin",
        data=json.dumps({"username": "first-admin", "password": "pw1234", "display_name": "First Admin"}),
        content_type="application/json",
    )
    assert register_response.status_code == 200
    assert register_response.json()["role"] == "admin"
    assert User.objects.get(username="first-admin").role == "admin"

    setup_response = client.get("/auth/setup-status")
    assert setup_response.status_code == 200
    assert setup_response.json()["needs_setup"] is False

    login_response = client.post(
        "/auth/login",
        data=json.dumps({"username": "first-admin", "password": "pw1234"}),
        content_type="application/json",
    )
    assert login_response.status_code == 200
    assert login_response.json()["role"] == "admin"


@pytest.mark.django_db(transaction=True)
def test_admin_gateway_settings_split_payment_fields_to_payment_domain(admin_token):
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    response = client.put(
        "/api/admin/gateway-settings",
        data=json.dumps(
            {
                "thinking_mode": "user_choice",
                "request_timeout": 77,
                "mbd_enabled": True,
                "mbd_app_id": "gateway-app",
                "mbd_app_key": "gateway-secret",
            }
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    gateway_settings = GatewaySettings.load()
    payment_settings = PaymentSettings.load()
    assert gateway_settings.thinking_mode == "user_choice"
    assert gateway_settings.request_timeout == 77
    assert payment_settings.mbd_enabled is True
    assert payment_settings.mbd_app_id == "gateway-app"
    assert payment_settings.mbd_app_key == "gateway-secret"

    get_response = client.get("/api/admin/gateway-settings")
    assert get_response.status_code == 200
    assert get_response.json()["mbd_app_key"] == "****cret"


@pytest.mark.django_db(transaction=True)
def test_admin_backup_r2_settings_are_persisted_and_masked(admin_token):
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    response = client.put(
        "/api/admin/backup/r2",
        data=json.dumps(
            {
                "enabled": True,
                "account_id": "account123",
                "bucket": "soloapi-backups",
                "access_key_id": "access123",
                "secret_access_key": "super-secret",
                "prefix": "soloapi",
            }
        ),
        content_type="application/json",
    )

    assert response.status_code == 200
    body = response.json()
    gateway_settings = GatewaySettings.load()
    assert gateway_settings.backup_r2_enabled is True
    assert gateway_settings.backup_r2_bucket == "soloapi-backups"
    assert gateway_settings.backup_r2_secret_access_key == "super-secret"
    assert body["secret_access_key"] == "****cret"

    status_response = client.get("/api/admin/backup/status")
    assert status_response.status_code == 200
    assert status_response.json()["r2"]["secret_access_key"] == "****cret"


@pytest.mark.django_db(transaction=True)
def test_admin_request_logs_filter_by_model_and_user(admin_token):
    user = User.objects.create_user(username="log-user", password="pw1234")
    api_key = ApiKey.objects.create(
        name="Log key",
        key_hash="log-hash",
        key_prefix="sk-log",
        user=user,
        is_active=True,
    )
    RequestLog.objects.create(
        request_id="req-domain-log",
        api_key=api_key,
        user=user,
        model="glm-domain-log",
        requested_model="glm-domain-log",
        resolved_model="glm-domain-log",
        app_type="openai",
        status_code=200,
        is_streaming=False,
    )
    RequestLog.objects.create(
        request_id="req-other-log",
        user=user,
        model="other-model",
        app_type="openai",
        status_code=500,
        is_streaming=False,
    )
    client = Client(HTTP_AUTHORIZATION=f"Bearer {admin_token}")

    response = client.get(f"/api/admin/request-logs?model=domain-log&user_id={user.id}&status_code=200")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["request_id"] == "req-domain-log"
    assert body["items"][0]["username"] == "log-user"
