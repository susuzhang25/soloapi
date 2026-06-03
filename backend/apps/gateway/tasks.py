"""Django 6.0 background tasks for the gateway app.

Uses the new ``django.tasks`` framework introduced in Django 6.0.
Tasks are registered with ``@task()`` and enqueued via ``.enqueue()``.

Backend is configured in settings.TASKS. For development/test the
ImmediateBackend is used (runs synchronously). In production replace with a
queue-backed backend such as django-tasks-scheduler.
"""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import transaction as db_transaction
from django.db.models import F
from django.tasks import task  # type: ignore[import-untyped]
from django.utils import timezone
from gateway.models import ApiKey, Provider, RequestLog
from gateway.services.product_context import GatewayContextService
from gateway.services.quota import active_quota_queryset, expire_stale_quotas, model_scope_matches

from apps.billing.calculators import CostService
from apps.billing.models import UserRequestQuota
from apps.wallet.cache import AccountStateService
from apps.wallet.ledger import CreditAccountLedgerService, CreditLedgerService
from apps.wallet.models import CreditAccount, CreditLedgerEntry


@task()
def expire_pending_recharge_orders(user_id: str | None = None) -> int:
    from apps.billing.services import PackageGrantService

    return PackageGrantService.expire_pending_orders(user_id=user_id)


