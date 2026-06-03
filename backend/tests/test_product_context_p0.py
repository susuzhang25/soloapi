from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import IntegrityError
from django.test import RequestFactory, override_settings
from gateway.models import ApiKey, VirtualModel
from gateway.proxy._auth import _authenticate
from gateway.proxy._dispatch import (
    _apply_product_fallback_context,
    _gateway_request_context,
    _product_fallback_model,
    _with_gateway_metadata,
)
from gateway.services.product_context import GatewayContextService, ProductContextError

from apps.products.capabilities import default_capabilities_for_product_type, validate_capabilities
from apps.products.models import ModelPricing, ProductDefinition, ProductUser, WorkspaceProduct
from apps.products.services import ProductInstallationService, product_enabled_model_ids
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
    monkeypatch.setitem(_authenticate.__globals__["GATEWAY"], "require_auth", True)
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
    monkeypatch.setitem(_authenticate.__globals__["GATEWAY"], "require_auth", True)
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
    assert api_key.key_type == "external_user"
    assert api_key.visibility == "user_visible"


@pytest.mark.django_db(transaction=True)
def test_internal_product_user_api_key_is_lazy_unique_and_internal():
    user = User.objects.create_user(username="internal-key-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)

    first = ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=context.workspace_product,
        account=user,
        source="test",
    )
    second = ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=context.workspace_product,
        account=user,
        source="test",
    )

    assert first.pk == second.pk
    assert first.product_user == context.product_user
    assert first.workspace_product == context.workspace_product
    assert first.key_type == "internal_product_user"
    assert first.visibility == "internal"
    assert "model_gateway.invoke" in first.scopes
    assert first.key_value == ""


@pytest.mark.django_db(transaction=True)
def test_workspace_product_api_key_list_hides_internal_keys():
    from gateway.api import api as _api  # noqa: F401

    from apps.products.api_workspace import list_my_workspace_product_api_keys

    user = User.objects.create_user(username="workspace-api-key-list-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    visible = ApiKey.objects.create(
        key_hash="visible-key-hash",
        key_prefix="visible",
        user=user,
        account=user,
        workspace_product=context.workspace_product,
        product_user=context.product_user,
        key_type="external_user",
        visibility="user_visible",
    )
    internal = ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=context.workspace_product,
        account=user,
        source="test",
    )

    response = list_my_workspace_product_api_keys.__wrapped__(
        SimpleNamespace(api_user=user),
        str(context.workspace_product.pk),
    )

    assert [item["id"] for item in response] == [str(visible.pk)]
    assert str(internal.pk) not in [item["id"] for item in response]


@pytest.mark.django_db(transaction=True)
def test_legacy_user_api_key_endpoints_hide_internal_keys_and_do_not_store_plaintext():
    from gateway.api import api as _api  # noqa: F401
    from gateway.api.user import create_my_key, delete_my_key, list_my_keys

    user = User.objects.create_user(username="legacy-api-key-list-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    internal = ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=context.workspace_product,
        account=user,
        source="test",
    )

    created = create_my_key.__wrapped__(SimpleNamespace(api_user=user), name="Legacy key")
    key = ApiKey.objects.get(pk=created["id"])
    listed = list_my_keys.__wrapped__(SimpleNamespace(api_user=user))

    assert created["raw_key"].startswith("sk-solo-")
    assert key.key_value == ""
    assert key.key_type == "external_user"
    assert key.visibility == "user_visible"
    assert [item["id"] for item in listed] == [str(key.pk)]

    delete_my_key.__wrapped__(SimpleNamespace(api_user=user), str(internal.pk))
    internal.refresh_from_db()
    assert internal.is_active is True


