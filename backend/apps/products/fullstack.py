from __future__ import annotations

import json
import re
import shlex
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from django.utils import timezone
from gateway.models import DeploymentIntegration
from gateway.services.backup import ensure_r2_bucket, server_upload_file

from apps.databases.models import ProductDatabase
from apps.databases.services.provisioning import _cloudflare_account_id
from apps.products.models import ProductDeploymentBinding, WorkspaceProduct
from apps.workspaces.models import Workspace


@dataclass
class FullstackProvisionResult:
    development_environment: dict[str, Any]
    platform: str = "server"
    warnings: list[str] = field(default_factory=list)
    r2: dict[str, Any] | None = None
    ssh_upload: dict[str, Any] | None = None
    binding: ProductDeploymentBinding | None = None


CLOUDFLARE_RECOMMENDED_STACK = {
    "runtime": "Cloudflare Workers or Pages Functions",
    "frontend": "Pages static assets with Vite",
    "backend": "Worker request handlers",
    "database": "Cloudflare D1",
    "storage": "Cloudflare R2",
    "notes": "Single Cloudflare project; frontend and backend are not separated.",
}

SERVER_RECOMMENDED_STACK = {
    "frontend": "Vite + Vue or React",
    "backend": "Django Ninja, FastAPI, or Node.js",
    "database": "Workspace-selected database service",
    "deployment": "Separate frontend/backend services on the selected server",
    "notes": "SoloAPI only provides docs and environment hints; product code is written by the user.",
}


def repository_url(workspace: Workspace, slug: str, provided_url: str = "") -> str:
    provided_url = (provided_url or "").strip()
    if provided_url:
        return provided_url
    owner = re.sub(r"[^a-zA-Z0-9_.-]+", "-", workspace.slug or workspace.name or "soloapi").strip("-")
    repo = re.sub(r"[^a-zA-Z0-9_.-]+", "-", slug or "app").strip("-")
    return f"https://github.com/{owner or 'soloapi-workspace'}/{repo or 'soloapi-app'}"


def development_environment(
    *,
    workspace: Workspace,
    slug: str,
    repo_url: str,
    ssh_integration: DeploymentIntegration | None = None,
) -> dict[str, Any]:
    public = ssh_integration.public_config if ssh_integration else {}
    host = str((public or {}).get("host") or "").strip()
    username = str((public or {}).get("username") or "").strip()
    port = int((public or {}).get("port") or 22)
    key_path = str((public or {}).get("key_path") or "").strip()
    host_alias = str((public or {}).get("host_alias") or "").strip() or f"soloapi-dev-{slug}"
    ssh_target = f"{username}@{host}" if username and host else host_alias
    workspace_path = str((public or {}).get("workspace_path") or f"/workspace/{workspace.slug}/{slug}").rstrip("/")
    ssh_parts = ["ssh"]
    if key_path:
        ssh_parts.extend(["-i", key_path])
    if port != 22:
        ssh_parts.extend(["-p", str(port)])
    ssh_parts.append(ssh_target)
    ssh_command = shlex.join(ssh_parts)
    return {
        "status": "ready" if ssh_integration else "pending_ssh_integration",
        "environment": "dev",
        "host_alias": host_alias,
        "ssh_integration_id": str(ssh_integration.id) if ssh_integration else None,
        "ssh_integration_name": ssh_integration.name if ssh_integration else "",
        "ssh_host": host,
        "ssh_port": port if host else None,
        "workspace_path": workspace_path,
        "package_directory": f"{workspace_path}/.soloapi/packages",
        "ssh_command": ssh_command,
        "vscode_url": f"vscode://vscode-remote/ssh-remote+{host_alias}{workspace_path}",
        "codex_command": f"{ssh_command} -t 'cd {workspace_path} && codex'",
        "dev_url": f"http://localhost:5173/dev/{slug}",
        "repository_url": repo_url,
    }


