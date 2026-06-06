from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import os
import shutil
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from django.conf import settings
from django.core import management
from django.utils import timezone
from gateway.models import BackupFileRecord, BackupPlan, DeploymentIntegration, GatewaySettings

BACKUP_APP_LABELS = ("users", "workspaces", "wallet", "products", "billing", "gateway", "payment")
BACKUP_FREQUENCIES = {
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "monthly": timedelta(days=30),
}
R2_TOKEN_PERMISSION_NAMES = {
    "Workers R2 Storage Read",
    "Workers R2 Storage Write",
    "Workers R2 Storage Bucket Item Read",
    "Workers R2 Storage Bucket Item Write",
}


@dataclass(frozen=True)
class R2Config:
    enabled: bool
    account_id: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    endpoint_url: str
    prefix: str

    @property
    def is_complete(self) -> bool:
        return bool(self.account_id and self.bucket and self.access_key_id and self.secret_access_key)


def backup_dir() -> Path:
    path = Path(settings.BASE_DIR) / "data" / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_backups() -> list[dict]:
    backups = []
    for file_path in sorted(backup_dir().glob("*.json.gz"), reverse=True):
        backups.append(
            {
                "filename": file_path.name,
                "size_bytes": file_path.stat().st_size,
                "created_at": int(file_path.stat().st_mtime),
            }
        )
    for file_path in sorted(backup_dir().glob("*.db"), reverse=True):
        backups.append(
            {
                "filename": file_path.name,
                "size_bytes": file_path.stat().st_size,
                "created_at": int(file_path.stat().st_mtime),
            }
        )
    backups.sort(key=lambda backup: backup["created_at"], reverse=True)
    return backups


def dump_project_data(stdout):
    management.call_command("dumpdata", *BACKUP_APP_LABELS, indent=2, stdout=stdout)


def create_backup(*, reason: str, upload_remote: bool = True) -> dict:
    backup_file, result, content = create_local_backup_file(reason=reason)

    gateway_settings = GatewaySettings.load()
    gateway_settings.backup_last_run_at = timezone.now()
    gateway_settings.save(update_fields=["backup_last_run_at", "updated_at"])

    if upload_remote:
        upload_result = upload_backup_file_to_target(backup_file, content=content)
        result.update(upload_result)

    return result


def create_local_backup_file(*, reason: str) -> tuple[Path, dict, bytes]:
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    backup_file = backup_dir() / f"backup_{timestamp}.json.gz"

    buf = io.StringIO()
    dump_project_data(buf)
    content = _gzip_text(buf.getvalue())
    backup_file.write_bytes(content)

    return (
        backup_file,
        {
            "filename": backup_file.name,
            "size_bytes": backup_file.stat().st_size,
            "created_at": int(backup_file.stat().st_mtime),
            "reason": reason,
            "remote_uploaded": False,
            "remote_key": None,
            "remote_error": None,
        },
        content,
    )


def next_backup_at(gateway_settings: GatewaySettings) -> int | None:
    if not gateway_settings.backup_auto_enabled:
        return None
    delta = BACKUP_FREQUENCIES.get(gateway_settings.backup_frequency)
    if not delta:
        return None
    if gateway_settings.backup_last_run_at:
        return int((gateway_settings.backup_last_run_at + delta).timestamp())
    return int(timezone.now().timestamp())


def backup_is_due(gateway_settings: GatewaySettings | None = None) -> bool:
    gateway_settings = gateway_settings or GatewaySettings.load()
    if not gateway_settings.backup_auto_enabled:
        return False
    delta = BACKUP_FREQUENCIES.get(gateway_settings.backup_frequency)
    if not delta:
        return False
    if not gateway_settings.backup_last_run_at:
        return True
    return timezone.now() >= gateway_settings.backup_last_run_at + delta


def backup_plan_next_run_at(plan: BackupPlan) -> int | None:
    if not plan.enabled or plan.frequency == "manual":
        return None
    delta = BACKUP_FREQUENCIES.get(plan.frequency)
    if not delta:
        return None
    if plan.last_run_at:
        return int((plan.last_run_at + delta).timestamp())
    return int(timezone.now().timestamp())


def backup_plan_is_due(plan: BackupPlan) -> bool:
    if not plan.enabled or plan.frequency == "manual":
        return False
    delta = BACKUP_FREQUENCIES.get(plan.frequency)
    if not delta:
        return False
    if not plan.last_run_at:
        return True
    return timezone.now() >= plan.last_run_at + delta


