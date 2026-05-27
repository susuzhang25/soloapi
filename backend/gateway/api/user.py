"""User portal endpoints – API keys, models, logs, dashboard, account."""

import hashlib
import secrets
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone
from ninja.errors import HttpError

from gateway.api import api
from gateway.api.deps import _pricing_to_dict, _require_auth, _ts, _user_log_to_dict
from gateway.api.schemas import (
    ChangePasswordIn,
    CreditPackageOut,
    RequestQuotaOut,
    RechargeOrderCreateIn,
    RechargeOrderOut,
    UserApiKeyOut,
    UserModelOut,
)
from gateway.models import ApiKey, CreditPackage, CreditRechargeOrder, ModelMapping, ModelPricing, RequestLog, UserRequestQuota
from gateway.services.credit import PackageGrantService
from gateway.services.quota import expire_stale_quotas


def _usage_period_stats(logs):
    aggregates = logs.aggregate(
        requests=Count("id"),
        success=Count("id", filter=Q(status_code__gte=200, status_code__lt=400)),
        errors=Count("id", filter=Q(status_code__gte=400)),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        cost_usd=Sum("total_cost_usd"),
        charged_credits=Sum("charged_credits"),
    )
    return {
        "requests": aggregates["requests"] or 0,
        "success": aggregates["success"] or 0,
        "errors": aggregates["errors"] or 0,
        "input_tokens": aggregates["input_tokens"] or 0,
        "output_tokens": aggregates["output_tokens"] or 0,
        "cost_usd": float(aggregates["cost_usd"] or 0),
        "charged_credits": float(aggregates["charged_credits"] or 0),
    }


# ── User API Keys ────────────────────────────────────────────────────────────


@api.get("/user/api-keys", response=list[UserApiKeyOut], tags=["User"])
@_require_auth
def list_my_keys(request):
    keys = request.api_user.api_keys.all()
    return [
        {
            "id": str(k.id),
            "name": k.name or None,
            "key_prefix": k.key_prefix or None,
            "key_value": k.key_value or None,
            "is_active": k.is_active,
            "expires_at": _ts(k.expires_at),
            "daily_limit_usd": str(k.daily_limit_usd) if k.daily_limit_usd else None,
            "total_requests": k.total_requests,
            "total_cost_usd": str(k.total_cost_usd),
            "created_at": _ts(k.created_at),
            "last_used_at": _ts(k.last_used_at),
        }
        for k in keys
    ]


@api.post("/user/api-keys", tags=["User"])
@_require_auth
def create_my_key(request, name: str, daily_limit_usd: str = ""):
    raw = f"sk-solo-{secrets.token_hex(24)}"
    key_hash = hashlib.sha256(raw.encode()).hexdigest()
    prefix = raw[:16]

    dl = None
    if daily_limit_usd:
        try:
            dl = Decimal(daily_limit_usd)
        except Exception:
            pass

    key = ApiKey.objects.create(
        name=name,
        key_hash=key_hash,
        key_value=raw,
        key_prefix=prefix,
        user=request.api_user,
        daily_limit_usd=dl,
    )
    return {
        "id": str(key.id),
        "name": key.name or None,
        "key_prefix": key.key_prefix or None,
        "key_value": key.key_value or None,
        "is_active": key.is_active,
        "expires_at": _ts(key.expires_at),
        "daily_limit_usd": str(key.daily_limit_usd) if key.daily_limit_usd else None,
        "total_requests": key.total_requests,
        "total_cost_usd": str(key.total_cost_usd),
        "created_at": _ts(key.created_at),
        "last_used_at": _ts(key.last_used_at),
        "raw_key": raw,
    }


@api.delete("/user/api-keys/{key_id}", tags=["User"])
@_require_auth
def delete_my_key(request, key_id: str):
    key = ApiKey.objects.filter(pk=key_id, user=request.api_user).first()
    if key:
        key.delete()
    return {"detail": "已删除"}


# ── User Models ──────────────────────────────────────────────────────────────


@api.get("/user/models", response=list[UserModelOut], tags=["User"])
@_require_auth
def list_user_models(request):
    pricing = ModelPricing.objects.filter(is_active=True)
    mappings = ModelMapping.objects.select_related("provider").filter(is_active=True)
    provider_map: dict[str, list[dict]] = {}
    for m in mappings:
        provider_map.setdefault(m.platform_model, []).append({"id": str(m.provider.id), "name": m.provider.name})
    return [_pricing_to_dict(mp, provider_map.get(mp.model_id)) for mp in pricing]


# ── User Request Logs ────────────────────────────────────────────────────────


@api.get("/user/request-logs", tags=["User"])
@_require_auth
def list_my_logs(request, page: int = 1, page_size: int = 20, model: str = "", sort: str = "desc"):
    logs = RequestLog.objects.filter(user=request.api_user)
    if model:
        logs = logs.filter(Q(model__icontains=model) | Q(request_model__icontains=model))

    if sort == "asc":
        logs = logs.order_by("created_at")
    else:
        logs = logs.order_by("-created_at")

    total = logs.count()
    start = (page - 1) * page_size
    end = start + page_size

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_user_log_to_dict(log) for log in logs[start:end]],
    }


