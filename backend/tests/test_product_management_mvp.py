from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import Client
from django.utils import timezone
from gateway.api.deps import _store_token
from gateway.models import ApiKey, DeploymentIntegration, RequestLog
from ninja.errors import HttpError

from apps.billing.models import CreditPackage
from apps.billing.schemas import CreditPackageIn
from apps.databases.models import DatabaseService, ProductDatabase
from apps.databases.services import provisioning
from apps.databases.services.provisioning import CommandResult
from apps.payment.models import PaymentSettings
from apps.products.models import ModelPricing, ProductDeploymentBinding, ProductUser, WorkspaceProduct
from apps.products.schemas import (
    ProductBillingPatchIn,
    ProductCreateIn,
    ProductDeploymentBindingIn,
    ProductModelsPatchIn,
    ProductPaymentPatchIn,
    ProductUserAddIn,
    ProductUserPatchIn,
)
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.users.schemas import UserCreateIn
from apps.workspaces.models import Workspace, WorkspaceMember


def _workspace_with_member(username: str = "product-admin", role: str = "owner"):
    user = User.objects.create_user(username=username, password="pw")
    workspace = Workspace.objects.create(
        name=f"{username} workspace",
        slug=f"{username}-workspace",
        type="team",
        owner_account=user if role == "owner" else None,
    )
    WorkspaceMember.objects.create(workspace=workspace, account=user, role=role, status="active")
    return user, workspace


def _database_service(workspace: Workspace, user: User, *, status: str = "available") -> DatabaseService:
    return DatabaseService.objects.create(
        workspace=workspace,
        name="Local Docker PG",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        status=status,
        created_by=user,
    )


@pytest.mark.django_db(transaction=True)
def test_fullstack_product_create_requires_available_database_service_route():
    from gateway.api import api as _api  # noqa: F401

    user, workspace = _workspace_with_member("product-requires-db")
    _store_token("product-requires-db-token", str(user.pk))

    response = Client().post(
        f"/api/workspaces/{workspace.pk}/products",
        data=json.dumps({"name": "SoloPPT", "slug": "soloppt", "type": "app"}),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer product-requires-db-token",
    )

    assert response.status_code == 400
    assert "No available database service" in response.json()["detail"]


