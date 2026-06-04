import hashlib
import hmac
import json
import time
from decimal import Decimal

import pytest
from django.test import Client

from apps.billing.models import CreditPackage, CreditRechargeOrder, PaymentEvent, PaymentPriceMapping, Plan, Subscription
from apps.billing.paddle import PaddleBillingService
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.providers.stripe import CHECKOUT_SESSIONS_URL, StripeProvider
from apps.payment.services import PaymentService
from apps.products.models import ProductUser, WorkspaceProduct
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.workspaces.models import Workspace


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


def signed_paddle_body(payload: dict, secret: str = "whsec") -> tuple[bytes, str]:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{timestamp}:".encode() + raw, hashlib.sha256).hexdigest()
    return raw, f"ts={timestamp};h1={signature}"


def signed_stripe_body(payload: dict, secret: str = "whsec") -> tuple[bytes, str]:
    raw = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, f"t={timestamp},v1={signature}"


@pytest.mark.django_db(transaction=True)
def test_paddle_checkout_payload_returns_price_mapping_and_custom_data():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-checkout", email="paddle-checkout@example.com")
    context = ProductInstallationService.bootstrap_account(user)
    credit_pack = CreditPackage.objects.create(
        workspace_product=context.workspace_product,
        name="Credits 100K",
        package_type="credit",
        price_amount=Decimal("10.00"),
        price_currency="USD",
        credit_amount=Decimal("100000"),
        is_active=True,
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_credit",
        item_type="credit_pack",
        workspace_product=context.workspace_product,
        credit_pack=credit_pack,
    )

    checkout = PaddleBillingService.checkout_payload(account=user, mapping=mapping)

    assert checkout.price_id == "pri_credit"
    assert checkout.client_token == "test_client_token"
    assert checkout.environment == "sandbox"
    assert checkout.custom_data["soloapi_account_id"] == str(user.pk)
    assert checkout.custom_data["soloapi_workspace_id"] == str(context.workspace.pk)
    assert checkout.custom_data["soloapi_workspace_product_id"] == str(context.workspace_product.pk)
    assert checkout.custom_data["soloapi_price_mapping_id"] == str(mapping.pk)
    order = CreditRechargeOrder.objects.get(pk=checkout.custom_data["soloapi_order_id"])
    assert checkout.custom_data["soloapi_order_no"] == order.order_no
    assert order.status == "pending"
    assert order.payment_provider == "paddle"
    assert order.metadata["paddle_price_mapping_id"] == str(mapping.pk)


@pytest.mark.django_db(transaction=True)
def test_paddle_checkout_payload_uses_explicit_product_context_for_platform_plan():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-domain-context", email="paddle-domain-context@example.com")
    default_context = ProductInstallationService.bootstrap_account(user)
    workspace = Workspace.objects.create(
        name="Domain Product Workspace",
        slug="domain-product-workspace",
        type="developer",
        owner_account=user,
    )
    workspace_product = WorkspaceProduct.objects.create(
        workspace=workspace,
        product_definition=default_context.workspace_product.product_definition,
        instance_name="Domain TokenRouter",
        installed_by_account=user,
    )
    ProductInstallationService.ensure_product_signup_context(
        workspace_product=workspace_product,
        account=user,
        source="self_signup",
    )
    plan = Plan.objects.create(
        slug="domain_pro_monthly",
        name="Domain Pro",
        monthly_credits=Decimal("100000"),
        billing_interval="month",
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_domain_plan",
        item_type="subscription",
        plan=plan,
        metadata={"synced_amount": "700", "synced_currency": "USD"},
    )

    checkout = PaddleBillingService.checkout_payload(
        account=user,
        mapping=mapping,
        workspace_product=workspace_product,
    )

    assert checkout.custom_data["soloapi_workspace_id"] == str(workspace.pk)
    assert checkout.custom_data["soloapi_workspace_product_id"] == str(workspace_product.pk)
    assert checkout.custom_data["soloapi_workspace_product_id"] != str(default_context.workspace_product.pk)
    order = CreditRechargeOrder.objects.get(pk=checkout.custom_data["soloapi_order_id"])
    assert order.workspace_product_id == workspace_product.pk
    assert order.metadata["workspace_product_id"] == str(workspace_product.pk)


