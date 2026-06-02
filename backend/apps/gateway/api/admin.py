"""SoloAPI admin endpoints registered on the ``api`` NinjaAPI instance."""

import time
from datetime import datetime, timedelta
from decimal import Decimal

from asgiref.sync import sync_to_async
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek, TruncYear
from django.utils import timezone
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
    _virtual_model_candidate_to_dict,
    _virtual_model_to_dict,
)
from gateway.api.schemas import (
    HealthResponse,
    ProviderCreateIn,
    ProviderKeyIn,
    ProviderKeyOut,
    ProviderOut,
    ProviderUpdateIn,
    SyncResult,
    TestResult,
    VirtualModelCandidateIn,
    VirtualModelCandidateOut,
    VirtualModelCreateIn,
    VirtualModelOut,
    VirtualModelUpdateIn,
)
from gateway.models import (
    ApiKey,
    ModelMapping,
    Provider,
    ProviderHealth,
    ProviderKey,
    RequestLog,
    VirtualModel,
    VirtualModelCandidate,
)
from ninja.errors import HttpError

from apps.products.models import ModelPricing
from apps.users.models import User
from apps.wallet.models import Transaction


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
        logs = logs.filter(
            Q(model__icontains=model)
            | Q(request_model__icontains=model)
            | Q(requested_model__icontains=model)
            | Q(resolved_model__icontains=model)
        )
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


def _validate_choice(value: str, allowed: set[str], field: str) -> str:
    normalized = (value or "").strip()
    if normalized not in allowed:
        raise HttpError(400, f"Invalid {field}: {value}")
    return normalized


def _ensure_virtual_model_pricing(virtual_model: VirtualModel) -> None:
    ModelPricing.objects.get_or_create(
        model_id=virtual_model.model_id,
        defaults={
            "display_name": virtual_model.display_name or virtual_model.model_id,
            "is_active": False,
        },
    )


@api.get("/admin/virtual-models", response=list[VirtualModelOut], tags=["Admin"])
@_require_admin
def list_virtual_models(request):
    virtual_models = VirtualModel.objects.prefetch_related("candidates__provider").order_by("model_id")
    return [_virtual_model_to_dict(virtual_model) for virtual_model in virtual_models]


@api.post("/admin/virtual-models", response=VirtualModelOut, tags=["Admin"])
@_require_admin
def create_virtual_model(request, payload: VirtualModelCreateIn):
    model_id = (payload.model_id or "").strip().lower()
    if not model_id:
        raise HttpError(400, "model_id is required")
    mode = _validate_choice(payload.mode, {"random", "auto"}, "mode")
    pricing_policy = _validate_choice(payload.pricing_policy, {"alias", "selected_model"}, "pricing_policy")
    if VirtualModel.objects.filter(model_id__iexact=model_id).exists():
        raise HttpError(400, "virtual model already exists")

    virtual_model = VirtualModel.objects.create(
        model_id=model_id,
        display_name=payload.display_name or "",
        mode=mode,
        pricing_policy=pricing_policy,
        expose_to_users=payload.expose_to_users,
        is_active=payload.is_active,
        config=payload.config or {},
        notes=payload.notes or "",
    )
    _ensure_virtual_model_pricing(virtual_model)
    return _virtual_model_to_dict(virtual_model)


@api.put("/admin/virtual-models/{model_id}", response=VirtualModelOut, tags=["Admin"])
@_require_admin
def update_virtual_model(request, model_id: str, payload: VirtualModelUpdateIn):
    virtual_model = VirtualModel.objects.filter(model_id__iexact=model_id).first()
    if not virtual_model:
        raise HttpError(404, "virtual model not found")

    values = payload.model_dump(exclude_unset=True)
    if "mode" in values and values["mode"] is not None:
        values["mode"] = _validate_choice(values["mode"], {"random", "auto"}, "mode")
    if "pricing_policy" in values and values["pricing_policy"] is not None:
        values["pricing_policy"] = _validate_choice(
            values["pricing_policy"],
            {"alias", "selected_model"},
            "pricing_policy",
        )
    for field, value in values.items():
        if value is None:
            continue
        setattr(virtual_model, field, value)
    virtual_model.save()
    _ensure_virtual_model_pricing(virtual_model)
    return _virtual_model_to_dict(virtual_model)


