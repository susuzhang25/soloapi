from gateway.api.deps import _require_admin
from gateway.api.schemas import GatewaySettingsIn, GatewaySettingsOut
from gateway.models import GatewaySettings
from gateway.services.gateway_config import GatewayConfigService
from ninja import Router

from apps.payment.models import PaymentSettings

router = Router(tags=["Admin"])


@router.get("/admin/gateway-settings", response=GatewaySettingsOut)
@_require_admin
def get_gateway_settings(request):
    gs = GatewaySettings.load()
    ps = PaymentSettings.load_with_gateway_fallback()
    return {
        "thinking_mode": gs.thinking_mode,
        "provider_selection_mode": gs.provider_selection_mode,
        "provider_cache_enabled": gs.provider_cache_enabled,
        "provider_cache_ttl": gs.provider_cache_ttl,
        "max_provider_attempts": gs.max_provider_attempts,
        "max_key_attempts_per_provider": gs.max_key_attempts_per_provider,
        "failover_enabled": gs.failover_enabled,
        "failover_max_attempts": gs.failover_max_attempts,
        "request_timeout": gs.request_timeout,
        "stream_timeout": gs.stream_timeout,
        "upstream_connect_timeout": gs.upstream_connect_timeout,
        "cb_failure_threshold": gs.cb_failure_threshold,
        "cb_recovery_timeout": gs.cb_recovery_timeout,
        "cooldown_auth_error": gs.cooldown_auth_error,
        "cooldown_rate_limit": gs.cooldown_rate_limit,
        "cooldown_server_error": gs.cooldown_server_error,
        "cooldown_quota_exhausted": gs.cooldown_quota_exhausted,
        "cooldown_timeout": gs.cooldown_timeout,
        "prompt_caching_enabled": gs.prompt_caching_enabled,
        "max_tokens_cap": gs.max_tokens_cap,
        "default_max_tokens": gs.default_max_tokens,
        "log_level": gs.log_level,
        "request_trace_enabled": gs.request_trace_enabled,
        "log_request_body": gs.log_request_body,
        "mbd_enabled": ps.mbd_enabled,
        "mbd_app_id": ps.mbd_app_id or "",
        "mbd_app_key": ("****" + ps.mbd_app_key[-4:]) if ps.mbd_app_key else "",
        "cdn_enabled": gs.cdn_enabled,
        "cdn_provider": gs.cdn_provider or "cloudflare",
        "cdn_origin_host": gs.cdn_origin_host or "",
        "cdn_primary_domain": gs.cdn_primary_domain or "soloapi.cloud",
        "cdn_wildcard_domain": gs.cdn_wildcard_domain or "*.soloapi.cloud",
        "updated_at": gs.updated_at.isoformat() if gs.updated_at else "",
    }


@router.put("/admin/gateway-settings")
@_require_admin
def update_gateway_settings(request, payload: GatewaySettingsIn):
    gs = GatewaySettings.load()
    ps = PaymentSettings.load()
    effective_payment = PaymentSettings.load_with_gateway_fallback()
    data = payload.dict(exclude_unset=True)
    # Skip masked app_key — frontend sends "****xxxx" when unchanged
    app_key = data.get("mbd_app_key")
    if isinstance(app_key, str) and app_key.startswith("****"):
        requested_app_id = data.get("mbd_app_id")
        if effective_payment.mbd_app_key and (
            requested_app_id is None or requested_app_id == effective_payment.mbd_app_id
        ):
            data["mbd_app_key"] = effective_payment.mbd_app_key
        elif requested_app_id is not None and requested_app_id != effective_payment.mbd_app_id:
            data["mbd_app_key"] = ""
        else:
            del data["mbd_app_key"]
    payment_fields = {}
    for field in ("mbd_enabled", "mbd_app_id", "mbd_app_key"):
        if field in data:
            payment_fields[field] = data.pop(field)
    for field, value in data.items():
        setattr(gs, field, value)
    gs.save()
    if payment_fields:
        for field, value in payment_fields.items():
            setattr(ps, field, value)
            setattr(gs, field, value)
        ps.save()
        gs.save()
    GatewayConfigService.invalidate_cache()
    return {"detail": "Gateway settings updated", "fields_updated": list(data.keys()) + list(payment_fields.keys())}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN BACKUP / SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════
