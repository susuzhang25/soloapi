from typing import Any

from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from gateway.api.deps import _require_auth, _ts
from gateway.models import DeploymentIntegration
from gateway.services.deployment_integrations import mask_secret
from ninja import Body, Router, Schema
from ninja.errors import HttpError

from apps.databases.models import DatabaseBackup, DatabaseService, ProductDatabase
from apps.databases.services.provisioning import (
    check_database_service,
    create_backup_record,
    create_product_database,
    provision_product_database,
    refresh_product_database_schema,
)
from apps.products.models import WorkspaceProduct
from apps.products.services import ProductInstallationService
from apps.workspaces.models import Workspace, WorkspaceMember
from apps.workspaces.permissions import can_manage_workspace, get_workspace_role, is_platform_admin

router = Router(tags=["Databases"])
REQUIRED_BODY = Body(...)


class WorkspaceOut(Schema):
    id: str
    name: str
    slug: str
    type: str
    role: str


class DatabaseServiceIn(Schema):
    name: str
    service_type: str
    source_type: str
    provisioning_mode: str = "isolated_container"
    integration_id: str | None = None
    host: str = ""
    port: int | None = None
    region: str = ""
    docker_config: dict[str, Any] = {}
    connection_config: dict[str, Any] = {}
    is_default: bool = False


class DatabaseServicePatchIn(Schema):
    name: str | None = None
    provisioning_mode: str | None = None
    integration_id: str | None = None
    host: str | None = None
    port: int | None = None
    region: str | None = None
    docker_config: dict[str, Any] | None = None
    connection_config: dict[str, Any] | None = None
    is_default: bool | None = None
    status: str | None = None


class ProductDatabaseIn(Schema):
    database_service_id: str
    name: str | None = None
    display_name: str = ""


class BackupCreateIn(Schema):
    backup_type: str = "manual"
    storage_type: str = "local"


def _workspace_or_404(workspace_id: str) -> Workspace:
    workspace = Workspace.objects.filter(pk=workspace_id).first()
    if not workspace:
        raise HttpError(404, "Workspace not found")
    return workspace


def _can_view_workspace(account, workspace: Workspace) -> bool:
    return is_platform_admin(account) or bool(get_workspace_role(account, workspace))


def _can_create_product_database(account, workspace: Workspace) -> bool:
    if is_platform_admin(account):
        return True
    return get_workspace_role(account, workspace) in {"owner", "admin", "developer"}


def _require_workspace_view(account, workspace: Workspace) -> None:
    if not _can_view_workspace(account, workspace):
        raise HttpError(403, "Workspace permission required")


def _require_database_admin(account, workspace: Workspace) -> None:
    if not can_manage_workspace(account, workspace):
        raise HttpError(403, "Workspace admin permission required")


def _require_database_operator(account, workspace: Workspace) -> None:
    if not _can_create_product_database(account, workspace):
        raise HttpError(403, "Workspace developer permission required")


def _visible_workspaces(account) -> list[Workspace]:
    if account:
        ProductInstallationService.ensure_default_workspace(account)
    if is_platform_admin(account):
        return list(Workspace.objects.filter(status="active").order_by("name"))
    workspace_ids = WorkspaceMember.objects.filter(account=account, status="active").values_list(
        "workspace_id", flat=True
    )
    return list(Workspace.objects.filter(id__in=workspace_ids, status="active").order_by("name"))


def _integration_or_none(integration_id: str | None) -> DeploymentIntegration | None:
    if not integration_id:
        return None
    integration = DeploymentIntegration.objects.filter(pk=integration_id).first()
    if not integration:
        raise HttpError(400, "Deployment integration not found")
    return integration


def _validate_service_payload(
    payload: DatabaseServiceIn | DatabaseServicePatchIn, integration: DeploymentIntegration | None
) -> None:
    service_type = getattr(payload, "service_type", None)
    source_type = getattr(payload, "source_type", None)
    provisioning_mode = getattr(payload, "provisioning_mode", None)
    if service_type == "cloudflare_d1":
        source_type = "cloudflare"
        provisioning_mode = "cloudflare_d1"
    if service_type == "cloudflare_d1" and integration and integration.provider != "cloudflare":
        raise HttpError(400, "Cloudflare D1 service requires a Cloudflare integration")
    if service_type == "cloudflare_d1" and not integration:
        raise HttpError(400, "Cloudflare D1 service requires a Cloudflare integration")
    if source_type == "local_docker":
        raise HttpError(400, "Local Docker is deprecated; add localhost as an SSH host instead")
    if source_type == "external" and provisioning_mode not in {None, "placeholder"}:
        raise HttpError(400, "External database services must use placeholder provisioning")
    if service_type == "postgresql" and source_type == "cloudflare":
        raise HttpError(400, "PostgreSQL Docker service cannot use Cloudflare as source")
    if service_type == "postgresql" and provisioning_mode == "cloudflare_d1":
        raise HttpError(400, "PostgreSQL Docker service cannot use Cloudflare D1 provisioning mode")
    if source_type == "ssh_docker" and integration and integration.provider != "ssh":
        raise HttpError(400, "SSH Docker service requires an SSH integration")


