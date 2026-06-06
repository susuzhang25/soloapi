"""User portal endpoints – API keys, models, logs, dashboard, account."""

import secrets
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone
from gateway.api import api
from gateway.api.deps import _append_soloapi_provider_refs, _pricing_to_dict, _require_auth, _ts, _user_log_to_dict
from gateway.api.schemas import (
    ChangePasswordIn,
    UserApiKeyOut,
    UserModelOut,
)
from gateway.models import ApiKey, ModelMapping, RequestLog, VirtualModel
from gateway.services.api_keys import api_key_digest
from gateway.services.quota import expire_stale_quotas
from ninja.errors import HttpError

from apps.billing.models import Subscription, UserRequestQuota
from apps.billing.schemas import RequestQuotaOut
from apps.products.models import ModelPricing
from apps.products.services import (
    BootstrapResult,
    ProductInstallationService,
    product_commerce_enabled,
    product_enabled_model_ids,
    resolve_product_domain_context,
)


def _user_product_context_or_403(request):
    account = request.api_user
    domain_context = resolve_product_domain_context(request)
    if domain_context.kind == "product" and domain_context.workspace_product:
        product_user = domain_context.workspace_product.product_users.filter(account=account, status="active").first()
        if not product_user:
            raise HttpError(403, "No product access assigned")
        credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
        return BootstrapResult(domain_context.workspace_product.workspace, domain_context.workspace_product, product_user, credit_account)
    product_context = ProductInstallationService.existing_account_context(account)
    if product_context is None:
        raise HttpError(403, "No product access assigned")
    return product_context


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
    product_context = _user_product_context_or_403(request)
    keys = request.api_user.api_keys.filter(
        visibility="user_visible",
        workspace_product=product_context.workspace_product,
        product_user=product_context.product_user,
    )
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
    key_hash = api_key_digest(raw)
    prefix = raw[:16]

    dl = None
    if daily_limit_usd:
        try:
            dl = Decimal(daily_limit_usd)
        except Exception:
            pass

    product_context = _user_product_context_or_403(request)
    key = ApiKey.objects.create(
        name=name,
        key_hash=key_hash,
        key_value=raw,
        key_prefix=prefix,
        user=request.api_user,
        account=request.api_user,
        created_by_account=request.api_user,
        legacy_user=request.api_user,
        workspace_product=product_context.workspace_product,
        product_user=product_context.product_user,
        key_type="external_user",
        visibility="user_visible",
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
    product_context = _user_product_context_or_403(request)
    key = ApiKey.objects.filter(
        pk=key_id,
        user=request.api_user,
        visibility="user_visible",
        workspace_product=product_context.workspace_product,
        product_user=product_context.product_user,
    ).first()
    if key:
        key.delete()
    return {"detail": "已删除"}


# ── User Models ──────────────────────────────────────────────────────────────


@api.get("/user/models", response=list[UserModelOut], tags=["User"])
@_require_auth
def list_user_models(request):
    product_context = _user_product_context_or_403(request)
    enabled_model_ids = product_enabled_model_ids(product_context.workspace_product)
    pricing = list(ModelPricing.objects.filter(is_active=True, model_id__in=enabled_model_ids))
    mappings = ModelMapping.objects.select_related("provider").filter(is_active=True)
    provider_map: dict[str, list[dict]] = {}
    for m in mappings:
        provider_map.setdefault(m.platform_model, []).append({"id": str(m.provider.id), "name": m.provider.name})
    virtual_model_ids = set(
        VirtualModel.objects.filter(
            model_id__in=[mp.model_id for mp in pricing],
            is_active=True,
            expose_to_users=True,
        ).values_list("model_id", flat=True)
    )
    _append_soloapi_provider_refs(provider_map, virtual_model_ids)
    return [_pricing_to_dict(mp, provider_map.get(mp.model_id)) for mp in pricing]


# ── User Request Logs ────────────────────────────────────────────────────────


@api.get("/user/request-logs", tags=["User"])
@_require_auth
def list_my_logs(request, page: int = 1, page_size: int = 20, model: str = "", sort: str = "desc"):
    logs = RequestLog.objects.filter(user=request.api_user)
    if model:
        logs = logs.filter(
            Q(model__icontains=model)
            | Q(request_model__icontains=model)
            | Q(requested_model__icontains=model)
            | Q(resolved_model__icontains=model)
        )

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


@api.get("/user/membership", tags=["User"])
@_require_auth
def user_membership(request):
    product_context = _user_product_context_or_403(request)
    subscription = (
        Subscription.objects.select_related("plan")
        .filter(
            workspace_product=product_context.workspace_product,
            workspace=product_context.workspace,
            status__in=["active", "trialing"],
        )
        .filter(Q(metadata__soloapi_account_id=str(request.api_user.pk)) | Q(metadata__custom_data__soloapi_account_id=str(request.api_user.pk)) | Q(metadata__soloapi_account_id__isnull=True, workspace__owner_account=request.api_user))
        .order_by("-current_period_ends_at", "-created_at")
        .first()
    )
    if not subscription:
        return {
            "status": "free",
            "tier_code": "free",
            "tier_name": "Free",
            "plan_name": "",
            "billing_interval": "",
            "current_period_starts_at": None,
            "current_period_ends_at": None,
            "period_credits": "0",
            "period_spent_credits": "0",
            "period_remaining_credits": "0",
        }

    period_logs = RequestLog.objects.filter(
        user=request.api_user,
        workspace_product=product_context.workspace_product,
    )
    if subscription.current_period_starts_at:
        period_logs = period_logs.filter(created_at__gte=subscription.current_period_starts_at)
    if subscription.current_period_ends_at:
        period_logs = period_logs.filter(created_at__lt=subscription.current_period_ends_at)
    spent = period_logs.aggregate(total=Sum("charged_credits"))["total"] or Decimal("0")
    credits = subscription.plan.monthly_credits
    remaining = max(Decimal("0"), credits - spent)
    metadata = dict(subscription.plan.metadata or {})
    return {
        "status": subscription.status,
        "tier_code": subscription.plan.plan_code or subscription.plan.slug,
        "tier_name": str(metadata.get("tier_name") or subscription.plan.plan_code or subscription.plan.name),
        "plan_name": subscription.plan.name,
        "billing_interval": subscription.plan.billing_interval,
        "current_period_starts_at": _ts(subscription.current_period_starts_at),
        "current_period_ends_at": _ts(subscription.current_period_ends_at),
        "period_credits": str(credits),
        "period_spent_credits": str(spent),
        "period_remaining_credits": str(remaining),
    }


# ── User Account ────────────────────────────────────────────────────────────


@api.get("/user/me", tags=["User"])
@_require_auth
def get_me(request):
    u = request.api_user
    product_capabilities = {}
    commerce_enabled = True
    try:
        product_context = _user_product_context_or_403(request)
        product_capabilities = product_context.workspace_product.enabled_capabilities or {}
        commerce_enabled = product_commerce_enabled(product_context.workspace_product)
    except HttpError:
        commerce_enabled = False
    return {
        "id": str(u.id),
        "username": u.username,
        "email": u.email or None,
        "display_name": u.display_name,
        "role": u.role,
        "status": u.status,
        "balance": str(u.balance),
        "notes": u.notes or None,
        "product_capabilities": product_capabilities,
        "commerce_enabled": commerce_enabled,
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