def process_record_and_bill(
    *,
    request_id: str,
    provider_id: str | None,
    api_key_id: str | None,
    model: str,
    provider_model: str,
    requested_model: str = "",
    resolved_model: str = "",
    routing_mode: str = "",
    routing_metadata: dict | None = None,
    app_type: str,
    user_agent: str = "",
    trace_id: str = "",
    source: str = "",
    task_id: str = "",
    run_id: str = "",
    agent_id: str = "",
    conversation_id: str = "",
    context_trace_id: str = "",
    step_id: str = "",
    model_selection_source: str = "",
    model_purpose: str = "",
    fallback_used: bool = False,
    fallback_reason: str = "",
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    latency_ms: int,
    first_token_ms: int | None = None,
    status_code: int,
    is_streaming: bool,
    client_ip: str,
    error_message: str = "",
    precomputed_costs: dict | None = None,
) -> None:
    """Persist a RequestLog row and update billing state."""
    if RequestLog.objects.filter(request_id=request_id).exists():
        return

    provider: Provider | None = None
    if provider_id:
        try:
            provider = Provider.objects.get(pk=provider_id)
        except Provider.DoesNotExist:
            provider = None

    api_key: ApiKey | None = None
    if api_key_id:
        try:
            api_key = ApiKey.objects.select_related(
                "user",
                "account",
                "product_user",
                "workspace_product",
                "workspace_product__workspace",
                "workspace_product__product_definition",
            ).get(pk=api_key_id)
        except ApiKey.DoesNotExist:
            api_key = None

    if precomputed_costs and "total_cost_usd" in precomputed_costs:
        costs = precomputed_costs
        for key in ("total_cost_usd", "charged_credits"):
            if key in costs and not isinstance(costs[key], Decimal):
                costs[key] = Decimal(str(costs[key]))
    else:
        multiplier = provider.cost_multiplier if provider else Decimal("1.0")
        costs = CostService.calculate(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
            multiplier=multiplier,
        )
    multiplier = provider.cost_multiplier if provider else Decimal("1.0")

    total_cost = costs["total_cost_usd"]
    charged_credits = costs["charged_credits"]
    request_quota_supported = costs.get("request_quota_supported", True)
    has_measured_usage = (input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens) > 0

    with db_transaction.atomic():
        if api_key and api_key.user_id:
            type(api_key.user).objects.select_for_update().only("id").get(pk=api_key.user_id)
        if RequestLog.objects.filter(request_id=request_id).exists():
            return

        billing_metadata = {
            "model": model,
            "api_key_id": str(api_key.pk) if api_key else "",
            "key_type": getattr(api_key, "key_type", "") if api_key else "",
            "workspace_product_id": str(api_key.workspace_product_id)
            if api_key and api_key.workspace_product_id
            else "",
            "product_user_id": str(api_key.product_user_id) if api_key and api_key.product_user_id else "",
            "task_id": task_id,
            "run_id": run_id,
            "step_id": step_id,
            "requested_model": requested_model or model,
            "resolved_model": resolved_model or model,
        }
        charge = _settle_usage_charge(
            api_key=api_key,
            model=model,
            request_id=request_id,
            charged_credits=charged_credits,
            request_quota_supported=request_quota_supported,
            status_code=status_code,
            has_measured_usage=has_measured_usage,
            billing_metadata=billing_metadata,
        )
        revenue_amount_usd = CostService.calculate_revenue_usd_from_credits(
            model,
            charge["charged_credits"],
        )
        gross_profit_usd = revenue_amount_usd - total_cost

        RequestLog.objects.create(
            request_id=request_id,
            provider=provider,
            api_key=api_key,
            user=api_key.user if api_key else None,
            account=(api_key.account or api_key.user) if api_key else None,
            legacy_user=api_key.user if api_key else None,
            workspace_product=api_key.workspace_product if api_key else None,
            product_user=api_key.product_user if api_key else None,
            owner_workspace_id_snapshot=(
                api_key.workspace_product.workspace_id if api_key and api_key.workspace_product_id else None
            ),
            product_definition_id_snapshot=(
                api_key.workspace_product.product_definition_id if api_key and api_key.workspace_product_id else None
            ),
            app_type=app_type,
            user_agent=user_agent,
            model=model,
            request_model=provider_model,
            requested_model=requested_model or model,
            resolved_model=resolved_model or model,
            routing_mode=routing_mode,
            routing_metadata=routing_metadata or {},
            source=source,
            task_id=task_id,
            run_id=run_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            trace_id=context_trace_id,
            step_id=step_id,
            model_selection_source=model_selection_source,
            model_purpose=model_purpose,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
            input_cost_usd=costs["input_cost_usd"],
            output_cost_usd=costs["output_cost_usd"],
            cache_read_cost_usd=costs["cache_read_cost_usd"],
            cache_creation_cost_usd=costs["cache_creation_cost_usd"],
            total_cost_usd=total_cost,
            revenue_amount_usd=revenue_amount_usd,
            gross_profit_usd=gross_profit_usd,
            cost_multiplier=multiplier,
            charge_mode=charge["charge_mode"],
            charged_credits=charge["charged_credits"],
            charged_quota=charge["charged_quota"],
            quota_count_before=charge["quota_count_before"],
            quota_count_after=charge["quota_count_after"],
            credit_balance_before=charge["credit_balance_before"],
            credit_balance_after=charge["credit_balance_after"],
            latency_ms=latency_ms,
            first_token_ms=first_token_ms,
            status_code=status_code,
            is_streaming=is_streaming,
            client_ip=client_ip,
            session_id=(trace_id or "")[:100],
            error_message=error_message[:500] if error_message else "",
        )

        if api_key:
            ApiKey.objects.filter(pk=api_key.pk).update(
                total_requests=F("total_requests") + 1,
                total_cost_usd=F("total_cost_usd") + total_cost,
                last_used_at=timezone.now(),
            )


@task(queue_name="default")
def record_and_bill(
    *,
    request_id: str,
    provider_id: str,
    api_key_id: str | None,
    model: str,
    provider_model: str,
    requested_model: str = "",
    resolved_model: str = "",
    routing_mode: str = "",
    routing_metadata: dict | None = None,
    app_type: str,
    user_agent: str = "",
    trace_id: str = "",
    source: str = "",
    task_id: str = "",
    run_id: str = "",
    agent_id: str = "",
    conversation_id: str = "",
    context_trace_id: str = "",
    step_id: str = "",
    model_selection_source: str = "",
    model_purpose: str = "",
    fallback_used: bool = False,
    fallback_reason: str = "",
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    latency_ms: int,
    first_token_ms: int | None = None,
    status_code: int,
    is_streaming: bool,
    client_ip: str,
    error_message: str = "",
    precomputed_costs: dict | None = None,
) -> None:
    """Compute cost, persist a RequestLog row, and deduct user balance.

    Arguments are plain serialisable values (IDs instead of ORM objects) so
    the task is safe to re-enqueue after process restarts if the backend
    supports persistence.
    """
    process_record_and_bill(
        request_id=request_id,
        provider_id=provider_id,
        api_key_id=api_key_id,
        model=model,
        provider_model=provider_model,
        requested_model=requested_model or model,
        resolved_model=resolved_model or model,
        routing_mode=routing_mode,
        routing_metadata=routing_metadata or {},
        app_type=app_type,
        user_agent=user_agent,
        trace_id=trace_id,
        source=source,
        task_id=task_id,
        run_id=run_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        context_trace_id=context_trace_id,
        step_id=step_id,
        model_selection_source=model_selection_source,
        model_purpose=model_purpose,
        fallback_used=fallback_used,
        fallback_reason=fallback_reason,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_creation_tokens=cache_creation_tokens,
        latency_ms=latency_ms,
        first_token_ms=first_token_ms,
        status_code=status_code,
        is_streaming=is_streaming,
        client_ip=client_ip,
        error_message=error_message,
        precomputed_costs=precomputed_costs,
    )