def _normalized_service_create_payload(
    payload: DatabaseServiceIn, integration: DeploymentIntegration | None
) -> dict[str, Any]:
    if payload.service_type == "cloudflare_d1":
        return {
            "service_type": "cloudflare_d1",
            "source_type": "cloudflare",
            "provisioning_mode": "cloudflare_d1",
            "host": "",
            "port": None,
            "docker_config": {},
            "connection_config": payload.connection_config or {},
            "region": payload.region.strip(),
        }
    if payload.source_type == "external":
        return {
            "service_type": payload.service_type,
            "source_type": "external",
            "provisioning_mode": "placeholder",
            "host": payload.host.strip(),
            "port": payload.port,
            "docker_config": {},
            "connection_config": payload.connection_config or {},
            "region": payload.region.strip(),
        }
    host = payload.host.strip()
    if not host and payload.source_type == "local_docker":
        host = "127.0.0.1"
    if not host and payload.source_type == "ssh_docker" and integration:
        host = str((integration.public_config or {}).get("host") or "").strip()
    port = payload.port or 5432
    docker_config = dict(payload.docker_config or {})
    if port and not docker_config.get("host_port"):
        docker_config["host_port"] = str(port)
    return {
        "service_type": payload.service_type,
        "source_type": payload.source_type,
        "provisioning_mode": payload.provisioning_mode,
        "host": host,
        "port": port,
        "docker_config": docker_config,
        "connection_config": payload.connection_config or {},
        "region": payload.region.strip(),
    }


def _masked_config(config: dict[str, Any]) -> dict[str, Any]:
    sensitive_words = ("password", "secret", "token", "key", "connection", "url", "dsn")
    masked: dict[str, Any] = {}
    for key, value in (config or {}).items():
        key_text = str(key).lower()
        if isinstance(value, str) and any(word in key_text for word in sensitive_words):
            masked[key] = mask_secret(value)
        elif isinstance(value, dict):
            masked[key] = _masked_config(value)
        else:
            masked[key] = value
    return masked


def _product_summary(workspace_product: WorkspaceProduct | None) -> dict[str, Any] | None:
    if not workspace_product:
        return None
    return {
        "id": str(workspace_product.id),
        "name": workspace_product.instance_name or workspace_product.product_definition.name,
        "slug": workspace_product.product_definition.slug,
        "status": workspace_product.status,
    }


def _service_summary(service: DatabaseService | None) -> dict[str, Any] | None:
    if not service:
        return None
    return {
        "id": str(service.id),
        "name": service.name,
        "service_type": service.service_type,
        "source_type": service.source_type,
        "provisioning_mode": service.provisioning_mode,
        "status": service.status,
    }


def _service_to_dict(service: DatabaseService) -> dict[str, Any]:
    is_cloudflare_d1 = service.service_type == "cloudflare_d1"
    return {
        "id": str(service.id),
        "workspace_id": str(service.workspace_id),
        "name": service.name,
        "service_type": service.service_type,
        "source_type": service.source_type,
        "provisioning_mode": service.provisioning_mode,
        "integration_id": str(service.integration_id) if service.integration_id else None,
        "integration": {
            "id": str(service.integration_id),
            "name": service.integration.name,
            "provider": service.integration.provider,
        }
        if service.integration_id and service.integration
        else None,
        "host": "" if is_cloudflare_d1 else service.host,
        "port": None if is_cloudflare_d1 else service.port,
        "region": service.region,
        "docker_config": {} if is_cloudflare_d1 else service.docker_config or {},
        "connection_config": _masked_config(service.connection_config or {}),
        "capability_snapshot": service.capability_snapshot or {},
        "is_default": service.is_default,
        "status": service.status,
        "last_checked_at": _ts(service.last_checked_at),
        "last_error": service.last_error,
        "product_database_count": getattr(service, "product_database_count", 0),
        "created_at": _ts(service.created_at),
        "updated_at": _ts(service.updated_at),
    }


