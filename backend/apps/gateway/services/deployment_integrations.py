import hashlib
import hmac
import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from django.utils import timezone
from gateway.models import DeploymentIntegration

MASK_PREFIX = "****"


@dataclass
class ProbeResult:
    status: str
    permissions: list[dict[str, Any]]
    capabilities: list[dict[str, Any]]
    metadata: dict[str, Any]
    error: str = ""


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    value = str(value)
    if value.startswith(MASK_PREFIX):
        return value
    return f"{MASK_PREFIX}{value[-4:]}" if len(value) > 4 else MASK_PREFIX


def integration_to_dict(integration: DeploymentIntegration) -> dict[str, Any]:
    secret_preview = {
        key: mask_secret(value)
        for key, value in (integration.secret_config or {}).items()
        if isinstance(value, str) and value
    }
    return {
        "id": str(integration.id),
        "provider": integration.provider,
        "name": integration.name,
        "status": integration.status,
        "public_config": integration.public_config or {},
        "secret_preview": secret_preview,
        "permissions": integration.permissions or [],
        "capabilities": integration.capabilities or [],
        "metadata": integration.metadata or {},
        "last_checked_at": int(integration.last_checked_at.timestamp()) if integration.last_checked_at else None,
        "last_error": integration.last_error or "",
        "created_at": int(integration.created_at.timestamp()) if integration.created_at else None,
        "updated_at": int(integration.updated_at.timestamp()) if integration.updated_at else None,
    }


def _now() -> datetime:
    return timezone.now()


def _permission_from_group(group: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    meta = group.get("meta") if isinstance(group.get("meta"), dict) else {}
    return {
        "name": group.get("name") or meta.get("label") or group.get("id") or "Unknown permission",
        "scope": meta.get("scopes") or "",
        "label": meta.get("label") or "",
        "effect": policy.get("effect") or "",
        "resources": policy.get("resources") or {},
    }


def _cloudflare_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:1000]
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        return "; ".join(str(item.get("message") or item) for item in errors)[:2000]
    return str(payload)[:2000]


