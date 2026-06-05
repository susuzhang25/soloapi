from __future__ import annotations

import json
import zipfile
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
from apps.products import fullstack
from apps.products.models import ModelPricing, ProductDeploymentBinding, ProductDomain, ProductUser, WorkspaceProduct
from apps.products.schemas import (
    ProductBillingPatchIn,
    ProductCreateIn,
    ProductDeploymentBindingIn,
    ProductDomainCreateIn,
    ProductModelsPatchIn,
    ProductPaymentPatchIn,
    ProductUserAddIn,
    ProductUserBalanceAdjustIn,
    ProductUserPasswordResetIn,
    ProductUserPatchIn,
)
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
def test_admin_role_cannot_list_products_in_unjoined_workspace():
    from gateway.api import api as _api  # noqa: F401

    from apps.products.api_workspace import list_workspace_products

    admin = User.objects.create_user(username="product-unjoined-admin", password="pw", role="admin")
    other_user, other_workspace = _workspace_with_member("product-unjoined-owner")

    with pytest.raises(HttpError) as exc:
        list_workspace_products.__wrapped__(SimpleNamespace(api_user=admin), str(other_workspace.pk))

    assert exc.value.status_code == 403
    assert WorkspaceMember.objects.filter(workspace=other_workspace, account=other_user, status="active").exists()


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
    assert dev_binding.status == "unknown"
    assert dev_binding.metadata["vscode_url"].startswith("vscode://")
    assert "No SSH deployment integration found" in response["warnings"][-1]
    assert DeploymentIntegration.objects.filter(provider="ssh", environment="dev", status="unknown").exists()
    assert any(command[:3] == ["docker", "volume", "create"] for command in commands)


@pytest.mark.django_db(transaction=True)
def test_gateway_product_create_uses_tokenrouter_template_without_runtime_data():
    from apps.products.api_workspace import create_workspace_product

    user, workspace = _workspace_with_member("gateway-product-create")
    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(
            name="网关中文站",
            slug="gateway-cn",
            type="router",
            description="Chinese gateway",
            source="gateway",
        ),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    definition = workspace_product.product_definition

    assert workspace_product.status == "active"
    assert workspace_product.install_source == "workspace_admin"
    assert workspace_product.settings["product_mode"] == "gateway_product"
    assert workspace_product.settings["gateway_template"]["slug"] == "tokenrouter"
    assert definition.slug == "gateway-cn"
    assert definition.name == "网关中文站"
    assert definition.type == "router"
    assert definition.is_official is False
    assert definition.installable is False
    assert definition.default_capabilities["ai_gateway"] is True
    assert definition.default_capabilities["api_management"] is True
    assert definition.default_capabilities["payment"] is False
    assert workspace_product.enabled_capabilities == definition.default_capabilities
    assert not ProductUser.objects.filter(workspace_product=workspace_product).exists()
    domain = ProductDomain.objects.get(workspace_product=workspace_product, domain_type="platform_subdomain")
    assert domain.domain == f"gateway-cn-{workspace_product.id.hex[:8]}.soloapi.cloud"
    assert domain.status == "active"
    assert domain.is_primary is True
    assert response["builtin"] is False


@pytest.mark.django_db(transaction=True)
def test_cloudflare_fullstack_product_create_provisions_d1_r2_without_ssh_upload(monkeypatch):
    from apps.products.api_workspace import create_workspace_product

    user, workspace = _workspace_with_member("product-cloudflare-fullstack")
    cloudflare = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="Cloudflare",
        environment="shared",
        public_config={"account_id": "acc_123"},
        secret_config={"api_token": "cf-token"},
        status="healthy",
    )
    DeploymentIntegration.objects.create(
        provider="ssh",
        name="Dev Server",
        environment="dev",
        public_config={"host": "dev.example.com", "port": 2222, "username": "deploy"},
        status="healthy",
    )
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="Cloudflare D1",
        service_type="cloudflare_d1",
        source_type="cloudflare",
        provisioning_mode="cloudflare_d1",
        integration=cloudflare,
        status="available",
        created_by=user,
    )
    cloudflare_requests = []
    r2_buckets = []
    uploads = []

    def fake_cloudflare(token, method, path, body=None):
        cloudflare_requests.append((token, method, path, body))
        return {"success": True, "result": {"uuid": "d1_uuid"}}

    def fake_ensure_r2_bucket(api_token, account_id, bucket):
        r2_buckets.append((api_token, account_id, bucket))

    def fake_server_upload_file(integration, file_path, directory):
        uploads.append((integration, file_path.name, directory, file_path.exists()))
        return f"{directory}/{file_path.name}"

    monkeypatch.setattr(provisioning, "_cloudflare_api_request", fake_cloudflare)
    monkeypatch.setattr(fullstack, "ensure_r2_bucket", fake_ensure_r2_bucket)
    monkeypatch.setattr(fullstack, "server_upload_file", fake_server_upload_file)

    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(
            name="Cloud App",
            slug="cloud-app",
            type="app",
            source="fullstack_app",
            fullstack_platform="cloudflare",
            database_service_id=str(service.pk),
        ),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    product_database = ProductDatabase.objects.get(workspace_product=workspace_product)
    dev_binding = ProductDeploymentBinding.objects.get(workspace_product=workspace_product, environment="dev")

    assert product_database.external_database_id == "d1_uuid"
    assert cloudflare_requests == [("cf-token", "POST", "/accounts/acc_123/d1/database", {"name": product_database.name})]
    assert r2_buckets == [("cf-token", "acc_123", f"soloapi-{workspace.slug}-cloud-app")]
    assert uploads == []
    assert response["warnings"] == []
    assert response["resources"]["deployment_binding_count"] == 1
    assert workspace_product.settings["fullstack_platform"] == "cloudflare"
    assert workspace_product.settings["r2"]["bucket"] == f"soloapi-{workspace.slug}-cloud-app"
    assert workspace_product.settings["starter_package"]["package_type"] == "docs_env_only"
    assert dev_binding.status == "healthy"
    assert dev_binding.component_type == "worker"
    assert dev_binding.metadata["starter_package"]["package_type"] == "docs_env_only"