def backup_r2_settings_to_dict(gateway_settings: GatewaySettings) -> dict:
    return {
        "enabled": gateway_settings.backup_r2_enabled,
        "account_id": gateway_settings.backup_r2_account_id or "",
        "bucket": gateway_settings.backup_r2_bucket or "",
        "access_key_id": gateway_settings.backup_r2_access_key_id or "",
        "secret_access_key": mask_secret(gateway_settings.backup_r2_secret_access_key),
        "endpoint_url": gateway_settings.backup_r2_endpoint_url or "",
        "prefix": gateway_settings.backup_r2_prefix or "soloapi-backups",
        "last_upload_key": gateway_settings.backup_r2_last_upload_key or "",
        "last_upload_at": int(gateway_settings.backup_r2_last_upload_at.timestamp())
        if gateway_settings.backup_r2_last_upload_at
        else None,
        "last_error": gateway_settings.backup_r2_last_error or "",
    }


def backup_target_settings_to_dict(gateway_settings: GatewaySettings) -> dict:
    return {
        "target": gateway_settings.backup_target or "local",
        "cloudflare_integration_id": str(gateway_settings.backup_cloudflare_integration_id or ""),
        "server_integration_id": str(gateway_settings.backup_server_integration_id or ""),
        "server_directory": gateway_settings.backup_server_directory or "",
        "server_last_upload_path": gateway_settings.backup_server_last_upload_path or "",
        "server_last_upload_at": int(gateway_settings.backup_server_last_upload_at.timestamp())
        if gateway_settings.backup_server_last_upload_at
        else None,
        "server_last_error": gateway_settings.backup_server_last_error or "",
    }


def update_backup_target_settings(data: dict) -> GatewaySettings:
    gateway_settings = GatewaySettings.load()
    if "target" in data:
        target = (data.get("target") or "local").strip()
        if target not in {"local", "r2", "server"}:
            raise ValueError("Invalid backup target")
        gateway_settings.backup_target = target
        gateway_settings.backup_r2_enabled = target == "r2"
    if "cloudflare_integration_id" in data:
        gateway_settings.backup_cloudflare_integration_id = data.get("cloudflare_integration_id") or None
    if "server_integration_id" in data:
        gateway_settings.backup_server_integration_id = data.get("server_integration_id") or None
    if "server_directory" in data:
        gateway_settings.backup_server_directory = (data.get("server_directory") or "").strip()

    if gateway_settings.backup_cloudflare_integration_id:
        integration = DeploymentIntegration.objects.filter(
            id=gateway_settings.backup_cloudflare_integration_id, provider="cloudflare"
        ).first()
        if integration:
            public_config = integration.public_config or {}
            account_id = str(public_config.get("account_id") or "").strip()
            if account_id:
                gateway_settings.backup_r2_account_id = account_id
                if not gateway_settings.backup_r2_endpoint_url:
                    gateway_settings.backup_r2_endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"

    gateway_settings.save()
    return gateway_settings


def backup_plan_to_dict(plan: BackupPlan) -> dict:
    return {
        "id": str(plan.id),
        "name": plan.name or "",
        "enabled": plan.enabled,
        "target": plan.target,
        "mode": plan.mode,
        "frequency": plan.frequency,
        "cloudflare_integration_id": str(plan.cloudflare_integration_id or ""),
        "server_integration_id": str(plan.server_integration_id or ""),
        "server_directory": plan.server_directory or "",
        "r2_account_id": plan.r2_account_id or "",
        "r2_bucket": plan.r2_bucket or "",
        "r2_access_key_id": plan.r2_access_key_id or "",
        "r2_secret_access_key": mask_secret(plan.r2_secret_access_key),
        "r2_endpoint_url": plan.r2_endpoint_url or "",
        "r2_prefix": plan.r2_prefix or "soloapi-backups",
        "r2_token_id": plan.r2_token_id or "",
        "r2_token_name": plan.r2_token_name or "",
        "retention_count": plan.retention_count,
        "last_run_at": int(plan.last_run_at.timestamp()) if plan.last_run_at else None,
        "last_success_at": int(plan.last_success_at.timestamp()) if plan.last_success_at else None,
        "next_run_at": backup_plan_next_run_at(plan),
        "last_upload_key": plan.last_upload_key or "",
        "last_error": plan.last_error or "",
        "created_at": int(plan.created_at.timestamp()) if plan.created_at else None,
        "updated_at": int(plan.updated_at.timestamp()) if plan.updated_at else None,
    }


def list_backup_plans() -> list[dict]:
    return [backup_plan_to_dict(plan) for plan in BackupPlan.objects.all()]


def backup_file_record_to_dict(record: BackupFileRecord) -> dict:
    return {
        "id": str(record.id),
        "plan_id": str(record.plan_id or ""),
        "filename": record.filename,
        "size_bytes": record.size_bytes,
        "created_at": int(record.created_at.timestamp()) if record.created_at else None,
        "reason": record.reason or "",
        "target": record.target or "",
        "remote_uploaded": record.remote_uploaded,
        "remote_key": record.remote_key or "",
        "remote_error": record.remote_error or "",
    }