@api.get("/user/request-quotas", response=list[RequestQuotaOut], tags=["User"])
@_require_auth
def list_my_request_quotas(request):
    expire_stale_quotas(user_id=str(request.api_user.id))
    quotas = UserRequestQuota.objects.filter(user=request.api_user).order_by("-created_at")
    return [
        {
            "id": str(quota.id),
            "user_id": str(quota.user_id),
            "model_scope": quota.model_scope,
            "total_count": quota.total_count,
            "used_count": quota.used_count,
            "remaining_count": quota.remaining_count,
            "starts_at": _ts(quota.starts_at),
            "expires_at": _ts(quota.expires_at),
            "status": quota.status,
            "notes": quota.notes or None,
            "created_at": _ts(quota.created_at),
            "updated_at": _ts(quota.updated_at),
        }
        for quota in quotas
    ]


# ── User Dashboard ──────────────────────────────────────────────────────────


def _credit_package_to_dict(package: CreditPackage) -> dict:
    return {
        "id": str(package.id),
        "name": package.name,
        "description": package.description,
        "package_type": package.package_type,
        "price_amount": str(package.price_amount),
        "price_currency": package.price_currency,
        "credit_amount": str(package.credit_amount),
        "request_count": package.request_count,
        "model_scope": package.model_scope,
        "valid_days": package.valid_days,
        "is_active": package.is_active,
        "sort_order": package.sort_order,
        "created_at": _ts(package.created_at),
        "updated_at": _ts(package.updated_at),
    }


def _recharge_order_to_dict(order: CreditRechargeOrder) -> dict:
    return {
        "id": str(order.id),
        "order_no": order.order_no,
        "user_id": str(order.user_id),
        "username": getattr(order.user, "username", None),
        "package_id": str(order.package_id) if order.package_id else None,
        "package_name": order.package_name,
        "package_type": order.package_type,
        "status": order.status,
        "price_amount": str(order.price_amount),
        "price_currency": order.price_currency,
        "credit_amount": str(order.credit_amount),
        "request_count": order.request_count,
        "model_scope": order.model_scope or None,
        "valid_days": order.valid_days,
        "payment_provider": order.payment_provider or None,
        "payment_trade_no": order.payment_trade_no or None,
        "paid_at": _ts(order.paid_at),
        "granted_at": _ts(order.granted_at),
        "expires_at": _ts(order.expires_at),
        "created_at": _ts(order.created_at),
        "updated_at": _ts(order.updated_at),
    }


@api.get("/user/credit-packages", response=list[CreditPackageOut], tags=["User"])
@_require_auth
def list_user_credit_packages(request):
    packages = CreditPackage.objects.filter(is_active=True).order_by("sort_order", "price_amount", "created_at")
    return [_credit_package_to_dict(package) for package in packages]


@api.get("/user/recharge-orders", response=list[RechargeOrderOut], tags=["User"])
@_require_auth
def list_my_recharge_orders(request, limit: int = 50):
    limit = min(limit, 200)
    PackageGrantService.expire_pending_orders(user_id=str(request.api_user.pk))
    orders = (
        CreditRechargeOrder.objects.select_related("package", "user")
        .filter(user=request.api_user)
        .order_by("-created_at")[:limit]
    )
    return [_recharge_order_to_dict(order) for order in orders]


@api.post("/user/recharge-orders", response=RechargeOrderOut, tags=["User"])
@_require_auth
def create_my_recharge_order(request, payload: RechargeOrderCreateIn):
    package = CreditPackage.objects.filter(pk=payload.package_id, is_active=True).first()
    if not package:
        raise HttpError(404, "Package not found")
    try:
        order = PackageGrantService.create_order(user=request.api_user, package=package)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _recharge_order_to_dict(order)


@api.post("/user/recharge-orders/{order_id}/cancel", response=RechargeOrderOut, tags=["User"])
@_require_auth
def cancel_my_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _recharge_order_to_dict(order)


@api.get("/user/dashboard", tags=["User"])
@_require_auth
def user_dashboard(request):
    user = request.api_user
    today = timezone.now().date()
    today_start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()))

    today_logs = RequestLog.objects.filter(user=user, created_at__gte=today_start)
    all_logs = RequestLog.objects.filter(user=user)
    active_keys = ApiKey.objects.filter(user=user, is_active=True).count()

    return {
        "balance": str(user.balance),
        "active_api_keys": active_keys,
        "today": _usage_period_stats(today_logs),
        "total": _usage_period_stats(all_logs),
    }


# ── User Account ────────────────────────────────────────────────────────────


@api.get("/user/me", tags=["User"])
@_require_auth
def get_me(request):
    u = request.api_user
    return {
        "id": str(u.id),
        "username": u.username,
        "email": u.email or None,
        "display_name": u.display_name,
        "role": u.role,
        "status": u.status,
        "balance": str(u.balance),
        "notes": u.notes or None,
        "created_at": _ts(u.created_at),
        "last_login_at": _ts(u.last_login_at),
    }


@api.post("/user/me/password", tags=["User"])
@_require_auth
def change_my_password(request, payload: ChangePasswordIn):
    user = request.api_user
    if not user.check_password(payload.old_password):
        raise HttpError(400, "当前密码不正确")
    user.set_password(payload.new_password)
    user.save()
    return {"detail": "密码已修改"}
