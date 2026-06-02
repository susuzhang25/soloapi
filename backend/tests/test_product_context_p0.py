from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import IntegrityError
from django.test import RequestFactory, override_settings
from gateway.models import ApiKey
from gateway.proxy._auth import _authenticate
from gateway.services.product_context import GatewayContextService, ProductContextError

from apps.products.capabilities import default_capabilities_for_product_type, validate_capabilities
from apps.products.models import ProductDefinition, ProductUser, WorkspaceProduct
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.wallet.ledger import CreditAccountLedgerService
from apps.wallet.models import CreditAccount, CreditLedgerEntry
from apps.workspaces.models import AccountDefaultWorkspace, Workspace, WorkspaceMember


@pytest.mark.django_db(transaction=True)
def test_bootstrap_account_creates_default_workspace_tokenrouter_wallet_and_opening_ledger():
    user = User.objects.create_user(username="tenant-user", password="pw", balance=Decimal("12.5"))

    first = ProductInstallationService.bootstrap_account(user, source="migration")
    second = ProductInstallationService.bootstrap_account(user, source="migration")

    assert first.workspace == second.workspace
    assert AccountDefaultWorkspace.objects.filter(account=user, workspace=first.workspace).count() == 1
    assert WorkspaceMember.objects.filter(account=user, workspace=first.workspace, role="owner").count() == 1
    assert ProductDefinition.objects.filter(slug="tokenrouter", is_official=True).count() == 1
    assert (
        WorkspaceProduct.objects.filter(workspace=first.workspace, product_definition__slug="tokenrouter").count() == 1
    )
    assert ProductUser.objects.filter(account=user, workspace_product=first.workspace_product).count() == 1
    assert CreditAccount.objects.filter(product_user=first.product_user, credit_type="tokenrouter_credit").count() == 1
    assert first.credit_account.balance == Decimal("12.500000")
    assert CreditLedgerEntry.objects.filter(reason="migration_opening_balance").count() == 1


@pytest.mark.django_db
def test_product_capability_templates_reject_unknown_and_required_disabled():
    router_defaults = default_capabilities_for_product_type("router")

    assert router_defaults["ai_gateway"] is True
    assert router_defaults["api_management"] is True
    assert router_defaults["agent_task"] is False

    with pytest.raises(ValueError, match="Unknown product capabilities"):
        validate_capabilities("router", {"unknown": True})

    with pytest.raises(ValueError, match="Required product capabilities"):
        validate_capabilities("router", {"ai_gateway": False})

    with pytest.raises(ValueError, match="dependencies"):
        validate_capabilities("app", {"billing": True, "usage_metering": False})


@pytest.mark.django_db(transaction=True)
def test_gateway_context_resolves_api_key_context_and_strict_rejects_missing_context():
    user = User.objects.create_user(username="context-user", password="pw", balance=Decimal("5"))
    context = ProductInstallationService.bootstrap_account(user)
    api_key = ApiKey.objects.create(
        key_hash="ctx-hash",
        key_prefix="ctx",
        name="Context key",
        is_active=True,
        user=user,
        account=user,
        legacy_user=user,
        workspace_product=context.workspace_product,
        product_user=context.product_user,
    )

    resolved = GatewayContextService.resolve(api_key, strict=True)

    assert resolved is not None
    assert resolved.account == user
    assert resolved.workspace_product == context.workspace_product
    assert resolved.product_user == context.product_user
    assert resolved.credit_account == context.credit_account

    legacy_key = ApiKey.objects.create(
        key_hash="legacy-hash",
        key_prefix="legacy",
        name="Legacy key",
        is_active=True,
        user=user,
    )
    assert GatewayContextService.resolve(legacy_key, strict=False) is None
    with pytest.raises(ProductContextError):
        GatewayContextService.resolve(legacy_key, strict=True)


@pytest.mark.django_db(transaction=True)
def test_cached_auth_validates_existing_product_context_even_when_not_strict(monkeypatch):
    user = User.objects.create_user(username="cached-context-user", password="pw", balance=Decimal("9"))
    context = ProductInstallationService.bootstrap_account(user)
    raw_key = "sk-solo-cached"
    api_key = ApiKey.objects.create(
        key_hash="cached-hash",
        key_prefix="cached",
        name="Cached context key",
        is_active=True,
        user=user,
        account=user,
        legacy_user=user,
        workspace_product=context.workspace_product,
        product_user=context.product_user,
    )
    context.product_user.status = "disabled"
    context.product_user.save(update_fields=["status"])

    monkeypatch.setattr(
        "gateway.services.auth_state.AuthStateService.get",
        lambda _key_hash: {
            "valid": True,
            "api_key_id": str(api_key.pk),
            "user_id": str(user.pk),
            "balance": "9",
        },
    )
    request = RequestFactory().post("/v1/chat/completions", HTTP_AUTHORIZATION=f"Bearer {raw_key}")

    with override_settings(GATEWAY_USE_PRODUCT_CONTEXT=True, GATEWAY_PRODUCT_CONTEXT_STRICT=False):
        auth, response = _authenticate(request)

    assert auth is None
    assert response is not None
    assert response.status_code == 403