@api.delete("/admin/virtual-models/{model_id}", tags=["Admin"])
@_require_admin
def delete_virtual_model(request, model_id: str):
    virtual_model = VirtualModel.objects.filter(model_id__iexact=model_id).first()
    if not virtual_model:
        raise HttpError(404, "virtual model not found")
    virtual_model.delete()
    return {"detail": "deleted"}


@api.post(
    "/admin/virtual-models/{model_id}/candidates",
    response=VirtualModelCandidateOut,
    tags=["Admin"],
)
@_require_admin
def create_virtual_model_candidate(request, model_id: str, payload: VirtualModelCandidateIn):
    virtual_model = VirtualModel.objects.filter(model_id__iexact=model_id).first()
    if not virtual_model:
        raise HttpError(404, "virtual model not found")

    target_model = (payload.target_model or "").strip().lower()
    if not target_model:
        raise HttpError(400, "target_model is required")
    if target_model == virtual_model.model_id:
        raise HttpError(400, "target_model cannot point to the same virtual model")

    provider = None
    if payload.provider_id:
        provider = Provider.objects.filter(pk=payload.provider_id).first()
        if not provider:
            raise HttpError(404, "provider not found")

    candidate = VirtualModelCandidate.objects.create(
        virtual_model=virtual_model,
        target_model=target_model,
        provider=provider,
        weight=payload.weight,
        quality_score=Decimal(str(payload.quality_score)),
        min_context_length=payload.min_context_length,
        supports_vision=payload.supports_vision,
        supports_function_calling=payload.supports_function_calling,
        supports_json_mode=payload.supports_json_mode,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
        notes=payload.notes or "",
    )
    return _virtual_model_candidate_to_dict(candidate)


@api.put(
    "/admin/virtual-model-candidates/{candidate_id}",
    response=VirtualModelCandidateOut,
    tags=["Admin"],
)
@_require_admin
def update_virtual_model_candidate(request, candidate_id: str, payload: VirtualModelCandidateIn):
    candidate = VirtualModelCandidate.objects.select_related("virtual_model", "provider").filter(pk=candidate_id).first()
    if not candidate:
        raise HttpError(404, "virtual model candidate not found")

    target_model = (payload.target_model or "").strip().lower()
    if not target_model:
        raise HttpError(400, "target_model is required")
    if target_model == candidate.virtual_model.model_id:
        raise HttpError(400, "target_model cannot point to the same virtual model")

    provider = None
    if payload.provider_id:
        provider = Provider.objects.filter(pk=payload.provider_id).first()
        if not provider:
            raise HttpError(404, "provider not found")

    candidate.target_model = target_model
    candidate.provider = provider
    candidate.weight = payload.weight
    candidate.quality_score = Decimal(str(payload.quality_score))
    candidate.min_context_length = payload.min_context_length
    candidate.supports_vision = payload.supports_vision
    candidate.supports_function_calling = payload.supports_function_calling
    candidate.supports_json_mode = payload.supports_json_mode
    candidate.is_active = payload.is_active
    candidate.sort_order = payload.sort_order
    candidate.notes = payload.notes or ""
    candidate.save()
    return _virtual_model_candidate_to_dict(candidate)


@api.delete("/admin/virtual-model-candidates/{candidate_id}", tags=["Admin"])
@_require_admin
def delete_virtual_model_candidate(request, candidate_id: str):
    candidate = VirtualModelCandidate.objects.filter(pk=candidate_id).first()
    if not candidate:
        raise HttpError(404, "virtual model candidate not found")
    candidate.delete()
    return {"detail": "deleted"}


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
