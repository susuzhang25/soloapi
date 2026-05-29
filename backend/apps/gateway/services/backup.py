from __future__ import annotations

import gzip
import hashlib
import hmac
import io
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from django.conf import settings
from django.core import management
from django.utils import timezone
from gateway.models import GatewaySettings

BACKUP_APP_LABELS = ("users", "wallet", "products", "billing", "gateway", "payment")
BACKUP_FREQUENCIES = {
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "monthly": timedelta(days=30),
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
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    backup_file = backup_dir() / f"backup_{timestamp}.json.gz"

    buf = io.StringIO()
    dump_project_data(buf)
    content = _gzip_text(buf.getvalue())
    backup_file.write_bytes(content)

    result = {
        "filename": backup_file.name,
        "size_bytes": backup_file.stat().st_size,
        "created_at": int(backup_file.stat().st_mtime),
        "reason": reason,
        "remote_uploaded": False,
        "remote_key": None,
        "remote_error": None,
    }

    gateway_settings = GatewaySettings.load()
    gateway_settings.backup_last_run_at = timezone.now()
    gateway_settings.save(update_fields=["backup_last_run_at", "updated_at"])

    if upload_remote:
        upload_result = upload_backup_file_to_r2(backup_file, content=content)
        result.update(upload_result)

    return result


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
