import getpass
import os
from typing import Any
from uuid import UUID

from django.shortcuts import get_object_or_404
from gateway.api.deps import _require_admin
from gateway.models import DeploymentIntegration
from gateway.services.deployment_integrations import (
    integration_to_dict,
    probe_aliyun,
    probe_cloudflare,
    probe_local_ssh,
    probe_ssh,
    probe_tencent,
    save_probe_result,
)
from ninja import Router, Schema
from ninja.errors import HttpError

router = Router(tags=["Admin"])


class DeploymentIntegrationOut(Schema):
    id: str
    provider: str
    name: str
    environment: str = "shared"
    status: str
    public_config: dict[str, Any] = {}
    secret_preview: dict[str, str] = {}
    permissions: list[dict[str, Any]] = []
    capabilities: Any = []
    metadata: dict[str, Any] = {}
    last_checked_at: int | None = None
    last_error: str = ""
    created_at: int | None = None
    updated_at: int | None = None


class CloudflareConnectIn(Schema):
    name: str = "Cloudflare"
    environment: str = "shared"
    account_id: str = ""
    api_token: str


class TencentConnectIn(Schema):
    name: str = "Tencent Cloud"
    environment: str = "shared"
    secret_id: str
    secret_key: str
    region: str = "ap-guangzhou"


class AliyunConnectIn(Schema):
    name: str = "Alibaba Cloud"
    environment: str = "shared"
    access_key_id: str
    access_key_secret: str
    region: str = "cn-hangzhou"


class SSHConnectIn(Schema):
    name: str = "SSH Server"
    environment: str = "shared"
    host: str
    port: int = 22
    username: str = ""
    private_key: str = ""
    key_path: str = ""


def _serialize(integration: DeploymentIntegration) -> dict[str, Any]:
    return integration_to_dict(integration)


def _environment(value: str | None) -> str:
    value = (value or "shared").strip()
    choices = {choice[0] for choice in DeploymentIntegration.ENVIRONMENT_CHOICES}
    if value not in choices:
        raise HttpError(400, "Invalid deployment integration environment")
    return value


@router.get("/admin/deployments/integrations", response=list[DeploymentIntegrationOut])
@_require_admin
def list_deployment_integrations(request):
    return [_serialize(item) for item in DeploymentIntegration.objects.all()]


@router.get("/admin/deployments/ssh-local-defaults")
@_require_admin
def get_local_ssh_defaults(request):
    username = os.environ.get("USER") or os.environ.get("USERNAME") or getpass.getuser()
    return {
        "name": "本机 SSH",
        "environment": "dev",
        "host": "localhost",
        "port": 22,
        "username": username,
        "private_key": "",
        "key_path": "",
    }


@router.post("/admin/deployments/ssh-local", response=DeploymentIntegrationOut)
@_require_admin
def connect_local_ssh(request):
    username = os.environ.get("USER") or os.environ.get("USERNAME") or getpass.getuser()
    integration = DeploymentIntegration.objects.filter(provider="ssh", metadata__local_builtin=True).first()
    if not integration:
        integration = DeploymentIntegration.objects.create(provider="ssh")
    integration.name = "本机 SSH"
    integration.environment = "dev"
    integration.public_config = {
        "host": "localhost",
        "port": 22,
        "username": username,
        "key_path": "",
        "local": True,
    }
    integration.secret_config = {}
    metadata = dict(integration.metadata or {})
    metadata.update({"local_builtin": True, "managed_by": "soloapi"})
    integration.metadata = metadata
    integration.status = "unknown"
    integration.save()
    try:
        result = probe_local_ssh()
    except Exception as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:4000]
        integration.save()
        raise HttpError(400, f"Local SSH probe failed: {exc}")
    save_probe_result(integration, result)
    return _serialize(integration)


@router.post("/admin/deployments/cloudflare", response=DeploymentIntegrationOut)
@_require_admin
def connect_cloudflare(request, payload: CloudflareConnectIn):
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name=payload.name.strip() or "Cloudflare",
        environment=_environment(payload.environment),
        public_config={"account_id": payload.account_id.strip()},
        secret_config={"api_token": payload.api_token.strip()},
        status="unknown",
    )
    try:
        result = probe_cloudflare(payload.api_token.strip(), account_id=payload.account_id.strip())
    except Exception as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:4000]
        integration.save()
        raise HttpError(400, f"Cloudflare probe failed: {exc}")
    save_probe_result(integration, result)
    return _serialize(integration)