def _product_database_to_dict(product_database: ProductDatabase) -> dict[str, Any]:
    secrets = product_database.secret_config or {}
    return {
        "id": str(product_database.id),
        "workspace_id": str(product_database.workspace_id),
        "workspace_product_id": str(product_database.workspace_product_id),
        "workspace_product": _product_summary(product_database.workspace_product),
        "database_service_id": str(product_database.database_service_id),
        "database_service": _service_summary(product_database.database_service),
        "name": product_database.name,
        "display_name": product_database.display_name,
        "external_database_id": product_database.external_database_id,
        "container_name": product_database.container_name,
        "volume_name": product_database.volume_name,
        "status": product_database.status,
        "schema_snapshot": product_database.schema_snapshot or {},
        "table_count": product_database.table_count,
        "connection_preview": product_database.connection_preview or {},
        "secret_preview": {
            key: mask_secret(value) for key, value in secrets.items() if isinstance(value, str) and value
        },
        "provisioning_error": product_database.provisioning_error,
        "created_at": _ts(product_database.created_at),
        "updated_at": _ts(product_database.updated_at),
    }


def _backup_to_dict(backup: DatabaseBackup) -> dict[str, Any]:
    return {
        "id": str(backup.id),
        "workspace_id": str(backup.workspace_id),
        "product_database_id": str(backup.product_database_id),
        "product_database": _product_database_to_dict(backup.product_database),
        "backup_type": backup.backup_type,
        "storage_type": backup.storage_type,
        "storage_path": backup.storage_path,
        "size_bytes": backup.size_bytes,
        "metadata": backup.metadata or {},
        "status": backup.status,
        "started_at": _ts(backup.started_at),
        "finished_at": _ts(backup.finished_at),
        "error_message": backup.error_message,
        "created_at": _ts(backup.created_at),
    }


@router.get("/workspaces", response=list[WorkspaceOut])
@_require_auth
def list_my_workspaces(request):
    return [
        {
            "id": str(workspace.id),
            "name": workspace.name,
            "slug": workspace.slug,
            "type": workspace.type,
            "role": "admin" if is_platform_admin(request.api_user) else get_workspace_role(request.api_user, workspace),
        }
        for workspace in _visible_workspaces(request.api_user)
    ]


@router.get("/workspaces/{workspace_id}/database-services")
@_require_auth
def list_database_services(
    request,
    workspace_id: str,
    service_type: str | None = None,
    source_type: str | None = None,
    status: str | None = None,
    is_default: bool | None = None,
):
    workspace = _workspace_or_404(workspace_id)
    _require_workspace_view(request.api_user, workspace)
    services = DatabaseService.objects.select_related("integration").filter(workspace=workspace)
    if service_type:
        services = services.filter(service_type=service_type)
    if source_type:
        services = services.filter(source_type=source_type)
    if status:
        services = services.filter(status=status)
    if is_default is not None:
        services = services.filter(is_default=is_default)
    services = services.annotate(product_database_count=Count("product_databases"))
    return [_service_to_dict(service) for service in services]


@router.post("/workspaces/{workspace_id}/database-services")
@_require_auth
def create_database_service(request, workspace_id: str, payload: DatabaseServiceIn = REQUIRED_BODY):
    workspace = _workspace_or_404(workspace_id)
    _require_database_admin(request.api_user, workspace)
    integration = _integration_or_none(payload.integration_id)
    _validate_service_payload(payload, integration)
    normalized = _normalized_service_create_payload(payload, integration)
    with transaction.atomic():
        if payload.is_default:
            DatabaseService.objects.filter(workspace=workspace, is_default=True).update(is_default=False)
        service = DatabaseService.objects.create(
            workspace=workspace,
            name=payload.name.strip(),
            service_type=normalized["service_type"],
            source_type=normalized["source_type"],
            provisioning_mode=normalized["provisioning_mode"],
            integration=integration,
            host=normalized["host"],
            port=normalized["port"],
            region=normalized["region"],
            docker_config=normalized["docker_config"],
            connection_config=normalized["connection_config"],
            is_default=payload.is_default,
            created_by=request.api_user,
        )
    check_database_service(service)
    service.product_database_count = 0
    return _service_to_dict(service)