def list_backup_plan_records(plan: BackupPlan) -> list[dict]:
    return [backup_file_record_to_dict(record) for record in plan.file_records.all()]


def update_backup_plan(plan: BackupPlan, data: dict) -> BackupPlan:
    secret = data.get("r2_secret_access_key")
    if isinstance(secret, str) and secret.startswith("****"):
        data.pop("r2_secret_access_key", None)
    for api_name, model_name in {
        "name": "name",
        "enabled": "enabled",
        "target": "target",
        "mode": "mode",
        "frequency": "frequency",
        "cloudflare_integration_id": "cloudflare_integration_id",
        "server_integration_id": "server_integration_id",
        "server_directory": "server_directory",
        "r2_account_id": "r2_account_id",
        "r2_bucket": "r2_bucket",
        "r2_access_key_id": "r2_access_key_id",
        "r2_secret_access_key": "r2_secret_access_key",
        "r2_endpoint_url": "r2_endpoint_url",
        "r2_prefix": "r2_prefix",
        "retention_count": "retention_count",
    }.items():
        if api_name not in data:
            continue
        value = data[api_name]
        if api_name in {"cloudflare_integration_id", "server_integration_id"}:
            value = value or None
        elif api_name == "retention_count":
            value = max(1, int(value or 1))
        elif isinstance(value, str):
            value = value.strip()
        setattr(plan, model_name, value)

    if plan.target not in {"local", "r2", "server"}:
        raise ValueError("Invalid backup target")
    if plan.mode not in {"auto", "manual"}:
        raise ValueError("Invalid backup mode")
    if plan.frequency not in {"manual", "daily", "weekly", "monthly"}:
        raise ValueError("Invalid backup frequency")

    if plan.target == "r2" and plan.cloudflare_integration_id and not plan.r2_account_id:
        integration = DeploymentIntegration.objects.filter(
            id=plan.cloudflare_integration_id, provider="cloudflare"
        ).first()
        if integration:
            account_id = str((integration.public_config or {}).get("account_id") or "").strip()
            if account_id:
                plan.r2_account_id = account_id
                if not plan.r2_endpoint_url:
                    plan.r2_endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"
    if plan.target == "r2" and not plan.r2_bucket:
        plan.r2_bucket = "soloapi-backups"
    if plan.target == "r2" and not plan.r2_prefix:
        plan.r2_prefix = "soloapi-backups"
    if plan.name == "":
        plan.name = default_backup_plan_name(plan)

    plan.save()
    return plan


def create_backup_plan(data: dict) -> BackupPlan:
    plan = BackupPlan()
    return update_backup_plan(plan, data)


def default_backup_plan_name(plan: BackupPlan) -> str:
    if plan.target == "r2":
        return "Cloudflare R2 backup"
    if plan.target == "server":
        return "Server directory backup"
    return "Local backup"


def execute_backup_plan(plan: BackupPlan, *, reason: str = "manual plan backup") -> dict:
    backup_file, result, content = create_local_backup_file(reason=reason)
    plan.last_run_at = timezone.now()
    try:
        upload_result = upload_backup_file_to_plan(plan, backup_file, content=content)
        result.update(upload_result)
    except Exception as exc:
        error = str(exc)
        result.update({"remote_uploaded": False, "remote_key": None, "remote_error": error})
        plan.last_error = error[:4000]
        create_backup_file_record(plan, result)
        plan.save(update_fields=["last_run_at", "last_error", "updated_at"])
        enforce_backup_plan_retention(plan)
        return result

    if result.get("remote_error"):
        plan.last_error = str(result["remote_error"])[:4000]
    else:
        plan.last_error = ""
        plan.last_success_at = timezone.now()
        plan.last_upload_key = result.get("remote_key") or ""
    plan.save(update_fields=["last_run_at", "last_success_at", "last_upload_key", "last_error", "updated_at"])
    create_backup_file_record(plan, result)
    enforce_backup_plan_retention(plan)
    return result


def create_backup_file_record(plan: BackupPlan, result: dict) -> BackupFileRecord:
    return BackupFileRecord.objects.create(
        plan=plan,
        filename=result["filename"],
        size_bytes=int(result.get("size_bytes") or 0),
        reason=result.get("reason") or "",
        target=plan.target,
        remote_uploaded=bool(result.get("remote_uploaded")),
        remote_key=result.get("remote_key") or "",
        remote_error=result.get("remote_error") or "",
    )


