from typing import Any
from uuid import UUID

from django.shortcuts import get_object_or_404
from gateway.api.deps import _require_admin
from gateway.models import DeploymentIntegration
from gateway.services.deployment_integrations import (
    integration_to_dict,
    probe_cloudflare,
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
    status: str
    public_config: dict[str, Any] = {}
    secret_preview: dict[str, str] = {}
    permissions: list[dict[str, Any]] = []
    capabilities: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}
    last_checked_at: int | None = None
    last_error: str = ""
    created_at: int | None = None
    updated_at: int | None = None


class CloudflareConnectIn(Schema):
    name: str = "Cloudflare"
    account_id: str = ""
    api_token: str


class TencentConnectIn(Schema):
    name: str = "Tencent Cloud"
    secret_id: str
    secret_key: str
    region: str = "ap-guangzhou"


class SSHConnectIn(Schema):
    name: str = "SSH Server"
    host: str
    port: int = 22
    username: str = ""
    private_key: str = ""
    key_path: str = ""


def _serialize(integration: DeploymentIntegration) -> dict[str, Any]:
    return integration_to_dict(integration)


@router.get("/admin/deployments/integrations", response=list[DeploymentIntegrationOut])
@_require_admin
def list_deployment_integrations(request):
    return [_serialize(item) for item in DeploymentIntegration.objects.all()]


@router.post("/admin/deployments/cloudflare", response=DeploymentIntegrationOut)
@_require_admin
def connect_cloudflare(request, payload: CloudflareConnectIn):
    integration = DeploymentIntegration.objects.create(
        provider="cloudflare",
        name=payload.name.strip() or "Cloudflare",
        public_config={"account_id": payload.account_id.strip()},
        secret_config={"api_token": payload.api_token.strip()},
        status="unknown",
    )
    try:
        result = probe_cloudflare(payload.api_token.strip())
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


@router.post("/admin/deployments/ssh", response=DeploymentIntegrationOut)
@_require_admin
def connect_ssh(request, payload: SSHConnectIn):
    integration = DeploymentIntegration.objects.create(
        provider="ssh",
        name=payload.name.strip() or payload.host.strip(),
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
            result = probe_cloudflare(str(secrets.get("api_token") or ""))
        elif integration.provider == "tencent":
            result = probe_tencent(
                secret_id=str(secrets.get("secret_id") or ""),
                secret_key=str(secrets.get("secret_key") or ""),
                region=str(public.get("region") or "ap-guangzhou"),
            )
        elif integration.provider == "ssh":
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
