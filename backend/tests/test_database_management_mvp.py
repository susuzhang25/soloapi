from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from django.test import Client
from gateway.api.deps import _store_token
from gateway.models import DeploymentIntegration

from apps.databases.models import DatabaseService, ProductDatabase
from apps.databases.services import provisioning
from apps.databases.services.provisioning import CommandResult, create_product_database
from apps.products.models import ProductDefinition, WorkspaceProduct
from apps.users.models import User
from apps.workspaces.models import Workspace, WorkspaceMember


def _workspace_with_admin(username: str = "db-admin"):
    user = User.objects.create_user(username=username, password="pw")
    workspace = Workspace.objects.create(
        name=f"{username} workspace", slug=f"{username}-workspace", type="team", owner_account=user
    )
    WorkspaceMember.objects.create(workspace=workspace, account=user, role="owner", status="active")
    return user, workspace


def _workspace_product(workspace: Workspace, slug: str = "solo-ppt") -> WorkspaceProduct:
    definition = ProductDefinition.objects.create(
        publisher_workspace=workspace,
        slug=slug,
        name="SoloPPT",
        type="app",
        status="active",
        visibility="workspace",
    )
    return WorkspaceProduct.objects.create(
        workspace=workspace,
        product_definition=definition,
        instance_name="SoloPPT",
        status="active",
        install_source="workspace_admin",
    )


@pytest.mark.django_db(transaction=True)
def test_database_service_default_is_unique_per_workspace():
    user, workspace = _workspace_with_admin("default-db-admin")
    first = DatabaseService.objects.create(
        workspace=workspace,
        name="First",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        is_default=True,
        created_by=user,
    )
    DatabaseService.objects.filter(workspace=workspace, is_default=True).update(is_default=False)
    second = DatabaseService.objects.create(
        workspace=workspace,
        name="Second",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        is_default=True,
        created_by=user,
    )

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.is_default is False
    assert second.is_default is True


@pytest.mark.django_db(transaction=True)
def test_database_workspace_list_bootstraps_default_workspace():
    from gateway.api import api as _api  # noqa: F401

    from apps.databases import api_workspace
    from apps.workspaces.models import AccountDefaultWorkspace

    user = User.objects.create_user(username="db-workspace-bootstrap", password="pw")

    response = api_workspace.list_my_workspaces.__wrapped__(SimpleNamespace(api_user=user))

    assert len(response) == 1
    assert response[0]["role"] == "owner"
    assert AccountDefaultWorkspace.objects.filter(account=user).exists()
    assert WorkspaceMember.objects.filter(account=user, role="owner", status="active").exists()


@pytest.mark.django_db(transaction=True)
def test_database_workspace_list_limits_admin_role_to_memberships():
    from gateway.api import api as _api  # noqa: F401

    from apps.databases import api_workspace

    admin = User.objects.create_user(username="workspace-list-admin", password="pw", role="admin")
    other_user = User.objects.create_user(username="workspace-list-other", password="pw")
    other_workspace = Workspace.objects.create(
        name="Other Workspace",
        slug="workspace-list-other",
        type="team",
        owner_account=other_user,
    )
    WorkspaceMember.objects.create(
        workspace=other_workspace,
        account=other_user,
        role="owner",
        status="active",
    )

    response = api_workspace.list_my_workspaces.__wrapped__(SimpleNamespace(api_user=admin))

    assert len(response) == 1
    assert response[0]["name"] == "workspace-list-admin's Workspace"
    assert response[0]["role"] == "owner"
    assert response[0]["id"] != str(other_workspace.pk)


@pytest.mark.django_db(transaction=True)
def test_postgresql_isolated_container_provisioning_uses_local_docker(monkeypatch):
    user, workspace = _workspace_with_admin("isolated-db-admin")
    workspace_product = _workspace_product(workspace)
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="Local Docker PG",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        docker_config={"host_port": "15440"},
        status="available",
        created_by=user,
    )
    commands: list[list[str]] = []

    def fake_run_local(command, *, timeout=60):
        commands.append(command)
        return CommandResult(stdout="ok")

    monkeypatch.setattr(provisioning, "_run_local", fake_run_local)
    product_database = create_product_database(workspace_product=workspace_product, service=service, account=user)

    assert product_database.status == "available"
    assert product_database.container_name.startswith("soloapi-")
    assert product_database.volume_name.endswith("-data")
    assert product_database.connection_preview["password"].startswith("****")
    assert product_database.secret_config["password"]
    assert any(command[:3] == ["docker", "volume", "create"] for command in commands)
    assert any(command[:2] == ["docker", "run"] and "postgres:16" in command for command in commands)
    assert any(command[:3] == ["docker", "exec", product_database.container_name] for command in commands)


