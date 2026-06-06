import hashlib
import hmac
import json
import time
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.conf import settings as django_settings
from django.test import Client, override_settings
from django.utils import timezone
from gateway.api.deps import _store_token

from apps.billing.models import (
    CreditPackage,
    CreditRechargeOrder,
    MembershipTier,
    PaymentEvent,
    PaymentPriceMapping,
    Plan,
    Subscription,
)
from apps.billing.paddle import PaddleBillingService
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings
from apps.payment.providers.stripe import CHECKOUT_SESSIONS_URL, StripeProvider
from apps.payment.schemas import LoginSettingsIn
from apps.payment.services import PaymentService
from apps.products.models import ProductDomain, ProductUser, WorkspaceProduct
from apps.products.services import ProductInstallationService, set_product_capability_config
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
def test_paddle_catalog_sync_uses_workspace_product_name(monkeypatch):
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_api_key = "paddle-api-key"
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-product-name", email="paddle-product-name@example.com")
    context = ProductInstallationService.bootstrap_account(user)
    context.workspace_product.instance_name = "TokenRouter"
    context.workspace_product.save(update_fields=["instance_name"])

    calls = []

    def fake_create_product(cls, *, api_key, sandbox, payload):
        calls.append(("product", payload))
        return {"data": {"id": f"pro_{len(calls)}"}}

    def fake_create_price(cls, *, api_key, sandbox, payload):
        calls.append(("price", payload))
        return {"data": {"id": f"pri_{len(calls)}"}}

    def fake_get_price(cls, *, api_key, sandbox, price_id):
        raise ValueError("missing price")

    monkeypatch.setattr(PaddleBillingService, "create_product", classmethod(fake_create_product))
    monkeypatch.setattr(PaddleBillingService, "create_price", classmethod(fake_create_price))
    monkeypatch.setattr(PaddleBillingService, "get_price", classmethod(fake_get_price))

    package = CreditPackage.objects.create(
        name="Credits 100K",
        package_type="credit",
        price_amount=Decimal("10.00"),
        price_currency="USD",
        payment_provider="paddle",
        credit_amount=Decimal("100000"),
        is_active=True,
    )
    pack_mapping = PaddleBillingService.ensure_credit_pack_price_mapping(
        credit_pack=package,
        workspace_product=context.workspace_product,
    )

    plan = Plan.objects.create(
        slug="plus-product-name",
        name="Plus",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
        metadata={"price_amount": "8.00", "price_currency": "USD"},
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pending-product-name-plan",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
        metadata={"desired_amount": "800", "desired_currency": "USD"},
    )
    subscription_mapping = PaddleBillingService.ensure_subscription_price_mapping(mapping=mapping)

    product_payloads = [payload for kind, payload in calls if kind == "product"]
    price_payloads = [payload for kind, payload in calls if kind == "price"]
    assert [payload["name"] for payload in product_payloads] == ["TokenRouter", "TokenRouter"]
    assert price_payloads[0]["name"] == "Credits 100K"
    assert price_payloads[1]["name"] == "Plus"
    assert pack_mapping.metadata["paddle_product_name"] == "TokenRouter"
    assert subscription_mapping.metadata["paddle_product_name"] == "TokenRouter"


