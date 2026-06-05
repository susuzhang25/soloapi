"""Shared authentication helpers, decorators, and serialization utilities."""

import time
from functools import wraps
from pathlib import Path

from django.conf import settings
from gateway.api.schemas import ProviderRef
from gateway.models import (
    ModelMapping,
    Provider,
    ProviderKey,
    RequestLog,
    VirtualModel,
    VirtualModelCandidate,
)
from ninja.errors import HttpError

from apps.products.services import resolve_product_domain_context
from apps.products.models import ModelPricing
from apps.users.models import User
from apps.workspaces.permissions import is_platform_admin

# ── Auth helpers ──────────────────────────────────────────────────────────────


class AuthError(Exception):
    pass


class AuthForbidden(Exception):
    pass


def _resolve_token(request):
    """Extract Bearer token from Authorization header."""
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    return None


_fallback_store: dict[str, tuple[str, float]] = {}

_TOKEN_TTL = 7 * 24 * 3600  # 7 days


def _store_token(token: str, user_id: str) -> None:
    from gateway.services.redis_client import safe_set

    key = f"gateway:session:{token}"
    if not safe_set(key, str(user_id), ex=_TOKEN_TTL):
        _fallback_store[token] = (str(user_id), time.monotonic() + _TOKEN_TTL)


def _get_fallback_user_id(token: str) -> str | None:
    fallback = _fallback_store.get(token)
    if not fallback:
        return None

    user_id, expires_at = fallback
    if time.monotonic() >= expires_at:
        _fallback_store.pop(token, None)
        return None
    return user_id


def _get_user_from_store(token: str) -> User:
    from gateway.services.redis_client import safe_delete, safe_get

    key = f"gateway:session:{token}"
    uid = safe_get(key)
    if not uid:
        uid = _get_fallback_user_id(token)
    if not uid:
        raise AuthError("令牌无效")
    try:
        user = User.objects.get(pk=uid)
    except User.DoesNotExist:
        safe_delete(key)
        _fallback_store.pop(token, None)
        raise AuthError("令牌无效")
    if user.status != "active":
        raise AuthError("账号已被停用")
    return user


def _product_domain_blocks_platform_admin(request, user: User) -> bool:
    try:
        context = resolve_product_domain_context(request)
    except Exception:
        return False
    return bool(context.kind == "product" and context.workspace_product and is_platform_admin(user))


def _api_auth(request):
    """Authenticate request via Bearer token. Attaches request.api_user."""
    token = _resolve_token(request)
    if not token:
        raise AuthError("需要登录认证")
    user = _get_user_from_store(token)
    if _product_domain_blocks_platform_admin(request, user):
        raise AuthForbidden("管理员账号不能通过产品域名访问，请使用平台域名登录")
    request.api_user = user


def _require_auth(func):
    """Decorator: validates Bearer token and injects request.api_user."""

    @wraps(func)
    def wrapper(request, *args, **kwargs):
        try:
            _api_auth(request)
        except AuthError as e:
            raise HttpError(401, str(e))
        except AuthForbidden as e:
            raise HttpError(403, str(e))
        return func(request, *args, **kwargs)

    return wrapper


def _require_admin(func):
    """Decorator: auth + admin role check."""

    @wraps(func)
    def wrapper(request, *args, **kwargs):
        try:
            _api_auth(request)
        except AuthError as e:
            raise HttpError(401, str(e))
        except AuthForbidden as e:
            raise HttpError(403, str(e))
        if not is_platform_admin(request.api_user):
            raise HttpError(403, "需要管理员权限")
        return func(request, *args, **kwargs)

    return wrapper


def _require_admin_check(request):
    """Non-decorator version: validates auth + admin role, raises HttpError on failure."""
    try:
        _api_auth(request)
    except AuthError as e:
        raise HttpError(401, str(e))
    except AuthForbidden as e:
        raise HttpError(403, str(e))
    if not is_platform_admin(request.api_user):
        raise HttpError(403, "需要管理员权限")


