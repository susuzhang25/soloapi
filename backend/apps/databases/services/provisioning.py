from __future__ import annotations

import json
import secrets
import shlex
import subprocess
import time
from dataclasses import dataclass
from typing import Any

import httpx
from django.db import transaction
from django.utils import timezone
from gateway.models import DeploymentIntegration
from gateway.services.deployment_integrations import mask_secret
from ninja.errors import HttpError

from apps.databases.models import DatabaseBackup, DatabaseService, ProductDatabase
from apps.databases.services.naming import docker_safe_name, unique_database_name
from apps.products.models import WorkspaceProduct

POSTGRES_IMAGE = "postgres:16"
DEFAULT_DOCKER_TIMEOUT = 60


@dataclass
class CommandResult:
    stdout: str = ""
    stderr: str = ""


class ProvisioningError(Exception):
    pass


def _run_local(command: list[str], *, timeout: int = DEFAULT_DOCKER_TIMEOUT) -> CommandResult:
    completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=timeout)
    if completed.returncode != 0:
        raise ProvisioningError((completed.stderr or completed.stdout or "Command failed").strip()[-2000:])
    return CommandResult(stdout=completed.stdout, stderr=completed.stderr)


def _ssh_target(integration: DeploymentIntegration) -> tuple[str, list[str]]:
    public = integration.public_config or {}
    secret = integration.secret_config or {}
    host = str(public.get("host") or "").strip()
    if not host:
        raise ProvisioningError("SSH integration host is missing")
    port = int(public.get("port") or 22)
    username = str(public.get("username") or "").strip()
    key_path = str(public.get("key_path") or "").strip()
    if secret.get("private_key"):
        raise ProvisioningError("Inline SSH private keys are not supported for database Docker provisioning yet")
    target = f"{username}@{host}" if username else host
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-p",
        str(port),
    ]
    if key_path:
        cmd.extend(["-i", key_path])
    return target, cmd


def _run_ssh(
    integration: DeploymentIntegration, command: list[str], *, timeout: int = DEFAULT_DOCKER_TIMEOUT
) -> CommandResult:
    public = integration.public_config or {}
    metadata = integration.metadata or {}
    if public.get("local") or metadata.get("local_builtin"):
        return _run_local(command, timeout=timeout)
    target, base = _ssh_target(integration)
    remote_command = shlex.join(command)
    completed = subprocess.run(
        base + [target, remote_command], check=False, capture_output=True, text=True, timeout=timeout
    )
    if completed.returncode != 0:
        raise ProvisioningError((completed.stderr or completed.stdout or "SSH command failed").strip()[-2000:])
    return CommandResult(stdout=completed.stdout, stderr=completed.stderr)


def _run_docker(
    service: DatabaseService, command: list[str], *, timeout: int = DEFAULT_DOCKER_TIMEOUT
) -> CommandResult:
    if service.source_type == "local_docker":
        return _run_local(command, timeout=timeout)
    if service.source_type == "ssh_docker":
        if not service.integration or service.integration.provider != "ssh":
            raise ProvisioningError("SSH Docker service requires an SSH deployment integration")
        return _run_ssh(service.integration, command, timeout=timeout)
    raise ProvisioningError(f"Unsupported PostgreSQL Docker source: {service.source_type}")


def _postgres_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _postgres_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _docker_config(service: DatabaseService) -> dict[str, Any]:
    return service.docker_config or {}