@pytest.mark.django_db(transaction=True)
def test_paddle_upgrade_price_uses_workspace_product_name(monkeypatch):
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_api_key = "paddle-api-key"
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(
        username="paddle-upgrade-product-name", email="paddle-upgrade-product-name@example.com"
    )
    context = ProductInstallationService.bootstrap_account(user)
    context.workspace_product.instance_name = "TokenRouter"
    context.workspace_product.save(update_fields=["instance_name"])
    plan = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="pro-upgrade-product-name",
        name="Pro",
        monthly_credits=Decimal("10000"),
        billing_interval="month",
    )
    base_mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_base_upgrade_product_name",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
    )
    calls = []

    def fake_create_product(cls, *, api_key, sandbox, payload):
        calls.append(("product", payload))
        return {"data": {"id": "pro_upgrade_name"}}

    def fake_create_price(cls, *, api_key, sandbox, payload):
        calls.append(("price", payload))
        return {"data": {"id": "pri_upgrade_name"}}

    monkeypatch.setattr(PaddleBillingService, "create_product", classmethod(fake_create_product))
    monkeypatch.setattr(PaddleBillingService, "create_price", classmethod(fake_create_price))

    upgrade_mapping = PaddleBillingService.create_one_time_subscription_price_mapping(
        base_mapping=base_mapping,
        amount=Decimal("12.34"),
        currency="USD",
        metadata={"purchase_action": "upgrade"},
    )

    product_payloads = [payload for kind, payload in calls if kind == "product"]
    price_payloads = [payload for kind, payload in calls if kind == "price"]
    assert product_payloads[0]["name"] == "TokenRouter"
    assert price_payloads[0]["name"] == "Pro upgrade"
    assert upgrade_mapping.metadata["paddle_product_name"] == "TokenRouter"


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
def test_paddle_pending_order_syncs_completed_transaction(monkeypatch):
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_api_key = "paddle-api-key"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-sync", email="paddle-sync@example.com", balance=Decimal("0"))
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
        price_id="pri_sync_pack",
        item_type="credit_pack",
        workspace_product=context.workspace_product,
        credit_pack=package,
    )
    order = PackageGrantService.create_order(
        user=user,
        package=package,
        payment_provider="paddle",
        metadata={
            "paddle_price_mapping_id": str(mapping.pk),
            "paddle_transaction_id": "txn_sync_1",
        },
    )

    monkeypatch.setattr(
        PaddleBillingService,
        "get_transaction",
        classmethod(
            lambda cls, *, api_key, sandbox, transaction_id: {
                "data": {
                    "id": transaction_id,
                    "status": "completed",
                    "custom_data": {
                        "soloapi_price_mapping_id": str(mapping.pk),
                        "soloapi_account_id": str(user.pk),
                        "soloapi_order_id": str(order.pk),
                        "soloapi_order_no": order.order_no,
                    },
                    "items": [{"price_id": "pri_sync_pack"}],
                }
            }
        ),
    )

    synced = PaddleBillingService.sync_order_transaction(order=order)

    user.refresh_from_db()
    assert synced.status == "granted"
    assert synced.payment_trade_no == "txn_sync_1"
    assert user.balance == Decimal("100.000000")


@pytest.mark.django_db(transaction=True)
def test_paddle_granted_order_receipt_url(monkeypatch):
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_api_key = "paddle-api-key"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-receipt", email="paddle-receipt@example.com", balance=Decimal("0"))
    context = ProductInstallationService.bootstrap_account(user)
    package = CreditPackage.objects.create(
        workspace_product=context.workspace_product,
        name="Credits",
        package_type="credit",
        price_amount=Decimal("10.00"),
        price_currency="USD",
        payment_provider="paddle",
        credit_amount=Decimal("100"),
        is_active=True,
    )
    order = PackageGrantService.create_order(user=user, package=package, payment_provider="paddle")
    PackageGrantService.mark_paid(order_id=str(order.pk), payment_provider="paddle", payment_trade_no="txn_receipt_1")

    calls = []
    monkeypatch.setattr(
        PaddleBillingService,
        "get_transaction_invoice_url",
        classmethod(
            lambda cls, *, api_key, sandbox, transaction_id, disposition="attachment": (
                calls.append(
                    {
                        "api_key": api_key,
                        "sandbox": sandbox,
                        "transaction_id": transaction_id,
                        "disposition": disposition,
                    }
                )
                or "https://paddle.example/invoice.pdf"
            )
        ),
    )
    token = "paddle-receipt-token"
    _store_token(token, str(user.pk))

    response = Client().get(
        f"/api/user/recharge-orders/{order.pk}/receipt",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )

    assert response.status_code == 200
    assert response.json() == {"receipt_url": "https://paddle.example/invoice.pdf"}
    assert calls == [
        {
            "api_key": "paddle-api-key",
            "sandbox": True,
            "transaction_id": "txn_receipt_1",
            "disposition": "attachment",
        }
    ]


