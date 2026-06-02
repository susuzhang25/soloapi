from __future__ import annotations

import hashlib
import json
import logging
import random
import sys
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import timedelta, timezone
from decimal import Decimal

# Python 3.10 兼容性
UTC = timezone.utc

import httpx
from asgiref.sync import sync_to_async
from django.conf import settings
from django.db.models import Sum
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter
from apps.billing.calculators import CostService
from apps.wallet.cache import AccountStateService
from gateway.models import ApiKey, Provider, ProviderKey, ProviderModelHealth, RequestLog
from gateway.services.auth_state import AuthStateService
from gateway.services.error_utils import (
    classify_upstream_error,
    extract_usage_tokens,
)
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.health import HealthService
from gateway.services.http_client import get_async_client
from gateway.services.key_pool import KeyPool
from gateway.services.model_mapping import ModelMappingService
from gateway.services.product_context import GatewayContextService
from gateway.services.provider_state import ProviderStateManager
from gateway.services.quota import has_usable_request_quota
from gateway.services.quota_state import QuotaStateService

GATEWAY = settings.GATEWAY_SETTINGS
logger = logging.getLogger(__name__)

def _write_dead_letter(payload: dict) -> None:
    import json
    import os
    from datetime import datetime

    dead_letter_dir = os.environ.get("BILLING_DEAD_LETTER_DIR", "")
    if not dead_letter_dir:
        return
    try:
        os.makedirs(dead_letter_dir, exist_ok=True)
        filepath = os.path.join(dead_letter_dir, "billing_dead_letter.jsonl")
        entry = {
            "written_at": datetime.now(UTC).isoformat(),
            "payload": payload,
        }
        with open(filepath, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str, ensure_ascii=False) + "\n")
    except Exception:
        pass

def _valid_uuid(value) -> str:
    if value in (None, ""):
        return ""
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return ""


def _use_credit_account_primary() -> bool:
    return getattr(settings, "BILLING_LEDGER_MODE", "credit_primary") == "credit_primary"


def _get_billable_balance(api_key: ApiKey | None) -> Decimal | None:
    if not api_key:
        return None
    user = getattr(api_key, "user", None)
    if _use_credit_account_primary():
        credit_account = GatewayContextService.ensure_credit_account(api_key)
        if credit_account:
            return credit_account.balance

    if user is None:
        return None
    balance = getattr(user, "balance", None)
    if balance is None and getattr(user, "id", None):
        balance = AccountStateService.get_balance(str(user.id))
    return balance


def _check_balance(api_key: ApiKey | None, model: str = "") -> JsonResponse | None:
    """Return 402 when the key has exhausted its spending controls."""
    api_key_id = _valid_uuid(getattr(api_key, "pk", None))
    if api_key_id:
        try:
            key_limits = ApiKey.objects.only("daily_limit_usd").get(pk=api_key_id)
        except ApiKey.DoesNotExist:
            return JsonResponse(
                {"error": {"type": "auth_error", "message": "Invalid API key"}},
                status=401,
            )
        if key_limits.daily_limit_usd:
            today = timezone.now()
            today_start = today.replace(hour=0, minute=0, second=0, microsecond=0)
            today_cost = RequestLog.objects.filter(
                api_key_id=api_key_id,
                created_at__gte=today_start,
                status_code__gte=200,
                status_code__lt=400,
            ).aggregate(total=Sum("total_cost_usd"))["total"] or Decimal("0")
            if today_cost >= key_limits.daily_limit_usd:
                return JsonResponse(
                    {
                        "error": {
                            "type": "daily_limit_exceeded",
                            "message": "API key daily spending limit exceeded",
                        }
                    },
                    status=429,
                )

    user = getattr(api_key, "user", None)
    if user is None:
        return None
    balance = _get_billable_balance(api_key)
    if balance is None:
        return None
    if balance <= Decimal("0"):
        user_id = _valid_uuid(getattr(user, "id", None))
        if user_id and has_usable_request_quota(user_id, model):
            return None
        return JsonResponse(
            {"error": {"type": "insufficient_balance", "message": "Insufficient balance"}},
            status=402,
        )
    return None


