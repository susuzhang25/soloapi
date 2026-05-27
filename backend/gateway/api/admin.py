"""SoloAPI admin endpoints registered on the ``api`` NinjaAPI instance."""

import gzip
import io
import time
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core import management
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek, TruncYear
from django.http import FileResponse, StreamingHttpResponse
from django.utils import timezone
from ninja.errors import HttpError

from gateway.api import api
from gateway.api.deps import (
    _backup_dir,
    _list_backups,
    _log_to_dict,
    _pricing_to_dict,
    _provider_key_to_dict,
    _provider_to_dict,
    _require_admin,
    _require_admin_check,
    _sync_model_artifacts,
    _ts,
    _user_to_dict,
)
from gateway.api.schemas import (
    BackupCreatedOut,
    BackupRecordOut,
    BackupStatusOut,
    BalanceIn,
    CreditPackageIn,
    CreditPackageOut,
    GatewaySettingsIn,
    GatewaySettingsOut,
    HealthResponse,
    ModelPricingUpdateIn,
    ProviderCreateIn,
    ProviderKeyIn,
    ProviderKeyOut,
    ProviderOut,
    ProviderUpdateIn,
    RequestQuotaIn,
    RequestQuotaOut,
    RechargeOrderMarkPaidIn,
    RechargeOrderOut,
    ResetPasswordIn,
    SyncResult,
    TestResult,
    TransactionOut,
    UserCreateIn,
    UserOut,
)
from gateway.models import (
    ApiKey,
    CreditPackage,
    CreditRechargeOrder,
    GatewaySettings,
    ModelMapping,
    ModelPricing,
    Provider,
    ProviderHealth,
    ProviderKey,
    RequestLog,
    Transaction,
    User,
    UserRequestQuota,
)
from gateway.services.cost import CostService
from gateway.services.credit import CreditLedgerService, PackageGrantService
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.quota import expire_stale_quotas, normalize_model_scope


def _money_period_stats(logs):
    cost = logs.aggregate(total=Sum("total_cost_usd"))["total"] or Decimal("0")
    credits = logs.aggregate(total=Sum("charged_credits"))["total"] or Decimal("0")
    revenue = logs.aggregate(total=Sum("revenue_amount_usd"))["total"] or Decimal("0")
    gross_profit = logs.aggregate(total=Sum("gross_profit_usd"))["total"] or Decimal("0")
    gross_margin = (gross_profit / revenue * Decimal("100")) if revenue > 0 else Decimal("0")
    return {
        "cost_usd": float(cost),
        "charged_credits": float(credits),
        "revenue_usd": float(revenue),
        "gross_profit_usd": float(gross_profit),
        "gross_margin": float(gross_margin),
    }


def _parse_time_range(start_time: int = 0, end_time: int = 0, default_days: int = 30):
    tz = timezone.get_current_timezone()
    end = datetime.fromtimestamp(end_time, tz=tz) if end_time else timezone.now()
    start = datetime.fromtimestamp(start_time, tz=tz) if start_time else end - timedelta(days=default_days)
    if start > end:
        start, end = end, start
    return start, end


def _trunc_for_group(group_by: str):
    if group_by == "week":
        return TruncWeek("created_at")
    if group_by == "month":
        return TruncMonth("created_at")
    if group_by == "year":
        return TruncYear("created_at")
    return TruncDay("created_at")


def _bucket_key(dt) -> str:
    return dt.date().isoformat() if hasattr(dt, "date") else str(dt)


def _gross_margin(revenue: Decimal, profit: Decimal) -> float:
    if revenue <= 0:
        return 0
    return float(profit / revenue * Decimal("100"))


# ═══════════════════════════════════════════════════════════════════════════════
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


def _validate_credit_package_payload(payload: CreditPackageIn) -> dict:
    package_type = payload.package_type
    if package_type not in {"credit", "request_quota", "mixed"}:
        raise ValueError("Invalid package_type")

    try:
        price_amount = Decimal(payload.price_amount)
        credit_amount = Decimal(payload.credit_amount)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid decimal amount") from exc
    if price_amount < 0:
        raise ValueError("price_amount must be non-negative")
    if credit_amount < 0:
        raise ValueError("credit_amount must be non-negative")
    if payload.request_count < 0:
        raise ValueError("request_count must be non-negative")
    if payload.valid_days is not None and payload.valid_days <= 0:
        raise ValueError("valid_days must be positive")
    if package_type == "credit" and credit_amount <= 0:
        raise ValueError("credit package requires credit_amount")
    if package_type == "request_quota" and payload.request_count <= 0:
        raise ValueError("request_quota package requires request_count")
    if package_type == "mixed" and credit_amount <= 0 and payload.request_count <= 0:
        raise ValueError("mixed package requires credit_amount or request_count")

    model_scope = normalize_model_scope(payload.model_scope or "*") if payload.request_count > 0 else "*"
    return {
        "package_type": package_type,
        "price_amount": price_amount,
        "credit_amount": credit_amount,
        "model_scope": model_scope,
    }


@api.get("/admin/credit-packages", response=list[CreditPackageOut], tags=["Admin"])
@_require_admin
def list_credit_packages(request, limit: int = 100, offset: int = 0):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    packages = CreditPackage.objects.all().order_by("sort_order", "price_amount", "created_at")
    return [_credit_package_to_dict(package) for package in packages[offset : offset + limit]]