@pytest.mark.django_db(transaction=True)
def test_paddle_subscription_transaction_completed_grants_order_and_period_credits():
    user = User.objects.create_user(username="paddle-sub-txn", email="paddle-sub-txn@example.com", balance=Decimal("0"))
    context = ProductInstallationService.bootstrap_account(user)
    plan = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="plus-monthly",
        name="Plus",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub_txn",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
    )
    order = PackageGrantService.create_subscription_order(
        user=user,
        plan=plan,
        workspace_product=context.workspace_product,
        price_amount=Decimal("8.00"),
        price_currency="USD",
        metadata={"paddle_price_mapping_id": str(mapping.pk)},
    )
    payload = {
        "event_id": "evt_sub_txn_1",
        "event_type": "transaction.completed",
        "data": {
            "id": "txn_sub_1",
            "status": "completed",
            "subscription_id": None,
            "custom_data": {
                "soloapi_price_mapping_id": str(mapping.pk),
                "soloapi_account_id": str(user.pk),
                "soloapi_workspace_id": str(context.workspace.pk),
                "soloapi_workspace_product_id": str(context.workspace_product.pk),
                "soloapi_order_id": str(order.pk),
                "soloapi_order_no": order.order_no,
            },
        },
    }

    PaddleBillingService.process_webhook(payload=payload)
    PaddleBillingService.process_webhook(payload=payload)

    user.refresh_from_db()
    order.refresh_from_db()
    subscription = Subscription.objects.get(provider="paddle", provider_subscription_id="txn_txn_sub_1")
    assert order.status == "granted"
    assert order.payment_trade_no == "txn_sub_1"
    assert subscription.status == "active"
    assert subscription.plan == plan
    context.workspace.refresh_from_db()
    assert context.workspace.settings["billing_plan"]["slug"] == "plus-monthly"
    assert user.balance == Decimal("2000.000000")


@pytest.mark.django_db(transaction=True)
def test_paddle_paid_subscription_order_backfill_grants_once():
    user = User.objects.create_user(
        username="paddle-sub-backfill", email="paddle-sub-backfill@example.com", balance=Decimal("0")
    )
    context = ProductInstallationService.bootstrap_account(user)
    plan = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="plus-monthly",
        name="Plus",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub_backfill",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
    )
    order = PackageGrantService.create_subscription_order(
        user=user,
        plan=plan,
        workspace_product=context.workspace_product,
        price_amount=Decimal("8.00"),
        price_currency="USD",
        metadata={
            "paddle_price_mapping_id": str(mapping.pk),
            "paddle_transaction_id": "txn_sub_backfill_1",
        },
    )
    PackageGrantService.mark_paid_without_grant(
        order_id=str(order.pk),
        payment_provider="paddle",
        payment_trade_no="txn_sub_backfill_1",
    )

    first = PaddleBillingService.grant_paid_subscription_order(order=order)
    second = PaddleBillingService.grant_paid_subscription_order(order=first)

    user.refresh_from_db()
    second.refresh_from_db()
    assert second.status == "granted"
    assert user.balance == Decimal("2000.000000")
    assert Subscription.objects.filter(provider_subscription_id="txn_txn_sub_backfill_1").count() == 1


@pytest.mark.django_db(transaction=True)
def test_paddle_subscription_renewal_extends_existing_period_and_grants_once():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(
        username="paddle-sub-renew", email="paddle-sub-renew@example.com", balance=Decimal("0")
    )
    context = ProductInstallationService.bootstrap_account(user)
    MembershipTier.objects.create(code="plus-renew", name="Plus", sort_order=20)
    plan = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="plus-renew-monthly",
        name="Plus",
        plan_code="plus-renew",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
        metadata={"price_amount": "8.00", "price_currency": "USD"},
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub_renew",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
        metadata={"synced_amount": "800", "synced_currency": "USD"},
    )
    starts_at = timezone.now() - timezone.timedelta(days=20)
    old_ends_at = timezone.now() + timezone.timedelta(days=10)
    subscription = Subscription.objects.create(
        provider="paddle",
        provider_subscription_id="sub_renew_existing",
        workspace=context.workspace,
        workspace_product=context.workspace_product,
        plan=plan,
        status="active",
        current_period_starts_at=starts_at,
        current_period_ends_at=old_ends_at,
        metadata={"soloapi_account_id": str(user.pk)},
    )

    checkout = PaddleBillingService.checkout_payload(
        account=user, mapping=mapping, workspace_product=context.workspace_product
    )
    order = CreditRechargeOrder.objects.get(pk=checkout.custom_data["soloapi_order_id"])
    assert order.metadata["purchase_action"] == "renew"

    PaddleBillingService.process_webhook(
        payload={
            "event_id": "evt_sub_renew",
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_sub_renew",
                "status": "completed",
                "custom_data": checkout.custom_data,
                "items": [{"price_id": checkout.price_id}],
            },
        }
    )

    user.refresh_from_db()
    order.refresh_from_db()
    subscription.refresh_from_db()
    assert order.status == "granted"
    assert subscription.plan == plan
    assert subscription.current_period_ends_at.date() == (old_ends_at + timezone.timedelta(days=30)).date()
    assert user.balance == Decimal("2000.000000")