@pytest.mark.django_db(transaction=True)
def test_postgresql_shared_container_over_ssh_uses_ssh_integration(monkeypatch):
    user, workspace = _workspace_with_admin("ssh-db-admin")
    workspace_product = _workspace_product(workspace)
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Server",
        public_config={"host": "db.example.com", "port": 22, "username": "root"},
        status="healthy",
    )
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="Remote Docker PG",
        service_type="postgresql",
        source_type="ssh_docker",
        provisioning_mode="shared_container_database",
        integration=integration,
        docker_config={"shared_container_name": "shared-postgres"},
        status="available",
        created_by=user,
    )
    calls = []

    def fake_run_ssh(received_integration, command, *, timeout=60):
        calls.append((received_integration, command))
        return CommandResult(stdout="ok")

    monkeypatch.setattr(provisioning, "_run_ssh", fake_run_ssh)
    product_database = create_product_database(workspace_product=workspace_product, service=service, account=user)

    assert product_database.status == "available"
    assert product_database.container_name == "shared-postgres"
    assert calls
    assert all(call[0] == integration for call in calls)
    assert any(command[:3] == ["docker", "exec", "shared-postgres"] for _, command in calls)


@pytest.mark.django_db(transaction=True)
def test_cloudflare_d1_provisioning_calls_create_database(monkeypatch):
    user, workspace = _workspace_with_admin("d1-db-admin")
    workspace_product = _workspace_product(workspace)
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="Cloudflare",
        public_config={"account_id": "acc_123"},
        secret_config={"api_token": "cf-token"},
        status="healthy",
    )
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="D1",
        service_type="cloudflare_d1",
        source_type="cloudflare",
        provisioning_mode="cloudflare_d1",
        integration=integration,
        status="available",
        created_by=user,
    )
    requests = []

    def fake_cloudflare(token, method, path, body=None):
        requests.append((token, method, path, body))
        return {"success": True, "result": {"uuid": "d1_uuid"}}

    monkeypatch.setattr(provisioning, "_cloudflare_api_request", fake_cloudflare)
    product_database = create_product_database(workspace_product=workspace_product, service=service, account=user)

    assert product_database.status == "available"
    assert product_database.external_database_id == "d1_uuid"
    assert requests == [("cf-token", "POST", "/accounts/acc_123/d1/database", {"name": product_database.name})]


@pytest.mark.django_db(transaction=True)
def test_cloudflare_d1_service_create_ignores_docker_fields(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.databases import api_workspace

    user, workspace = _workspace_with_admin("d1-service-admin")
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="Cloudflare",
        public_config={"account_id": "acc_123"},
        secret_config={"api_token": "cf-token"},
        status="healthy",
    )

    def fake_check(service):
        service.status = "available"
        service.save(update_fields=["status", "updated_at"])
        return service

    monkeypatch.setattr(api_workspace, "check_database_service", fake_check)
    response = api_workspace.create_database_service.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        api_workspace.DatabaseServiceIn(
            name="D1",
            service_type="cloudflare_d1",
            source_type="local_docker",
            provisioning_mode="isolated_container",
            integration_id=str(integration.pk),
            host="127.0.0.1",
            port=15432,
            docker_config={"image": "postgres:16", "host_port": "15432"},
            is_default=True,
        ),
    )
    service = DatabaseService.objects.get(pk=response["id"])

    assert response["source_type"] == "cloudflare"
    assert response["provisioning_mode"] == "cloudflare_d1"
    assert response["host"] == ""
    assert response["port"] is None
    assert response["docker_config"] == {}
    assert service.host == ""
    assert service.port is None
    assert service.docker_config == {}