def probe_cloudflare(api_token: str) -> ProbeResult:
    api_token = api_token.strip()
    if api_token.lower().startswith("bearer "):
        api_token = api_token[7:].strip()
    headers = {"Authorization": f"Bearer {api_token}"}
    metadata: dict[str, Any] = {}
    permissions: list[dict[str, Any]] = []
    capabilities: list[dict[str, Any]] = []
    errors: list[str] = []

    with httpx.Client(base_url="https://api.cloudflare.com/client/v4", headers=headers, timeout=20) as client:
        verify_response = client.get("/user/tokens/verify")
        if verify_response.status_code >= 400:
            return ProbeResult(
                status="error",
                permissions=[],
                capabilities=[],
                metadata={"verify_status_code": verify_response.status_code},
                error=f"Cloudflare token verify failed: {_cloudflare_error(verify_response)}",
            )

        verify_payload = verify_response.json()
        token_info = verify_payload.get("result") or {}
        metadata["token"] = token_info
        capabilities.append(
            {
                "name": "Token verify",
                "status": token_info.get("status") or "active",
                "detail": token_info.get("id") or "verified",
            }
        )

        token_id = token_info.get("id")
        tokens_response = client.get("/user/tokens", params={"per_page": 50, "direction": "desc"})
        if tokens_response.status_code < 400:
            tokens_payload = tokens_response.json()
            tokens = tokens_payload.get("result") or []
            current = next((item for item in tokens if item.get("id") == token_id), None)
            if current is None and len(tokens) == 1:
                current = tokens[0]
            if current:
                metadata["token"] = {**token_info, **current}
                for policy in current.get("policies") or []:
                    for group in policy.get("permission_groups") or []:
                        permissions.append(_permission_from_group(group, policy))
                capabilities.append(
                    {
                        "name": "Token policy read",
                        "status": "ok",
                        "detail": f"{len(permissions)} permission group(s)",
                    }
                )
            else:
                errors.append("Token list succeeded, but the current token was not found in the first page.")
        else:
            errors.append(
                "Unable to read full token policies. Grant this token 'User API Tokens Read' to display all permissions."
            )
            metadata["token_list_error"] = _cloudflare_error(tokens_response)

        accounts_response = client.get("/accounts", params={"per_page": 50})
        if accounts_response.status_code < 400:
            accounts_payload = accounts_response.json()
            accounts = accounts_payload.get("result") or []
            metadata["accounts"] = [
                {"id": item.get("id"), "name": item.get("name")} for item in accounts if isinstance(item, dict)
            ]
            capabilities.append(
                {
                    "name": "Account list",
                    "status": "ok",
                    "detail": f"{len(accounts)} account(s)",
                }
            )
        else:
            metadata["account_list_error"] = _cloudflare_error(accounts_response)

    status = "healthy" if not errors else "healthy"
    return ProbeResult(
        status=status, permissions=permissions, capabilities=capabilities, metadata=metadata, error="\n".join(errors)
    )


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _tencent_request(
    *,
    secret_id: str,
    secret_key: str,
    service: str,
    action: str,
    version: str,
    region: str = "",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    host = f"{service}.tencentcloudapi.com"
    timestamp = int(time.time())
    date = datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%d")
    payload = json.dumps(params or {}, separators=(",", ":"))
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_headers = f"content-type:application/json\nhost:{host}\n"
    signed_headers = "content-type;host"
    canonical_request = "\n".join(["POST", "/", "", canonical_headers, signed_headers, hashed_payload])
    credential_scope = f"{date}/{service}/tc3_request"
    hashed_request = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = "\n".join(["TC3-HMAC-SHA256", str(timestamp), credential_scope, hashed_request])

    secret_date = _hmac_sha256(("TC3" + secret_key).encode("utf-8"), date)
    secret_service = _hmac_sha256(secret_date, service)
    secret_signing = _hmac_sha256(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    authorization = (
        f"TC3-HMAC-SHA256 Credential={secret_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Authorization": authorization,
        "Content-Type": "application/json",
        "Host": host,
        "X-TC-Action": action,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": version,
    }
    if region:
        headers["X-TC-Region"] = region

    response = httpx.post(f"https://{host}", headers=headers, content=payload, timeout=20)
    try:
        data = response.json()
    except ValueError:
        data = {"Response": {"Error": {"Code": str(response.status_code), "Message": response.text[:1000]}}}
    return data


def _tencent_error(data: dict[str, Any]) -> str:
    response = data.get("Response") if isinstance(data, dict) else {}
    error = response.get("Error") if isinstance(response, dict) else None
    if isinstance(error, dict):
        return f"{error.get('Code')}: {error.get('Message')}"
    return ""


def probe_tencent(secret_id: str, secret_key: str, region: str = "ap-guangzhou") -> ProbeResult:
    metadata: dict[str, Any] = {}
    permissions: list[dict[str, Any]] = []
    capabilities: list[dict[str, Any]] = []
    errors: list[str] = []

    checks = [
        ("cvm", "DescribeRegions", "2017-03-12", region, {}),
        ("cvm", "DescribeInstances", "2017-03-12", region, {"Limit": 1}),
    ]
    for service, action, version, check_region, params in checks:
        data = _tencent_request(
            secret_id=secret_id,
            secret_key=secret_key,
            service=service,
            action=action,
            version=version,
            region=check_region,
            params=params,
        )
        metadata[action] = data.get("Response", data)
        error = _tencent_error(data)
        if error:
            errors.append(f"{action}: {error}")
            capabilities.append({"name": action, "status": "error", "detail": error})
            continue
        permissions.append(
            {
                "name": action,
                "scope": service,
                "label": f"{service}:{action}",
                "effect": "allow",
                "resources": {"region": check_region or "*"},
            }
        )
        capabilities.append({"name": action, "status": "ok", "detail": check_region or "global"})

    status = "healthy" if permissions else "error"
    return ProbeResult(
        status=status, permissions=permissions, capabilities=capabilities, metadata=metadata, error="\n".join(errors)
    )


def probe_ssh(
    *,
    host: str,
    port: int,
    username: str,
    private_key: str = "",
    key_path: str = "",
) -> ProbeResult:
    temp_key_path = ""
    try:
        identity_path = key_path
        if private_key:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as key_file:
                key_file.write(private_key.strip() + "\n")
                temp_key_path = key_file.name
            if os.name == "nt":
                user = os.environ.get("USERNAME") or os.getlogin()
                subprocess.run(["icacls", temp_key_path, "/inheritance:r"], check=False, capture_output=True, text=True)
                subprocess.run(
                    ["icacls", temp_key_path, "/grant:r", f"{user}:R"], check=False, capture_output=True, text=True
                )
            else:
                os.chmod(temp_key_path, 0o600)
            identity_path = temp_key_path

        remote = (
            "printf '__SOLOAPI__\\n'; "
            "id -un; "
            "uname -a; "
            "command -v docker >/dev/null 2>&1 && echo docker || true; "
            "command -v systemctl >/dev/null 2>&1 && echo systemctl || true; "
            "sudo -n true >/dev/null 2>&1 && echo sudo || true"
        )
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            "-o",
            "StrictHostKeyChecking=accept-new",
            "-p",
            str(port),
        ]
        if identity_path:
            cmd.extend(["-i", identity_path])
        target = f"{username}@{host}" if username else host
        cmd.extend([target, remote])
        completed = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=20)
        if completed.returncode != 0:
            return ProbeResult(
                status="error",
                permissions=[],
                capabilities=[],
                metadata={"returncode": completed.returncode, "stderr": completed.stderr[-2000:]},
                error=completed.stderr.strip()[-2000:] or "SSH connection failed",
            )

        lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
        marker_index = lines.index("__SOLOAPI__") if "__SOLOAPI__" in lines else -1
        data_lines = lines[marker_index + 1 :] if marker_index >= 0 else lines
        login_user = data_lines[0] if data_lines else username
        uname = data_lines[1] if len(data_lines) > 1 else ""
        feature_lines = set(data_lines[2:])
        capabilities = [
            {"name": "SSH login", "status": "ok", "detail": login_user},
            {"name": "System", "status": "ok", "detail": uname},
        ]
        for feature in ("docker", "systemctl", "sudo"):
            capabilities.append(
                {
                    "name": feature,
                    "status": "ok" if feature in feature_lines else "missing",
                    "detail": feature,
                }
            )
        permissions = [
            {
                "name": "SSH command execution",
                "scope": f"{username}@{host}:{port}",
                "label": "ssh:exec",
                "effect": "allow",
                "resources": {"host": host, "port": port, "user": login_user},
            }
        ]
        return ProbeResult(
            status="healthy",
            permissions=permissions,
            capabilities=capabilities,
            metadata={"user": login_user, "uname": uname},
        )
    finally:
        if temp_key_path:
            try:
                os.unlink(temp_key_path)
            except OSError:
                pass


def save_probe_result(integration: DeploymentIntegration, result: ProbeResult) -> DeploymentIntegration:
    integration.status = result.status
    integration.permissions = result.permissions
    integration.capabilities = result.capabilities
    integration.metadata = result.metadata
    integration.last_error = result.error[:4000]
    integration.last_checked_at = _now()
    integration.save()
    return integration