def cloudflare_environment(
    *,
    workspace: Workspace,
    slug: str,
    repo_url: str,
    cloudflare_integration: DeploymentIntegration | None = None,
) -> dict[str, Any]:
    public = cloudflare_integration.public_config if cloudflare_integration else {}
    account_id = str((public or {}).get("account_id") or "").strip()
    project_name = _cloudflare_project_name(workspace, slug)
    return {
        "status": "ready" if cloudflare_integration else "pending_cloudflare_integration",
        "environment": "dev",
        "platform": "cloudflare",
        "cloudflare_integration_id": str(cloudflare_integration.id) if cloudflare_integration else None,
        "cloudflare_integration_name": cloudflare_integration.name if cloudflare_integration else "",
        "account_id": account_id,
        "project_name": project_name,
        "worker_name": project_name,
        "pages_project_name": project_name,
        "repository_url": repo_url,
        "recommended_stack": CLOUDFLARE_RECOMMENDED_STACK,
        "dev_command": "npm create cloudflare@latest",
        "deploy_command": f"npx wrangler deploy --name {project_name}",
        "docs_package": "soloapi-manifest.json + .env.example + README.md",
    }


def provision_fullstack_app_resources(
    *,
    workspace: Workspace,
    workspace_product: WorkspaceProduct,
    product_database: ProductDatabase | None,
    created_by,
    platform: str = "server",
) -> FullstackProvisionResult:
    platform = _normalize_platform(platform)
    slug = workspace_product.product_definition.slug
    settings = dict(workspace_product.settings or {})
    repo_url = str((settings.get("github") or {}).get("repository_url") or repository_url(workspace, slug))
    if platform == "cloudflare":
        return _provision_cloudflare_fullstack(
            workspace=workspace,
            workspace_product=workspace_product,
            product_database=product_database,
            created_by=created_by,
            repo_url=repo_url,
            settings=settings,
        )
    return _provision_server_fullstack(
        workspace=workspace,
        workspace_product=workspace_product,
        product_database=product_database,
        created_by=created_by,
        repo_url=repo_url,
        settings=settings,
    )


def _provision_cloudflare_fullstack(
    *,
    workspace: Workspace,
    workspace_product: WorkspaceProduct,
    product_database: ProductDatabase | None,
    created_by,
    repo_url: str,
    settings: dict[str, Any],
) -> FullstackProvisionResult:
    cloudflare_integration = _select_cloudflare_integration(product_database)
    env = cloudflare_environment(
        workspace=workspace,
        slug=workspace_product.product_definition.slug,
        repo_url=repo_url,
        cloudflare_integration=cloudflare_integration,
    )
    result = FullstackProvisionResult(development_environment=env, platform="cloudflare")
    if cloudflare_integration:
        try:
            result.r2 = _ensure_product_r2_bucket(workspace_product, cloudflare_integration)
        except Exception as exc:
            result.warnings.append(f"R2 bucket provisioning failed: {exc}")
    else:
        result.warnings.append("No Cloudflare integration found for Cloudflare full-stack provisioning.")

    docs_package = _documentation_package_manifest(
        workspace_product=workspace_product,
        product_database=product_database,
        environment=env,
        r2=result.r2,
        platform="cloudflare",
    )
    result.binding = ensure_cloudflare_binding(
        workspace=workspace,
        workspace_product=workspace_product,
        created_by=created_by,
        cloudflare_integration=cloudflare_integration,
        development_environment=env,
        warnings=result.warnings,
        r2=result.r2,
        docs_package=docs_package,
    )
    settings["fullstack_platform"] = "cloudflare"
    settings["development_environment"] = env
    settings["r2"] = result.r2 or {}
    settings["recommended_stack"] = CLOUDFLARE_RECOMMENDED_STACK
    settings["starter_package"] = docs_package
    settings["last_provisioning_warnings"] = result.warnings
    workspace_product.settings = settings
    workspace_product.save(update_fields=["settings", "updated_at"])
    return result