def enforce_backup_plan_retention(plan: BackupPlan) -> None:
    keep = max(1, int(plan.retention_count or 1))
    old_records = list(plan.file_records.order_by("-created_at")[keep:])
    for record in old_records:
        try:
            delete_backup_record_file(record)
        except Exception as exc:
            record.remote_error = f"Retention cleanup failed: {exc}"[:4000]
            record.save(update_fields=["remote_error"])
            continue
        record.delete()


def delete_backup_record_file(record: BackupFileRecord) -> None:
    if record.filename and ".." not in record.filename:
        (backup_dir() / record.filename).unlink(missing_ok=True)
    if not record.remote_uploaded or not record.remote_key or not record.plan_id:
        return
    if record.target == "r2":
        config = r2_config_from_plan(record.plan)
        if not config.is_complete:
            raise ValueError("Cloudflare R2 configuration is incomplete")
        r2_request(config, "DELETE", record.remote_key)
        return
    if record.target == "server":
        plan = record.plan
        if not plan.server_integration_id:
            raise ValueError("No server integration selected")
        integration = DeploymentIntegration.objects.filter(id=plan.server_integration_id, provider="ssh").first()
        if not integration:
            raise ValueError("Selected server integration was not found")
        _run_ssh(integration, f"rm -f {shlex.quote(record.remote_key)}")


def run_due_backup_plans() -> list[tuple[BackupPlan, dict]]:
    results = []
    for plan in BackupPlan.objects.filter(enabled=True).order_by("target", "name", "created_at"):
        if backup_plan_is_due(plan):
            results.append((plan, execute_backup_plan(plan, reason="scheduled plan backup")))
    return results


def upload_backup_file_to_plan(plan: BackupPlan, file_path: Path, *, content: bytes | None = None) -> dict:
    if plan.target == "local":
        return {"remote_uploaded": False, "remote_key": None, "remote_error": None}
    if plan.target == "server":
        return upload_backup_file_to_server_plan(plan, file_path)
    if plan.target == "r2":
        if plan.mode == "auto" and not (plan.r2_access_key_id and plan.r2_secret_access_key):
            provision_r2_plan(plan)
        return upload_backup_file_to_r2_plan(plan, file_path, content=content)
    raise ValueError("Invalid backup target")


def upload_backup_file_to_server_plan(plan: BackupPlan, file_path: Path) -> dict:
    if not plan.server_integration_id:
        return {"remote_uploaded": False, "remote_key": None, "remote_error": "No server integration selected"}
    if not (plan.server_directory or "").strip():
        return {"remote_uploaded": False, "remote_key": None, "remote_error": "No server backup directory configured"}
    integration = DeploymentIntegration.objects.filter(id=plan.server_integration_id, provider="ssh").first()
    if not integration:
        return {
            "remote_uploaded": False,
            "remote_key": None,
            "remote_error": "Selected server integration was not found",
        }
    remote_path = server_upload_file(integration, file_path, plan.server_directory)
    return {"remote_uploaded": True, "remote_key": remote_path, "remote_error": None}


def upload_backup_file_to_r2_plan(plan: BackupPlan, file_path: Path, *, content: bytes | None = None) -> dict:
    config = r2_config_from_plan(plan)
    if not config.is_complete:
        return {
            "remote_uploaded": False,
            "remote_key": None,
            "remote_error": "Cloudflare R2 configuration is incomplete",
        }
    content = content if content is not None else file_path.read_bytes()
    key = _join_object_key(config.prefix, file_path.name)
    r2_request(config, "PUT", key, content=content, content_type="application/gzip")
    return {"remote_uploaded": True, "remote_key": key, "remote_error": None}


def test_backup_plan(plan: BackupPlan) -> dict:
    if plan.target == "server":
        timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as test_file:
            test_file.write(f"SoloAPI server backup plan test {timestamp}\n")
            test_path = Path(test_file.name)
        try:
            result = upload_backup_file_to_server_plan(plan, test_path)
            if not result["remote_uploaded"]:
                raise ValueError(result["remote_error"])
            integration = DeploymentIntegration.objects.get(id=plan.server_integration_id, provider="ssh")
            _run_ssh(
                integration, f"test -s {shlex.quote(result['remote_key'])} && rm -f {shlex.quote(result['remote_key'])}"
            )
            return {"success": True, "message": "Server directory upload test succeeded", "key": result["remote_key"]}
        finally:
            test_path.unlink(missing_ok=True)
    if plan.target == "r2":
        if plan.mode == "auto" and not (plan.r2_access_key_id and plan.r2_secret_access_key):
            provision_r2_plan(plan)
        config = r2_config_from_plan(plan)
        if not config.is_complete:
            raise ValueError("Cloudflare R2 configuration is incomplete")
        timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
        key = _join_object_key(config.prefix, f"_healthcheck/soloapi-plan-r2-test-{timestamp}.txt")
        content = f"SoloAPI R2 backup plan test {timestamp}\n".encode()
        r2_request(config, "PUT", key, content=content, content_type="text/plain; charset=utf-8")
        r2_request(config, "HEAD", key)
        r2_request(config, "DELETE", key)
        return {"success": True, "message": "Cloudflare R2 upload test succeeded", "key": key}
    return {"success": True, "message": "Local backup plan does not require remote testing", "key": ""}