def _consume_request_quota(api_key: ApiKey, model: str) -> tuple[UserRequestQuota, int, int] | None:
    user = api_key.user
    if not user:
        return None

    from django.db import transaction as db_transaction

    user_id = str(user.pk)
    with db_transaction.atomic():
        expire_stale_quotas(user_id=user_id)
        quotas = active_quota_queryset(user_id, lock=True).order_by("expires_at", "created_at")
        for quota in quotas:
            if not model_scope_matches(quota.model_scope, model):
                continue
            before = quota.remaining_count
            quota.used_count += 1
            quota.remaining_count -= 1
            after = quota.remaining_count
            if quota.remaining_count <= 0:
                quota.status = "depleted"
            quota.save(update_fields=["used_count", "remaining_count", "status", "updated_at"])
            return quota, before, after
    return None


def _use_credit_account_primary() -> bool:
    return getattr(settings, "BILLING_LEDGER_MODE", "credit_primary") == "credit_primary"


def _current_credit_balance(api_key: ApiKey) -> Decimal | None:
    if _use_credit_account_primary():
        credit_account = GatewayContextService.ensure_credit_account(api_key)
        return credit_account.balance if credit_account else None

    user = api_key.user
    if not user:
        return None
    return AccountStateService.get_balance(str(user.pk), user.balance)


def _cancel_credit_reservation(api_key: ApiKey, request_id: str, model: str) -> tuple[Decimal | None, Decimal | None]:
    if _use_credit_account_primary():
        credit_account = GatewayContextService.ensure_credit_account(api_key)
        if not credit_account:
            return None, None
        reservation = CreditLedgerEntry.objects.filter(
            idempotency_key=f"credit_reserve:request_log:{request_id}",
        ).first()
        if not reservation:
            balance = credit_account.balance
            return balance, balance
        change = CreditAccountLedgerService.cancel_reservation(
            credit_account_id=str(credit_account.pk),
            reserved_amount=reservation.amount,
            source_type="request_log",
            source_id=request_id,
            metadata={"model": model, "api_key_id": str(api_key.pk)},
        )
        return change.before, change.after

    user = api_key.user
    if not user:
        return None, None
    from apps.wallet.models import Transaction

    reservation = Transaction.objects.filter(
        type="credit_reserve",
        reference_type="request_log",
        reference_id=request_id,
    ).first()
    if not reservation:
        balance = AccountStateService.get_balance(str(user.pk), user.balance)
        return balance, balance
    change = CreditLedgerService.cancel_reservation(
        user_id=str(user.pk),
        reserved_amount=abs(reservation.amount),
        reference_type="request_log",
        reference_id=request_id,
    )
    return change.before, change.after