def _provision_server_fullstack(
    *,
    workspace: Workspace,
    workspace_product: WorkspaceProduct,
    product_database: ProductDatabase | None,
    created_by,
    repo_url: str,
    settings: dict[str, Any],
) -> FullstackProvisionResult:
    ssh_integration = _select_ssh_integration(workspace_product)
    slug = workspace_product.product_definition.slug
    env = development_environment(workspace=workspace, slug=slug, repo_url=repo_url, ssh_integration=ssh_integration)
    env["platform"] = "server"
    env["recommended_stack"] = SERVER_RECOMMENDED_STACK
    result = FullstackProvisionResult(development_environment=env, platform="server")

    if ssh_integration:
        try:
            result.ssh_upload = _upload_development_package(
                workspace_product=workspace_product,
                product_database=product_database,
                ssh_integration=ssh_integration,
                environment=env,
                r2=None,
                platform="server",
            )
            env["package_remote_path"] = result.ssh_upload.get("remote_path")
            env["package_uploaded_at"] = result.ssh_upload.get("uploaded_at")
        except Exception as exc:
            result.warnings.append(f"SSH development package upload failed: {exc}")
    else:
        result.warnings.append("No SSH deployment integration found for development package upload.")

    result.binding = ensure_development_binding(
        workspace=workspace,
        workspace_product=workspace_product,
        created_by=created_by,
        development_environment=env,
        ssh_integration=ssh_integration,
        warnings=result.warnings,
        r2=result.r2,
        ssh_upload=result.ssh_upload,
    )
    settings["fullstack_platform"] = "server"
    settings["development_environment"] = env
    settings["recommended_stack"] = SERVER_RECOMMENDED_STACK
    settings["starter_package"] = _documentation_package_manifest(
        workspace_product=workspace_product,
        product_database=product_database,
        environment=env,
        r2=None,
        platform="server",
    )
    settings["last_provisioning_warnings"] = result.warnings
    workspace_product.settings = settings
    workspace_product.save(update_fields=["settings", "updated_at"])
    return result


def ensure_cloudflare_binding(
    *,
    workspace: Workspace,
    workspace_product: WorkspaceProduct,
    created_by,
    cloudflare_integration: DeploymentIntegration | None,
    development_environment: dict[str, Any],
    warnings: list[str] | None = None,
    r2: dict[str, Any] | None = None,
    docs_package: dict[str, Any] | None = None,
) -> ProductDeploymentBinding:
    integration = cloudflare_integration or _placeholder_cloudflare_integration(workspace, development_environment)
    binding, _ = ProductDeploymentBinding.objects.update_or_create(
        workspace=workspace,
        workspace_product=workspace_product,
        environment="dev",
        component_type="worker",
        name="Cloudflare Worker / Pages",
        defaults={
            "deployment_integration": integration,
            "url": "",
            "status": "healthy" if cloudflare_integration else "unknown",
            "notes": "Auto-created Cloudflare full-stack App environment.",
            "metadata": {
                **development_environment,
                "r2": r2 or {},
                "starter_package": docs_package or {},
                "warnings": warnings or [],
            },
            "created_by": created_by,
        },
    )
    return binding


def ensure_development_binding(
    *,
    workspace: Workspace,
    workspace_product: WorkspaceProduct,
    created_by,
    development_environment: dict[str, Any],
    ssh_integration: DeploymentIntegration | None = None,
    warnings: list[str] | None = None,
    r2: dict[str, Any] | None = None,
    ssh_upload: dict[str, Any] | None = None,
) -> ProductDeploymentBinding:
    integration = ssh_integration or _placeholder_ssh_integration(workspace, development_environment)
    binding, _ = ProductDeploymentBinding.objects.update_or_create(
        workspace=workspace,
        workspace_product=workspace_product,
        environment="dev",
        component_type="backend",
        name="Development Environment",
        defaults={
            "deployment_integration": integration,
            "url": development_environment.get("dev_url") or "",
            "status": "healthy" if ssh_upload or ssh_integration else "unknown",
            "notes": "Auto-created full-stack App development environment.",
            "metadata": {
                **development_environment,
                "r2": r2 or {},
                "ssh_upload": ssh_upload or {},
                "warnings": warnings or [],
            },
            "created_by": created_by,
        },
    )
    return binding


def _select_ssh_integration(workspace_product: WorkspaceProduct) -> DeploymentIntegration | None:
    configured_id = str((workspace_product.settings or {}).get("ssh_integration_id") or "").strip()
    queryset = DeploymentIntegration.objects.filter(provider="ssh").order_by("environment", "-updated_at")
    if configured_id:
        integration = queryset.filter(pk=configured_id).first()
        if integration:
            return integration
    return (
        queryset.filter(environment="dev", status="healthy").first()
        or queryset.filter(environment="shared", status="healthy").first()
        or queryset.filter(status="healthy").first()
    )