@router.get("/workspaces/{workspace_id}/database-services/{service_id}")
@_require_auth
def get_database_service(request, workspace_id: str, service_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_workspace_view(request.api_user, workspace)
    service = get_object_or_404(
        DatabaseService.objects.select_related("integration").annotate(
            product_database_count=Count("product_databases")
        ),
        pk=service_id,
        workspace=workspace,
    )
    return _service_to_dict(service)


@router.patch("/workspaces/{workspace_id}/database-services/{service_id}")
@_require_auth
def update_database_service(
    request, workspace_id: str, service_id: str, payload: DatabaseServicePatchIn = REQUIRED_BODY
):
    workspace = _workspace_or_404(workspace_id)
    _require_database_admin(request.api_user, workspace)
    service = get_object_or_404(
        DatabaseService.objects.select_related("integration"), pk=service_id, workspace=workspace
    )
    integration = (
        _integration_or_none(payload.integration_id) if payload.integration_id is not None else service.integration
    )
    _validate_service_payload(payload, integration)
    data = payload.dict(exclude_unset=True)
    if data.get("status") and data["status"] != "disabled":
        raise HttpError(400, "Only status=disabled can be set manually")
    if service.service_type == "cloudflare_d1":
        data["provisioning_mode"] = "cloudflare_d1"
        data["host"] = ""
        data["port"] = None
        data["docker_config"] = {}
    elif data.get("provisioning_mode") == "cloudflare_d1":
        raise HttpError(400, "PostgreSQL Docker service cannot use Cloudflare D1 provisioning mode")
    with transaction.atomic():
        if data.get("is_default") is True:
            DatabaseService.objects.filter(workspace=workspace, is_default=True).exclude(pk=service.pk).update(
                is_default=False
            )
        for field in (
            "name",
            "provisioning_mode",
            "host",
            "port",
            "region",
            "docker_config",
            "connection_config",
            "is_default",
            "status",
        ):
            if field in data:
                setattr(service, field, data[field])
        if "integration_id" in data:
            service.integration = integration
        service.save()
    service.product_database_count = service.product_databases.count()
    return _service_to_dict(service)


@router.post("/workspaces/{workspace_id}/database-services/{service_id}/check")
@_require_auth
def check_service(request, workspace_id: str, service_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_database_admin(request.api_user, workspace)
    service = get_object_or_404(
        DatabaseService.objects.select_related("integration"), pk=service_id, workspace=workspace
    )
    service = check_database_service(service)
    service.product_database_count = service.product_databases.count()
    return _service_to_dict(service)


@router.post("/workspaces/{workspace_id}/database-services/{service_id}/set-default")
@_require_auth
def set_default_database_service(request, workspace_id: str, service_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_database_admin(request.api_user, workspace)
    service = get_object_or_404(DatabaseService, pk=service_id, workspace=workspace)
    with transaction.atomic():
        DatabaseService.objects.filter(workspace=workspace, is_default=True).exclude(pk=service.pk).update(
            is_default=False
        )
        service.is_default = True
        service.save(update_fields=["is_default", "updated_at"])
    service.product_database_count = service.product_databases.count()
    return _service_to_dict(service)


@router.post("/workspaces/{workspace_id}/database-services/{service_id}/disable")
@_require_auth
def disable_database_service(request, workspace_id: str, service_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_database_admin(request.api_user, workspace)
    service = get_object_or_404(DatabaseService, pk=service_id, workspace=workspace)
    service.status = "disabled"
    service.is_default = False
    service.save(update_fields=["status", "is_default", "updated_at"])
    service.product_database_count = service.product_databases.count()
    return _service_to_dict(service)


@router.delete("/workspaces/{workspace_id}/database-services/{service_id}")
@_require_auth
def delete_database_service(request, workspace_id: str, service_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_database_admin(request.api_user, workspace)
    service = get_object_or_404(DatabaseService, pk=service_id, workspace=workspace)
    product_database_count = service.product_databases.count()
    if product_database_count:
        raise HttpError(400, "Database service is used by product databases; disable it instead")
    service.delete()
    return {"deleted": True}


@router.get("/workspaces/{workspace_id}/workspace-products")
@_require_auth
def list_workspace_products_for_databases(request, workspace_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_workspace_view(request.api_user, workspace)
    products = (
        WorkspaceProduct.objects.select_related("product_definition")
        .filter(workspace=workspace)
        .order_by("instance_name", "installed_at")
    )
    return [_product_summary(product) for product in products]


@router.get("/workspaces/{workspace_id}/product-databases")
@_require_auth
def list_product_databases(
    request,
    workspace_id: str,
    workspace_product_id: str | None = None,
    database_service_id: str | None = None,
    status: str | None = None,
):
    workspace = _workspace_or_404(workspace_id)
    _require_workspace_view(request.api_user, workspace)
    databases = ProductDatabase.objects.select_related(
        "workspace_product",
        "workspace_product__product_definition",
        "database_service",
    ).filter(workspace=workspace)
    if workspace_product_id:
        databases = databases.filter(workspace_product_id=workspace_product_id)
    if database_service_id:
        databases = databases.filter(database_service_id=database_service_id)
    if status:
        databases = databases.filter(status=status)
    return [_product_database_to_dict(item) for item in databases]


@router.post("/workspaces/{workspace_id}/workspace-products/{workspace_product_id}/databases")
@_require_auth
def create_workspace_product_database(
    request, workspace_id: str, workspace_product_id: str, payload: ProductDatabaseIn = REQUIRED_BODY
):
    workspace = _workspace_or_404(workspace_id)
    _require_database_operator(request.api_user, workspace)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    service = get_object_or_404(
        DatabaseService.objects.select_related("integration"), pk=payload.database_service_id, workspace=workspace
    )
    if service.status == "disabled":
        raise HttpError(400, "Database service is disabled")
    product_database = create_product_database(
        workspace_product=workspace_product,
        service=service,
        account=request.api_user,
        name=payload.name,
        display_name=payload.display_name,
    )
    return _product_database_to_dict(product_database)


@router.get("/workspaces/{workspace_id}/product-databases/{database_id}")
@_require_auth
def get_product_database(request, workspace_id: str, database_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_workspace_view(request.api_user, workspace)
    product_database = get_object_or_404(
        ProductDatabase.objects.select_related(
            "workspace_product", "workspace_product__product_definition", "database_service"
        ),
        pk=database_id,
        workspace=workspace,
    )
    return _product_database_to_dict(product_database)


@router.post("/workspaces/{workspace_id}/product-databases/{database_id}/retry")
@_require_auth
def retry_product_database(request, workspace_id: str, database_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_database_operator(request.api_user, workspace)
    product_database = get_object_or_404(
        ProductDatabase.objects.select_related("database_service"), pk=database_id, workspace=workspace
    )
    if product_database.status not in {"failed", "creating"}:
        raise HttpError(400, "Only failed or creating databases can be retried")
    product_database.status = "creating"
    product_database.provisioning_error = ""
    product_database.save(update_fields=["status", "provisioning_error", "updated_at"])
    return _product_database_to_dict(provision_product_database(product_database))


@router.post("/workspaces/{workspace_id}/product-databases/{database_id}/refresh-schema")
@_require_auth
def refresh_product_database(request, workspace_id: str, database_id: str):
    workspace = _workspace_or_404(workspace_id)
    _require_database_operator(request.api_user, workspace)
    product_database = get_object_or_404(
        ProductDatabase.objects.select_related("database_service"), pk=database_id, workspace=workspace
    )
    return _product_database_to_dict(refresh_product_database_schema(product_database))


@router.get("/workspaces/{workspace_id}/database-backups")
@_require_auth
def list_database_backups(request, workspace_id: str, product_database_id: str | None = None):
    workspace = _workspace_or_404(workspace_id)
    _require_workspace_view(request.api_user, workspace)
    backups = DatabaseBackup.objects.select_related(
        "product_database",
        "product_database__workspace_product",
        "product_database__workspace_product__product_definition",
        "product_database__database_service",
    ).filter(workspace=workspace)
    if product_database_id:
        backups = backups.filter(product_database_id=product_database_id)
    return [_backup_to_dict(item) for item in backups[:200]]


@router.post("/workspaces/{workspace_id}/product-databases/{database_id}/backups")
@_require_auth
def create_product_database_backup(
    request, workspace_id: str, database_id: str, payload: BackupCreateIn = REQUIRED_BODY
):
    workspace = _workspace_or_404(workspace_id)
    _require_database_operator(request.api_user, workspace)
    product_database = get_object_or_404(ProductDatabase, pk=database_id, workspace=workspace)
    return _backup_to_dict(
        create_backup_record(product_database, backup_type=payload.backup_type, storage_type=payload.storage_type)
    )