@pytest.mark.django_db(transaction=True)
def test_database_service_create_route_accepts_json_body(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.databases import api_workspace

    user, workspace = _workspace_with_admin("d1-route-service-admin")
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name="Cloudflare",
        public_config={"account_id": "acc_123"},
        secret_config={"api_token": "cf-token"},
        status="healthy",
    )

    def fake_check(service):
        service.status = "available"
        service.save(update_fields=["status", "updated_at"])
        return service

    monkeypatch.setattr(api_workspace, "check_database_service", fake_check)
    _store_token("db-route-token", str(user.pk))
    response = Client().post(
        f"/api/workspaces/{workspace.pk}/database-services",
        data=json.dumps(
            {
                "name": "D1 Route",
                "service_type": "cloudflare_d1",
                "source_type": "local_docker",
                "provisioning_mode": "isolated_container",
                "integration_id": str(integration.pk),
                "host": "127.0.0.1",
                "port": 15432,
                "docker_config": {"image": "postgres:16"},
                "is_default": True,
            }
        ),
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer db-route-token",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["source_type"] == "cloudflare"
    assert payload["provisioning_mode"] == "cloudflare_d1"
    assert payload["host"] == ""
    assert payload["port"] is None
    assert payload["docker_config"] == {}


@pytest.mark.django_db(transaction=True)
def test_postgresql_service_create_defaults_endpoint_and_host_port(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.databases import api_workspace

    user, workspace = _workspace_with_admin("pg-service-defaults-admin")

    def fake_check(service):
        service.status = "available"
        service.save(update_fields=["status", "updated_at"])
        return service

    monkeypatch.setattr(api_workspace, "check_database_service", fake_check)
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name="Localhost SSH",
        public_config={"host": "localhost", "port": 22, "username": "dev"},
        status="healthy",
    )
    response = api_workspace.create_database_service.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        api_workspace.DatabaseServiceIn(
            name="SSH PG",
            service_type="postgresql",
            source_type="ssh_docker",
            provisioning_mode="isolated_container",
            integration_id=str(integration.id),
            docker_config={},
            is_default=True,
        ),
    )

    assert response["host"] == "localhost"
    assert response["port"] == 5432
    assert response["docker_config"]["host_port"] == "5432"


@pytest.mark.django_db(transaction=True)
def test_postgresql_service_create_rejects_local_docker():
    from apps.databases import api_workspace

    user, workspace = _workspace_with_admin("pg-service-local-rejected-admin")

    with pytest.raises(Exception, match="Local Docker is deprecated"):
        api_workspace.create_database_service.__wrapped__(
            SimpleNamespace(api_user=user),
            str(workspace.pk),
            api_workspace.DatabaseServiceIn(
                name="Local PG",
                service_type="postgresql",
                source_type="local_docker",
                provisioning_mode="isolated_container",
                docker_config={},
                is_default=True,
            ),
        )


@pytest.mark.django_db(transaction=True)
def test_database_service_delete_route_removes_unbound_service():
    from gateway.api import api as _api  # noqa: F401

    user, workspace = _workspace_with_admin("delete-service-admin")
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="Delete Me",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        status="available",
        created_by=user,
    )
    _store_token("db-delete-token", str(user.pk))

    response = Client().delete(
        f"/api/workspaces/{workspace.pk}/database-services/{service.pk}",
        HTTP_AUTHORIZATION="Bearer db-delete-token",
    )

    assert response.status_code == 200
    assert response.json() == {"deleted": True}
    assert not DatabaseService.objects.filter(pk=service.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_database_service_delete_route_rejects_bound_service():
    from gateway.api import api as _api  # noqa: F401

    user, workspace = _workspace_with_admin("delete-bound-service-admin")
    workspace_product = _workspace_product(workspace)
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="Bound",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        status="available",
        created_by=user,
    )
    ProductDatabase.objects.create(
        workspace=workspace,
        workspace_product=workspace_product,
        database_service=service,
        name="bound_db",
        status="available",
        created_by=user,
    )
    _store_token("db-delete-bound-token", str(user.pk))

    response = Client().delete(
        f"/api/workspaces/{workspace.pk}/database-services/{service.pk}",
        HTTP_AUTHORIZATION="Bearer db-delete-bound-token",
    )

    assert response.status_code == 400
    assert DatabaseService.objects.filter(pk=service.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_workspace_product_create_keeps_product_when_database_provisioning_fails(monkeypatch):
    from gateway.api import api as _api  # noqa: F401

    from apps.products.api_workspace import create_workspace_product
    from apps.products.schemas import ProductCreateIn

    user, workspace = _workspace_with_admin("create-db-admin")
    service = DatabaseService.objects.create(
        workspace=workspace,
        name="Local Docker PG",
        service_type="postgresql",
        source_type="local_docker",
        provisioning_mode="isolated_container",
        is_default=True,
        status="available",
        created_by=user,
    )

    def fail_local(command, *, timeout=60):
        raise provisioning.ProvisioningError("docker unavailable")

    monkeypatch.setattr(provisioning, "_run_local", fail_local)
    response = create_workspace_product.__wrapped__(
        SimpleNamespace(api_user=user),
        str(workspace.pk),
        ProductCreateIn(name="Custom App", slug="custom-app", type="app", database_service_id=str(service.pk)),
    )

    assert response["id"]
    assert response["warnings"] == ["docker unavailable"]
    assert response["product_database"]["status"] == "failed"
    assert WorkspaceProduct.objects.filter(pk=response["id"]).exists()
    assert ProductDatabase.objects.filter(database_service=service, status="failed").count() == 1