# ── Serialization helpers ─────────────────────────────────────────────────────


def _ts(dt) -> int | None:
    """Convert a datetime to unix timestamp (seconds) or None."""
    if dt is None:
        return None
    return int(dt.timestamp())


def _provider_to_dict(p: Provider) -> dict:
    return {
        "id": str(p.id),
        "name": p.name,
        "provider_type": p.provider_type or None,
        "app_type": p.app_type or None,
        "api_key": p.api_key or None,
        "api_key_header": p.api_key_header or None,
        "base_url": p.base_url or None,
        "openai_url": p.openai_url or None,
        "anthropic_url": p.anthropic_url or None,
        "default_model": p.default_model or None,
        "supported_models": p.supported_models or None,
        "category": p.category or None,
        "website_url": p.website_url or None,
        "cost_multiplier": str(p.cost_multiplier) if p.cost_multiplier else None,
        "limit_daily_usd": str(p.limit_daily_usd) if p.limit_daily_usd else None,
        "limit_monthly_usd": str(p.limit_monthly_usd) if p.limit_monthly_usd else None,
        "is_enabled": p.is_enabled,
        "in_failover_queue": p.in_failover_queue,
        "weight": p.weight,
        "config": p.config,
        "created_at": _ts(p.created_at),
        "updated_at": _ts(p.updated_at),
    }


def _user_to_dict(u: User) -> dict:
    return {
        "id": str(u.id),
        "username": u.username,
        "display_name": u.display_name or None,
        "email": u.email or None,
        "role": u.role,
        "status": u.status,
        "balance": str(u.balance),
        "notes": u.notes or None,
        "created_at": _ts(u.created_at),
        "updated_at": _ts(u.updated_at),
        "last_login_at": _ts(u.last_login_at),
    }


def _provider_key_to_dict(k: ProviderKey) -> dict:
    return {
        "id": str(k.id),
        "provider_id": str(k.provider_id),
        "name": k.name or None,
        "key_preview": k.api_key[:8] + "..." + k.api_key[-4:] if len(k.api_key) > 12 else k.api_key[:4] + "***",
        "is_active": k.is_active,
        "in_cooldown": k.in_cooldown,
        "total_requests": k.total_requests,
        "total_errors": k.total_errors,
        "last_used_at": _ts(k.last_used_at),
        "last_error": k.last_error or None,
        "weight": k.weight,
        "notes": k.notes or None,
        "created_at": _ts(k.created_at),
    }


def _virtual_model_candidate_to_dict(candidate: VirtualModelCandidate) -> dict:
    return {
        "id": str(candidate.id),
        "virtual_model_id": str(candidate.virtual_model_id),
        "target_model": candidate.target_model,
        "provider_id": str(candidate.provider_id) if candidate.provider_id else None,
        "provider_name": candidate.provider.name if candidate.provider else None,
        "weight": candidate.weight,
        "quality_score": str(candidate.quality_score),
        "min_context_length": candidate.min_context_length,
        "supports_vision": candidate.supports_vision,
        "supports_function_calling": candidate.supports_function_calling,
        "supports_json_mode": candidate.supports_json_mode,
        "is_active": candidate.is_active,
        "sort_order": candidate.sort_order,
        "notes": candidate.notes or None,
        "created_at": _ts(candidate.created_at),
        "updated_at": _ts(candidate.updated_at),
    }


def _virtual_model_to_dict(virtual_model: VirtualModel, *, include_candidates: bool = True) -> dict:
    candidates = []
    if include_candidates:
        candidates = [
            _virtual_model_candidate_to_dict(candidate)
            for candidate in virtual_model.candidates.select_related("provider").all()
        ]
    return {
        "id": str(virtual_model.id),
        "model_id": virtual_model.model_id,
        "display_name": virtual_model.display_name,
        "mode": virtual_model.mode,
        "pricing_policy": virtual_model.pricing_policy,
        "expose_to_users": virtual_model.expose_to_users,
        "is_active": virtual_model.is_active,
        "config": virtual_model.config or {},
        "notes": virtual_model.notes or None,
        "created_at": _ts(virtual_model.created_at),
        "updated_at": _ts(virtual_model.updated_at),
        "candidates": candidates,
    }