def provision_r2_plan(plan: BackupPlan) -> BackupPlan:
    if not plan.cloudflare_integration_id:
        raise ValueError("No Cloudflare integration selected")
    integration = DeploymentIntegration.objects.get(id=plan.cloudflare_integration_id, provider="cloudflare")
    api_token = str((integration.secret_config or {}).get("api_token") or "").strip()
    if not api_token:
        raise ValueError("Selected Cloudflare integration does not have an API token")
    account_id = plan.r2_account_id or str((integration.public_config or {}).get("account_id") or "").strip()
    if not account_id:
        raise ValueError("Cloudflare account ID is required")
    bucket = (plan.r2_bucket or "soloapi-backups").strip()
    prefix = (plan.r2_prefix or "soloapi-backups").strip().strip("/")

    ensure_r2_bucket(api_token, account_id, bucket)
    token = create_cloudflare_r2_token(api_token, account_id, bucket, plan.name or "SoloAPI R2 Backup")
    token_id = token.get("id") or ""
    token_value = token.get("value") or ""
    if not token_id or not token_value:
        raise ValueError("Cloudflare did not return token id/value for R2 credentials")

    plan.r2_account_id = account_id
    plan.r2_bucket = bucket
    plan.r2_prefix = prefix
    plan.r2_endpoint_url = plan.r2_endpoint_url or f"https://{account_id}.r2.cloudflarestorage.com"
    plan.r2_access_key_id = token_id
    plan.r2_secret_access_key = hashlib.sha256(token_value.encode("utf-8")).hexdigest()
    plan.r2_token_id = token_id
    plan.r2_token_name = token.get("name") or plan.r2_token_name or plan.name or "SoloAPI R2 Backup"
    plan.save()
    return plan


def ensure_r2_bucket(api_token: str, account_id: str, bucket: str) -> None:
    path = f"/accounts/{account_id}/r2/buckets/{bucket}"
    response = cloudflare_api_request(api_token, "GET", path)
    if response.status_code == 200:
        return
    if response.status_code not in {404, 400}:
        raise RuntimeError(f"Cloudflare bucket lookup failed: {_cloudflare_error(response)}")
    create_response = cloudflare_api_request(api_token, "POST", f"/accounts/{account_id}/r2/buckets", {"name": bucket})
    if create_response.status_code >= 400:
        message = _cloudflare_error(create_response)
        if "already exists" not in message.lower():
            raise RuntimeError(f"Cloudflare bucket create failed: {message}")


def create_cloudflare_r2_token(api_token: str, account_id: str, bucket: str, plan_name: str) -> dict:
    permission_groups = cloudflare_r2_permission_groups(api_token, account_id)
    if not permission_groups:
        raise ValueError("No Cloudflare R2 permission groups are available to create a scoped token")
    token_name = f"SoloAPI R2 {bucket} {timezone.now().strftime('%Y%m%d%H%M%S')}"[:120]
    policy = {
        "effect": "allow",
        "permission_groups": [{"id": group["id"]} for group in permission_groups],
        "resources": {f"com.cloudflare.api.account.{account_id}": "*"},
    }
    body = {"name": token_name or plan_name[:120], "policies": [policy]}
    for path in (f"/accounts/{account_id}/tokens", "/user/tokens"):
        response = cloudflare_api_request(api_token, "POST", path, body)
        if response.status_code < 400:
            return response.json().get("result") or {}
        last_error = _cloudflare_error(response)
    raise RuntimeError(f"Cloudflare R2 token create failed: {last_error}")


def cloudflare_r2_permission_groups(api_token: str, account_id: str) -> list[dict]:
    for path in (f"/accounts/{account_id}/tokens/permission_groups", "/user/tokens/permission_groups"):
        response = cloudflare_api_request(api_token, "GET", path)
        if response.status_code >= 400:
            continue
        groups = response.json().get("result") or []
        matched = [group for group in groups if group.get("name") in R2_TOKEN_PERMISSION_NAMES]
        if matched:
            return matched
    return []