@pytest.mark.django_db(transaction=True)
def test_server_fullstack_product_uploads_docs_env_package_to_ssh(monkeypatch):
    from apps.products.api_workspace import create_workspace_product

    user, workspace = _workspace_with_member("product-server-fullstack")
    service = _database_service(workspace, user)
    ssh = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Dev Server",
        environment="dev",
        public_config={"host": "dev.example.com", "port": 2222, "username": "deploy"},
        status="healthy",
    )
    package_files = []
    uploads = []

    monkeypatch.setattr(provisioning, "_run_local", lambda command, timeout=60: CommandResult(stdout="ok"))

    def fake_server_upload_file(integration, file_path, directory):
        uploads.append((integration, file_path.name, directory))
        with zipfile.ZipFile(file_path) as archive:
            package_files.extend(archive.namelist())
        return f"{directory}/{file_path.name}"

    monkeypatch.setattr(fullstack, "server_upload_file", fake_server_upload_file)

    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(
            name="Server App",
            slug="server-app",
            type="app",
            source="fullstack_app",
            fullstack_platform="server",
            database_service_id=str(service.pk),
        ),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    dev_binding = ProductDeploymentBinding.objects.get(workspace_product=workspace_product, environment="dev")

    assert uploads and uploads[0][0] == ssh
    assert set(package_files) == {"soloapi-manifest.json", ".env.example", "README.md"}
    assert workspace_product.settings["fullstack_platform"] == "server"
    assert workspace_product.settings["starter_package"]["package_type"] == "docs_env_only"
    assert workspace_product.settings["development_environment"]["package_remote_path"].endswith("-starter.zip")
    assert dev_binding.status == "healthy"
    assert dev_binding.metadata["ssh_upload"]["remote_path"].endswith("-starter.zip")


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
def test_product_subdomain_allows_www_on_external_base_domain_and_auto_generates_platform_prefix():
    from apps.products.api_workspace import create_workspace_product_domain, enable_tokenrouter_product

    user, workspace = _workspace_with_member("product-domain-owner")
    enabled = enable_tokenrouter_product.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    workspace_product = WorkspaceProduct.objects.get(pk=enabled["workspace_product_id"])

    external_domain = create_workspace_product_domain.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductDomainCreateIn(
            domain_type="managed_domain",
            subdomain_prefix="www",
            base_domain="jiuge.ai",
            is_primary=False,
        ),
    )

    assert external_domain["domain"] == "www.jiuge.ai"
    assert external_domain["domain_type"] == "managed_domain"
    assert external_domain["status"] == "active"

    expected_suffix = workspace_product.id.hex[:8]
    platform_domain = ProductDomain.objects.get(
        workspace_product=workspace_product,
        domain_type="platform_subdomain",
    )
    assert platform_domain.domain == f"tokenrouter-{expected_suffix}.soloapi.cloud"
    assert platform_domain.status == "active"

    with pytest.raises(HttpError, match="Platform subdomains are allocated automatically"):
        create_workspace_product_domain.__wrapped__(
            SimpleNamespace(api_user=user),
            str(workspace.pk),
            str(workspace_product.pk),
            ProductDomainCreateIn(
                domain_type="platform_subdomain",
                subdomain_prefix="www",
                base_domain="soloapi.cloud",
                is_primary=False,
            ),
        )