@pytest.mark.django_db(transaction=True)
def test_gateway_context_trusts_soloapi_headers_only_for_internal_keys():
    user = User.objects.create_user(username="internal-context-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    external_key = ApiKey.objects.create(
        key_hash="external-context-hash",
        key_prefix="external",
        user=user,
        account=user,
        workspace_product=context.workspace_product,
        product_user=context.product_user,
    )
    internal_key = ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=context.workspace_product,
        account=user,
        source="test",
    )
    request = RequestFactory().post(
        "/v1/chat/completions",
        HTTP_X_SOLOAPI_SOURCE="agent_runtime",
        HTTP_X_SOLOAPI_TASK_ID="task-123",
        HTTP_X_SOLOAPI_MODEL_PURPOSE="planner",
        HTTP_IDEMPOTENCY_KEY="run-1:planner",
    )

    external_context, external_error = _gateway_request_context(request, external_key)
    internal_context, internal_error = _gateway_request_context(request, internal_key)

    assert external_error is None
    assert external_context["source"] == "external"
    assert external_context["task_id"] == ""
    assert internal_error is None
    assert internal_context["source"] == "agent_runtime"
    assert internal_context["task_id"] == "task-123"
    assert internal_context["model_purpose"] == "planner"
    assert internal_context["idempotency_key"] == "run-1:planner"


@pytest.mark.django_db(transaction=True)
def test_product_model_access_modes_resolve_realtime_models():
    user = User.objects.create_user(username="model-policy-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    ModelPricing.objects.create(model_id="alpha", is_active=True)
    ModelPricing.objects.create(model_id="beta", is_active=True)
    VirtualModel.objects.create(model_id="solo.smart", is_active=True, expose_to_users=True)

    context.workspace_product.capability_settings = {
        "ai_gateway": {
            "model_access_mode": "inherit",
            "include_virtual_models": True,
            "enabled_model_ids": ["extra"],
            "disabled_model_ids": ["beta"],
        }
    }
    context.workspace_product.save(update_fields=["capability_settings", "updated_at"])

    assert product_enabled_model_ids(context.workspace_product) >= {"alpha", "solo.smart", "extra"}
    assert "beta" not in product_enabled_model_ids(context.workspace_product)

    context.workspace_product.capability_settings["ai_gateway"]["model_access_mode"] = "explicit"
    context.workspace_product.capability_settings["ai_gateway"]["enabled_model_ids"] = ["alpha"]
    context.workspace_product.save(update_fields=["capability_settings", "updated_at"])

    assert product_enabled_model_ids(context.workspace_product) == {"alpha"}


@pytest.mark.django_db(transaction=True)
def test_product_fallback_respects_strict_user_selection_and_records_metadata():
    user = User.objects.create_user(username="product-fallback-user", password="pw")
    context = ProductInstallationService.bootstrap_account(user)
    context.workspace_product.capability_settings = {
        "ai_gateway": {
            "model_access_mode": "explicit",
            "enabled_model_ids": ["solo.smart", "solo.fast"],
            "allow_fallback": True,
            "fallback_model_id": "solo.fast",
            "user_selection_strictness": "strict",
        }
    }
    context.workspace_product.save(update_fields=["capability_settings", "updated_at"])
    internal = ProductInstallationService.ensure_internal_product_user_api_key(
        workspace_product=context.workspace_product,
        account=user,
        source="test",
    )

    user_context = {"model_selection_source": "user"}
    step_context = {"model_selection_source": "agent_step"}

    assert _product_fallback_model(internal, "solo.smart", user_context, "provider_unavailable") == ""
    assert _product_fallback_model(internal, "solo.smart", step_context, "provider_unavailable") == "solo.fast"

    _apply_product_fallback_context(
        step_context,
        failed_model="solo.smart",
        fallback_model="solo.fast",
        reason="provider_unavailable",
    )
    metadata = _with_gateway_metadata({}, internal, step_context)

    assert metadata["fallback_used"] is True
    assert metadata["fallback_reason"] == "provider_unavailable"
    assert metadata["fallback_from_model"] == "solo.smart"
    assert metadata["fallback_to_model"] == "solo.fast"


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