@api.post("/admin/credit-packages", response=CreditPackageOut, tags=["Admin"])
@_require_admin
def create_credit_package(request, payload: CreditPackageIn):
    try:
        values = _validate_credit_package_payload(payload)
        package = CreditPackage.objects.create(
            name=payload.name,
            description=payload.description,
            package_type=values["package_type"],
            price_amount=values["price_amount"],
            price_currency=payload.price_currency,
            credit_amount=values["credit_amount"],
            request_count=payload.request_count,
            model_scope=values["model_scope"],
            valid_days=payload.valid_days,
            is_active=payload.is_active,
            sort_order=payload.sort_order,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _credit_package_to_dict(package)


@api.put("/admin/credit-packages/{package_id}", response=CreditPackageOut, tags=["Admin"])
@_require_admin
def update_credit_package(request, package_id: str, payload: CreditPackageIn):
    package = CreditPackage.objects.filter(pk=package_id).first()
    if not package:
        raise HttpError(404, "Package not found")
    try:
        values = _validate_credit_package_payload(payload)
        has_pending_orders = CreditRechargeOrder.objects.filter(package=package, status="pending").exists()
        immutable_fields_changed = any(
            [
                package.package_type != values["package_type"],
                package.price_amount != values["price_amount"],
                package.price_currency != payload.price_currency,
                package.credit_amount != values["credit_amount"],
                package.request_count != payload.request_count,
                package.model_scope != values["model_scope"],
                package.valid_days != payload.valid_days,
            ]
        )
        if has_pending_orders and immutable_fields_changed:
            raise ValueError("Package has pending orders; disable it or wait for orders to finish before changing price or benefits")
        package.name = payload.name
        package.description = payload.description
        package.package_type = values["package_type"]
        package.price_amount = values["price_amount"]
        package.price_currency = payload.price_currency
        package.credit_amount = values["credit_amount"]
        package.request_count = payload.request_count
        package.model_scope = values["model_scope"]
        package.valid_days = payload.valid_days
        package.is_active = payload.is_active
        package.sort_order = payload.sort_order
        package.save()
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _credit_package_to_dict(package)


@api.delete("/admin/credit-packages/{package_id}", tags=["Admin"])
@_require_admin
def delete_credit_package(request, package_id: str):
    package = CreditPackage.objects.filter(pk=package_id).first()
    if not package:
        raise HttpError(404, "Package not found")
    if CreditRechargeOrder.objects.filter(package=package).exists():
        raise HttpError(400, "Package has recharge orders and cannot be deleted; disable it instead")
    package.delete()
    return {"detail": "Package deleted"}


@api.get("/admin/recharge-orders", response=list[RechargeOrderOut], tags=["Admin"])
@_require_admin
def list_recharge_orders(request, status: str = "", user_id: str = "", limit: int = 100):
    limit = min(limit, 500)
    PackageGrantService.expire_pending_orders(user_id=user_id or None)
    orders = CreditRechargeOrder.objects.select_related("user", "package").order_by("-created_at")
    if status:
        orders = orders.filter(status=status)
    if user_id:
        orders = orders.filter(user_id=user_id)
    return [_recharge_order_to_dict(order) for order in orders[:limit]]


@api.post("/admin/recharge-orders/{order_id}/mark-paid", response=RechargeOrderOut, tags=["Admin"])
@_require_admin
def mark_recharge_order_paid(request, order_id: str, payload: RechargeOrderMarkPaidIn):
    try:
        order = PackageGrantService.mark_paid(
            order_id=order_id,
            payment_provider=payload.payment_provider,
            payment_trade_no=payload.payment_trade_no,
        )
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _recharge_order_to_dict(CreditRechargeOrder.objects.select_related("user", "package").get(pk=order.pk))


@api.post("/admin/recharge-orders/{order_id}/grant", response=RechargeOrderOut, tags=["Admin"])
@_require_admin
def grant_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.grant_order(order_id=order_id, operator=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _recharge_order_to_dict(CreditRechargeOrder.objects.select_related("user", "package").get(pk=order.pk))


@api.post("/admin/recharge-orders/{order_id}/cancel", response=RechargeOrderOut, tags=["Admin"])
@_require_admin
def cancel_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, operator=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _recharge_order_to_dict(CreditRechargeOrder.objects.select_related("user", "package").get(pk=order.pk))


# ADMIN DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════


@api.get("/admin/dashboard", tags=["Admin"])
@_require_admin
def admin_dashboard(request):
    today = timezone.now().date()
    today_start = timezone.make_aware(timezone.datetime.combine(today, timezone.datetime.min.time()))

    total_users = User.objects.count()
    admin_users = User.objects.filter(role="admin").count()
    active_keys = ApiKey.objects.filter(is_active=True).count()
    active_providers = Provider.objects.filter(is_enabled=True).count()
    total_balance = float(User.objects.aggregate(total=Sum("balance"))["total"] or 0)

    today_logs = RequestLog.objects.filter(created_at__gte=today_start)
    today_requests = today_logs.count()
    today_success = today_logs.filter(status_code__gte=200, status_code__lt=400).count()
    today_errors = today_logs.filter(status_code__gte=400).count()
    today_money = _money_period_stats(today_logs)
    today_input_tokens = today_logs.aggregate(total=Sum("input_tokens"))["total"] or 0
    today_output_tokens = today_logs.aggregate(total=Sum("output_tokens"))["total"] or 0

    all_logs = RequestLog.objects.all()
    total_requests = all_logs.count()
    total_money = _money_period_stats(all_logs)
    total_success = all_logs.filter(status_code__gte=200, status_code__lt=400).count()
    total_errors = all_logs.filter(status_code__gte=400).count()
    total_input_tokens = all_logs.aggregate(total=Sum("input_tokens"))["total"] or 0
    total_output_tokens = all_logs.aggregate(total=Sum("output_tokens"))["total"] or 0
    avg_latency = float(all_logs.aggregate(avg=Avg("latency_ms"))["avg"] or 0)

    return {
        "total_users": total_users,
        "admin_users": admin_users,
        "total_balance": total_balance,
        "active_api_keys": active_keys,
        "active_providers": active_providers,
        "today": {
            "requests": today_requests,
            "success": today_success,
            "errors": today_errors,
            "input_tokens": today_input_tokens,
            "output_tokens": today_output_tokens,
            **today_money,
        },
        "total": {
            "requests": total_requests,
            "success": total_success,
            "errors": total_errors,
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            **total_money,
            "avg_latency_ms": round(avg_latency, 1),
        },
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN PROVIDERS
# ═══════════════════════════════════════════════════════════════════════════════

# Business management endpoints.


@api.get("/admin/business/summary", tags=["Admin"])
@_require_admin
def business_summary(request, start_time: int = 0, end_time: int = 0):
    start, end = _parse_time_range(start_time, end_time)
    usage = RequestLog.objects.filter(created_at__gte=start, created_at__lte=end)
    payments = Transaction.objects.filter(created_at__gte=start, created_at__lte=end)

    usage_totals = usage.aggregate(
        requests=Count("id"),
        success=Count("id", filter=Q(status_code__gte=200, status_code__lt=400)),
        charged_credits=Sum("charged_credits"),
        revenue=Sum("revenue_amount_usd"),
        cost=Sum("total_cost_usd"),
        profit=Sum("gross_profit_usd"),
    )
    payment_totals = payments.aggregate(
        sales=Sum("base_amount_usd"),
        recharged_credits=Sum("amount", filter=Q(amount__gt=0)),
    )

    revenue = usage_totals["revenue"] or Decimal("0")
    profit = usage_totals["profit"] or Decimal("0")
    return {
        "start_time": int(start.timestamp()),
        "end_time": int(end.timestamp()),
        "sales_amount_usd": float(payment_totals["sales"] or Decimal("0")),
        "recharged_credits": float(payment_totals["recharged_credits"] or Decimal("0")),
        "charged_credits": float(usage_totals["charged_credits"] or Decimal("0")),
        "recognized_revenue_usd": float(revenue),
        "cost_usd": float(usage_totals["cost"] or Decimal("0")),
        "gross_profit_usd": float(profit),
        "gross_margin": _gross_margin(revenue, profit),
        "requests": usage_totals["requests"] or 0,
        "success": usage_totals["success"] or 0,
    }


@api.get("/admin/business/timeseries", tags=["Admin"])
@_require_admin
def business_timeseries(request, start_time: int = 0, end_time: int = 0, group_by: str = "day"):
    start, end = _parse_time_range(start_time, end_time)
    bucket = _trunc_for_group(group_by)

    usage_rows = (
        RequestLog.objects.filter(created_at__gte=start, created_at__lte=end)
        .annotate(bucket=bucket)
        .values("bucket")
        .annotate(
            requests=Count("id"),
            charged_credits=Sum("charged_credits"),
            revenue=Sum("revenue_amount_usd"),
            cost=Sum("total_cost_usd"),
            profit=Sum("gross_profit_usd"),
        )
        .order_by("bucket")
    )
    payment_rows = (
        Transaction.objects.filter(created_at__gte=start, created_at__lte=end)
        .annotate(bucket=bucket)
        .values("bucket")
        .annotate(
            sales=Sum("base_amount_usd"),
            recharged_credits=Sum("amount", filter=Q(amount__gt=0)),
        )
        .order_by("bucket")
    )

    series: dict[str, dict] = {}
    for row in usage_rows:
        key = _bucket_key(row["bucket"])
        revenue = row["revenue"] or Decimal("0")
        profit = row["profit"] or Decimal("0")
        series.setdefault(key, {"bucket": key})
        series[key].update(
            {
                "requests": row["requests"] or 0,
                "charged_credits": float(row["charged_credits"] or Decimal("0")),
                "recognized_revenue_usd": float(revenue),
                "cost_usd": float(row["cost"] or Decimal("0")),
                "gross_profit_usd": float(profit),
                "gross_margin": _gross_margin(revenue, profit),
            }
        )
    for row in payment_rows:
        key = _bucket_key(row["bucket"])
        series.setdefault(key, {"bucket": key})
        series[key].update(
            {
                "sales_amount_usd": float(row["sales"] or Decimal("0")),
                "recharged_credits": float(row["recharged_credits"] or Decimal("0")),
            }
        )

    defaults = {
        "sales_amount_usd": 0,
        "recharged_credits": 0,
        "charged_credits": 0,
        "recognized_revenue_usd": 0,
        "cost_usd": 0,
        "gross_profit_usd": 0,
        "gross_margin": 0,
        "requests": 0,
    }
    return {
        "start_time": int(start.timestamp()),
        "end_time": int(end.timestamp()),
        "group_by": group_by,
        "items": [{**defaults, **item} for _, item in sorted(series.items())],
    }


@api.get("/admin/business/usage-records", tags=["Admin"])
@_require_admin
def business_usage_records(
    request,
    page: int = 1,
    page_size: int = 20,
    start_time: int = 0,
    end_time: int = 0,
    model: str = "",
    provider_id: str = "",
    user_id: str = "",
    app_type: str = "",
    charge_mode: str = "",
    loss_only: bool = False,
):
    start, end = _parse_time_range(start_time, end_time)
    logs = RequestLog.objects.filter(created_at__gte=start, created_at__lte=end)
    if model:
        logs = logs.filter(Q(model__icontains=model) | Q(request_model__icontains=model))
    if provider_id:
        logs = logs.filter(provider_id=provider_id)
    if user_id:
        logs = logs.filter(user_id=user_id)
    if app_type:
        logs = logs.filter(app_type=app_type)
    if charge_mode:
        logs = logs.filter(charge_mode=charge_mode)
    if loss_only:
        logs = logs.filter(gross_profit_usd__lt=0)

    logs = logs.select_related("provider", "api_key", "user").order_by("-created_at")
    total = logs.count()
    start_idx = (page - 1) * page_size
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_log_to_dict(log) for log in logs[start_idx : start_idx + page_size]],
    }


@api.get("/admin/business/revenue-records", tags=["Admin"])
@_require_admin
def business_revenue_records(
    request,
    page: int = 1,
    page_size: int = 20,
    start_time: int = 0,
    end_time: int = 0,
    user_id: str = "",
    payment_provider: str = "",
    payment_status: str = "",
):
    start, end = _parse_time_range(start_time, end_time)
    txs = (
        Transaction.objects.select_related("user")
        .filter(
            created_at__gte=start,
            created_at__lte=end,
        )
        .filter(Q(base_amount_usd__gt=0) | Q(payment_amount__gt=0) | Q(type__in=["recharge", "credit_recharge"]))
    )
    if user_id:
        txs = txs.filter(user_id=user_id)
    if payment_provider:
        txs = txs.filter(payment_provider=payment_provider)
    if payment_status:
        txs = txs.filter(payment_status=payment_status)
    txs = txs.order_by("-created_at")
    total = txs.count()
    start_idx = (page - 1) * page_size
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": str(tx.id),
                "user_id": str(tx.user_id),
                "username": tx.user.username if tx.user else None,
                "type": tx.type,
                "amount": str(tx.amount),
                "payment_amount": str(tx.payment_amount),
                "payment_currency": tx.payment_currency,
                "base_amount_usd": str(tx.base_amount_usd),
                "exchange_rate": str(tx.exchange_rate),
                "payment_provider": tx.payment_provider or None,
                "payment_status": tx.payment_status or None,
                "description": tx.description or None,
                "created_at": _ts(tx.created_at),
            }
            for tx in txs[start_idx : start_idx + page_size]
        ],
    }