def check_database_service(service: DatabaseService) -> DatabaseService:
    try:
        if service.source_type == "external":
            snapshot = {
                "connectable": bool(service.connection_config or service.host),
                "can_create_database": False,
                "managed_by": "external",
                "provisioning_mode": "placeholder",
            }
        elif service.service_type == "postgresql":
            _run_docker(service, ["docker", "info"], timeout=20)
            snapshot = {
                "connectable": True,
                "can_create_database": True,
                "detected_by": service.source_type,
                "image": _docker_config(service).get("image") or POSTGRES_IMAGE,
                "provisioning_mode": service.provisioning_mode,
            }
        elif service.service_type == "cloudflare_d1":
            integration = service.integration
            if not integration or integration.provider != "cloudflare":
                raise ProvisioningError("Cloudflare D1 service requires a Cloudflare deployment integration")
            token = str((integration.secret_config or {}).get("api_token") or "").strip()
            account_id = _cloudflare_account_id(integration)
            if not token or not account_id:
                raise ProvisioningError("Cloudflare token or account id is missing")
            snapshot = {
                "connectable": True,
                "can_create_database": True,
                "provider": "cloudflare_d1",
                "account_id": account_id,
            }
        else:
            snapshot = {"connectable": False, "can_create_database": False, "placeholder": True}
            service.status = "pending"
            service.capability_snapshot = snapshot
            service.last_error = ""
            service.last_checked_at = timezone.now()
            service.save(update_fields=["status", "capability_snapshot", "last_error", "last_checked_at", "updated_at"])
            return service
        service.status = "available"
        service.capability_snapshot = snapshot
        service.last_error = ""
    except Exception as exc:
        service.status = "error"
        service.capability_snapshot = {"connectable": False, "can_create_database": False}
        service.last_error = str(exc)[:4000]
    service.last_checked_at = timezone.now()
    service.save(update_fields=["status", "capability_snapshot", "last_error", "last_checked_at", "updated_at"])
    return service


def _cloudflare_account_id(integration: DeploymentIntegration) -> str:
    public = integration.public_config or {}
    if public.get("account_id"):
        return str(public["account_id"]).strip()
    metadata = integration.metadata or {}
    accounts = metadata.get("accounts")
    if isinstance(accounts, list) and accounts:
        first = accounts[0]
        if isinstance(first, dict) and first.get("id"):
            return str(first["id"]).strip()
    token_meta = metadata.get("token")
    if isinstance(token_meta, dict) and token_meta.get("account_id"):
        return str(token_meta["account_id"]).strip()
    return ""