@pytest.mark.django_db(transaction=True)
def test_managed_product_domain_syncs_dns_with_selected_provider(monkeypatch):
    from apps.products.api_workspace import create_workspace_product_domain, enable_tokenrouter_product

    calls = []

    def fake_upsert(integration, *, zone_name, record_name, target):
        calls.append(
            {
                "integration_id": str(integration.pk),
                "zone_name": zone_name,
                "record_name": record_name,
                "target": target,
            }
        )
        return {"provider": integration.provider, "action": "created"}

    monkeypatch.setattr("apps.products.api_workspace.upsert_managed_domain_cname_record", fake_upsert)
    user, workspace = _workspace_with_member("product-domain-dns-owner")
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="Cloudflare DNS",
        public_config={"account_id": "acc_1"},
        secret_config={"api_token": "token"},
        status="healthy",
    )
    enabled = enable_tokenrouter_product.__wrapped__(SimpleNamespace(api_user=user), str(workspace.pk))
    workspace_product = WorkspaceProduct.objects.get(pk=enabled["workspace_product_id"])

    domain = create_workspace_product_domain.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductDomainCreateIn(
            domain_type="managed_domain",
            subdomain_prefix="www",
            base_domain="jiuge.ai",
            deployment_integration_id=str(integration.pk),
            is_primary=False,
        ),
    )

    assert domain["domain"] == "www.jiuge.ai"
    assert domain["dns_provider"] == "cloudflare"
    assert domain["deployment_integration_id"] == str(integration.pk)
    assert calls == [
        {
            "integration_id": str(integration.pk),
            "zone_name": "jiuge.ai",
            "record_name": "www.jiuge.ai",
            "target": "tokenrouter.soloapi.cloud",
        }
    ]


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
            "currency": "CNY",
            "system_enabled": True,
            "available": True,
            "product_enabled": True,
        },
        {
            "key": "alipay",
            "label": "支付宝",
            "source": "MBD Pay / 支付宝",
            "currency": "CNY",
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
            payment_provider="alipay",
            credit_amount="300",
            is_active=True,
        ),
    )
    assert package["source"] == "product"
    assert package["workspace_product_id"] == str(workspace_product.pk)
    assert package["payment_provider"] == "alipay"
    assert package["price_currency"] == "CNY"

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
def test_product_admin_can_reset_product_user_password_adjust_balance_and_user_sees_product_package():
    from apps.billing.api_user import get_billing_catalog
    from apps.products.api_workspace import (
        add_workspace_product_user,
        adjust_workspace_product_user_balance,
        create_workspace_product_package,
        enable_tokenrouter_product,
        reset_workspace_product_user_password,
    )

    owner, workspace = _workspace_with_member("product-user-admin-tools")
    enabled = enable_tokenrouter_product.__wrapped__(SimpleNamespace(api_user=owner), str(workspace.pk))
    workspace_product = WorkspaceProduct.objects.get(pk=enabled["workspace_product_id"])
    settings = PaymentSettings.load()
    settings.mbd_enabled = True
    settings.mbd_app_id = "app"
    settings.mbd_app_key = "key"
    settings.save(update_fields=["mbd_enabled", "mbd_app_id", "mbd_app_key", "updated_at"])

    package = create_workspace_product_package.__wrapped__(
        SimpleNamespace(api_user=owner),
        str(workspace.pk),
        str(workspace_product.pk),
        CreditPackageIn(
            name="Product User Starter",
            package_type="credit",
            price_amount="29.90",
            payment_provider="alipay",
            credit_amount="500",
            is_active=True,
        ),
    )
    product_user_payload = add_workspace_product_user.__wrapped__(
        SimpleNamespace(api_user=owner),
        str(workspace.pk),
        str(workspace_product.pk),
        ProductUserAddIn(email="managed-product-user@example.com", display_name="Managed Product User"),
    )
    product_user = ProductUser.objects.select_related("account").get(pk=product_user_payload["id"])

    assert product_user.account.has_usable_password() is False

    reset_workspace_product_user_password.__wrapped__(
        SimpleNamespace(api_user=owner),
        str(workspace.pk),
        str(workspace_product.pk),
        str(product_user.pk),
        ProductUserPasswordResetIn(new_password="new-admin-pass"),
    )
    product_user.account.refresh_from_db()
    assert product_user.account.check_password("new-admin-pass") is True

    adjusted = adjust_workspace_product_user_balance.__wrapped__(
        SimpleNamespace(api_user=owner),
        str(workspace.pk),
        str(workspace_product.pk),
        str(product_user.pk),
        ProductUserBalanceAdjustIn(amount="125.5", description="manual top up", reference_id="manual-1"),
    )

    assert Decimal(adjusted["balance"]) == Decimal("125.5")
    catalog = get_billing_catalog.__wrapped__(SimpleNamespace(api_user=product_user.account))
    visible_package = next(item for item in catalog["credit_packs"] if item["id"] == package["id"])
    assert visible_package["workspace_product_id"] == str(workspace_product.pk)
    assert visible_package["payment_provider"] == "alipay"
    assert visible_package["price_currency"] == "CNY"


@pytest.mark.django_db(transaction=True)
def test_admin_create_user_does_not_create_user_workspace_or_product_context():
    from apps.users.api_admin import create_user
    from apps.workspaces.models import AccountDefaultWorkspace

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

    assert not AccountDefaultWorkspace.objects.filter(account=user).exists()
    assert not ProductUser.objects.filter(account=user).exists()