@pytest.mark.django_db
def test_cached_auth_returns_cached_balance(monkeypatch):
    user = User.objects.create_user(username="cached-balance-user", password="pw", balance=Decimal("9"))
    raw_key = "sk-solo-balance"
    monkeypatch.setattr(
        "gateway.services.auth_state.AuthStateService.get",
        lambda _key_hash: {
            "valid": True,
            "api_key_id": "cached-api-key",
            "user_id": str(user.pk),
            "balance": "9.5",
        },
    )
    request = RequestFactory().post("/v1/chat/completions", HTTP_AUTHORIZATION=f"Bearer {raw_key}")

    with override_settings(GATEWAY_USE_PRODUCT_CONTEXT=False):
        auth, response = _authenticate(request)

    assert response is None
    assert auth is not None
    assert auth.user is not None
    assert auth.user.balance == Decimal("9.5")


@pytest.mark.django_db(transaction=True)
def test_backfill_existing_accounts_populates_legacy_api_key_context():
    user = User.objects.create_user(username="backfill-user", password="pw", balance=Decimal("3"))
    api_key = ApiKey.objects.create(
        key_hash="backfill-hash",
        key_prefix="backfill",
        name="Backfill key",
        is_active=True,
        user=user,
    )

    result = ProductInstallationService.backfill_existing_accounts(batch_size=10)

    api_key.refresh_from_db()
    assert result["failed"] == 0
    assert api_key.account == user
    assert api_key.legacy_user == user
    assert api_key.workspace_product is not None
    assert api_key.product_user is not None
    assert Workspace.objects.filter(owner_account=user).exists()


@pytest.mark.django_db(transaction=True)
def test_workspace_admin_created_product_definition_is_active(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.databases.models import DatabaseService
    from apps.databases.services import provisioning
    from apps.databases.services.provisioning import CommandResult
    from apps.products.api_workspace import create_workspace_product
    from apps.products.schemas import ProductCreateIn

    user = User.objects.create_user(username="workspace-admin-product", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    service = DatabaseService.objects.create(
        workspace=context.workspace,
        name="Local PG",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        status="available",
        created_by=user,
    )
    monkeypatch.setattr(provisioning, "_run_local", lambda command, timeout=60: CommandResult(stdout="ok"))

    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(context.workspace.pk),
        ProductCreateIn(
            name="Custom API",
            slug="custom-api",
            type="api",
            enabled_capabilities={"billing": True, "payment": True},
            database_service_id=str(service.pk),
        ),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    assert workspace_product.status == "draft"
    assert workspace_product.product_definition.status == "active"
    assert workspace_product.enabled_capabilities["payment"] is True
    assert workspace_product.enabled_capabilities["database"] is True


@pytest.mark.django_db(transaction=True)
def test_workspace_product_api_key_does_not_store_plaintext_key_value():
    from gateway.api import api as _api  # noqa: F401

    from apps.products.api_workspace import create_my_workspace_product_api_key
    from apps.products.schemas import ApiKeyCreateIn

    user = User.objects.create_user(username="workspace-api-key-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)

    response = create_my_workspace_product_api_key.__wrapped__(
        SimpleNamespace(api_user=user),
        str(context.workspace_product.pk),
        ApiKeyCreateIn(name="Scoped key"),
    )

    api_key = ApiKey.objects.get(pk=response["id"])
    assert response["raw_key"].startswith("sk-solo-")
    assert api_key.key_value == ""


@pytest.mark.django_db(transaction=True)
def test_credit_account_ledger_reraises_non_idempotency_integrity_errors():
    user = User.objects.create_user(username="ledger-integrity-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)

    with pytest.raises(IntegrityError):
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(context.credit_account.pk),
            amount=Decimal("-1"),
            reason="forced_negative",
            source_type="test",
            source_id="forced-negative",
            idempotency_key="forced-negative",
            allow_negative=True,
        )
