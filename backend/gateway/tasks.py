"""Django 6.0 background tasks for the gateway app.

Uses the new ``django.tasks`` framework introduced in Django 6.0.
Tasks are registered with ``@task()`` and enqueued via ``.enqueue()``.

Backend is configured in settings.TASKS. For development/test the
ImmediateBackend is used (runs synchronously). In production replace with a
queue-backed backend such as django-tasks-scheduler.
"""
from __future__ import annotations

from decimal import Decimal

from django.tasks import task  # type: ignore[import-untyped]

from gateway.models import ApiKey, Provider, RequestLog
from gateway.services.account_state import AccountStateService
from gateway.services.cost import CostService


def process_record_and_bill(
    *,
    request_id: str,
    provider_id: str | None,
    api_key_id: str | None,
    model: str,
    provider_model: str,
    app_type: str,
    user_agent: str = "",
    trace_id: str = "",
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
) -> None:
    """Persist a RequestLog row and update billing state."""
    provider: Provider | None = None
    if provider_id:
        try:
            provider = Provider.objects.get(pk=provider_id)
        except Provider.DoesNotExist:
            provider = None

    api_key: ApiKey | None = None
    if api_key_id:
        try:
            api_key = ApiKey.objects.select_related("user").get(pk=api_key_id)
        except ApiKey.DoesNotExist:
            api_key = None

    multiplier = provider.cost_multiplier if provider else Decimal("1.0")
    costs = CostService.calculate(
        model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_creation_tokens=cache_creation_tokens,
        multiplier=multiplier,
    )
    total_cost = costs["total_cost_usd"]

    RequestLog.objects.create(
        request_id=request_id,
        provider=provider,
        api_key=api_key,
        user=api_key.user if api_key else None,
        app_type=app_type,
        user_agent=user_agent,
        model=model,
        request_model=provider_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_creation_tokens=cache_creation_tokens,
        input_cost_usd=costs["input_cost_usd"],
        output_cost_usd=costs["output_cost_usd"],
        cache_read_cost_usd=costs["cache_read_cost_usd"],
        cache_creation_cost_usd=costs["cache_creation_cost_usd"],
        total_cost_usd=total_cost,
        cost_multiplier=multiplier,
        latency_ms=latency_ms,
        first_token_ms=first_token_ms,
        status_code=status_code,
        is_streaming=is_streaming,
        client_ip=client_ip,
        session_id=(trace_id or "")[:100],
        error_message=error_message[:500] if error_message else "",
    )

    if api_key and total_cost > 0:
        _deduct_balance(api_key, total_cost, request_id, model)


@task(queue_name="billing")
def record_and_bill(
    *,
    request_id: str,
    provider_id: str,
    api_key_id: str | None,
    model: str,
    provider_model: str,
    app_type: str,
    user_agent: str = "",
    trace_id: str = "",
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
        app_type=app_type,
        user_agent=user_agent,
        trace_id=trace_id,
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
    )


def _deduct_balance(api_key: ApiKey, cost: Decimal, request_id: str, model: str) -> None:
    """Deduct cost from the owner's balance inside an atomic transaction."""
    import sys

    from django.db import transaction as db_transaction

    from gateway.models import Transaction as TxModel

    user = api_key.user
    if not user:
        return

    try:
        with db_transaction.atomic():
            # Lock the user row to prevent concurrent over-spend.
            from gateway.models import User
            locked_user = User.objects.select_for_update().get(pk=user.pk)
            balance_before = locked_user.balance
            balance_after = balance_before - cost
            locked_user.balance = balance_after
            locked_user.save(update_fields=["balance", "updated_at"])
            AccountStateService.set_balance(str(locked_user.pk), balance_after)

            TxModel.objects.create(
                user=locked_user,
                type="usage_deduction",
                amount=-cost,
                balance_before=balance_before,
                balance_after=balance_after,
                description=f"API usage: {model}",
                reference_type="request_log",
                reference_id=request_id,
            )
    except Exception as exc:
        import sys
        print(f"[billing] deduct_balance failed: {exc}", file=sys.stderr)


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
