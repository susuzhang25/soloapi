from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from django.test import Client
from gateway.api.deps import _store_token
from gateway.models import DeploymentIntegration

from apps.databases.models import DatabaseService, ProductDatabase
from apps.databases.services import provisioning
from apps.databases.services.provisioning import CommandResult
from apps.products.models import ProductDeploymentBinding, WorkspaceProduct
from apps.products.schemas import ProductCreateIn, ProductDeploymentBindingIn
from apps.users.models import User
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
def test_product_create_requires_selected_database_service_route():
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
    assert "database_service_id" in response.json()["detail"]


@pytest.mark.django_db(transaction=True)
def test_product_create_generates_draft_product_and_real_product_database(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.products.api_workspace import create_workspace_product

    user, workspace = _workspace_with_member("product-create-db")
    service = _database_service(workspace, user)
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
            database_service_id=str(service.pk),
        ),
    )

    workspace_product = WorkspaceProduct.objects.get(pk=response["id"])
    product_database = ProductDatabase.objects.get(workspace_product=workspace_product)

    assert workspace_product.status == "draft"
    assert workspace_product.product_definition.status == "active"
    assert workspace_product.product_definition.description == "PPT product"
    assert workspace_product.enabled_capabilities["database"] is True
    assert response["product_database"]["status"] == "available"
    assert product_database.status == "available"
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

    assert len(response) == 1
    assert response[0]["name"] == "Viewer App"
    assert response[0]["database_status"] == "available"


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
            workspace=workspace, workspace_product_id=product_response["id"]
        ).count()
        == 1
    )