@router.post("/admin/deployments/tencent", response=DeploymentIntegrationOut)
@_require_admin
def connect_tencent(request, payload: TencentConnectIn):
    integration = DeploymentIntegration.objects.create(
        provider="tencent",
        name=payload.name.strip() or "Tencent Cloud",
        environment=_environment(payload.environment),
        public_config={"region": payload.region.strip() or "ap-guangzhou"},
        secret_config={"secret_id": payload.secret_id.strip(), "secret_key": payload.secret_key.strip()},
        status="unknown",
    )
    try:
        result = probe_tencent(
            secret_id=payload.secret_id.strip(),
            secret_key=payload.secret_key.strip(),
            region=payload.region.strip() or "ap-guangzhou",
        )
    except Exception as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:4000]
        integration.save()
        raise HttpError(400, f"Tencent Cloud probe failed: {exc}")
    save_probe_result(integration, result)
    return _serialize(integration)


@router.post("/admin/deployments/aliyun", response=DeploymentIntegrationOut)
@_require_admin
def connect_aliyun(request, payload: AliyunConnectIn):
    integration = DeploymentIntegration.objects.create(
        provider="aliyun",
        name=payload.name.strip() or "Alibaba Cloud",
        environment=_environment(payload.environment),
        public_config={"region": payload.region.strip() or "cn-hangzhou"},
        secret_config={
            "access_key_id": payload.access_key_id.strip(),
            "access_key_secret": payload.access_key_secret.strip(),
        },
        status="unknown",
    )
    try:
        result = probe_aliyun(
            access_key_id=payload.access_key_id.strip(),
            access_key_secret=payload.access_key_secret.strip(),
            region=payload.region.strip() or "cn-hangzhou",
        )
    except Exception as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:4000]
        integration.save()
        raise HttpError(400, f"Alibaba Cloud probe failed: {exc}")
    save_probe_result(integration, result)
    return _serialize(integration)


@router.post("/admin/deployments/ssh", response=DeploymentIntegrationOut)
@_require_admin
def connect_ssh(request, payload: SSHConnectIn):
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name=payload.name.strip() or payload.host.strip(),
        environment=_environment(payload.environment),
        public_config={
            "host": payload.host.strip(),
            "port": payload.port,
            "username": payload.username.strip(),
            "key_path": payload.key_path.strip(),
        },
        secret_config={"private_key": payload.private_key.strip()} if payload.private_key.strip() else {},
        status="unknown",
    )
    try:
        result = probe_ssh(
            host=payload.host.strip(),
            port=payload.port,
            username=payload.username.strip(),
            private_key=payload.private_key.strip(),
            key_path=payload.key_path.strip(),
        )
    except Exception as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:4000]
        integration.save()
        raise HttpError(400, f"SSH probe failed: {exc}")
    save_probe_result(integration, result)
    return _serialize(integration)


@router.post("/admin/deployments/integrations/{integration_id}/refresh", response=DeploymentIntegrationOut)
@_require_admin
def refresh_deployment_integration(request, integration_id: UUID):
    integration = get_object_or_404(DeploymentIntegration, id=integration_id)
    secrets = integration.secret_config or {}
    public = integration.public_config or {}
    try:
        if integration.provider == "cloudflare":
            result = probe_cloudflare(
                str(secrets.get("api_token") or ""),
                account_id=str(public.get("account_id") or ""),
            )
        elif integration.provider == "tencent":
            result = probe_tencent(
                secret_id=str(secrets.get("secret_id") or ""),
                secret_key=str(secrets.get("secret_key") or ""),
                region=str(public.get("region") or "ap-guangzhou"),
            )
        elif integration.provider == "aliyun":
            result = probe_aliyun(
                access_key_id=str(secrets.get("access_key_id") or ""),
                access_key_secret=str(secrets.get("access_key_secret") or ""),
                region=str(public.get("region") or "cn-hangzhou"),
            )
        elif integration.provider == "ssh":
            if public.get("local") or (integration.metadata or {}).get("local_builtin"):
                result = probe_local_ssh()
            else:
                result = probe_ssh(
                    host=str(public.get("host") or ""),
                    port=int(public.get("port") or 22),
                    username=str(public.get("username") or ""),
                    private_key=str(secrets.get("private_key") or ""),
                    key_path=str(public.get("key_path") or ""),
                )
        else:
            raise HttpError(400, f"Unsupported integration provider: {integration.provider}")
    except HttpError:
        raise
    except Exception as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:4000]
        integration.save()
        raise HttpError(400, f"Integration refresh failed: {exc}")
    save_probe_result(integration, result)
    return _serialize(integration)


@router.delete("/admin/deployments/integrations/{integration_id}")
@_require_admin
def delete_deployment_integration(request, integration_id: UUID):
    integration = get_object_or_404(DeploymentIntegration, id=integration_id)
    integration.delete()
    return {"detail": "deleted"}
