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
from gateway.services.provider_state import ProviderStateManager
from gateway.services.quota import has_usable_request_quota
from gateway.services.quota_state import QuotaStateService

GATEWAY = settings.GATEWAY_SETTINGS
logger = logging.getLogger(__name__)

def _pkg():
    return sys.modules["gateway.proxy"]

def _is_provider_over_quota(provider: Provider) -> bool:
    return QuotaStateService.is_over_quota(provider)


def _recent_model_failure_provider_ids(model: str, recovery_timeout: int) -> set[str]:
    cutoff = timezone.now() - timedelta(seconds=recovery_timeout)
    rows = ProviderModelHealth.objects.filter(
        model_id=model,
        is_healthy=False,
        last_check_at__gte=cutoff,
    ).values_list("provider_id", flat=True)
    return {str(provider_id) for provider_id in rows}


def _provider_error_message(provider: Provider, provider_model: str, error: str) -> str:
    provider_name = str(getattr(provider, "name", "") or "upstream")
    model_name = provider_model or "unknown-model"
    return f"{provider_name}/{model_name}: {error}"

def _select_providers(model: str, provider_id: str | None = None) -> list[Provider]:
    """Return enabled providers that support *model*, skipping open circuits and over-quota ones.

    Uses :meth:`HealthService.should_try_provider` which allows half-open trial
    when the circuit-breaker recovery timeout has elapsed.
    """
    ProviderStateManager.configure(max(1, int(GatewayConfigService.get("provider_cache_ttl", 30))))
    recovery_timeout = int(GatewayConfigService.get("cb_recovery_timeout", 60))
    candidates = list(ProviderStateManager.get_enabled_providers())
    if provider_id:
        candidates = [p for p in candidates if str(p.id) == str(provider_id)]
    candidates = [p for p in candidates if HealthService.should_try_provider(p, recovery_timeout)]
    # Skip providers that have exceeded their daily/monthly spend limits
    candidates = [p for p in candidates if not _pkg()._is_provider_over_quota(p)]
    recent_model_failures = _recent_model_failure_provider_ids(model, recovery_timeout)
    if recent_model_failures:
        candidates = [p for p in candidates if str(p.id) not in recent_model_failures]

    providers = [p for p in candidates if model in (p.supported_models or [])]

    # Legacy fallback only applies to generic providers that do not declare any
    # supported_models. Do not route to unrelated providers when a model-specific
    # provider is unavailable or unhealthy.
    if not providers:
        providers = [p for p in candidates if not (p.supported_models or [])]

    return _order_providers_for_request(providers, model)


def _compute_dynamic_weights(providers: list[Provider], model: str) -> dict[str, float]:
    """Compute per-provider dynamic weights based on model-level latency.

    Weight = base_weight × (min_latency / provider_latency).
    Providers with no latency history use their static weight as base_weight.
    """
    latencies = ProviderStateManager.get_model_latencies(model)
    if not latencies:
        return {}

    # Find the minimum latency among candidates as the baseline
    candidate_latencies = []
    for p in providers:
        lat = latencies.get(str(getattr(p, "id", "") or ""))
        if lat and lat > 0:
            candidate_latencies.append(lat)
    if not candidate_latencies:
        return {}

    min_latency = min(candidate_latencies)

    weights = {}
    for p in providers:
        pid = str(getattr(p, "id", "") or "")
        lat = latencies.get(pid)
        if lat and lat > 0:
            # Latency-inverse weight: faster → higher weight
            base = int(getattr(p, "weight", 0) or 100)
            dynamic = base * (min_latency / lat)
            # Floor at 1 so even slow providers get a tiny chance in load_balance
            weights[pid] = max(1.0, dynamic)
    return weights


def _provider_sort_key(provider: Provider) -> tuple[int, int, str]:
    sort_index = getattr(provider, "sort_index", None)
    return (
        -int(getattr(provider, "weight", 0) or 0),
        int(sort_index) if sort_index is not None else 0,
        str(getattr(provider, "name", "") or ""),
    )