@pytest.mark.django_db(transaction=True)
def test_external_service_product_create_does_not_require_database_route():
    from gateway.api import api as _api  # noqa: F401

    user, workspace = _workspace_with_member("product-external-no-db")
    _store_token("product-external-no-db-token", str(user.pk))

    response = Client().post(
        f"/api/workspaces/{workspace.pk}/products",
        data=json.dumps(
            {
                "name": "Dify Writer",
                "slug": "dify-writer",
                "type": "api",
                "source": "external_service",
                "external_service": {
                    "service_type": "dify",
                    "url": "https://dify.example.com/v1/workflows/run",
                    "api_key": "secret",
                },
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer product-external-no-db-token",
    )

    assert response.status_code == 200
    payload = response.json()
    workspace_product = WorkspaceProduct.objects.get(pk=payload["id"])
    assert payload["product_database"] is None
    assert workspace_product.enabled_capabilities["database"] is False
    assert workspace_product.settings["product_mode"] == "external_service"
    assert workspace_product.settings["external_service"]["service_type"] == "dify"


@pytest.mark.django_db(transaction=True)
def test_product_create_generates_draft_product_and_real_product_database(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.products.api_workspace import create_workspace_product

    user, workspace = _workspace_with_member("product-create-db")
    _database_service(workspace, user)
    commands: list[list[str]] = []

    def fake_run_local(command, *, timeout=60):
        commands.append(command)
        return CommandResult(stdout="ok")

    monkeypatch.setattr(provisioning, "_run_local", fake_run_local)
    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(
            name="SoloPPT",
            slug="soloppt",
            type="app",
            description="PPT product",
            source="fullstack_app",
        ),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    product_database = ProductDatabase.objects.get(workspace_product=workspace_product)

    assert workspace_product.status == "draft"
    assert workspace_product.product_definition.status == "active"
    assert workspace_product.product_definition.description == "PPT product"
    assert workspace_product.enabled_capabilities["database"] is True
    assert workspace_product.settings["product_mode"] == "fullstack_app"
    assert workspace_product.settings["github"]["repository_url"].endswith("/soloppt")
    assert workspace_product.settings["development_environment"]["ssh_command"] == "ssh soloapi-dev-soloppt"
    assert workspace_product.settings["development_environment"]["codex_command"].endswith("&& codex'")
    assert response["product_database"]["status"] == "available"
    assert response["resources"]["deployment_binding_count"] == 1
    assert product_database.status == "available"
    dev_binding = ProductDeploymentBinding.objects.get(workspace_product=workspace_product, environment="dev")
    assert dev_binding.status == "healthy"
    assert dev_binding.metadata["vscode_url"].startswith("vscode://")
    assert DeploymentIntegration.objects.filter(provider="ssh", environment="dev", status="healthy").exists()
    assert any(command[:3] == ["docker", "volume", "create"] for command in commands)


@pytest.mark.django_db(transaction=True)
def test_product_create_keeps_product_when_selected_database_provisioning_fails(monkeypatch):
    from apps.products.api_workspace import create_workspace_product

    user, workspace = _workspace_with_member("product-db-fails")
    service = _database_service(workspace, user)

    def fail_local(command, *, timeout=60):
        raise provisioning.ProvisioningError("docker unavailable")

    monkeypatch.setattr(provisioning, "_run_local", fail_local)
    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(name="Broken App", slug="broken-app", type="app", database_service_id=str(service.pk)),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    product_database = ProductDatabase.objects.get(workspace_product=workspace_product)

    assert workspace_product.status == "draft"
    assert product_database.status == "failed"
    assert response["warnings"] == ["docker unavailable"]
    assert response["product_database"]["provisioning_error"] == "docker unavailable"


@pytest.mark.django_db(transaction=True)
def test_product_list_allows_workspace_viewer_read_only(monkeypatch):
    from apps.products.api_workspace import create_workspace_product, list_workspace_products

    owner, workspace = _workspace_with_member("product-owner")
    viewer = User.objects.create_user(username="product-viewer", password="pw")
    WorkspaceMember.objects.create(workspace=workspace, account=viewer, role="viewer", status="active")
    service = _database_service(workspace, owner)
    monkeypatch.setattr(provisioning, "_run_local", lambda command, timeout=60: CommandResult(stdout="ok"))
    create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=owner),
        str(workspace.pk),
        ProductCreateIn(name="Viewer App", slug="viewer-app", type="app", database_service_id=str(service.pk)),
    )

    response = list_workspace_products.__wrapped__(SimpleNamespace(api_user=viewer), str(workspace.pk))

    viewer_app = next(item for item in response if item["slug"] == "viewer-app")
    assert viewer_app["name"] == "Viewer App"
    assert viewer_app["database_status"] == "available"
    assert any(item["slug"] == "tokenrouter" and item["status"] == "not_installed" for item in response)


@pytest.mark.django_db(transaction=True)
def test_product_deployment_binding_creates_record_without_remote_deploy(monkeypatch):
    from apps.products.api_workspace import create_product_deployment_binding, create_workspace_product

    user, workspace = _workspace_with_member("product-deploy-binding")
    service = _database_service(workspace, user)
    integration = DeploymentIntegration.objects.create(provider="ssh", name="Staging Server", status="healthy")
    monkeypatch.setattr(provisioning, "_run_local", lambda command, timeout=60: CommandResult(stdout="ok"))
    product_response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(name="Deploy App", slug="deploy-app", type="app", database_service_id=str(service.pk)),
    )

    response = create_product_deployment_binding.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        product_response["id"],
        ProductDeploymentBindingIn(
            deployment_integration_id=str(integration.pk),
            environment="staging",
            component_type="backend",
            name="API",
            url="https://api.example.com",
            status="healthy",
        ),
    )

    assert response["deployment_integration"]["name"] == "Staging Server"
    assert response["environment"] == "staging"
    assert (
        ProductDeploymentBinding.objects.filter(
            workspace=workspace,
            workspace_product_id=product_response["id"],
            environment="staging",
        ).count()
        == 1
    )


