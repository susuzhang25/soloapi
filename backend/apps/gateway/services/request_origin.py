from __future__ import annotations

import ipaddress

from django.conf import settings


def _ip_matches(ip: str, allowed_ranges: list[str]) -> bool:
    if "*" in allowed_ranges:
        return True
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False

    for item in allowed_ranges:
        try:
            if "/" in item:
                if address in ipaddress.ip_network(item, strict=False):
                    return True
            elif address == ipaddress.ip_address(item):
                return True
        except ValueError:
            continue
    return False


def _header(request, name: str) -> str:
    headers = getattr(request, "headers", {}) or {}
    value = headers.get(name, "")
    if value:
        return str(value).strip()
    meta_name = "HTTP_" + name.upper().replace("-", "_")
    return str(getattr(request, "META", {}).get(meta_name, "") or "").strip()


def _remote_addr(request) -> str:
    return str(getattr(request, "META", {}).get("REMOTE_ADDR", "") or "").strip()


def request_from_trusted_proxy(request) -> bool:
    trusted_proxies = getattr(settings, "TRUSTED_PROXY_IPS", None)
    if trusted_proxies is None:
        trusted_proxies = getattr(settings, "MBD_WEBHOOK_TRUSTED_PROXY_IPS", [])
    return _ip_matches(_remote_addr(request), list(trusted_proxies or []))


def request_host(request) -> str:
    if request_from_trusted_proxy(request):
        explicit = _header(request, "X-SoloAPI-Entry-Host")
        if explicit:
            return explicit.split(",", 1)[0].strip()
        forwarded = _header(request, "X-Forwarded-Host")
        if forwarded:
            return forwarded.split(",", 1)[0].strip()
    if hasattr(request, "get_host"):
        return request.get_host()
    return _header(request, "Host") or "localhost"


def request_scheme(request) -> str:
    if request_from_trusted_proxy(request):
        forwarded_proto = _header(request, "X-Forwarded-Proto").split(",", 1)[0].strip()
        if forwarded_proto in {"http", "https"}:
            return forwarded_proto
    return "https" if getattr(request, "is_secure", lambda: False)() else "http"


def request_origin(request) -> str:
    return f"{request_scheme(request)}://{request_host(request)}"


def configured_public_base_url() -> str:
    return (getattr(settings, "PUBLIC_BASE_URL", "") or "").rstrip("/")


def public_auth_origin(request) -> str:
    configured = configured_public_base_url()
    if configured:
        return configured
    if getattr(settings, "IS_PRODUCTION", False):
        return ""
    return request_origin(request).rstrip("/")