def _log_to_dict(log: RequestLog) -> dict:
    """Admin version of request log serialization."""
    return {
        "id": log.id,
        "request_id": log.request_id,
        "provider_id": str(log.provider_id) if log.provider_id else None,
        "provider_name": log.provider.name if log.provider else None,
        "api_key_name": log.api_key.name if log.api_key else None,
        "api_key_id": str(log.api_key_id) if log.api_key_id else None,
        "user_id": str(log.user_id) if log.user else None,
        "username": log.user.username if log.user else None,
        "app_type": log.app_type or None,
        "model": log.model or None,
        "request_model": log.request_model or None,
        "requested_model": log.requested_model or None,
        "resolved_model": log.resolved_model or None,
        "routing_mode": log.routing_mode or None,
        "routing_metadata": log.routing_metadata or {},
        "input_tokens": log.input_tokens,
        "output_tokens": log.output_tokens,
        "cache_read_tokens": log.cache_read_tokens,
        "cache_creation_tokens": log.cache_creation_tokens,
        "input_cost_usd": str(log.input_cost_usd),
        "output_cost_usd": str(log.output_cost_usd),
        "cache_read_cost_usd": str(log.cache_read_cost_usd),
        "cache_creation_cost_usd": str(log.cache_creation_cost_usd),
        "total_cost_usd": str(log.total_cost_usd),
        "revenue_amount_usd": str(log.revenue_amount_usd),
        "gross_profit_usd": str(log.gross_profit_usd),
        "cost_multiplier": str(log.cost_multiplier),
        "charge_mode": log.charge_mode or None,
        "charged_credits": str(log.charged_credits),
        "charged_quota_id": str(log.charged_quota_id) if log.charged_quota_id else None,
        "quota_count_before": log.quota_count_before,
        "quota_count_after": log.quota_count_after,
        "credit_balance_before": str(log.credit_balance_before) if log.credit_balance_before is not None else None,
        "credit_balance_after": str(log.credit_balance_after) if log.credit_balance_after is not None else None,
        "is_refunded": log.is_refunded,
        "latency_ms": log.latency_ms,
        "first_token_ms": log.first_token_ms,
        "status_code": log.status_code,
        "error_message": log.error_message or None,
        "error_type": log.error_type or None,
        "is_streaming": log.is_streaming,
        "client_ip": str(log.client_ip) if log.client_ip else None,
        "user_agent": log.user_agent or None,
        "session_id": log.session_id or None,
        "created_at": _ts(log.created_at) or 0,
        "completed_at": _ts(log.completed_at),
    }


def _user_log_to_dict(log: RequestLog) -> dict:
    """User version of request log serialization."""
    return {
        "id": log.id,
        "provider_id": str(log.provider_id) if log.provider_id else None,
        "provider_name": log.provider.name if log.provider else None,
        "api_key_name": log.api_key.name if log.api_key else None,
        "model": log.model or None,
        "requested_model": log.requested_model or None,
        "resolved_model": log.resolved_model or None,
        "routing_mode": log.routing_mode or None,
        "input_tokens": log.input_tokens,
        "output_tokens": log.output_tokens,
        "cache_read_tokens": log.cache_read_tokens,
        "cache_creation_tokens": log.cache_creation_tokens,
        "total_cost_usd": str(log.total_cost_usd),
        "charge_mode": log.charge_mode or None,
        "charged_credits": str(log.charged_credits),
        "quota_count_before": log.quota_count_before,
        "quota_count_after": log.quota_count_after,
        "latency_ms": log.latency_ms,
        "status_code": log.status_code,
        "error_message": log.error_message or None,
        "is_streaming": log.is_streaming,
        "created_at": _ts(log.created_at) or 0,
    }