@pytest.mark.django_db(transaction=True)
def test_paddle_subscription_order_locks_product_credit_multiplier_for_renewal():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(
        username="paddle-sub-multiplier", email="paddle-sub-multiplier@example.com", balance=Decimal("0")
    )
    context = ProductInstallationService.bootstrap_account(user)
    set_product_capability_config(
        context.workspace_product,
        "billing",
        {
            "inherit_platform_plans": True,
            "subscription_credit_multiplier": "0.5",
            "inherit_platform_packages": True,
        },
    )
    MembershipTier.objects.create(code="plus-multiplier", name="Plus", sort_order=20)
    plan = Plan.objects.create(
        slug="plus-multiplier-monthly",
        name="Plus",
        plan_code="plus-multiplier",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
        metadata={"price_amount": "8.00", "price_currency": "USD"},
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub_multiplier",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plan,
        metadata={"synced_amount": "800", "synced_currency": "USD"},
    )
    starts_at = timezone.now() - timezone.timedelta(days=20)
    old_ends_at = timezone.now() + timezone.timedelta(days=10)
    subscription = Subscription.objects.create(
        provider="paddle",
        provider_subscription_id="sub_multiplier_existing",
        workspace=context.workspace,
        workspace_product=context.workspace_product,
        plan=plan,
        status="active",
        current_period_starts_at=starts_at,
        current_period_ends_at=old_ends_at,
        metadata={
            "soloapi_account_id": str(user.pk),
            "effective_monthly_credits": "1000.000000",
            "subscription_credit_multiplier": "0.5",
        },
    )

    checkout = PaddleBillingService.checkout_payload(
        account=user, mapping=mapping, workspace_product=context.workspace_product
    )
    order = CreditRechargeOrder.objects.get(pk=checkout.custom_data["soloapi_order_id"])
    assert order.credit_amount == Decimal("1000.000000")
    assert order.metadata["effective_monthly_credits"] == "1000.000000"
    assert order.metadata["subscription_credit_multiplier"] == "0.5"

    PaddleBillingService.process_webhook(
        payload={
            "event_id": "evt_sub_multiplier",
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_sub_multiplier",
                "status": "completed",
                "custom_data": checkout.custom_data,
                "items": [{"price_id": checkout.price_id}],
            },
        }
    )

    user.refresh_from_db()
    subscription.refresh_from_db()
    assert subscription.metadata["effective_monthly_credits"] == "1000.000000"
    assert user.balance == Decimal("1000.000000")