@api.get("/admin/providers", response=list[ProviderOut], tags=["Admin"])
@_require_admin
def list_providers(request, limit: int = 500, offset: int = 0):
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    providers = Provider.objects.all().order_by("sort_index", "name")
    return [_provider_to_dict(p) for p in providers[offset : offset + limit]]


@api.post("/admin/providers", tags=["Admin"])
@_require_admin
def create_provider(request, payload: ProviderCreateIn):
    provider = Provider.objects.create(
        name=payload.name,
        provider_type=payload.provider_type,
        api_key=payload.api_key or "",
        base_url=payload.base_url or "",
        openai_url=payload.openai_url or (payload.config or {}).get("openai_url", "") or "",
        anthropic_url=payload.anthropic_url or (payload.config or {}).get("anthropic_url", "") or "",
        default_model=payload.default_model or "",
        supported_models=payload.supported_models,
        category=payload.category or "",
        weight=payload.weight,
        config=payload.config,
    )
    if payload.supported_models or payload.model_mappings:
        _sync_model_artifacts(provider, payload.supported_models, payload.model_mappings)
    return _provider_to_dict(provider)


@api.put("/admin/providers/{provider_id}", tags=["Admin"])
@_require_admin
def update_provider(request, provider_id: str, payload: ProviderUpdateIn):
    try:
        provider = Provider.objects.get(pk=provider_id)
    except Provider.DoesNotExist:
        raise HttpError(404, "提供商不存在")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if field in ("model_mappings", "supported_models"):
            continue
        if value is None:
            continue
        if field in ("cost_multiplier",):
            value = Decimal(str(value))
        if field in ("limit_daily_usd", "limit_monthly_usd"):
            value = Decimal(str(value))
        setattr(provider, field, value)
    provider.save()

    if payload.supported_models is not None or payload.model_mappings is not None:
        supported_models = (
            payload.supported_models if payload.supported_models is not None else provider.supported_models
        )
        _sync_model_artifacts(provider, supported_models, payload.model_mappings)

    return _provider_to_dict(provider)