@pytest.mark.django_db(transaction=True)
def test_builtin_tokenrouter_enable_and_console_summary():
    from apps.products.api_workspace import (
        enable_tokenrouter_product,
        get_workspace_product_console,
        list_builtin_products,
        list_workspace_product_users,
        update_workspace_product_user,
    )

    user, workspace = _workspace_with_member("builtin-tokenrouter")

    products = list_builtin_products.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    assert products[0]["slug"] == "tokenrouter"
    assert products[0]["installed"] is False

    enabled = enable_tokenrouter_product.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    workspace_product = WorkspaceProduct.objects.get(pk=enabled["workspace_product_id"])
    product_user = ProductUser.objects.get(workspace_product=workspace_product, account=user)
    ApiKey.objects.create(
        key_hash="builtin-tokenrouter-hash",
        key_prefix="builtin",
        name="TokenRouter key",
        user=user,
        account=user,
        workspace_product=workspace_product,
        product_user=product_user,
    )
    RequestLog.objects.create(
        request_id="builtin-tokenrouter-request",
        user=user,
        account=user,
        workspace_product=workspace_product,
        product_user=product_user,
        model="gpt-4o-mini",
        status_code=200,
        input_tokens=10,
        output_tokens=20,
        total_cost_usd=Decimal("0.01000000"),
        revenue_amount_usd=Decimal("0.02000000"),
        gross_profit_usd=Decimal("0.01000000"),
        charged_credits=Decimal("2.000000"),
        created_at=timezone.now(),
    )
    ModelPricing.objects.create(model_id="gpt-4o-mini", display_name="GPT 4o mini", is_active=True)
    CreditPackage.objects.create(
        name="Starter",
        package_type="credit",
        price_amount=Decimal("9.90"),
        credit_amount=Decimal("100"),
        is_active=True,
    )
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.save(update_fields=["mbd_enabled", "updated_at"])

    console = get_workspace_product_console.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
    )

    assert console["is_tokenrouter"] is True
    assert console["usage"]["last_30d"]["requests"] == 1
    assert console["usage"]["top_models_30d"][0]["model"] == "gpt-4o-mini"
    assert console["users"]["active"] == 1
    assert console["api_keys"]["active"] == 1
    assert console["models"]["active_model_count"] == 1
    assert console["payment"]["enabled_providers"] == ["mbd"]
    assert console["packages"]["active_package_count"] == 1

    users = list_workspace_product_users.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
    )
    assert users[0]["requests_30d"] == 1
    assert users[0]["api_key_count"] == 1

    updated_user = update_workspace_product_user.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        users[0]["id"],
        ProductUserPatchIn(status="disabled"),
    )
    assert updated_user["status"] == "disabled"


@pytest.mark.django_db(transaction=True)
def test_builtin_tokenrouter_appears_in_product_list_before_enable():
    from apps.products.api_workspace import enable_tokenrouter_product, list_workspace_products

    user, workspace = _workspace_with_member("builtin-tokenrouter-list")

    products = list_workspace_products.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    placeholder = next(item for item in products if item["slug"] == "tokenrouter")
    assert placeholder["builtin"] is True
    assert placeholder["installed"] is False
    assert placeholder["status"] == "not_installed"
    assert placeholder["workspace_product_id"] is None

    enabled = enable_tokenrouter_product.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    products = list_workspace_products.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    installed = next(item for item in products if item["slug"] == "tokenrouter")
    assert installed["installed"] is True
    assert installed["id"] == enabled["workspace_product_id"]