def _pricing_to_dict(mp: ModelPricing, providers: list[ProviderRef] | None = None) -> dict:
    return {
        "model_id": mp.model_id,
        "display_name": mp.display_name,
        "input_cost_per_million": str(mp.input_cost_per_million),
        "output_cost_per_million": str(mp.output_cost_per_million),
        "cache_read_cost_per_million": str(mp.cache_read_cost_per_million),
        "cache_creation_cost_per_million": str(mp.cache_creation_cost_per_million),
        "fixed_request_cost_usd": str(mp.fixed_request_cost_usd),
        "usd_cny_rate": str(mp.usd_cny_rate),
        "cost_buffer": str(mp.cost_buffer),
        "markup": str(mp.markup),
        "credits_per_cny": str(mp.credits_per_cny),
        "min_charge_credits": str(mp.min_charge_credits),
        "request_quota_supported": mp.request_quota_supported,
        "context_length": mp.context_length,
        "max_output_tokens": mp.max_output_tokens,
        "supports_streaming": mp.supports_streaming,
        "supports_vision": mp.supports_vision,
        "supports_function_calling": mp.supports_function_calling,
        "supports_json_mode": mp.supports_json_mode,
        "is_active": mp.is_active,
        "updated_at": _ts(mp.updated_at) or 0,
        "providers": [(p.model_dump() if hasattr(p, "model_dump") else p) for p in (providers or [])],
    }


SOLOAPI_PROVIDER_REF = {"id": "__soloapi__", "name": "SoloAPI"}


def _append_soloapi_provider_refs(provider_map: dict[str, list[dict]], model_ids: set[str]) -> None:
    """Mark virtual router models as provided by SoloAPI in model list responses."""
    for model_id in model_ids:
        providers = provider_map.setdefault(model_id, [])
        if not any(provider.get("id") == SOLOAPI_PROVIDER_REF["id"] for provider in providers):
            providers.append(dict(SOLOAPI_PROVIDER_REF))


def _sync_model_artifacts(provider, supported_models, custom_mappings=None):
    """Synchronize provider model mappings and pricing artifacts."""
    mappings_to_create = {}
    if custom_mappings:
        for platform_model, provider_model in custom_mappings.items():
            platform = platform_model.lower().strip()
            provider_name = provider_model.strip()
            if platform and provider_name:
                mappings_to_create[platform] = provider_name
    for m in supported_models or []:
        platform = m.lower().strip()
        if platform and platform not in mappings_to_create:
            mappings_to_create[platform] = m.strip()

    created_mappings = []
    created_pricings = []

    for platform_model, provider_model in mappings_to_create.items():
        mapping, created = ModelMapping.objects.update_or_create(
            platform_model=platform_model,
            provider=provider,
            defaults={
                "provider_model": provider_model,
                "is_active": True,
                "notes": f"从提供商 {provider.name} 同步",
            },
        )
        if created:
            created_mappings.append(platform_model)

        _, pricing_created = ModelPricing.objects.get_or_create(
            model_id=platform_model,
            defaults={"display_name": provider_model, "is_active": False},
        )
        if pricing_created:
            created_pricings.append(platform_model)

    ModelMapping.objects.filter(provider=provider).exclude(platform_model__in=mappings_to_create.keys()).update(
        is_active=False
    )

    return created_mappings, created_pricings


def _backup_dir() -> Path:
    d = Path(settings.BASE_DIR) / "data" / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _list_backups() -> list[dict]:
    backup_dir = _backup_dir()
    backups = []
    for f in sorted(backup_dir.glob("*.json.gz"), reverse=True):
        backups.append(
            {
                "filename": f.name,
                "size_bytes": f.stat().st_size,
                "created_at": int(f.stat().st_mtime),
            }
        )
    for f in sorted(backup_dir.glob("*.db"), reverse=True):
        backups.append(
            {
                "filename": f.name,
                "size_bytes": f.stat().st_size,
                "created_at": int(f.stat().st_mtime),
            }
        )
    backups.sort(key=lambda b: b["created_at"], reverse=True)
    return backups
