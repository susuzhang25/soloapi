import getpass
import hashlib
import hmac
import json
import os
import platform
import shutil
import subprocess
import tempfile
import time
import uuid
from base64 import b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx
from django.utils import timezone
from gateway.models import DeploymentIntegration

MASK_PREFIX = "****"


@dataclass
class ProbeResult:
    status: str
    permissions: list[dict[str, Any]]
    capabilities: Any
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
        "environment": integration.environment,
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


def _cloudflare_token(integration: DeploymentIntegration) -> str:
    token = str((integration.secret_config or {}).get("api_token") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def _cloudflare_zone_id(client: httpx.Client, zone_name: str) -> str:
    response = client.get("/zones", params={"name": zone_name, "status": "active", "per_page": 1})
    if response.status_code >= 400:
        raise ValueError(f"Cloudflare zone lookup failed: {_cloudflare_error(response)}")
    payload = response.json()
    zones = payload.get("result") if isinstance(payload, dict) else []
    zone_id = str((zones or [{}])[0].get("id") or "").strip()
    if not zone_id:
        raise ValueError(f"Cloudflare zone not found: {zone_name}")
    return zone_id


def upsert_cloudflare_cname_record(
    integration: DeploymentIntegration,
    *,
    zone_name: str,
    record_name: str,
    target: str,
) -> dict[str, Any]:
    token = _cloudflare_token(integration)
    if not token:
        raise ValueError("Cloudflare API token is missing")
    headers = {"Authorization": f"Bearer {token}"}
    record_name = record_name.strip().lower().rstrip(".")
    target = target.strip().lower().rstrip(".")
    with httpx.Client(base_url="https://api.cloudflare.com/client/v4", headers=headers, timeout=20) as client:
        zone_id = _cloudflare_zone_id(client, zone_name)
        existing_response = client.get(
            f"/zones/{zone_id}/dns_records",
            params={"type": "CNAME", "name": record_name, "per_page": 1},
        )
        if existing_response.status_code >= 400:
            raise ValueError(f"Cloudflare DNS record lookup failed: {_cloudflare_error(existing_response)}")
        existing_payload = existing_response.json()
        existing = (existing_payload.get("result") if isinstance(existing_payload, dict) else []) or []
        body = {"type": "CNAME", "name": record_name, "content": target, "ttl": 1, "proxied": False}
        if existing:
            record_id = str(existing[0].get("id") or "")
            response = client.put(f"/zones/{zone_id}/dns_records/{record_id}", json=body)
            action = "updated"
        else:
            response = client.post(f"/zones/{zone_id}/dns_records", json=body)
            action = "created"
        if response.status_code >= 400:
            raise ValueError(f"Cloudflare DNS record {action} failed: {_cloudflare_error(response)}")
        payload = response.json()
    result = payload.get("result") if isinstance(payload, dict) else {}
    return {"provider": "cloudflare", "action": action, "zone_id": zone_id, "record": result}


def probe_cloudflare(api_token: str, account_id: str = "") -> ProbeResult:
    api_token = api_token.strip()
    account_id = (account_id or "").strip()
    if api_token.lower().startswith("bearer "):
        api_token = api_token[7:].strip()
    headers = {"Authorization": f"Bearer {api_token}"}
    metadata: dict[str, Any] = {}
    permissions: list[dict[str, Any]] = []
    capabilities: list[dict[str, Any]] = []
    errors: list[str] = []

    with httpx.Client(base_url="https://api.cloudflare.com/client/v4", headers=headers, timeout=20) as client:
        verify_path = f"/accounts/{account_id}/tokens/verify" if account_id else "/user/tokens/verify"
        verify_response = client.get(verify_path)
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
                metadata["token_policy_readable"] = False
                capabilities.append(
                    {
                        "name": "Token policy read",
                        "status": "unavailable",
                        "detail": "Current token was not found in the token list response.",
                    }
                )
        else:
            metadata["token_policy_readable"] = False
            capabilities.append(
                {
                    "name": "Token policy read",
                    "status": "unavailable",
                    "detail": "Cloudflare did not allow reading token policies; resource probes are used instead.",
                }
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
            if account_id:
                account_response = client.get(f"/accounts/{account_id}")
                if account_response.status_code < 400:
                    account_payload = account_response.json()
                    account = account_payload.get("result") or {}
                    metadata["accounts"] = [{"id": account.get("id"), "name": account.get("name")}]
                    capabilities.append(
                        {
                            "name": "Account read",
                            "status": "ok",
                            "detail": account.get("name") or account_id,
                        }
                    )
                else:
                    metadata["account_read_error"] = _cloudflare_error(account_response)

        zones_response = client.get("/zones", params={"per_page": 50})
        if zones_response.status_code < 400:
            zones_payload = zones_response.json()
            zones = zones_payload.get("result") or []
            metadata["zones"] = [
                {"id": item.get("id"), "name": item.get("name"), "status": item.get("status")}
                for item in zones
                if isinstance(item, dict)
            ]
            capabilities.append(
                {
                    "name": "Zone list",
                    "status": "ok",
                    "detail": f"{len(zones)} zone(s)",
                }
            )
        else:
            metadata["zone_list_error"] = _cloudflare_error(zones_response)

        resource_probes = [
            ("D1 database list", f"/accounts/{account_id}/d1/database"),
            ("R2 bucket list", f"/accounts/{account_id}/r2/buckets"),
            ("Pages project list", f"/accounts/{account_id}/pages/projects"),
        ]
        if account_id:
            for name, path in resource_probes:
                response = client.get(path)
                metadata_key = name.lower().replace(" ", "_")
                if response.status_code < 400:
                    payload = response.json()
                    result = payload.get("result")
                    if isinstance(result, dict) and "buckets" in result:
                        count = len(result.get("buckets") or [])
                    elif isinstance(result, list):
                        count = len(result)
                    else:
                        count = None
                    metadata[metadata_key] = {"status": "ok", "count": count}
                    capabilities.append(
                        {
                            "name": name,
                            "status": "ok",
                            "detail": f"{count} item(s)" if count is not None else "available",
                        }
                    )
                else:
                    metadata[metadata_key] = {"status": "unavailable", "error": _cloudflare_error(response)}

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


def _tencent_record_prefix(record_name: str, zone_name: str) -> str:
    record_name = record_name.strip().lower().rstrip(".")
    zone_name = zone_name.strip().lower().rstrip(".")
    suffix = f".{zone_name}"
    if record_name == zone_name:
        return "@"
    if not record_name.endswith(suffix):
        raise ValueError(f"Record {record_name} is not under zone {zone_name}")
    return record_name[: -len(suffix)]


def upsert_tencent_cname_record(
    integration: DeploymentIntegration,
    *,
    zone_name: str,
    record_name: str,
    target: str,
) -> dict[str, Any]:
    secrets_config = integration.secret_config or {}
    public = integration.public_config or {}
    secret_id = str(secrets_config.get("secret_id") or "").strip()
    secret_key = str(secrets_config.get("secret_key") or "").strip()
    if not secret_id or not secret_key:
        raise ValueError("Tencent Cloud credentials are missing")
    region = str(public.get("region") or "")
    record_line = str(public.get("record_line") or "默认")
    subdomain = _tencent_record_prefix(record_name, zone_name)
    common = {
        "Domain": zone_name,
        "Subdomain": subdomain,
        "RecordType": "CNAME",
    }
    list_data = _tencent_request(
        secret_id=secret_id,
        secret_key=secret_key,
        service="dnspod",
        action="DescribeRecordList",
        version="2021-03-23",
        region=region,
        params=common,
    )
    error = _tencent_error(list_data)
    if error:
        raise ValueError(f"Tencent DNS record lookup failed: {error}")
    response = list_data.get("Response") if isinstance(list_data, dict) else {}
    records = response.get("RecordList") if isinstance(response, dict) else []
    target = target.strip().lower().rstrip(".")
    if records:
        record_id = int(records[0].get("RecordId"))
        params = {
            "Domain": zone_name,
            "RecordId": record_id,
            "SubDomain": subdomain,
            "RecordType": "CNAME",
            "RecordLine": record_line,
            "Value": target,
        }
        action = "ModifyRecord"
    else:
        params = {
            "Domain": zone_name,
            "SubDomain": subdomain,
            "RecordType": "CNAME",
            "RecordLine": record_line,
            "Value": target,
        }
        action = "CreateRecord"
    data = _tencent_request(
        secret_id=secret_id,
        secret_key=secret_key,
        service="dnspod",
        action=action,
        version="2021-03-23",
        region=region,
        params=params,
    )
    error = _tencent_error(data)
    if error:
        raise ValueError(f"Tencent DNS record upsert failed: {error}")
    return {"provider": "tencent", "action": action, "response": data.get("Response", data)}


def upsert_managed_domain_cname_record(
    integration: DeploymentIntegration,
    *,
    zone_name: str,
    record_name: str,
    target: str,
) -> dict[str, Any]:
    zone_name = zone_name.strip().lower().rstrip(".")
    if integration.provider == "cloudflare":
        return upsert_cloudflare_cname_record(
            integration,
            zone_name=zone_name,
            record_name=record_name,
            target=target,
        )
    if integration.provider == "tencent":
        return upsert_tencent_cname_record(
            integration,
            zone_name=zone_name,
            record_name=record_name,
            target=target,
        )
    raise ValueError(f"Unsupported DNS provider: {integration.provider}")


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


def _aliyun_percent_encode(value: Any) -> str:
    return quote(str(value), safe="~-_.")


def _aliyun_rpc_request(
    *,
    access_key_id: str,
    access_key_secret: str,
    action: str,
    version: str = "2014-05-26",
    region: str = "cn-hangzhou",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    query: dict[str, Any] = {
        "Action": action,
        "Version": version,
        "Format": "JSON",
        "AccessKeyId": access_key_id,
        "SignatureMethod": "HMAC-SHA1",
        "Timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "SignatureVersion": "1.0",
        "SignatureNonce": str(uuid.uuid4()),
    }
    query.update(params or {})
    canonical_query = "&".join(
        f"{_aliyun_percent_encode(key)}={_aliyun_percent_encode(query[key])}" for key in sorted(query)
    )
    string_to_sign = "GET&%2F&" + _aliyun_percent_encode(canonical_query)
    signature = b64encode(
        hmac.new(
            (access_key_secret + "&").encode("utf-8"),
            string_to_sign.encode("utf-8"),
            lambda data=b"": hashlib.sha1(data, usedforsecurity=False),
        ).digest()
    ).decode("utf-8")
    response = httpx.get(
        f"https://ecs.{region}.aliyuncs.com/",
        params={**query, "Signature": signature},
        timeout=20,
    )
    try:
        data = response.json()
    except ValueError:
        data = {"Code": str(response.status_code), "Message": response.text[:1000]}
    return data


def _aliyun_error(data: dict[str, Any]) -> str:
    code = data.get("Code")
    if code and code != "200":
        return f"{code}: {data.get('Message') or data.get('Recommend') or 'Aliyun API error'}"
    return ""


def probe_aliyun(access_key_id: str, access_key_secret: str, region: str = "cn-hangzhou") -> ProbeResult:
    metadata: dict[str, Any] = {}
    permissions: list[dict[str, Any]] = []
    capabilities: list[dict[str, Any]] = []
    errors: list[str] = []

    checks = [
        ("DescribeRegions", {}),
        ("DescribeInstances", {"RegionId": region, "PageSize": 1}),
    ]
    for action, params in checks:
        data = _aliyun_rpc_request(
            access_key_id=access_key_id,
            access_key_secret=access_key_secret,
            action=action,
            region=region,
            params=params,
        )
        metadata[action] = data
        error = _aliyun_error(data)
        if error:
            errors.append(f"{action}: {error}")
            capabilities.append({"name": action, "status": "error", "detail": error})
            continue
        permissions.append(
            {
                "name": action,
                "scope": "ecs",
                "label": f"ecs:{action}",
                "effect": "allow",
                "resources": {"region": region if params.get("RegionId") else "*"},
            }
        )
        capabilities.append({"name": action, "status": "ok", "detail": region})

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

        remote = r"""
printf '__SOLOAPI_JSON__\n'
PYTHON_BIN="$(command -v python3 2>/dev/null || command -v python 2>/dev/null || true)"
if [ -z "$PYTHON_BIN" ]; then
printf "{\"user\":\"%s\",\"uname\":\"%s\",\"docker_available\":%s,\"docker_version\":\"%s\",\"docker_compose\":%s,\"systemctl\":%s,\"sudo\":%s,\"disk_free_gb\":%s,\"memory_gb\":%s,\"postgres_containers\":[],\"postgres_ports\":[]}\n" \
  "$(id -un 2>/dev/null)" "$(uname -a 2>/dev/null)" \
  "$(command -v docker >/dev/null 2>&1 && echo true || echo false)" \
  "$(docker --version 2>/dev/null | sed "s/\"/'\''/g" || true)" \
  "$(docker compose version >/dev/null 2>&1 && echo true || echo false)" \
  "$(command -v systemctl >/dev/null 2>&1 && echo true || echo false)" \
  "$(sudo -n true >/dev/null 2>&1 && echo true || echo false)" \
  "$(df -Pk / 2>/dev/null | awk "NR==2 {printf \"%.1f\", \$4/1024/1024}" || echo 0)" \
  "$(awk "/MemTotal/ {printf \"%.1f\", \$2/1024/1024}" /proc/meminfo 2>/dev/null || echo 0)"
else
"$PYTHON_BIN" - <<'PY'
import json
import os
import platform
import shutil
import subprocess

def run(command):
    try:
        return subprocess.run(command, shell=True, check=False, capture_output=True, text=True, timeout=6)
    except Exception as exc:
        return type("Result", (), {"returncode": 1, "stdout": "", "stderr": str(exc)})()

def first_line(text):
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""

docker_available = shutil.which("docker") is not None
docker_version = first_line(run("docker --version").stdout) if docker_available else ""
docker_compose = docker_available and run("docker compose version").returncode == 0
postgres_containers = []
postgres_ports = []
if docker_available:
    ps = run("docker ps --format '{{.Names}}|{{.Image}}|{{.Ports}}'")
    for line in ps.stdout.splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        name, image, ports = parts
        if "postgres" not in image.lower() and "postgres" not in name.lower():
            continue
        postgres_containers.append(name)
        for token in ports.replace(",", " ").split():
            if "->5432" in token:
                left = token.split("->", 1)[0]
                port = left.rsplit(":", 1)[-1]
                if port.isdigit():
                    postgres_ports.append(int(port))

disk_free_gb = 0
try:
    usage = shutil.disk_usage("/")
    disk_free_gb = round(usage.free / 1024 / 1024 / 1024, 1)
except Exception:
    pass

memory_gb = 0
try:
    with open("/proc/meminfo", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MemTotal:"):
                memory_gb = round(int(line.split()[1]) / 1024 / 1024, 1)
                break
except Exception:
    pass

agent_cli = {}
for cli in ("claude", "codex", "opencode"):
    path = shutil.which(cli) or ""
    version = ""
    if path:
        result = run(f"{cli} --version")
        version = first_line(result.stdout or result.stderr)
    agent_cli[cli] = {"installed": bool(path), "path": path, "version": version}

print(json.dumps({
    "user": first_line(run("id -un").stdout),
    "uname": platform.platform(),
    "docker_available": docker_available,
    "docker_version": docker_version,
    "docker_compose": docker_compose,
    "systemctl": shutil.which("systemctl") is not None,
    "sudo": run("sudo -n true").returncode == 0,
    "disk_free_gb": disk_free_gb,
    "memory_gb": memory_gb,
    "agent_cli": agent_cli,
    "postgres_containers": postgres_containers,
    "postgres_ports": sorted(set(postgres_ports)),
}))
PY
fi
"""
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
        marker_index = lines.index("__SOLOAPI_JSON__") if "__SOLOAPI_JSON__" in lines else -1
        data_lines = lines[marker_index + 1 :] if marker_index >= 0 else lines
        probe_data = json.loads(data_lines[0]) if data_lines else {}
        login_user = str(probe_data.get("user") or username)
        uname = str(probe_data.get("uname") or platform.platform())
        agent_cli = probe_data.get("agent_cli") if isinstance(probe_data.get("agent_cli"), dict) else {}
        capabilities = {
            "ssh": {"available": True, "user": login_user},
            "docker": {
                "available": bool(probe_data.get("docker_available")),
                "version": str(probe_data.get("docker_version") or ""),
                "compose": bool(probe_data.get("docker_compose")),
            },
            "agent_cli": agent_cli,
            "system": {
                "os": uname,
                "systemctl": bool(probe_data.get("systemctl")),
                "sudo": bool(probe_data.get("sudo")),
                "disk_free_gb": probe_data.get("disk_free_gb") or 0,
                "memory_gb": probe_data.get("memory_gb") or 0,
            },
            "postgresql": {
                "containers": probe_data.get("postgres_containers") or [],
                "ports": probe_data.get("postgres_ports") or [],
            },
        }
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
            metadata={"user": login_user, "uname": uname, "capability_schema": "ssh_host_v1"},
        )
    finally:
        if temp_key_path:
            try:
                os.unlink(temp_key_path)
            except OSError:
                pass


def probe_local_ssh() -> ProbeResult:
    def run(command: str):
        try:
            return subprocess.run(command, shell=True, check=False, capture_output=True, text=True, timeout=6)
        except Exception as exc:
            return type("Result", (), {"returncode": 1, "stdout": "", "stderr": str(exc)})()

    def first_line(text: str) -> str:
        return (text or "").strip().splitlines()[0] if (text or "").strip() else ""

    login_user = getpass.getuser()
    docker_available = shutil.which("docker") is not None
    docker_version = first_line(run("docker --version").stdout) if docker_available else ""
    docker_compose = docker_available and run("docker compose version").returncode == 0
    postgres_containers = []
    postgres_ports = []
    if docker_available:
        ps = run("docker ps --format '{{.Names}}|{{.Image}}|{{.Ports}}'")
        for line in ps.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) != 3:
                continue
            name, image, ports = parts
            if "postgres" not in image.lower() and "postgres" not in name.lower():
                continue
            postgres_containers.append(name)
            for token in ports.replace(",", " ").split():
                if "->5432" in token:
                    left = token.split("->", 1)[0]
                    port = left.rsplit(":", 1)[-1]
                    if port.isdigit():
                        postgres_ports.append(int(port))

    disk_free_gb = 0
    try:
        usage = shutil.disk_usage("/")
        disk_free_gb = round(usage.free / 1024 / 1024 / 1024, 1)
    except Exception:
        pass

    memory_gb = 0
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    memory_gb = round(int(line.split()[1]) / 1024 / 1024, 1)
                    break
    except Exception:
        pass

    agent_cli = {}
    for cli in ("claude", "codex", "opencode"):
        path = shutil.which(cli) or ""
        version = ""
        if path:
            result = run(f"{cli} --version")
            version = first_line(result.stdout or result.stderr)
        agent_cli[cli] = {"installed": bool(path), "path": path, "version": version}

    uname = platform.platform()
    capabilities = {
        "ssh": {"available": True, "user": login_user, "local": True},
        "docker": {"available": docker_available, "version": docker_version, "compose": docker_compose},
        "agent_cli": agent_cli,
        "system": {
            "os": uname,
            "systemctl": shutil.which("systemctl") is not None,
            "sudo": run("sudo -n true").returncode == 0,
            "disk_free_gb": disk_free_gb,
            "memory_gb": memory_gb,
        },
        "postgresql": {"containers": postgres_containers, "ports": sorted(set(postgres_ports))},
    }
    permissions = [
        {
            "name": "Local command execution",
            "scope": f"{login_user}@localhost",
            "label": "local:exec",
            "effect": "allow",
            "resources": {"host": "localhost", "user": login_user, "local": True},
        }
    ]
    return ProbeResult(
        status="healthy",
        permissions=permissions,
        capabilities=capabilities,
        metadata={"user": login_user, "uname": uname, "capability_schema": "ssh_host_v1", "local_builtin": True},
    )


def save_probe_result(integration: DeploymentIntegration, result: ProbeResult) -> DeploymentIntegration:
    integration.status = result.status
    integration.permissions = result.permissions
    integration.capabilities = result.capabilities
    integration.metadata = result.metadata
    integration.last_error = result.error[:4000]
    integration.last_checked_at = _now()
    integration.save()
    return integration