def cloudflare_api_request(api_token: str, method: str, path: str, body: dict | None = None) -> httpx.Response:
    token = api_token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return httpx.request(
        method,
        f"https://api.cloudflare.com/client/v4{path}",
        headers={"Authorization": f"Bearer {token}"},
        json=body,
        timeout=30,
        trust_env=False,
    )


def _cloudflare_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:1000]
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        return "; ".join(str(item.get("message") or item) for item in errors)[:2000]
    return str(payload)[:2000]


def update_r2_settings(data: dict) -> GatewaySettings:
    gateway_settings = GatewaySettings.load()
    secret = data.get("secret_access_key")
    if isinstance(secret, str) and secret.startswith("****"):
        data.pop("secret_access_key", None)
    for api_name, model_name in {
        "enabled": "backup_r2_enabled",
        "account_id": "backup_r2_account_id",
        "bucket": "backup_r2_bucket",
        "access_key_id": "backup_r2_access_key_id",
        "secret_access_key": "backup_r2_secret_access_key",
        "endpoint_url": "backup_r2_endpoint_url",
        "prefix": "backup_r2_prefix",
    }.items():
        if api_name in data:
            value = data[api_name]
            if isinstance(value, str):
                value = value.strip()
            setattr(gateway_settings, model_name, value)
    gateway_settings.save()
    return gateway_settings


def upload_backup_file_to_target(file_path: Path, *, content: bytes | None = None) -> dict:
    gateway_settings = GatewaySettings.load()
    target = gateway_settings.backup_target or ("r2" if gateway_settings.backup_r2_enabled else "local")
    if target == "r2":
        return upload_backup_file_to_r2(file_path, content=content)
    if target == "server":
        return upload_backup_file_to_server(file_path)
    return {"remote_uploaded": False, "remote_key": None, "remote_error": None}


def upload_backup_file_to_r2(file_path: Path, *, content: bytes | None = None) -> dict:
    gateway_settings = GatewaySettings.load()
    config = r2_config_from_settings(gateway_settings)
    if not config.enabled:
        return {"remote_uploaded": False, "remote_key": None, "remote_error": None}
    if not config.is_complete:
        error = "Cloudflare R2 backup is enabled but configuration is incomplete"
        gateway_settings.backup_r2_last_error = error
        gateway_settings.save(update_fields=["backup_r2_last_error", "updated_at"])
        return {"remote_uploaded": False, "remote_key": None, "remote_error": error}

    content = content if content is not None else file_path.read_bytes()
    key = _join_object_key(config.prefix, file_path.name)
    try:
        r2_request(
            config,
            "PUT",
            key,
            content=content,
            content_type="application/gzip",
        )
    except Exception as exc:
        error = str(exc)
        gateway_settings.backup_r2_last_error = error[:2000]
        gateway_settings.save(update_fields=["backup_r2_last_error", "updated_at"])
        return {"remote_uploaded": False, "remote_key": None, "remote_error": error}

    gateway_settings.backup_r2_last_upload_key = key
    gateway_settings.backup_r2_last_upload_at = timezone.now()
    gateway_settings.backup_r2_last_error = ""
    gateway_settings.save(
        update_fields=[
            "backup_r2_last_upload_key",
            "backup_r2_last_upload_at",
            "backup_r2_last_error",
            "updated_at",
        ]
    )
    return {"remote_uploaded": True, "remote_key": key, "remote_error": None}


def upload_backup_file_to_server(file_path: Path) -> dict:
    gateway_settings = GatewaySettings.load()
    if not gateway_settings.backup_server_integration_id:
        error = "Server backup target is enabled but no server integration is selected"
        gateway_settings.backup_server_last_error = error
        gateway_settings.save(update_fields=["backup_server_last_error", "updated_at"])
        return {"remote_uploaded": False, "remote_key": None, "remote_error": error}
    directory = (gateway_settings.backup_server_directory or "").strip()
    if not directory:
        error = "Server backup target is enabled but no directory is configured"
        gateway_settings.backup_server_last_error = error
        gateway_settings.save(update_fields=["backup_server_last_error", "updated_at"])
        return {"remote_uploaded": False, "remote_key": None, "remote_error": error}
    integration = DeploymentIntegration.objects.filter(
        id=gateway_settings.backup_server_integration_id, provider="ssh"
    ).first()
    if not integration:
        error = "Selected server integration was not found"
        gateway_settings.backup_server_last_error = error
        gateway_settings.save(update_fields=["backup_server_last_error", "updated_at"])
        return {"remote_uploaded": False, "remote_key": None, "remote_error": error}

    try:
        remote_path = server_upload_file(integration, file_path, directory)
    except Exception as exc:
        error = str(exc)
        gateway_settings.backup_server_last_error = error[:2000]
        gateway_settings.save(update_fields=["backup_server_last_error", "updated_at"])
        return {"remote_uploaded": False, "remote_key": None, "remote_error": error}

    gateway_settings.backup_server_last_upload_path = remote_path
    gateway_settings.backup_server_last_upload_at = timezone.now()
    gateway_settings.backup_server_last_error = ""
    gateway_settings.save(
        update_fields=[
            "backup_server_last_upload_path",
            "backup_server_last_upload_at",
            "backup_server_last_error",
            "updated_at",
        ]
    )
    return {"remote_uploaded": True, "remote_key": remote_path, "remote_error": None}