def _cloudflare_api_request(token: str, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    token = token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(base_url="https://api.cloudflare.com/client/v4", headers=headers, timeout=30) as client:
        response = client.request(method, path, json=body)
    try:
        payload = response.json()
    except ValueError:
        payload = {"success": False, "errors": [{"message": response.text[:1000]}]}
    if response.status_code >= 400 or payload.get("success") is False:
        errors = payload.get("errors") or []
        message = (
            "; ".join(str(item.get("message") or item) for item in errors) if isinstance(errors, list) else str(errors)
        )
        raise ProvisioningError(message or f"Cloudflare API failed with status {response.status_code}")
    return payload


def _product_slug(workspace_product: WorkspaceProduct) -> str:
    definition = workspace_product.product_definition
    return definition.slug or str(workspace_product.id)


def _product_name(workspace_product: WorkspaceProduct) -> str:
    return workspace_product.instance_name or workspace_product.product_definition.name


def _create_pending_product_database(
    *,
    workspace_product: WorkspaceProduct,
    service: DatabaseService,
    name: str | None,
    display_name: str,
    account,
) -> ProductDatabase:
    db_name = name or unique_database_name(str(workspace_product.workspace_id), _product_slug(workspace_product))
    return ProductDatabase.objects.create(
        workspace=workspace_product.workspace,
        workspace_product=workspace_product,
        database_service=service,
        name=db_name,
        display_name=display_name or f"{_product_name(workspace_product)} main database",
        status="creating",
        created_by=account,
    )


def create_product_database(
    *,
    workspace_product: WorkspaceProduct,
    service: DatabaseService,
    account,
    name: str | None = None,
    display_name: str = "",
) -> ProductDatabase:
    with transaction.atomic():
        if ProductDatabase.objects.filter(workspace_product=workspace_product).exclude(status="archived").exists():
            raise HttpError(400, "Workspace product already has a database")
        if service.workspace_id != workspace_product.workspace_id:
            raise HttpError(400, "Database service must belong to the same workspace")
        product_database = _create_pending_product_database(
            workspace_product=workspace_product,
            service=service,
            name=name,
            display_name=display_name,
            account=account,
        )
    return provision_product_database(product_database)


def provision_product_database(product_database: ProductDatabase) -> ProductDatabase:
    service = product_database.database_service
    try:
        if service.status == "disabled":
            raise ProvisioningError("Database service is disabled")
        if service.service_type == "postgresql":
            result = _provision_postgresql(product_database)
        elif service.service_type == "cloudflare_d1":
            result = _provision_cloudflare_d1(product_database)
        else:
            raise ProvisioningError(f"Unsupported database service type: {service.service_type}")
        for field, value in result.items():
            setattr(product_database, field, value)
        product_database.status = "available"
        product_database.provisioning_error = ""
    except Exception as exc:
        product_database.status = "failed"
        product_database.provisioning_error = str(exc)[:4000]
    product_database.save(
        update_fields=[
            "external_database_id",
            "container_name",
            "volume_name",
            "status",
            "connection_preview",
            "secret_config",
            "schema_snapshot",
            "provisioning_error",
            "updated_at",
        ]
    )
    return product_database


def _provision_postgresql(product_database: ProductDatabase) -> dict[str, Any]:
    service = product_database.database_service
    if service.source_type == "external":
        preview = dict(service.connection_config or {})
        for key, value in list(preview.items()):
            if isinstance(value, str) and any(
                word in str(key).lower() for word in ("password", "secret", "token", "key", "connection", "url", "dsn")
            ):
                preview[key] = mask_secret(value)
        if service.host:
            preview.setdefault("host", service.host)
        if service.port:
            preview.setdefault("port", service.port)
        preview.setdefault("database", product_database.name)
        return {
            "external_database_id": str(service.connection_config.get("external_id") or product_database.name),
            "connection_preview": preview,
            "secret_config": service.connection_config or {},
            "schema_snapshot": {"real_created": False, "engine": service.service_type, "mode": "external"},
        }
    config = _docker_config(service)
    image = str(config.get("image") or POSTGRES_IMAGE)
    username = f"u_{product_database.name}"[:63]
    password = secrets.token_urlsafe(24)
    database_name = product_database.name
    host = service.host or str(config.get("host") or "")
    port = service.port or config.get("port")
    connection_preview: dict[str, Any] = {
        "host": host,
        "port": port,
        "database": database_name,
        "username": username,
        "password": mask_secret(password),
        "mode": service.provisioning_mode,
    }
    secret_config = {"username": username, "password": password, "database": database_name}

    if service.provisioning_mode == "shared_container_database":
        container_name = str(config.get("shared_container_name") or config.get("container_name") or "").strip()
        if not container_name:
            raise ProvisioningError("shared_container_name is required for shared PostgreSQL mode")
        admin_user = str(config.get("admin_user") or "postgres")
        sql = (
            f"CREATE USER {_postgres_ident(username)} WITH PASSWORD {_postgres_literal(password)}; "
            f"CREATE DATABASE {_postgres_ident(database_name)} OWNER {_postgres_ident(username)};"
        )
        _run_docker(
            service,
            [
                "docker",
                "exec",
                container_name,
                "psql",
                "-U",
                admin_user,
                "-d",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                sql,
            ],
        )
        connection_preview["container"] = container_name
        return {
            "container_name": container_name,
            "volume_name": "",
            "connection_preview": connection_preview,
            "secret_config": secret_config,
            "schema_snapshot": {"real_created": True, "engine": "postgresql", "mode": service.provisioning_mode},
        }

    container_name = docker_safe_name(f"soloapi-{database_name}")
    volume_name = docker_safe_name(f"{container_name}-data")
    _run_docker(service, ["docker", "volume", "create", volume_name])
    run_cmd = [
        "docker",
        "run",
        "-d",
        "--name",
        container_name,
        "-e",
        f"POSTGRES_DB={database_name}",
        "-e",
        f"POSTGRES_USER={username}",
        "-e",
        f"POSTGRES_PASSWORD={password}",
        "-v",
        f"{volume_name}:/var/lib/postgresql/data",
    ]
    host_port = str(config.get("host_port") or "").strip()
    if host_port:
        run_cmd.extend(["-p", f"{host_port}:5432"])
        connection_preview["port"] = int(host_port) if host_port.isdigit() else host_port
    run_cmd.append(image)
    _run_docker(service, run_cmd, timeout=120)
    _wait_for_postgres_container(service, container_name, username, database_name)
    connection_preview["container"] = container_name
    connection_preview["volume"] = volume_name
    return {
        "container_name": container_name,
        "volume_name": volume_name,
        "connection_preview": connection_preview,
        "secret_config": secret_config,
        "schema_snapshot": {"real_created": True, "engine": "postgresql", "mode": service.provisioning_mode},
    }


def _wait_for_postgres_container(
    service: DatabaseService, container_name: str, username: str, database_name: str
) -> None:
    last_error = ""
    for _ in range(12):
        try:
            _run_docker(
                service,
                ["docker", "exec", container_name, "pg_isready", "-U", username, "-d", database_name],
                timeout=15,
            )
            return
        except ProvisioningError as exc:
            last_error = str(exc)
            time.sleep(2)
    raise ProvisioningError(f"PostgreSQL container did not become ready: {last_error}")


def _provision_cloudflare_d1(product_database: ProductDatabase) -> dict[str, Any]:
    service = product_database.database_service
    integration = service.integration
    if not integration or integration.provider != "cloudflare":
        raise ProvisioningError("Cloudflare D1 service requires a Cloudflare deployment integration")
    token = str((integration.secret_config or {}).get("api_token") or "").strip()
    account_id = _cloudflare_account_id(integration)
    if not token or not account_id:
        raise ProvisioningError("Cloudflare token or account id is missing")
    payload = _cloudflare_api_request(
        token,
        "POST",
        f"/accounts/{account_id}/d1/database",
        {"name": product_database.name},
    )
    result = payload.get("result") or {}
    database_id = str(result.get("uuid") or result.get("id") or "")
    if not database_id:
        raise ProvisioningError("Cloudflare D1 did not return a database id")
    return {
        "external_database_id": database_id,
        "connection_preview": {"provider": "cloudflare_d1", "account_id": account_id, "database_id": database_id},
        "secret_config": {},
        "schema_snapshot": {"real_created": True, "engine": "cloudflare_d1"},
    }


def refresh_product_database_schema(product_database: ProductDatabase) -> ProductDatabase:
    service = product_database.database_service
    if service.service_type == "postgresql" and product_database.container_name:
        try:
            user = str((product_database.secret_config or {}).get("username") or "postgres")
            db_name = str((product_database.secret_config or {}).get("database") or product_database.name)
            result = _run_docker(
                service,
                [
                    "docker",
                    "exec",
                    product_database.container_name,
                    "psql",
                    "-U",
                    user,
                    "-d",
                    db_name,
                    "-t",
                    "-A",
                    "-c",
                    "SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY table_name;",
                ],
                timeout=30,
            )
            tables = [
                {"name": line.strip(), "columns_count": None} for line in result.stdout.splitlines() if line.strip()
            ]
            product_database.schema_snapshot = {"tables": tables, "refreshed_by": "information_schema"}
            product_database.table_count = len(tables)
            product_database.provisioning_error = ""
        except Exception as exc:
            product_database.provisioning_error = str(exc)[:4000]
    else:
        product_database.schema_snapshot = {"tables": [], "refreshed_by": "placeholder", "engine": service.service_type}
        product_database.table_count = 0
    product_database.save(update_fields=["schema_snapshot", "table_count", "provisioning_error", "updated_at"])
    return product_database


def create_backup_record(
    product_database: ProductDatabase, *, backup_type: str = "manual", storage_type: str = "local"
) -> DatabaseBackup:
    return DatabaseBackup.objects.create(
        workspace=product_database.workspace,
        product_database=product_database,
        backup_type=backup_type or "manual",
        storage_type=storage_type or "local",
        status="pending",
        metadata={"execution": "not_implemented", "message": "Backup execution is not implemented in MVP."},
        error_message="Backup execution is not implemented in MVP.",
    )


def safe_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