@pytest.mark.django_db(transaction=True)
def test_paddle_checkout_payload_reuses_existing_pending_order():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-existing-order", email="paddle-existing-order@example.com")
    context = ProductInstallationService.bootstrap_account(user)
    credit_pack = CreditPackage.objects.create(
        workspace_product=context.workspace_product,
        name="Credits 100K",
        package_type="credit",
        price_amount=Decimal("10.00"),
        price_currency="USD",
        credit_amount=Decimal("100000"),
        is_active=True,
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_credit_existing",
        item_type="credit_pack",
        workspace_product=context.workspace_product,
        credit_pack=credit_pack,
    )
    order = PackageGrantService.create_order(user=user, package=credit_pack)

    checkout = PaddleBillingService.checkout_payload(account=user, mapping=mapping, order=order)

    order.refresh_from_db()
    assert checkout.custom_data["soloapi_order_id"] == str(order.pk)
    assert checkout.custom_data["soloapi_order_no"] == order.order_no
    assert order.payment_provider == "paddle"
    assert order.metadata["paddle_price_mapping_id"] == str(mapping.pk)
    assert CreditRechargeOrder.objects.filter(user=user).count() == 1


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
def test_paddle_credit_pack_webhook_grants_once():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_webhook_secret = "whsec"
    settings.save()

    user = User.objects.create_user(username="paddle-pack", email="paddle-pack@example.com", balance=Decimal("0"))
    context = ProductInstallationService.bootstrap_account(user)
    package = CreditPackage.objects.create(
        workspace_product=context.workspace_product,
        name="Credits",
        package_type="credit",
        price_amount=Decimal("10.00"),
        price_currency="USD",
        credit_amount=Decimal("100"),
        is_active=True,
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_pack",
        item_type="credit_pack",
        workspace_product=context.workspace_product,
        credit_pack=package,
    )
    order = PackageGrantService.create_order(
        user=user,
        package=package,
        payment_provider="paddle",
        metadata={"paddle_price_mapping_id": str(mapping.pk)},
    )
    payload = {
        "event_id": "evt_pack_1",
        "event_type": "transaction.completed",
        "data": {
            "id": "txn_1",
            "custom_data": {
                "soloapi_price_mapping_id": str(mapping.pk),
                "soloapi_account_id": str(user.pk),
                "soloapi_order_id": str(order.pk),
                "soloapi_order_no": order.order_no,
            },
        },
    }
    raw, signature = signed_paddle_body(payload)

    assert PaddleBillingService.verify_signature(raw_body=raw, signature_header=signature, webhook_secret="whsec")
    first_event = PaddleBillingService.process_webhook(payload=payload)
    second_event = PaddleBillingService.process_webhook(payload=payload)

    user.refresh_from_db()
    order.refresh_from_db()
    assert user.balance == Decimal("100.000000")
    assert order.status == "granted"
    assert order.payment_provider == "paddle"
    assert order.payment_trade_no == "txn_1"
    assert first_event.pk == second_event.pk
    assert PaymentEvent.objects.filter(provider="paddle", provider_event_id="evt_pack_1").count() == 1