def test_r2_settings() -> dict:
    gateway_settings = GatewaySettings.load()
    config = r2_config_from_settings(gateway_settings)
    if not config.is_complete:
        raise ValueError("Cloudflare R2 configuration is incomplete")

    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    key = _join_object_key(config.prefix, f"_healthcheck/soloapi-r2-test-{timestamp}.txt")
    content = f"SoloAPI R2 backup test {timestamp}\n".encode()
    r2_request(config, "PUT", key, content=content, content_type="text/plain; charset=utf-8")
    r2_request(config, "HEAD", key)
    r2_request(config, "DELETE", key)
    gateway_settings.backup_r2_last_error = ""
    gateway_settings.save(update_fields=["backup_r2_last_error", "updated_at"])
    return {"success": True, "message": "Cloudflare R2 upload test succeeded", "key": key}


def test_server_backup_settings() -> dict:
    gateway_settings = GatewaySettings.load()
    if not gateway_settings.backup_server_integration_id:
        raise ValueError("No server integration selected")
    if not (gateway_settings.backup_server_directory or "").strip():
        raise ValueError("No server backup directory configured")
    integration = DeploymentIntegration.objects.get(id=gateway_settings.backup_server_integration_id, provider="ssh")
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as test_file:
        test_file.write(f"SoloAPI server backup test {timestamp}\n")
        test_path = Path(test_file.name)
    try:
        remote_path = server_upload_file(integration, test_path, gateway_settings.backup_server_directory)
        _run_ssh(integration, f"test -s {shlex.quote(remote_path)} && rm -f {shlex.quote(remote_path)}")
    finally:
        test_path.unlink(missing_ok=True)
    gateway_settings.backup_server_last_error = ""
    gateway_settings.save(update_fields=["backup_server_last_error", "updated_at"])
    return {"success": True, "message": "Server directory upload test succeeded", "key": remote_path}


def r2_config_from_settings(gateway_settings: GatewaySettings) -> R2Config:
    account_id = (gateway_settings.backup_r2_account_id or "").strip()
    endpoint_url = (gateway_settings.backup_r2_endpoint_url or "").strip()
    if not endpoint_url and account_id:
        endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"
    return R2Config(
        enabled=gateway_settings.backup_r2_enabled,
        account_id=account_id,
        bucket=(gateway_settings.backup_r2_bucket or "").strip(),
        access_key_id=(gateway_settings.backup_r2_access_key_id or "").strip(),
        secret_access_key=(gateway_settings.backup_r2_secret_access_key or "").strip(),
        endpoint_url=endpoint_url.rstrip("/"),
        prefix=(gateway_settings.backup_r2_prefix or "soloapi-backups").strip().strip("/"),
    )


def r2_config_from_plan(plan: BackupPlan) -> R2Config:
    account_id = (plan.r2_account_id or "").strip()
    endpoint_url = (plan.r2_endpoint_url or "").strip()
    if not endpoint_url and account_id:
        endpoint_url = f"https://{account_id}.r2.cloudflarestorage.com"
    return R2Config(
        enabled=True,
        account_id=account_id,
        bucket=(plan.r2_bucket or "").strip(),
        access_key_id=(plan.r2_access_key_id or "").strip(),
        secret_access_key=(plan.r2_secret_access_key or "").strip(),
        endpoint_url=endpoint_url.rstrip("/"),
        prefix=(plan.r2_prefix or "soloapi-backups").strip().strip("/"),
    )