def _settle_usage_charge(
    *,
    api_key: ApiKey | None,
    model: str,
    request_id: str,
    charged_credits: Decimal,
    request_quota_supported: bool,
    status_code: int,
    has_measured_usage: bool,
    billing_metadata: dict | None = None,
) -> dict:
    empty = {
        "charge_mode": "free",
        "charged_credits": Decimal("0"),
        "charged_quota": None,
        "quota_count_before": None,
        "quota_count_after": None,
        "credit_balance_before": None,
        "credit_balance_after": None,
    }
    account = (api_key.account or api_key.user) if api_key else None
    if not api_key or not account:
        return empty

    if not (200 <= status_code < 400):
        before, after = _cancel_credit_reservation(api_key, request_id, model)
        balance = after if after is not None else _current_credit_balance(api_key)
        return {
            "charge_mode": "free",
            "charged_credits": Decimal("0"),
            "charged_quota": None,
            "quota_count_before": None,
            "quota_count_after": None,
            "credit_balance_before": before if before is not None else balance,
            "credit_balance_after": balance,
        }

    if 200 <= status_code < 400 and request_quota_supported and has_measured_usage:
        quota_result = _consume_request_quota(api_key, model)
        if quota_result:
            quota, quota_before, quota_after = quota_result
            before, after = _cancel_credit_reservation(api_key, request_id, model)
            balance = after if after is not None else _current_credit_balance(api_key)
            return {
                "charge_mode": "request_quota",
                "charged_credits": Decimal("0"),
                "charged_quota": quota,
                "quota_count_before": quota_before,
                "quota_count_after": quota_after,
                "credit_balance_before": before if before is not None else balance,
                "credit_balance_after": balance,
            }

    if charged_credits <= 0:
        return empty

    before, after, deduct_status = _deduct_credits(
        api_key,
        charged_credits,
        request_id,
        model,
        billing_metadata=billing_metadata,
    )
    if deduct_status == "insufficient_balance":
        return {
            "charge_mode": "insufficient_balance",
            "charged_credits": Decimal("0"),
            "charged_quota": None,
            "quota_count_before": None,
            "quota_count_after": None,
            "credit_balance_before": before,
            "credit_balance_after": after,
        }
    if deduct_status == "billing_error":
        return {
            "charge_mode": "billing_error",
            "charged_credits": Decimal("0"),
            "charged_quota": None,
            "quota_count_before": None,
            "quota_count_after": None,
            "credit_balance_before": before,
            "credit_balance_after": after,
        }
    return {
        "charge_mode": "credit",
        "charged_credits": charged_credits,
        "charged_quota": None,
        "quota_count_before": None,
        "quota_count_after": None,
        "credit_balance_before": before,
        "credit_balance_after": after,
    }


def _deduct_credits(
    api_key: ApiKey,
    credits: Decimal,
    request_id: str,
    model: str,
    *,
    billing_metadata: dict | None = None,
) -> tuple[Decimal | None, Decimal | None, str]:
    """Finalize credit reservation from the primary credit ledger."""
    import logging

    _logger = logging.getLogger(__name__)

    account = api_key.account or api_key.user
    if not account:
        return None, None, False
    metadata = billing_metadata or {"model": model, "api_key_id": str(api_key.pk)}

    try:
        if _use_credit_account_primary():
            credit_account = GatewayContextService.ensure_credit_account(api_key)
            if not credit_account:
                return None, None, "billing_error"

            reservation = CreditLedgerEntry.objects.filter(
                idempotency_key=f"credit_reserve:request_log:{request_id}",
            ).first()
            if reservation:
                change = CreditAccountLedgerService.finalize_reservation(
                    credit_account_id=str(credit_account.pk),
                    reserved_amount=reservation.amount,
                    actual_amount=credits,
                    source_type="request_log",
                    source_id=request_id,
                    metadata=metadata,
                )
            else:
                change = CreditAccountLedgerService.apply_credit_change(
                    credit_account_id=str(credit_account.pk),
                    amount=-credits,
                    reason="gateway_usage",
                    source_type="request_log",
                    source_id=request_id,
                    idempotency_key=f"gateway_charge:{request_id}",
                    metadata=metadata,
                )
            if api_key.user:
                from apps.wallet.models import Transaction

                Transaction.objects.get_or_create(
                    type="credit_consume",
                    reference_type="request_log",
                    reference_id=request_id,
                    defaults={
                        "user": api_key.user,
                        "amount": -credits,
                        "balance_before": change.before,
                        "balance_after": change.after,
                        "description": f"API usage credits: {model}",
                    },
                )
        else:
            user = api_key.user
            if not user:
                return None, None, "billing_error"
            from apps.wallet.models import Transaction

            reservation = Transaction.objects.filter(
                type="credit_reserve",
                reference_type="request_log",
                reference_id=request_id,
            ).first()

            if reservation:
                reserved_amount = abs(reservation.amount)
                change = CreditLedgerService.finalize_reservation(
                    user_id=str(user.pk),
                    reserved_amount=reserved_amount,
                    actual_amount=credits,
                    reference_type="request_log",
                    reference_id=request_id,
                    description=f"API usage credits: {model}",
                )
            else:
                change = CreditLedgerService.apply_balance_change(
                    user_id=str(user.pk),
                    amount=-credits,
                    tx_type="credit_consume",
                    description=f"API usage credits: {model}",
                    reference_type="request_log",
                    reference_id=request_id,
                )

            if getattr(settings, "BILLING_LEDGER_MODE", "credit_primary") == "credit_shadow":
                _shadow_credit_account_charge(api_key, credits, request_id, model)
        return change.before, change.after, "credit"
    except ValueError:
        balance = _current_credit_balance(api_key)
        return balance, balance, "insufficient_balance"
    except Exception as exc:
        _logger.error(
            "billing deduct_credits failed: user_id=%s request_id=%s model=%s credits=%s error=%s",
            str(account.pk),
            request_id,
            model,
            str(credits),
            exc,
            exc_info=True,
        )
    return None, None, "billing_error"