def _iter_text_for_token_estimate(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        parts: list[str] = []
        for key in ("text", "content", "partial_json"):
            parts.extend(_iter_text_for_token_estimate(value.get(key)))
        return parts
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            parts.extend(_iter_text_for_token_estimate(item))
        return parts
    return [str(value)]


def _estimate_input_tokens(body: dict) -> int:
    """Cheap lower-bound token estimate for preflight credit checks."""
    text_parts: list[str] = []
    text_parts.extend(_iter_text_for_token_estimate(body.get("system")))
    for message in body.get("messages", []) or []:
        if isinstance(message, dict):
            text_parts.extend(_iter_text_for_token_estimate(message.get("content")))
    for item in body.get("input", []) or []:
        text_parts.extend(_iter_text_for_token_estimate(item))
    text = "\n".join(part for part in text_parts if part)
    if not text:
        text = json.dumps(body, ensure_ascii=False, default=str)
    cjk_count = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    non_cjk_count = max(len(text) - cjk_count, 0)
    return max(1, cjk_count + (non_cjk_count + 3) // 4)


def _check_estimated_input_cost(
    api_key: ApiKey | None,
    model: str,
    body: dict,
) -> JsonResponse | None:
    user = getattr(api_key, "user", None) if api_key else None
    if user is None:
        return None
    user_id = _valid_uuid(getattr(user, "id", None))
    if not user_id:
        return None
    if user_id and has_usable_request_quota(user_id, model):
        return None

    balance = _get_billable_balance(api_key)
    if balance is None:
        return None

    input_tokens = _estimate_input_tokens(body)
    costs = CostService.calculate(model, input_tokens=input_tokens)
    estimated_credits = costs.get("charged_credits", Decimal("0"))
    if estimated_credits > balance:
        return JsonResponse(
            {
                "error": {
                    "type": "insufficient_balance",
                    "message": "Insufficient balance for estimated input cost",
                    "estimated_input_tokens": input_tokens,
                    "estimated_credits": str(estimated_credits),
                    "balance": str(balance),
                }
            },
            status=402,
        )
    return None


def _reserve_credits_for_request(
    api_key: ApiKey | None,
    model: str,
    body: dict,
    request_id: str,
) -> tuple[Decimal | None, JsonResponse | None]:
    """Reserve credits for a request. Returns (reserved_amount, error_response)."""
    from apps.wallet.ledger import CreditAccountLedgerService, CreditLedgerService
    
    user = getattr(api_key, "user", None) if api_key else None
    if user is None:
        return None, None
    user_id = _valid_uuid(getattr(user, "id", None))
    if not user_id:
        return None, None
    if user_id and has_usable_request_quota(user_id, model):
        return None, None

    balance = _get_billable_balance(api_key)
    if balance is None:
        return None, None

    # Estimate cost and reserve
    input_tokens = _estimate_input_tokens(body)
    costs = CostService.calculate(model, input_tokens=input_tokens)
    estimated_credits = costs.get("charged_credits", Decimal("0"))
    
    # Add 20% buffer for output tokens
    reserve_amount = estimated_credits * Decimal("1.2")
    if reserve_amount <= 0:
        return None, None
    
    try:
        if _use_credit_account_primary():
            credit_account = GatewayContextService.ensure_credit_account(api_key)
            if not credit_account:
                return None, None
            CreditAccountLedgerService.reserve_credit(
                credit_account_id=str(credit_account.pk),
                amount=reserve_amount,
                source_type="request_log",
                source_id=request_id,
                metadata={"model": model, "api_key_id": str(api_key.pk)},
            )
        else:
            CreditLedgerService.reserve_balance(
                user_id=user_id,
                amount=reserve_amount,
                reference_type="request_log",
                reference_id=request_id,
            )
        return reserve_amount, None
    except ValueError as exc:
        return None, JsonResponse(
            {
                "error": {
                    "type": "insufficient_balance",
                    "message": str(exc),
                    "estimated_credits": str(reserve_amount),
                    "balance": str(balance),
                }
            },
            status=402,
        )


async def _record_and_bill(
    *,
    request_id: str,
    provider: Provider,
    api_key: ApiKey | None,
    model: str,
    provider_model: str,
    requested_model: str = "",
    resolved_model: str = "",
    routing_mode: str = "",
    routing_metadata: dict | None = None,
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
    """Enqueue billing asynchronously via Django task backend."""
    import logging

    _logger = logging.getLogger(__name__)
    from gateway.tasks import record_and_bill as _billing_task

    provider_id = str(provider.id) if provider else None
    api_key_id = str(api_key.pk) if api_key else None
    precomputed_costs = None

    if provider_id:
        costs = await sync_to_async(CostService.calculate, thread_sensitive=True)(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
            multiplier=provider.cost_multiplier,
        )
        QuotaStateService.record_usage(provider_id, costs["total_cost_usd"])
        precomputed_costs = {
            "input_cost_usd": str(costs["input_cost_usd"]),
            "output_cost_usd": str(costs["output_cost_usd"]),
            "cache_read_cost_usd": str(costs["cache_read_cost_usd"]),
            "cache_creation_cost_usd": str(costs["cache_creation_cost_usd"]),
            "total_cost_usd": str(costs["total_cost_usd"]),
            "charged_credits": str(costs["charged_credits"]),
            "request_quota_supported": costs["request_quota_supported"],
        }

    payload = dict(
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

    try:
        await _billing_task.aenqueue(**payload)
    except Exception as exc:
        _logger.warning(
            "billing aenqueue failed, falling back to sync: request_id=%s model=%s error=%s",
            request_id,
            model,
            exc,
        )
        try:
            from gateway.tasks import process_record_and_bill

            await sync_to_async(process_record_and_bill, thread_sensitive=True)(**payload)
        except Exception as fallback_exc:
            _logger.error(
                "billing sync fallback also failed: request_id=%s model=%s error=%s",
                request_id,
                model,
                fallback_exc,
                exc_info=True,
            )
            _write_dead_letter(payload)