@pytest.mark.django_db(transaction=True)
def test_paddle_subscription_lifecycle_grants_monthly_credits_and_cancels():
    user = User.objects.create_user(username="paddle-sub", email="paddle-sub@example.com", balance=Decimal("0"))
    context = ProductInstallationService.bootstrap_account(user)
    plan = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="pro_monthly",
        name="Pro Monthly",
        monthly_credits=Decimal("250"),
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
    )
    activated_payload = {
        "event_id": "evt_sub_1",
        "event_type": "subscription.activated",
        "data": {
            "id": "sub_1",
            "status": "active",
            "custom_data": {"soloapi_price_mapping_id": str(mapping.pk), "soloapi_workspace_id": str(context.workspace.pk)},
            "current_billing_period": {
                "starts_at": "2026-06-04T00:00:00Z",
                "ends_at": "2026-07-04T00:00:00Z",
            },
        },
    }

    PaddleBillingService.process_webhook(payload=activated_payload)
    PaddleBillingService.process_webhook(payload=activated_payload)

    user.refresh_from_db()
    context.workspace.refresh_from_db()
    subscription = Subscription.objects.get(provider="paddle", provider_subscription_id="sub_1")
    assert subscription.status == "active"
    assert context.workspace.settings["billing_plan"]["slug"] == "pro_monthly"
    assert user.balance == Decimal("250.000000")

    canceled_payload = {
        "event_id": "evt_sub_2",
        "event_type": "subscription.canceled",
        "data": {
            "id": "sub_1",
            "status": "canceled",
            "custom_data": {"soloapi_price_mapping_id": str(mapping.pk), "soloapi_workspace_id": str(context.workspace.pk)},
        },
    }

    PaddleBillingService.process_webhook(payload=canceled_payload)

    user.refresh_from_db()
    subscription.refresh_from_db()
    context.workspace.refresh_from_db()
    assert subscription.status == "canceled"
    assert context.workspace.settings["billing_plan"]["slug"] == "free"
    assert user.balance == Decimal("250.000000")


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
def test_paddle_callback_rejects_bad_signature():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_webhook_secret = "whsec"
    settings.save()

    response = Client().post(
        "/api/webhooks/paddle",
        data=json.dumps({"event_id": "evt_bad", "event_type": "transaction.completed"}),
        content_type="application/json",
        HTTP_PADDLE_SIGNATURE="bad",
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
    settings.resend_enabled = True
    settings.resend_api_key = "re_test"
    settings.resend_from_email = "noreply@example.com"
    settings.save()

    sent = []
    monkeypatch.setattr("apps.users.email_auth.generate_code", lambda: "123456")
    monkeypatch.setattr(
        "gateway.api.auth.send_verification_email",
        lambda email, purpose, code, settings=None: sent.append((email, purpose, code)),
    )

    owner = User.objects.create_user(username="email-code-owner", password="pw", role="admin")
    context = ProductInstallationService.bootstrap_account(owner)
    product_host = f"{context.workspace_product.product_definition.slug}.soloapi.local"
    headers = {"HTTP_X_SOLOAPI_ENTRY_HOST": product_host}
    client = Client()
    public_settings = client.get("/auth/email-settings", **headers)
    assert public_settings.status_code == 200
    assert public_settings.json()["smtp_configured"] is True
    assert public_settings.json()["resend_configured"] is True

    code_response = client.post(
        "/auth/email-code",
        data=json.dumps({"email": "Register@Example.com", "purpose": "register"}),
        content_type="application/json",
        **headers,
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
        **headers,
    )
    assert register_response.status_code == 200
    user = User.objects.get(email="register@example.com")
    assert user.display_name == "Registered User"
    assert user.check_password("pw1234")
    assert ProductUser.objects.filter(account=user, workspace_product=context.workspace_product).exists()

    login_code_response = client.post(
        "/auth/email-code",
        data=json.dumps({"email": "register@example.com", "purpose": "login"}),
        content_type="application/json",
        **headers,
    )
    assert login_code_response.status_code == 200

    login_response = client.post(
        "/auth/email-login",
        data=json.dumps({"email": "register@example.com", "code": "123456"}),
        content_type="application/json",
        **headers,
    )
    assert login_response.status_code == 200
    assert login_response.json()["role"] == "user"


@pytest.mark.django_db(transaction=True)
def test_resend_verification_email_posts_resend_api(monkeypatch):
    from apps.users.email_auth import send_verification_email

    settings = PaymentSettings.load()
    settings.resend_enabled = True
    settings.resend_api_key = "re_test"
    settings.resend_from_email = "noreply@example.com"
    settings.resend_from_name = "SoloAPI"
    settings.save()
    calls = []

    def fake_post(url, *, headers, json, timeout):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResponse({"id": "email-id"})

    monkeypatch.setattr("apps.users.email_auth.httpx.post", fake_post)

    send_verification_email("User@Example.com", "login", "123456", settings)

    assert calls[0]["url"] == "https://api.resend.com/emails"
    assert calls[0]["headers"]["Authorization"] == "Bearer re_test"
    assert calls[0]["headers"]["User-Agent"] == "SoloAPI/1.0"
    assert calls[0]["json"]["from"] == "SoloAPI <noreply@example.com>"
    assert calls[0]["json"]["to"] == ["user@example.com"]
    assert calls[0]["json"]["subject"] == "SoloAPI verification code"
    assert "123456" in calls[0]["json"]["html"]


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
    from apps.workspaces.models import AccountDefaultWorkspace

    assert not AccountDefaultWorkspace.objects.filter(account=user).exists()
    assert not user.product_users.exists()