def _shadow_credit_account_charge(api_key: ApiKey, credits: Decimal, request_id: str, model: str) -> None:
    from django.conf import settings

    if getattr(settings, "BILLING_LEDGER_MODE", "credit_shadow") == "legacy_primary":
        return
    account = api_key.account or api_key.user
    if not account or not api_key.product_user_id or not api_key.workspace_product_id:
        return
    credit_account = CreditAccount.objects.filter(
        product_user_id=api_key.product_user_id,
        workspace_product_id=api_key.workspace_product_id,
        account=account,
        status="active",
    ).first()
    if not credit_account:
        return
    try:
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(credit_account.pk),
            amount=-credits,
            reason="gateway_usage",
            source_type="request_log",
            source_id=request_id,
            idempotency_key=f"gateway_charge:{request_id}",
            metadata={"model": model, "api_key_id": str(api_key.pk)},
        )
    except ValueError:
        return


async def _sync_openrouter_pricing():
    """Internal async function to preview OpenRouter market prices."""
    from gateway.services.openrouter_pricing import OpenRouterPricingClient, OpenRouterPricingSync

    client = OpenRouterPricingClient()
    sync = OpenRouterPricingSync(client)

    return await sync.preview_all()


@task(queue_name="default")
def sync_openrouter_pricing():
    """Background task to preview market prices from OpenRouter API.

    This task fetches the latest market model prices from OpenRouter. It no
    longer persists them and is intended for diagnostics or future integrations.

    Returns:
        dict: Sync statistics including counts of created/updated models.
    """
    import asyncio

    try:
        stats = asyncio.run(_sync_openrouter_pricing())
        print(f"[pricing] OpenRouter sync completed: {stats}")
        return stats
    except Exception as exc:
        import sys

        print(f"[pricing] OpenRouter sync failed: {exc}", file=sys.stderr)
        raise


@task(queue_name="default")
def reconcile_ledgers_daily() -> dict:
    """每日对账任务：检查双账本一致性"""
    from datetime import timedelta

    from apps.billing.reconciliation import LedgerReconciliationService

    # 对账最近7天的数据
    end_date = timezone.now()
    start_date = end_date - timedelta(days=7)

    results = LedgerReconciliationService.reconcile_all_users(
        start_date=start_date,
        end_date=end_date,
    )

    # 如果发现不一致，发送告警
    if results["inconsistent_users"] > 0:
        import logging

        logger = logging.getLogger(__name__)
        logger.error(
            f"Daily reconciliation found {results['inconsistent_users']} inconsistent users",
            extra=results,
        )

        # TODO: 发送告警邮件或通知
        # send_alert("ledger_inconsistency", results)

    return results


@task(queue_name="default")
def reconcile_user_ledger(user_id: str) -> dict:
    """对账单个用户的账本"""
    from apps.billing.reconciliation import LedgerReconciliationService

    return LedgerReconciliationService.reconcile_user_balance(user_id)


@task(queue_name="default")
def fix_ledger_inconsistency(user_id: str, dry_run: bool = True) -> dict:
    """修复用户的账本不一致问题"""
    from apps.billing.reconciliation import LedgerReconciliationService

    return LedgerReconciliationService.fix_inconsistency(user_id, dry_run=dry_run)