def _select_cloudflare_integration(product_database: ProductDatabase | None) -> DeploymentIntegration | None:
    if product_database and product_database.database_service.integration_id:
        integration = product_database.database_service.integration
        if integration and integration.provider == "cloudflare":
            return integration
    return (
        DeploymentIntegration.objects.filter(provider="cloudflare", environment="dev", status="healthy").first()
        or DeploymentIntegration.objects.filter(provider="cloudflare", environment="shared", status="healthy").first()
        or DeploymentIntegration.objects.filter(provider="cloudflare", status="healthy").first()
    )


def _ensure_product_r2_bucket(workspace_product: WorkspaceProduct, integration: DeploymentIntegration) -> dict[str, Any]:
    api_token = str((integration.secret_config or {}).get("api_token") or "").strip()
    account_id = _cloudflare_account_id(integration)
    if not api_token or not account_id:
        raise ValueError("Cloudflare token or account id is missing")
    bucket = _r2_bucket_name(workspace_product)
    prefix = f"products/{workspace_product.product_definition.slug}".strip("/")
    ensure_r2_bucket(api_token, account_id, bucket)
    return {
        "provider": "cloudflare_r2",
        "integration_id": str(integration.id),
        "account_id": account_id,
        "bucket": bucket,
        "prefix": prefix,
        "endpoint_url": f"https://{account_id}.r2.cloudflarestorage.com",
        "status": "available",
    }


