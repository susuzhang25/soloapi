import json

import pytest
from django.test import Client
from gateway.models import GatewaySettings

from apps.payment.models import PaymentSettings
from apps.payment.services import PaymentService
from apps.users.models import User


@pytest.mark.django_db(transaction=True)
def test_partial_payment_settings_fall_back_to_legacy_gateway_key():
    gateway_settings = GatewaySettings.load()
    gateway_settings.mbd_enabled = True
    gateway_settings.mbd_app_id = "legacy-app"
    gateway_settings.mbd_app_key = "legacy-secret"
    gateway_settings.save()

    payment_settings = PaymentSettings.load()
    payment_settings.mbd_enabled = True
    payment_settings.mbd_app_id = "legacy-app"
    payment_settings.mbd_app_key = ""
    payment_settings.save()

    effective = PaymentSettings.load_with_gateway_fallback()

    assert effective.mbd_enabled is True
    assert effective.mbd_app_id == "legacy-app"
    assert effective.mbd_app_key == "legacy-secret"
    assert PaymentService.available_methods() == ["wx", "alipay"]


@pytest.mark.django_db(transaction=True)
def test_official_payment_settings_add_methods_without_duplicates():
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "mbd-app"
    settings.mbd_app_key = "mbd-secret"
    settings.alipay_enabled = True
    settings.alipay_app_id = "alipay-app"
    settings.alipay_private_key = "private-key"
    settings.alipay_public_key = "public-key"
    settings.wechat_pay_enabled = True
    settings.wechat_pay_app_id = "wx-app"
    settings.wechat_pay_mch_id = "mch"
    settings.wechat_pay_api_v3_key = "12345678901234567890123456789012"
    settings.wechat_pay_cert_serial_no = "serial"
    settings.wechat_pay_private_key = "private-key"
    settings.stripe_enabled = True
    settings.stripe_secret_key = "sk_test"
    settings.save()

    assert PaymentService.available_methods() == ["wx", "alipay", "stripe"]


@pytest.mark.django_db(transaction=True)
def test_gateway_settings_masked_payment_key_persists_effective_key():
    gateway_settings = GatewaySettings.load()
    gateway_settings.mbd_enabled = True
    gateway_settings.mbd_app_id = "gateway-app"
    gateway_settings.mbd_app_key = "gateway-secret"
    gateway_settings.save()

    admin = User.objects.create_user(username="settings-admin", password="pw1234", role="admin")
    client = Client()
    login = client.post(
        "/auth/login",
        data=json.dumps({"username": admin.username, "password": "pw1234"}),
        content_type="application/json",
    )
    token = login.json()["token"]

    response = client.put(
        "/api/admin/gateway-settings",
        data=json.dumps(
            {
                "mbd_enabled": True,
                "mbd_app_id": "gateway-app",
                "mbd_app_key": "****cret",
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    payment_settings = PaymentSettings.load()
    assert payment_settings.mbd_enabled is True
    assert payment_settings.mbd_app_id == "gateway-app"
    assert payment_settings.mbd_app_key == "gateway-secret"


@pytest.mark.django_db(transaction=True)
def test_masked_payment_key_is_not_reused_for_different_app_id():
    payment_settings = PaymentSettings.load()
    payment_settings.mbd_enabled = True
    payment_settings.mbd_app_id = "old-app"
    payment_settings.mbd_app_key = "old-secret"
    payment_settings.save()

    admin = User.objects.create_user(username="settings-admin-new-app", password="pw1234", role="admin")
    client = Client()
    login = client.post(
        "/auth/login",
        data=json.dumps({"username": admin.username, "password": "pw1234"}),
        content_type="application/json",
    )
    token = login.json()["token"]

    response = client.put(
        "/api/admin/gateway-settings",
        data=json.dumps(
            {
                "mbd_enabled": True,
                "mbd_app_id": "new-app",
                "mbd_app_key": "****cret",
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    payment_settings = PaymentSettings.load()
    assert payment_settings.mbd_app_id == "new-app"
    assert payment_settings.mbd_app_key == ""