def _provider_selection_mode() -> str:
    mode = str(GatewayConfigService.get("provider_selection_mode", "load_balance") or "load_balance").strip().lower()
    if mode in {"load_balance", "speed_priority", "performance_priority"}:
        if mode == "performance_priority":
            mode = "speed_priority"
        return mode
    return "load_balance"


def _model_latency_sort_key(provider: Provider, model: str, dynamic_weights: dict[str, float]) -> tuple:
    """Sort key that prioritizes providers by model-level latency (ascending).

    Providers with dynamic weights (known latency) sort first by latency.
    Providers without data sort after, using their static weight.
    """
    pid = str(getattr(provider, "id", "") or "")
    if pid in dynamic_weights:
        # Higher dynamic weight = lower latency = sort first
        return (0, -dynamic_weights[pid], str(getattr(provider, "name", "")))
    else:
        # No latency data: fall back to static weight
        return (1, -int(getattr(provider, "weight", 0) or 0), str(getattr(provider, "name", "")))


def _weighted_provider_order(
    providers: list[Provider], dynamic_weights: dict[str, float] | None = None
) -> list[Provider]:
    """Weighted random ordering of providers.

    When dynamic_weights are provided (from model-level latency), use them
    instead of the static provider.weight. Providers without dynamic data
    fall back to their static weight.
    """
    dw = dynamic_weights or {}
    has_dynamic = any(str(getattr(p, "id", "") or "") in dw for p in providers)

    if has_dynamic:
        # Use dynamic weights for providers that have latency data,
        # static weight for the rest
        weighted = []
        fallback = []
        for p in providers:
            pid = str(getattr(p, "id", "") or "")
            if pid in dw and dw[pid] > 0:
                weighted.append(p)
            else:
                fallback.append(p)
    else:
        # No dynamic data at all: use static weights
        weighted = [p for p in providers if int(getattr(p, "weight", 0) or 0) > 0]
        fallback = sorted(
            [p for p in providers if int(getattr(p, "weight", 0) or 0) <= 0],
            key=_provider_sort_key,
        )

    ordered: list[Provider] = []
    remaining = list(weighted)

    while remaining:
        # Compute total weight for the remaining pool
        total_weight = 0.0
        for p in remaining:
            pid = str(getattr(p, "id", "") or "")
            total_weight += dw.get(pid, int(getattr(p, "weight", 0) or 100))
        if total_weight <= 0:
            break

        pick = random.uniform(0, total_weight)
        cumulative = 0.0

        for index, provider in enumerate(remaining):
            pid = str(provider.id)
            w = dw.get(pid, int(getattr(provider, "weight", 0) or 100))
            cumulative += w
            if pick <= cumulative:
                ordered.append(provider)
                remaining.pop(index)
                break

    if remaining:
        ordered.extend(sorted(remaining, key=_provider_sort_key))

    ordered.extend(sorted(fallback, key=_provider_sort_key))
    return ordered


def _order_providers_for_request(providers: list[Provider], model: str = "") -> list[Provider]:
    """Order providers for a request based on the selection mode.

    - load_balance: dynamic-weight random (faster providers get higher probability)
    - speed_priority: sort by model-level latency (fastest first)
    """
    if len(providers) < 2:
        return providers

    mode = _provider_selection_mode()
    dynamic_weights = _compute_dynamic_weights(providers, model) if model else {}

    if mode == "speed_priority":
        return sorted(providers, key=lambda p: _model_latency_sort_key(p, model, dynamic_weights))
    else:
        # load_balance (default)
        return _weighted_provider_order(providers, dynamic_weights)


def _has_configured_provider(model: str, provider_id: str | None = None) -> bool:
    """Return True when any enabled provider explicitly declares support for model."""
    providers = ProviderStateManager.get_enabled_providers()
    if provider_id:
        providers = [provider for provider in providers if str(provider.id) == str(provider_id)]
    return any(model in (provider.supported_models or []) for provider in providers)