@api.post("/admin/providers/{provider_id}/enable", tags=["Admin"])
@_require_admin
def toggle_provider(request, provider_id: str, enabled: bool = True):
    try:
        provider = Provider.objects.get(pk=provider_id)
    except Provider.DoesNotExist:
        raise HttpError(404, "提供商不存在")
    provider.is_enabled = enabled
    provider.save(update_fields=["is_enabled", "updated_at"])
    return _provider_to_dict(provider)


@api.delete("/admin/providers/{provider_id}", tags=["Admin"])
@_require_admin
def delete_provider(request, provider_id: str):
    try:
        provider = Provider.objects.get(pk=provider_id)
    except Provider.DoesNotExist:
        raise HttpError(404, "提供商不存在")
    provider.delete()
    return {"detail": "已删除"}


@api.post("/admin/providers/{provider_id}/test", response=TestResult, tags=["Admin"])
async def test_provider(request, provider_id: str, model: str = ""):
    await sync_to_async(_require_admin_check)(request)
    from gateway.proxy import _select_protocol_and_url
    from gateway.services.http_client import get_async_client
    from gateway.services.key_pool import KeyPool

    try:
        provider = await sync_to_async(Provider.objects.get)(pk=provider_id)
    except Provider.DoesNotExist:
        raise HttpError(404, "提供商不存在")

    pool_key = await sync_to_async(KeyPool.get_key)(str(provider.id))
    api_key_value = (pool_key.api_key if pool_key else None) or provider.api_key
    if not api_key_value:
        return TestResult(success=False, message="未配置 API Key")

    models_to_test = list(provider.supported_models or [])
    if not models_to_test and provider.default_model:
        models_to_test = [provider.default_model]
    if model:
        models_to_test = [model]
    if not models_to_test:
        return TestResult(success=False, message="未配置模型")
    test_model = models_to_test[0]

    protocol, url = _select_protocol_and_url(provider, "openai")
    if not url:
        return TestResult(success=False, message="无法解析服务商 URL")

    start = time.time()
    try:
        if protocol == "anthropic":
            headers = {
                "x-api-key": api_key_value,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            body = {"model": test_model, "max_tokens": 16, "messages": [{"role": "user", "content": "Hi"}]}
        else:
            key_header = provider.api_key_header or "Authorization"
            key_val = f"Bearer {api_key_value}" if key_header.lower() == "authorization" else api_key_value
            headers = {key_header: key_val, "content-type": "application/json"}
            body = {
                "model": test_model,
                "messages": [{"role": "user", "content": "Hi"}],
                "max_tokens": 32,
                "stream": False,
            }

        client = get_async_client(protocol=protocol, timeout=30)
        resp = await client.post(url, json=body, headers=headers)
        latency_ms = int((time.time() - start) * 1000)
        ok = resp.status_code < 400
        msg = _extract_test_response_message(resp, protocol, ok)

        return TestResult(
            success=ok, status_code=resp.status_code, latency_ms=latency_ms, model=test_model, message=msg
        )
    except Exception as exc:
        latency_ms = int((time.time() - start) * 1000)
        return TestResult(success=False, latency_ms=latency_ms, model=test_model, message=str(exc))


def _extract_test_response_message(resp, protocol: str, ok: bool) -> str:
    """Extract a human-readable message from a provider test response."""
    try:
        rbody = resp.json()
    except Exception:
        return resp.text[:200] or f"HTTP {resp.status_code}"

    if not ok:
        err = rbody.get("error") or rbody
        if isinstance(err, dict):
            return err.get("message") or str(err)[:200]
        return str(err)[:200]

    if protocol == "anthropic":
        blocks = rbody.get("content", [])
        if blocks and isinstance(blocks[0], dict):
            return blocks[0].get("text", "")
        return str(blocks[0])[:200] if blocks else ""

    choices = rbody.get("choices", [])
    if not choices or not isinstance(choices, list):
        return str(rbody)[:200]
    first = choices[0]
    if isinstance(first, str):
        return first[:200]
    if isinstance(first, dict):
        msg = first.get("message")
        if isinstance(msg, dict):
            return msg.get("content") or msg.get("reasoning_content") or ""
        if isinstance(msg, str):
            return msg
        delta = first.get("delta") or {}
        if isinstance(delta, dict):
            return delta.get("content") or delta.get("reasoning_content") or ""
    return str(first)[:200]


# ── Provider Keys ────────────────────────────────────────────────────────────


@api.get("/admin/provider-keys", response=list[ProviderKeyOut], tags=["Admin"])
@_require_admin
def list_provider_keys(request, provider_id: str = ""):
    qs = ProviderKey.objects.all()
    if provider_id:
        qs = qs.filter(provider_id=provider_id)
    return [_provider_key_to_dict(k) for k in qs]


@api.post("/admin/provider-keys", response=ProviderKeyOut, tags=["Admin"])
@_require_admin
def add_provider_key(request, payload: ProviderKeyIn):
    try:
        provider = Provider.objects.get(pk=payload.provider_id)
    except Provider.DoesNotExist:
        raise HttpError(404, "提供商不存在")
    key = ProviderKey.objects.create(
        provider=provider,
        name=payload.name,
        api_key=payload.api_key,
        weight=payload.weight,
    )
    return _provider_key_to_dict(key)


@api.delete("/admin/provider-keys/{key_id}", tags=["Admin"])
@_require_admin
def delete_provider_key(request, key_id: str):
    try:
        key = ProviderKey.objects.get(pk=key_id)
    except ProviderKey.DoesNotExist:
        raise HttpError(404, "密钥不存在")
    key.delete()
    return {"detail": "已删除"}


@api.post("/admin/provider-keys/{key_id}/enable", response=ProviderKeyOut, tags=["Admin"])
@_require_admin
def enable_provider_key(request, key_id: str):
    try:
        key = ProviderKey.objects.get(pk=key_id)
    except ProviderKey.DoesNotExist:
        raise HttpError(404, "密钥不存在")
    key.is_active = True
    key.save(update_fields=["is_active"])
    return _provider_key_to_dict(key)


@api.post("/admin/provider-keys/{key_id}/disable", response=ProviderKeyOut, tags=["Admin"])
@_require_admin
def disable_provider_key(request, key_id: str):
    try:
        key = ProviderKey.objects.get(pk=key_id)
    except ProviderKey.DoesNotExist:
        raise HttpError(404, "密钥不存在")
    key.is_active = False
    key.save(update_fields=["is_active"])
    return _provider_key_to_dict(key)


@api.get("/admin/provider-keys/{key_id}/reveal", tags=["Admin"])
@_require_admin
def reveal_provider_key(request, key_id: str):
    try:
        key = ProviderKey.objects.get(pk=key_id)
    except ProviderKey.DoesNotExist:
        raise HttpError(404, "密钥不存在")
    return {"api_key": key.api_key}


# ── Provider Health ──────────────────────────────────────────────────────────


@api.get("/admin/health", response=HealthResponse, tags=["Admin"])
@_require_admin
def provider_health(request):
    providers = Provider.objects.filter(is_enabled=True)
    health_map = {h.provider_id: h for h in ProviderHealth.objects.all()}
    result = []
    for p in providers:
        record = health_map.get(p.id)
        status = "unknown"
        keys_qs = p.keys.all()
        total_keys = keys_qs.count()
        active_keys = keys_qs.filter(is_active=True, in_cooldown=False).count()
        cooldown_keys = keys_qs.filter(in_cooldown=True).count()

        cb = {
            "state": "closed",
            "consecutive_failures": 0,
            "recovery_remaining_s": None,
            "last_failure_ago_s": None,
            "last_success_ago_s": None,
        }
        probe = None

        if record:
            if not record.is_healthy:
                if record.consecutive_failures >= 5:
                    status = "open"
                    cb["state"] = "open"
                else:
                    status = "degraded"
                    cb["state"] = "half_open"
            else:
                status = "ok"
            cb["consecutive_failures"] = record.consecutive_failures or 0
            now = timezone.now()
            if record.last_failure_at:
                cb["last_failure_ago_s"] = int((now - record.last_failure_at).total_seconds())
            if record.last_success_at:
                cb["last_success_ago_s"] = int((now - record.last_success_at).total_seconds())
            probe = {
                "is_healthy": record.is_healthy,
                "status": record.status,
                "last_check_at": _ts(record.last_check_at),
                "last_success_at": _ts(record.last_success_at),
                "last_failure_at": _ts(record.last_failure_at),
                "avg_response_time_ms": record.avg_response_time_ms,
                "consecutive_failures": record.consecutive_failures,
            }

        if total_keys == 0 and status == "unknown":
            status = "no_keys"

        result.append(
            {
                "id": str(p.id),
                "name": p.name,
                "is_enabled": p.is_enabled,
                "status": status,
                "circuit_breaker": cb,
                "keys": {"total": total_keys, "available": active_keys, "in_cooldown": cooldown_keys},
                "last_probe": probe,
            }
        )
    return {"providers": result}


@api.post("/admin/reload", tags=["Admin"])
@_require_admin
def reload_providers(request):
    from gateway.services import key_pool as _kp
    from gateway.services.model_mapping import ModelMappingService

    ModelMappingService.reload()
    _kp._key_cache.clear()
    return {"status": "ok", "message": "Provider 缓存已重载"}


@api.post("/admin/circuit-breakers/reset", tags=["Admin"])
@_require_admin
def reset_circuit_breakers(request):
    ProviderHealth.objects.all().update(is_healthy=True, status="healthy", consecutive_failures=0)
    return {"reset": [str(p_id) for p_id in ProviderHealth.objects.values_list("provider_id", flat=True)]}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN USERS
# ═══════════════════════════════════════════════════════════════════════════════


@api.get("/admin/users", response=list[UserOut], tags=["Admin"])
@_require_admin
def list_users(request, limit: int = 500, offset: int = 0):
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    return [_user_to_dict(u) for u in User.objects.all()[offset : offset + limit]]


@api.post("/admin/users", response=UserOut, tags=["Admin"])
@_require_admin
def create_user(request, payload: UserCreateIn):
    if User.objects.filter(username=payload.username).exists():
        raise HttpError(400, "用户名已存在")
    user = User.objects.create_user(
        username=payload.username,
        password=payload.password,
        display_name=payload.display_name or payload.username,
        email=payload.email,
        role=payload.role,
        notes=payload.notes,
    )
    return _user_to_dict(user)


@api.put("/admin/users/{user_id}", tags=["Admin"])
@_require_admin
def update_user(
    request, user_id: str, display_name: str = "", email: str = "", role: str = "", notes: str = "", status: str = ""
):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")

    if display_name:
        user.display_name = display_name
    if email:
        user.email = email
    if role:
        user.role = role
    if notes:
        user.notes = notes
    if status:
        user.status = status
    user.save()
    return _user_to_dict(user)


@api.delete("/admin/users/{user_id}", tags=["Admin"])
@_require_admin
def delete_user(request, user_id: str):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    if str(user.id) == str(request.api_user.id):
        raise HttpError(400, "不能删除自己的账号")
    user.delete()
    return {"detail": "已删除"}


@api.post("/admin/users/{user_id}/balance", tags=["Admin"])
@_require_admin
def adjust_balance(request, user_id: str, payload: BalanceIn):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")

    try:
        amount = Decimal(payload.amount)
        description = payload.description or f"Admin credit adjustment: {amount}"
        change = CreditLedgerService.apply_balance_change(
            user_id=str(user.pk),
            amount=amount,
            tx_type="admin_adjustment",
            description=description,
            operator=request.api_user,
            reference_type="admin_adjustment",
            reference_id=payload.reference_id or str(uuid.uuid4()),
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return {"balance": str(change.after)}


@api.get("/admin/users/{user_id}/transactions", response=list[TransactionOut], tags=["Admin"])
@_require_admin
def user_transactions(request, user_id: str, limit: int = 50):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    txs = user.transactions.all()[:limit]
    return [
        {
            "id": str(tx.id),
            "type": tx.type,
            "amount": str(tx.amount),
            "payment_amount": str(tx.payment_amount),
            "payment_currency": tx.payment_currency,
            "base_amount_usd": str(tx.base_amount_usd),
            "exchange_rate": str(tx.exchange_rate),
            "payment_provider": tx.payment_provider or None,
            "payment_status": tx.payment_status or None,
            "balance_before": str(tx.balance_before),
            "balance_after": str(tx.balance_after),
            "description": tx.description or None,
            "created_at": _ts(tx.created_at),
        }
        for tx in txs
    ]


def _quota_to_dict(quota: UserRequestQuota) -> dict:
    return {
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


@api.get("/admin/users/{user_id}/request-quotas", response=list[RequestQuotaOut], tags=["Admin"])
@_require_admin
def user_request_quotas(request, user_id: str):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    expire_stale_quotas(user_id=str(user.id))
    return [_quota_to_dict(quota) for quota in user.request_quotas.all()]


@api.post("/admin/users/{user_id}/request-quotas", response=RequestQuotaOut, tags=["Admin"])
@_require_admin
def grant_request_quota(request, user_id: str, payload: RequestQuotaIn):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    if payload.total_count <= 0:
        raise HttpError(400, "total_count 必须为正数")
    try:
        model_scope = normalize_model_scope(payload.model_scope)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc

    tz = timezone.get_current_timezone()
    starts_at = datetime.fromtimestamp(payload.starts_at, tz=tz) if payload.starts_at else timezone.now()
    expires_at = datetime.fromtimestamp(payload.expires_at, tz=tz) if payload.expires_at else None
    if expires_at and expires_at <= starts_at:
        raise HttpError(400, "expires_at 必须晚于 starts_at")
    quota = UserRequestQuota.objects.create(
        user=user,
        model_scope=model_scope,
        total_count=payload.total_count,
        used_count=0,
        remaining_count=payload.total_count,
        starts_at=starts_at,
        expires_at=expires_at,
        status="active",
        notes=payload.notes,
    )
    return _quota_to_dict(quota)


@api.post("/admin/users/{user_id}/reset-password", tags=["Admin"])
@_require_admin
def reset_user_password(request, user_id: str, payload: ResetPasswordIn):
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        raise HttpError(404, "用户不存在")
    user.set_password(payload.new_password)
    user.save()
    return {"detail": "密码已重置"}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN REQUEST LOGS
# ═══════════════════════════════════════════════════════════════════════════════


@api.get("/admin/request-logs", tags=["Admin"])
@_require_admin
def list_request_logs(
    request,
    page: int = 1,
    page_size: int = 20,
    provider_id: str = "",
    provider_name: str = "",
    model: str = "",
    user_id: str = "",
    app_type: str = "",
    status_code: int = 0,
    is_streaming: bool | None = None,
    key_name: str = "",
    sort: str = "desc",
    start_time: int = 0,
    end_time: int = 0,
):
    logs = RequestLog.objects.all()

    if model:
        logs = logs.filter(Q(model__icontains=model) | Q(request_model__icontains=model))
    if provider_name:
        logs = logs.filter(provider__name__icontains=provider_name)
    if provider_id:
        logs = logs.filter(provider_id=provider_id)
    if user_id:
        logs = logs.filter(user_id=user_id)
    if app_type:
        logs = logs.filter(app_type=app_type)
    if status_code:
        if status_code < 400:
            logs = logs.filter(status_code__gte=200, status_code__lt=400)
        else:
            logs = logs.filter(status_code__gte=400)
    if is_streaming is not None:
        logs = logs.filter(is_streaming=is_streaming)
    if key_name:
        logs = logs.filter(api_key__name__icontains=key_name)
    if start_time:
        logs = logs.filter(created_at__gte=datetime.fromtimestamp(start_time, tz=timezone.get_current_timezone()))
    if end_time:
        logs = logs.filter(created_at__lte=datetime.fromtimestamp(end_time, tz=timezone.get_current_timezone()))

    if sort == "asc":
        logs = logs.order_by("created_at")
    else:
        logs = logs.order_by("-created_at")

    total = logs.count()
    start = (page - 1) * page_size
    page_logs = logs.select_related("provider", "api_key", "user")[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_log_to_dict(log) for log in page_logs],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN MODEL PRICING
# ═══════════════════════════════════════════════════════════════════════════════


@api.get("/admin/model-pricing", tags=["Admin"])
@_require_admin
def list_model_pricing(request, provider_id: str = ""):
    pricing = ModelPricing.objects.all()
    # Build provider map: model_id -> [ProviderRef]
    mappings = ModelMapping.objects.select_related("provider").all()
    provider_map: dict[str, list[dict]] = {}
    for m in mappings:
        provider_map.setdefault(m.platform_model, []).append({"id": str(m.provider.id), "name": m.provider.name})
    if provider_id:
        model_ids = set(m.platform_model for m in mappings if str(m.provider_id) == provider_id)
        pricing = pricing.filter(model_id__in=model_ids)
    return [_pricing_to_dict(mp, provider_map.get(mp.model_id)) for mp in pricing]


@api.post("/admin/model-pricing/sync", response=SyncResult, tags=["Admin"])
@_require_admin
def sync_model_pricing(request):
    providers = Provider.objects.filter(is_enabled=True)
    count = 0
    for provider in providers:
        if provider.supported_models:
            for model_name in provider.supported_models:
                model_id = model_name.lower().strip()
                _, created = ModelPricing.objects.get_or_create(
                    model_id=model_id,
                    defaults={"display_name": model_name, "is_active": True},
                )
                if created:
                    count += 1
    return {"message": f"已同步 {count} 条新定价记录", "created": count}


@api.put("/admin/model-pricing/{model_id}", tags=["Admin"])
@_require_admin
def update_model_pricing(request, model_id: str, payload: ModelPricingUpdateIn):
    try:
        mp = ModelPricing.objects.get(pk=model_id)
    except ModelPricing.DoesNotExist:
        raise HttpError(404, "定价不存在")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if field in (
            "input_cost_per_million",
            "output_cost_per_million",
            "cache_read_cost_per_million",
            "cache_creation_cost_per_million",
            "fixed_request_cost_usd",
            "usd_cny_rate",
            "cost_buffer",
            "markup",
            "credits_per_cny",
            "min_charge_credits",
        ):
            value = Decimal(str(value))
        setattr(mp, field, value)
    mp.save()
    CostService.invalidate(mp.model_id)

    mappings = ModelMapping.objects.select_related("provider").filter(platform_model=mp.model_id)
    providers = [{"id": str(m.provider.id), "name": m.provider.name} for m in mappings]
    return _pricing_to_dict(mp, providers)


@api.delete("/admin/model-pricing/{model_id}", tags=["Admin"])
@_require_admin
def delete_model_pricing(request, model_id: str):
    try:
        mp = ModelPricing.objects.get(pk=model_id)
    except ModelPricing.DoesNotExist:
        raise HttpError(404, "定价不存在")
    mp.delete()
    CostService.invalidate(model_id)
    return {"detail": "已删除"}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN GATEWAY SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════


@api.get("/admin/gateway-settings", response=GatewaySettingsOut, tags=["Admin"])
@_require_admin
def get_gateway_settings(request):
    gs = GatewaySettings.load()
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
        "updated_at": gs.updated_at.isoformat() if gs.updated_at else "",
    }


@api.put("/admin/gateway-settings", tags=["Admin"])
@_require_admin
def update_gateway_settings(request, payload: GatewaySettingsIn):
    gs = GatewaySettings.load()
    data = payload.dict(exclude_unset=True)
    for field, value in data.items():
        setattr(gs, field, value)
    gs.save()
    GatewayConfigService.invalidate_cache()
    return {"detail": "网关设置已更新", "fields_updated": list(data.keys())}


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN BACKUP / SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════


@api.get("/admin/backup/status", response=BackupStatusOut, tags=["Admin"])
@_require_admin
def backup_status(request):
    backups = _list_backups()
    frequency = settings.GATEWAY_SETTINGS.get("backup_frequency", "weekly")
    return {
        "running": False,
        "frequency": frequency,
        "last_backup_at": backups[0]["created_at"] if backups else None,
        "next_backup_at": None,
    }


@api.post("/admin/backup/now", response=BackupCreatedOut, tags=["Admin"])
@_require_admin
def backup_now(request):
    backup_dir = _backup_dir()
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    backup_file = backup_dir / f"backup_{timestamp}.json.gz"

    buf = io.StringIO()
    management.call_command("dumpdata", "gateway", indent=2, stdout=buf)
    with gzip.open(str(backup_file), "wt", encoding="utf-8") as gz:
        gz.write(buf.getvalue())

    return {
        "filename": backup_file.name,
        "size_bytes": backup_file.stat().st_size,
        "created_at": int(backup_file.stat().st_mtime),
        "reason": "手动备份",
    }


@api.put("/admin/backup/frequency", tags=["Admin"])
@_require_admin
def set_backup_frequency(request, frequency: str):
    if frequency not in ("daily", "weekly", "monthly"):
        raise HttpError(400, "无效的备份频率")
    settings.GATEWAY_SETTINGS["backup_frequency"] = frequency
    return {"frequency": frequency}


@api.get("/admin/backup/list", response=list[BackupRecordOut], tags=["Admin"])
@_require_admin
def list_backups(request):
    return _list_backups()


@api.post("/admin/backup/upload", tags=["Admin"])
@_require_admin
def upload_backup(request, filename: str = "upload"):
    body = request.body
    if not body:
        raise HttpError(400, "未上传文件")

    backup_dir = _backup_dir()
    ts = timezone.now().strftime("%Y%m%d_%H%M%S")

    name = filename.lower()
    if name.endswith(".gz"):
        ext = ".json.gz"
    elif name.endswith(".json"):
        ext = ".json"
    elif name.endswith(".db"):
        ext = ".db"
    else:
        ext = ".json.gz"

    dest = backup_dir / f"upload_{ts}{ext}"
    dest.write_bytes(body)

    return {
        "filename": dest.name,
        "size_bytes": dest.stat().st_size,
        "created_at": int(dest.stat().st_mtime),
        "reason": "上传",
    }


@api.delete("/admin/backup/{filename}", tags=["Admin"])
@_require_admin
def delete_backup(request, filename: str):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        file_path.unlink()
    return {"detail": "已删除"}


@api.post("/admin/backup/{filename}/restore", tags=["Admin"])
@_require_admin
def restore_backup(request, filename: str):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename

    if not file_path.exists() or ".." in filename:
        raise HttpError(404, "备份不存在")

    # Create safety backup first
    safety = None
    try:
        ts = timezone.now().strftime("%Y%m%d_%H%M%S")
        safety_file = backup_dir / f"pre_restore_{ts}.json.gz"
        buf = io.StringIO()
        management.call_command("dumpdata", "gateway", indent=2, stdout=buf)
        with gzip.open(str(safety_file), "wt", encoding="utf-8") as gz:
            gz.write(buf.getvalue())
        safety = {
            "filename": safety_file.name,
            "size_bytes": safety_file.stat().st_size,
            "created_at": int(safety_file.stat().st_mtime),
            "reason": "还原前安全备份",
        }
    except Exception:
        pass

    try:
        if filename.endswith(".json.gz"):
            with gzip.open(str(file_path), "rt", encoding="utf-8") as gz:
                data = gz.read()
        elif filename.endswith(".json"):
            data = file_path.read_text(encoding="utf-8")
        else:
            raise HttpError(400, "不支持该备份格式")

        tmp = backup_dir / "_restore_tmp.json"
        tmp.write_text(data, encoding="utf-8")
        management.call_command("flush", interactive=False, verbosity=0)
        management.call_command("migrate", "--run-syncdb", verbosity=0)
        management.call_command("loaddata", str(tmp), verbosity=0)
        tmp.unlink(missing_ok=True)
    except Exception as e:
        tmp = backup_dir / "_restore_tmp.json"
        tmp.unlink(missing_ok=True)
        raise HttpError(500, f"还原失败: {e}")

    return {
        "filename": filename,
        "restored_at": int(timezone.now().timestamp()),
        "safety_backup": safety,
    }


@api.get("/admin/backup/database/download", tags=["Admin"])
@_require_admin
def download_database(request):
    buf = io.StringIO()
    management.call_command("dumpdata", "gateway", indent=2, stdout=buf)
    content = buf.getvalue().encode("utf-8")

    resp = StreamingHttpResponse(io.BytesIO(content), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="soloapi_backup.json"'
    resp["Content-Length"] = len(content)
    return resp


@api.get("/admin/backup/{filename}/download", tags=["Admin"])
@_require_admin
def download_backup(request, filename: str):
    backup_dir = _backup_dir()
    file_path = backup_dir / filename
    if file_path.exists() and ".." not in filename:
        return FileResponse(open(str(file_path), "rb"), as_attachment=True, filename=filename)
    raise HttpError(404, "备份不存在")