@pytest.mark.django_db(transaction=True)
def test_paddle_subscription_blocks_downgrade_while_higher_tier_active():
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(username="paddle-sub-downgrade", email="paddle-sub-downgrade@example.com")
    context = ProductInstallationService.bootstrap_account(user)
    MembershipTier.objects.create(code="plus-down", name="Plus", sort_order=20)
    MembershipTier.objects.create(code="pro-down", name="Pro", sort_order=30)
    plus = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="plus-down-monthly",
        name="Plus",
        plan_code="plus-down",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
        metadata={"price_amount": "8.00", "price_currency": "USD"},
    )
    pro = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="pro-down-monthly",
        name="Pro",
        plan_code="pro-down",
        monthly_credits=Decimal("10000"),
        billing_interval="month",
        metadata={"price_amount": "20.00", "price_currency": "USD"},
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub_plus_down",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=plus,
        metadata={"synced_amount": "800", "synced_currency": "USD"},
    )
    Subscription.objects.create(
        provider="paddle",
        provider_subscription_id="sub_higher_existing",
        workspace=context.workspace,
        workspace_product=context.workspace_product,
        plan=pro,
        status="active",
        current_period_starts_at=timezone.now() - timezone.timedelta(days=1),
        current_period_ends_at=timezone.now() + timezone.timedelta(days=29),
        metadata={"soloapi_account_id": str(user.pk)},
    )

    with pytest.raises(ValueError, match="higher"):
        PaddleBillingService.checkout_payload(
            account=user, mapping=mapping, workspace_product=context.workspace_product
        )