def _upload_development_package(
    *,
    workspace_product: WorkspaceProduct,
    product_database: ProductDatabase | None,
    ssh_integration: DeploymentIntegration,
    environment: dict[str, Any],
    r2: dict[str, Any] | None,
    platform: str,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as temp_dir:
        package_path = Path(temp_dir) / f"{workspace_product.product_definition.slug}-starter.zip"
        _write_development_package(
            package_path=package_path,
            workspace_product=workspace_product,
            product_database=product_database,
            environment=environment,
            r2=r2,
            platform=platform,
        )
        size_bytes = package_path.stat().st_size
        remote_path = server_upload_file(ssh_integration, package_path, environment["package_directory"])
    return {
        "remote_path": remote_path,
        "uploaded_at": int(timezone.now().timestamp()),
        "size_bytes": size_bytes,
    }


def _write_development_package(
    *,
    package_path: Path,
    workspace_product: WorkspaceProduct,
    product_database: ProductDatabase | None,
    environment: dict[str, Any],
    r2: dict[str, Any] | None,
    platform: str,
) -> None:
    manifest = _documentation_package_manifest(
        workspace_product=workspace_product,
        product_database=product_database,
        environment=environment,
        r2=r2,
        platform=platform,
    )
    readme = (
        f"# {manifest['name']}\n\n"
        "This package contains SoloAPI product documentation and environment variables only.\n\n"
        "## Platform\n\n"
        f"{platform}\n\n"
        "## Environment\n\n"
        "Copy `.env.example` into your own project and fill secrets locally.\n"
    )
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("soloapi-manifest.json", json.dumps(manifest, indent=2))
        archive.writestr(".env.example", _env_example(manifest))
        archive.writestr("README.md", readme)


def _database_manifest(product_database: ProductDatabase | None) -> dict[str, Any]:
    if not product_database:
        return {"status": "missing"}
    service = product_database.database_service
    return {
        "id": str(product_database.id),
        "name": product_database.name,
        "display_name": product_database.display_name,
        "service_type": service.service_type,
        "external_database_id": product_database.external_database_id,
        "connection_preview": product_database.connection_preview or {},
        "status": product_database.status,
    }


def _env_example(manifest: dict[str, Any]) -> str:
    database = manifest.get("database") or {}
    storage = manifest.get("storage") or {}
    return "\n".join(
        [
            f"SOLOAPI_PRODUCT_ID={manifest['product_id']}",
            f"SOLOAPI_WORKSPACE_ID={manifest['workspace_id']}",
            f"SOLOAPI_PRODUCT_SLUG={manifest['slug']}",
            f"DATABASE_NAME={database.get('name', '')}",
            f"CLOUDFLARE_D1_DATABASE_ID={database.get('external_database_id', '')}",
            f"CLOUDFLARE_R2_BUCKET={storage.get('bucket', '')}",
            f"CLOUDFLARE_R2_PREFIX={storage.get('prefix', '')}",
            f"SOLOAPI_FULLSTACK_PLATFORM={manifest.get('platform', '')}",
            "",
        ]
    )


def _documentation_package_manifest(
    *,
    workspace_product: WorkspaceProduct,
    product_database: ProductDatabase | None,
    environment: dict[str, Any],
    r2: dict[str, Any] | None,
    platform: str,
) -> dict[str, Any]:
    return {
        "product_id": str(workspace_product.id),
        "workspace_id": str(workspace_product.workspace_id),
        "slug": workspace_product.product_definition.slug,
        "name": workspace_product.instance_name or workspace_product.product_definition.name,
        "platform": platform,
        "package_type": "docs_env_only",
        "repository_url": environment.get("repository_url"),
        "workspace_path": environment.get("workspace_path"),
        "database": _database_manifest(product_database),
        "storage": r2 or {},
        "recommended_stack": environment.get("recommended_stack") or {},
        "files": ["soloapi-manifest.json", ".env.example", "README.md"],
        "created_at": int(timezone.now().timestamp()),
    }


def _normalize_platform(platform: str | None) -> str:
    value = (platform or "server").strip()
    if value in {"cloudflare", "cloudflare_fullstack"}:
        return "cloudflare"
    return "server"


def _placeholder_ssh_integration(workspace: Workspace, development_environment: dict[str, Any]) -> DeploymentIntegration:
    integration, _ = DeploymentIntegration.objects.get_or_create(
        provider="ssh",
        name=f"{workspace.slug} development host",
        environment="dev",
        defaults={
            "status": "unknown",
            "public_config": {
                "host_alias": development_environment["host_alias"],
                "workspace_path": development_environment["workspace_path"],
            },
            "metadata": {"managed_by": "soloapi_fullstack_app", "placeholder": True},
            "capabilities": [
                {"key": "ssh", "label": "SSH", "status": "pending"},
                {"key": "vscode", "label": "VS Code Remote", "status": "pending"},
            ],
        },
    )
    return integration


def _placeholder_cloudflare_integration(
    workspace: Workspace, development_environment: dict[str, Any]
) -> DeploymentIntegration:
    integration, _ = DeploymentIntegration.objects.get_or_create(
        provider="cloudflare",
        name=f"{workspace.slug} Cloudflare",
        environment="dev",
        defaults={
            "status": "unknown",
            "public_config": {
                "project_name": development_environment["project_name"],
            },
            "metadata": {"managed_by": "soloapi_cloudflare_fullstack", "placeholder": True},
            "capabilities": [
                {"key": "workers", "label": "Workers", "status": "pending"},
                {"key": "pages", "label": "Pages", "status": "pending"},
                {"key": "d1", "label": "D1", "status": "pending"},
                {"key": "r2", "label": "R2", "status": "pending"},
            ],
        },
    )
    return integration


def _r2_bucket_name(workspace_product: WorkspaceProduct) -> str:
    workspace_slug = workspace_product.workspace.slug or "workspace"
    product_slug = workspace_product.product_definition.slug or "app"
    raw = f"soloapi-{workspace_slug}-{product_slug}".lower()
    bucket = re.sub(r"[^a-z0-9.-]+", "-", raw).strip(".-")
    bucket = re.sub(r"-{2,}", "-", bucket)
    return bucket[:63].strip(".-") or "soloapi-app"


def _cloudflare_project_name(workspace: Workspace, slug: str) -> str:
    raw = f"{workspace.slug}-{slug}".lower()
    project = re.sub(r"[^a-z0-9-]+", "-", raw).strip("-")
    project = re.sub(r"-{2,}", "-", project)
    return project[:58].strip("-") or "soloapi-app"