@pytest.mark.django_db(transaction=True)
def test_product_level_models_payment_packages_and_users():
    from apps.products.api_workspace import (
        add_workspace_product_user,
        create_workspace_product_package,
        enable_tokenrouter_product,
        get_workspace_product_payment,
        list_workspace_product_models,
        list_workspace_product_user_candidates,
        update_workspace_product_models,
        update_workspace_product_package_settings,
        update_workspace_product_payment,
    )

    user, workspace = _workspace_with_member("product-config-owner")
    member = User.objects.create_user(
        username="product-config-member",
        email="product-config-member@example.com",
        password="pw",
    )
    admin_member = User.objects.create_user(
        username="product-config-admin-member",
        email="product-config-admin-member@example.com",
        password="pw",
        role="admin",
        is_staff=True,
        is_superuser=True,
    )
    enabled = enable_tokenrouter_product.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    workspace_product = WorkspaceProduct.objects.get(pk=enabled["workspace_product_id"])
    ModelPricing.objects.create(model_id="alpha-model", display_name="Alpha", is_active=True)
    ModelPricing.objects.create(model_id="beta-model", display_name="Beta", is_active=True)
    platform_package = CreditPackage.objects.create(
        name="Platform Starter",
        package_type="credit",
        price_amount=Decimal("9.90"),
        credit_amount=Decimal("100"),
        is_active=True,
    )
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "key"
    settings.save(update_fields=["mbd_enabled", "mbd_app_id", "mbd_app_key", "updated_at"])

    models = list_workspace_product_models.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
    )
    assert {item["model_id"]: item["product_enabled"] for item in models["models"]} == {
        "alpha-model": True,
        "beta-model": True,
    }

    models = update_workspace_product_models.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductModelsPatchIn(
            inherit_platform_models=True,
            include_virtual_models=True,
            enabled_model_ids=[],
            disabled_model_ids=["beta-model"],
        ),
    )
    assert next(item for item in models["models"] if item["model_id"] == "alpha-model")["product_enabled"] is True
    assert next(item for item in models["models"] if item["model_id"] == "beta-model")["product_enabled"] is False

    payment = get_workspace_product_payment.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
    )
    assert payment["enabled_providers"] == ["wx", "alipay"]
    assert payment["platform_payment_providers"] == [
        {
            "key": "wx",
            "label": "微信支付",
            "source": "MBD Pay / 微信支付",
            "system_enabled": True,
            "available": True,
            "product_enabled": True,
        },
        {
            "key": "alipay",
            "label": "支付宝",
            "source": "MBD Pay / 支付宝",
            "system_enabled": True,
            "available": True,
            "product_enabled": True,
        },
    ]

    payment = update_workspace_product_payment.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductPaymentPatchIn(
            inherit_platform_payment=True,
            enabled_payment_providers=[],
            disabled_payment_providers=["wx"],
        ),
    )
    assert payment["enabled_providers"] == ["alipay"]

    package = create_workspace_product_package.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        CreditPackageIn(
            name="Product Starter",
            package_type="credit",
            price_amount="19.90",
            credit_amount="300",
            is_active=True,
        ),
    )
    assert package["source"] == "product"
    assert package["workspace_product_id"] == str(workspace_product.pk)

    packages = update_workspace_product_package_settings.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductBillingPatchIn(
            inherit_platform_packages=True,
            enabled_platform_package_ids=[],
            disabled_platform_package_ids=[str(platform_package.pk)],
        ),
    )
    platform_item = next(item for item in packages["packages"] if item["id"] == str(platform_package.pk))
    product_item = next(item for item in packages["packages"] if item["id"] == package["id"])
    assert platform_item["product_enabled"] is False
    assert product_item["source"] == "product"
    assert product_item["product_enabled"] is True

    candidates = list_workspace_product_user_candidates.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
    )
    assert any(candidate["id"] == str(member.pk) for candidate in candidates)
    assert all(candidate["id"] != str(admin_member.pk) for candidate in candidates)

    product_user = add_workspace_product_user.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductUserAddIn(account_id=str(member.pk)),
    )
    assert product_user["account_id"] == str(member.pk)
    assert product_user["status"] == "active"

    created_product_user = add_workspace_product_user.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductUserAddIn(email="new-product-user@example.com", display_name="New Product User"),
    )
    created_account = User.objects.get(email="new-product-user@example.com")
    assert created_product_user["account_id"] == str(created_account.pk)
    assert created_product_user["account_role"] == "user"
    assert created_account.has_usable_password() is False

    with pytest.raises(HttpError):
        add_workspace_product_user.__wrapped__(
            SimpleNamespace(api_user=user),
            str(workspace.pk),
            str(workspace_product.pk),
            ProductUserAddIn(account_id=str(admin_member.pk)),
        )


@pytest.mark.django_db(transaction=True)
def test_admin_create_user_defaults_to_tokenrouter_product():
    from apps.users.api_admin import create_user

    admin = User.objects.create_user(username="creator-admin", password="pw", role="admin")
    created = create_user.__wrapped__(
        SimpleNamespace(api_user=admin),
        UserCreateIn(
            username="created-tokenrouter-user",
            password="pw",
            email="created-tokenrouter-user@example.com",
            role="user",
        ),
    )

    user = User.objects.get(pk=created["id"])
    context = ProductInstallationService.bootstrap_account(user)

    assert context.workspace_product.product_definition.slug == "tokenrouter"
    assert ProductUser.objects.filter(
        account=user, workspace_product=context.workspace_product, status="active"
    ).exists()