@pytest.mark.django_db(transaction=True)
def test_paddle_subscription_upgrade_creates_discounted_order_and_switches_plan(monkeypatch):
    settings = PaymentSettings.load()
    settings.paddle_enabled = True
    settings.paddle_client_token = "test_client_token"
    settings.paddle_sandbox = True
    settings.save()

    user = User.objects.create_user(
        username="paddle-sub-upgrade", email="paddle-sub-upgrade@example.com", balance=Decimal("0")
    )
    context = ProductInstallationService.bootstrap_account(user)
    MembershipTier.objects.create(code="plus-up", name="Plus", sort_order=20)
    MembershipTier.objects.create(code="pro-up", name="Pro", sort_order=30)
    plus = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="plus-up-monthly",
        name="Plus",
        plan_code="plus-up",
        monthly_credits=Decimal("2000"),
        billing_interval="month",
        metadata={"price_amount": "8.00", "price_currency": "USD"},
    )
    pro = Plan.objects.create(
        workspace_product=context.workspace_product,
        slug="pro-up-monthly",
        name="Pro",
        plan_code="pro-up",
        monthly_credits=Decimal("10000"),
        billing_interval="month",
        metadata={"price_amount": "20.00", "price_currency": "USD"},
    )
    mapping = PaymentPriceMapping.objects.create(
        provider="paddle",
        price_id="pri_sub_pro_up",
        item_type="subscription",
        workspace_product=context.workspace_product,
        plan=pro,
        metadata={"synced_amount": "2000", "synced_currency": "USD"},
    )
    starts_at = timezone.now() - timezone.timedelta(days=15)
    old_subscription = Subscription.objects.create(
        provider="paddle",
        provider_subscription_id="sub_upgrade_existing",
        workspace=context.workspace,
        workspace_product=context.workspace_product,
        plan=plus,
        status="active",
        current_period_starts_at=starts_at,
        current_period_ends_at=starts_at + timezone.timedelta(days=30),
        metadata={"soloapi_account_id": str(user.pk)},
    )

    def fake_one_time_mapping(cls, *, base_mapping, amount, currency, metadata):
        return PaymentPriceMapping.objects.create(
            provider="paddle",
            price_id="pri_sub_pro_up_discounted",
            item_type="subscription",
            workspace_product=base_mapping.workspace_product,
            plan=base_mapping.plan,
            metadata={**metadata, "synced_amount": str(int(amount * Decimal("100"))), "synced_currency": currency},
        )

    monkeypatch.setattr(
        PaddleBillingService, "create_one_time_subscription_price_mapping", classmethod(fake_one_time_mapping)
    )

    checkout = PaddleBillingService.checkout_payload(
        account=user, mapping=mapping, workspace_product=context.workspace_product
    )
    order = CreditRechargeOrder.objects.get(pk=checkout.custom_data["soloapi_order_id"])
    assert order.metadata["purchase_action"] == "upgrade"
    assert order.price_amount < Decimal("20.00")
    assert checkout.price_id == "pri_sub_pro_up_discounted"

    PaddleBillingService.process_webhook(
        payload={
            "event_id": "evt_sub_upgrade",
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_sub_upgrade",
                "status": "completed",
                "custom_data": checkout.custom_data,
                "items": [{"price_id": checkout.price_id}],
            },
        }
    )

    user.refresh_from_db()
    old_subscription.refresh_from_db()
    order.refresh_from_db()
    assert order.status == "granted"
    assert old_subscription.plan == pro
    assert old_subscription.current_period_ends_at > timezone.now()
    assert user.balance == Decimal("10000.000000")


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
            "custom_data": {
                "soloapi_price_mapping_id": str(mapping.pk),
                "soloapi_workspace_id": str(context.workspace.pk),
            },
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
            "custom_data": {
                "soloapi_price_mapping_id": str(mapping.pk),
                "soloapi_workspace_id": str(context.workspace.pk),
            },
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
    settings.google_client_secret = "google-secret"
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
    expected_google_callback = f"{django_settings.PUBLIC_BASE_URL or 'http://testserver'}/auth/google-callback"
    public_settings = client.get("/auth/google-settings")
    assert public_settings.status_code == 200
    assert public_settings.json() == {
        "enabled": True,
        "client_id": "client-1",
        "redirect_uri": expected_google_callback,
    }
    proxied_settings = client.get(
        "/auth/google-settings",
        HTTP_X_FORWARDED_PROTO="https",
        HTTP_X_SOLOAPI_ENTRY_HOST="tokenrouter.soloapi.cloud",
    )
    assert proxied_settings.status_code == 200
    assert proxied_settings.json()["redirect_uri"] == (
        expected_google_callback
        if django_settings.PUBLIC_BASE_URL
        else "https://tokenrouter.soloapi.cloud/auth/google-callback"
    )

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
@override_settings(PUBLIC_BASE_URL="", IS_PRODUCTION=True)
def test_google_settings_disabled_in_production_without_public_base_url():
    settings = PaymentSettings.load()
    settings.google_login_enabled = True
    settings.google_client_ids = "client-1"
    settings.google_client_secret = "google-secret"
    settings.save()

    response = Client().get(
        "/auth/google-settings",
        HTTP_X_FORWARDED_PROTO="https",
        HTTP_X_SOLOAPI_ENTRY_HOST="tokenrouter.soloapi.cloud",
    )

    assert response.status_code == 200
    assert response.json() == {
        "enabled": False,
        "client_id": "",
        "redirect_uri": "",
    }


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
        lambda email, purpose, code, settings=None, **kwargs: sent.append((email, purpose, code, kwargs)),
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
    code_payload = code_response.json()
    assert code_payload["sent"] is True
    assert code_payload["expires_in"] <= 300
    assert code_payload["expires_in"] > 250
    assert code_payload["product_name"] == context.workspace_product.instance_name
    assert sent[-1][:3] == ("register@example.com", "register", "123456")
    assert sent[-1][3]["product_name"] == context.workspace_product.instance_name
    assert sent[-1][3]["expires_minutes"] == 5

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

    auto_code_response = client.post(
        "/auth/email-code",
        data=json.dumps({"email": "AutoCreate@Example.com", "purpose": "login"}),
        content_type="application/json",
        **headers,
    )
    assert auto_code_response.status_code == 200
    assert sent[-1][:3] == ("autocreate@example.com", "login", "123456")

    auto_login_response = client.post(
        "/auth/email-login",
        data=json.dumps({"email": "AutoCreate@Example.com", "code": "123456"}),
        content_type="application/json",
        **headers,
    )
    assert auto_login_response.status_code == 200
    auto_user = User.objects.get(email="autocreate@example.com")
    assert auto_user.role == "user"
    assert auto_user.has_usable_password() is False
    assert ProductUser.objects.filter(account=auto_user, workspace_product=context.workspace_product).exists()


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

    send_verification_email("User@Example.com", "login", "123456", settings, product_name="TokenRouter")

    assert calls[0]["url"] == "https://api.resend.com/emails"
    assert calls[0]["headers"]["Authorization"] == "Bearer re_test"
    assert calls[0]["headers"]["User-Agent"] == "SoloAPI/1.0"
    assert calls[0]["json"]["from"] == "TokenRouter <noreply@example.com>"
    assert calls[0]["json"]["to"] == ["user@example.com"]
    assert calls[0]["json"]["subject"] == "TokenRouter 验证码"
    assert "123 456" in calls[0]["json"]["html"]
    assert "TokenRouter" in calls[0]["json"]["html"]
    assert "5 分钟" in calls[0]["json"]["html"]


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
            return GithubResponse([{"email": "new-github@example.com", "verified": True, "primary": True}])
        return GithubResponse({"login": "octo", "name": "New GitHub", "email": None})

    monkeypatch.setattr("gateway.api.auth.httpx.post", fake_post)
    monkeypatch.setattr("gateway.api.auth.httpx.get", fake_get)

    client = Client()
    expected_github_callback = f"{django_settings.PUBLIC_BASE_URL or 'http://testserver'}/auth/github-callback"
    public_settings = client.get("/auth/github-settings")
    assert public_settings.status_code == 200
    assert public_settings.json() == {
        "enabled": True,
        "client_id": "github-client",
        "redirect_uri": expected_github_callback,
    }
    proxied_settings = client.get(
        "/auth/github-settings",
        HTTP_X_FORWARDED_PROTO="https",
        HTTP_X_SOLOAPI_ENTRY_HOST="tokenrouter.soloapi.cloud",
    )
    assert proxied_settings.status_code == 200
    assert proxied_settings.json()["redirect_uri"] == (
        expected_github_callback
        if django_settings.PUBLIC_BASE_URL
        else "https://tokenrouter.soloapi.cloud/auth/github-callback"
    )

    response = client.post(
        "/auth/github-login",
        data=json.dumps({"code": "code", "redirect_uri": expected_github_callback}),
        content_type="application/json",
    )

    assert response.status_code == 200
    user = User.objects.get(email="new-github@example.com")
    assert user.has_usable_password() is False
    assert user.display_name == "New GitHub"