def r2_request(
    config: R2Config,
    method: str,
    key: str,
    *,
    content: bytes = b"",
    content_type: str | None = None,
    timeout: float = 60,
) -> None:
    method = method.upper()
    endpoint_url = config.endpoint_url or f"https://{config.account_id}.r2.cloudflarestorage.com"
    canonical_uri = "/" + quote(config.bucket, safe="") + "/" + quote(key, safe="/~")
    url = endpoint_url.rstrip("/") + canonical_uri
    parsed = urlparse(url)
    host = parsed.netloc

    now = timezone.now()
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(content).hexdigest()
    headers = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers["content-type"] = content_type

    signed_headers = ";".join(sorted(headers))
    canonical_headers = "".join(f"{name}:{headers[name].strip()}\n" for name in sorted(headers))
    canonical_request = "\n".join(
        [
            method,
            canonical_uri,
            "",
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )
    credential_scope = f"{date_stamp}/auto/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    signing_key = _signature_key(config.secret_access_key, date_stamp, "auto", "s3")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    headers["authorization"] = (
        "AWS4-HMAC-SHA256 "
        f"Credential={config.access_key_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, "
        f"Signature={signature}"
    )

    response = httpx.request(
        method,
        url,
        headers=headers,
        content=content if method not in {"HEAD", "GET"} else None,
        timeout=timeout,
        trust_env=False,
    )
    if response.status_code >= 400:
        body = response.text[:500]
        raise RuntimeError(f"Cloudflare R2 {method} {key} failed: HTTP {response.status_code} {body}")


def server_upload_file(integration: DeploymentIntegration, file_path: Path, directory: str) -> str:
    directory = directory.strip().rstrip("/")
    if not directory:
        raise ValueError("Server backup directory is empty")
    remote_path = f"{directory}/{file_path.name}"
    if _is_local_ssh_integration(integration):
        Path(directory).mkdir(parents=True, exist_ok=True)
        shutil.copy2(file_path, remote_path)
        return remote_path
    _run_ssh(integration, f"mkdir -p {shlex.quote(directory)}")
    _run_scp(integration, file_path, remote_path)
    return remote_path


def _is_local_ssh_integration(integration: DeploymentIntegration) -> bool:
    public_config = integration.public_config or {}
    metadata = integration.metadata or {}
    return bool(public_config.get("local") or metadata.get("local_builtin"))


def _ssh_base_cmd(integration: DeploymentIntegration) -> tuple[list[str], str, str]:
    public_config = integration.public_config or {}
    secret_config = integration.secret_config or {}
    host = str(public_config.get("host") or "").strip()
    port = int(public_config.get("port") or 22)
    username = str(public_config.get("username") or "").strip()
    key_path = str(public_config.get("key_path") or "").strip()
    private_key = str(secret_config.get("private_key") or "").strip()
    temp_key_path = ""
    if private_key:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as key_file:
            key_file.write(private_key + "\n")
            temp_key_path = key_file.name
        if os.name == "nt":
            user = os.environ.get("USERNAME") or os.getlogin()
            subprocess.run(["icacls", temp_key_path, "/inheritance:r"], check=False, capture_output=True, text=True)
            subprocess.run(
                ["icacls", temp_key_path, "/grant:r", f"{user}:R"], check=False, capture_output=True, text=True
            )
        else:
            os.chmod(temp_key_path, 0o600)
        key_path = temp_key_path
    target = f"{username}@{host}" if username else host
    base = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=12", "-o", "StrictHostKeyChecking=accept-new", "-p", str(port)]
    if key_path:
        base.extend(["-i", key_path])
    return base, target, temp_key_path


def _run_ssh(integration: DeploymentIntegration, remote_command: str) -> None:
    if _is_local_ssh_integration(integration):
        completed = subprocess.run(remote_command, shell=True, check=False, capture_output=True, text=True, timeout=30)
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or completed.stdout).strip() or "Local command failed")
        return
    base, target, temp_key_path = _ssh_base_cmd(integration)
    try:
        completed = subprocess.run(
            ["ssh", *base, target, remote_command], check=False, capture_output=True, text=True, timeout=30
        )
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or completed.stdout).strip() or "SSH command failed")
    finally:
        if temp_key_path:
            Path(temp_key_path).unlink(missing_ok=True)


def _run_scp(integration: DeploymentIntegration, local_path: Path, remote_path: str) -> None:
    if _is_local_ssh_integration(integration):
        Path(remote_path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local_path, remote_path)
        return
    base, target, temp_key_path = _ssh_base_cmd(integration)
    scp_base = []
    index = 0
    while index < len(base):
        item = base[index]
        if item == "-p":
            scp_base.extend(["-P", base[index + 1]])
            index += 2
            continue
        scp_base.append(item)
        index += 1
    try:
        completed = subprocess.run(
            ["scp", *scp_base, str(local_path), f"{target}:{remote_path}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or completed.stdout).strip() or "SCP upload failed")
    finally:
        if temp_key_path:
            Path(temp_key_path).unlink(missing_ok=True)


def mask_secret(value: str) -> str:
    if not value:
        return ""
    return "****" + value[-4:]


def _gzip_text(text: str) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        gz.write(text.encode("utf-8"))
    return buf.getvalue()


def _signature_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _join_object_key(prefix: str, filename: str) -> str:
    prefix = (prefix or "").strip().strip("/")
    if prefix:
        return f"{prefix}/{filename}"
    return filename