@pytest.mark.django_db(transaction=True)
@override_settings(PUBLIC_BASE_URL="", IS_PRODUCTION=True)
def test_github_settings_disabled_in_production_without_public_base_url():
    settings = PaymentSettings.load()
    settings.github_login_enabled = True
    settings.github_client_id = "github-client"
    settings.github_client_secret = "github-secret"
    settings.save()

    response = Client().get(
        "/auth/github-settings",
        HTTP_X_FORWARDED_PROTO="https",
        HTTP_X_SOLOAPI_ENTRY_HOST="tokenrouter.soloapi.cloud",
    )

    assert response.status_code == 200
    assert response.json() == {
        "enabled": False,
        "client_id": "",
        "redirect_uri": "",
    }


@pytest.mark.django_db(transaction=True)
def test_github_callback_returns_to_allowed_product_domain(monkeypatch):
    from gateway.api.auth import _encode_oauth_state

    user = User.objects.create_user(username="github-callback-owner", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    ProductDomain.objects.create(
        workspace_product=context.workspace_product,
        domain="www.jiuge.ai",
        domain_type="custom",
        status="active",
        is_primary=True,
    )
    state = _encode_oauth_state({"state": "frontend-state", "return_uri": "https://www.jiuge.ai/login"})

    response = Client().get("/auth/github-callback", {"code": "gh-code", "state": state})

    assert response.status_code == 302
    assert response["Location"] == "https://www.jiuge.ai/login?code=gh-code&state=frontend-state"


@pytest.mark.django_db(transaction=True)
def test_login_settings_preserve_existing_secrets_when_blank_or_masked():
    from gateway.api import api as _api  # noqa: F401

    from apps.payment.api_admin import update_login_settings

    settings = PaymentSettings.load()
    settings.google_client_secret = "google-real-secret"
    settings.github_client_secret = "github-real-secret"
    settings.resend_api_key = "resend-real-secret"
    settings.save()
    request = SimpleNamespace(
        headers={},
        is_secure=lambda: False,
        get_host=lambda: "testserver",
    )

    update_login_settings.__wrapped__(
        request,
        LoginSettingsIn(
            google_client_secret="",
            github_client_secret="********",
            resend_api_key="****cret",
        ),
    )

    settings.refresh_from_db()
    assert settings.google_client_secret == "google-real-secret"
    assert settings.github_client_secret == "github-real-secret"
    assert settings.resend_api_key == "resend-real-secret"
