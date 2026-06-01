"""Async health tracking service with batched DB writes."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from asgiref.sync import sync_to_async
from django.utils import timezone

from gateway.models import ProviderHealth, ProviderModelHealth
from gateway.services.provider_state import ProviderStateManager
from gateway.services.redis_client import safe_get, safe_incr, safe_set

logger = logging.getLogger(__name__)

# Unhealthy threshold
CIRCUIT_OPEN_THRESHOLD = 5

# EMA alpha for latency
MODEL_LATENCY_ALPHA = 0.2

# Batch flush interval
FLUSH_INTERVAL_SECONDS = 5


@dataclass
class HealthMetric:
    """In-memory health metric before flushing to DB."""
    success_count: int = 0
    failure_count: int = 0
    total_latency_ms: int = 0
    last_latency_ms: int = 0
    last_updated: float = 0


class AsyncHealthService:
    """Async health service with batched DB writes."""
    
    _provider_metrics: dict[str, HealthMetric] = {}
    _model_metrics: dict[tuple[str, str], HealthMetric] = {}
    _flush_task: asyncio.Task | None = None
    _lock = asyncio.Lock()

    @classmethod
    async def start_background_flush(cls):
        """Start background task to flush metrics to DB."""
        if cls._flush_task is None or cls._flush_task.done():
            cls._flush_task = asyncio.create_task(cls._flush_loop())

    @classmethod
    async def _flush_loop(cls):
        """Background loop to flush metrics every N seconds."""
        while True:
            try:
                await asyncio.sleep(FLUSH_INTERVAL_SECONDS)
                await cls.flush_metrics()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Health metrics flush failed: %s", exc, exc_info=True)

    @classmethod
    async def flush_metrics(cls):
        """Flush accumulated metrics to database."""
        async with cls._lock:
            if not cls._provider_metrics and not cls._model_metrics:
                return

            provider_metrics = dict(cls._provider_metrics)
            model_metrics = dict(cls._model_metrics)
            cls._provider_metrics.clear()
            cls._model_metrics.clear()

        # Flush provider metrics
        for provider_id, metric in provider_metrics.items():
            try:
                await cls._flush_provider_metric(provider_id, metric)
            except Exception as exc:
                logger.error("Failed to flush provider metric %s: %s", provider_id, exc)

        # Flush model metrics
        for (provider_id, model_id), metric in model_metrics.items():
            try:
                await cls._flush_model_metric(provider_id, model_id, metric)
            except Exception as exc:
                logger.error("Failed to flush model metric %s/%s: %s", provider_id, model_id, exc)

    @classmethod
    async def _flush_provider_metric(cls, provider_id: str, metric: HealthMetric):
        """Flush a single provider metric to DB."""
        def _update():
            h, _ = ProviderHealth.objects.get_or_create(provider_id=provider_id)
            
            if metric.success_count > 0:
                h.is_healthy = True
                h.status = "healthy"
                h.consecutive_failures = 0
                h.last_success_at = timezone.now()
                
                # Update average latency
                if metric.total_latency_ms > 0:
                    avg_latency = metric.total_latency_ms // metric.success_count
                    if h.avg_response_time_ms is None:
                        h.avg_response_time_ms = avg_latency
                    else:
                        h.avg_response_time_ms = int(0.8 * h.avg_response_time_ms + 0.2 * avg_latency)
                    h.last_response_time_ms = metric.last_latency_ms
            
            if metric.failure_count > 0:
                h.consecutive_failures += metric.failure_count
                h.last_failure_at = timezone.now()
                
                if h.consecutive_failures >= CIRCUIT_OPEN_THRESHOLD:
                    h.is_healthy = False
                    h.status = "unhealthy"
                else:
                    h.status = "degraded"
            
            h.last_check_at = timezone.now()
            h.save()
            
            if metric.success_count > 0 or metric.failure_count > 0:
                ProviderStateManager.invalidate(provider_id)

        await sync_to_async(_update, thread_sensitive=False)()

    @classmethod
    async def _flush_model_metric(cls, provider_id: str, model_id: str, metric: HealthMetric):
        """Flush a single model metric to DB."""
        def _update():
            mh, _ = ProviderModelHealth.objects.get_or_create(
                provider_id=provider_id,
                model_id=model_id,
            )
            
            if metric.success_count > 0:
                mh.is_healthy = True
                mh.error_message = ""
                
                # Update EMA latency
                if metric.total_latency_ms > 0:
                    avg_latency = metric.total_latency_ms // metric.success_count
                    if mh.latency_ms is None:
                        mh.latency_ms = avg_latency
                    else:
                        mh.latency_ms = int((1 - MODEL_LATENCY_ALPHA) * mh.latency_ms + MODEL_LATENCY_ALPHA * avg_latency)
            
            if metric.failure_count > 0:
                mh.is_healthy = False
            
            mh.last_check_at = timezone.now()
            mh.checked_by = "request"
            mh.save()
            
            if metric.success_count > 0 or metric.failure_count > 0:
                ProviderStateManager.invalidate_model_health(provider_id, model_id)

        await sync_to_async(_update, thread_sensitive=False)()

    @classmethod
    async def record_success(cls, provider_id: str, latency_ms: int = 0):
        """Record a successful request (async, batched)."""
        async with cls._lock:
            metric = cls._provider_metrics.get(provider_id)
            if metric is None:
                metric = HealthMetric()
                cls._provider_metrics[provider_id] = metric
            
            metric.success_count += 1
            metric.total_latency_ms += latency_ms
            metric.last_latency_ms = latency_ms
            metric.last_updated = time.monotonic()

    @classmethod
    async def record_failure(cls, provider_id: str, error: str = "", *, force_circuit_break: bool = False):
        """Record a failed request (async, batched)."""
        async with cls._lock:
            metric = cls._provider_metrics.get(provider_id)
            if metric is None:
                metric = HealthMetric()
                cls._provider_metrics[provider_id] = metric
            
            metric.failure_count += 1
            metric.last_updated = time.monotonic()
        
        # Force circuit break requires immediate DB write
        if force_circuit_break:
            def _force_break():
                h, _ = ProviderHealth.objects.get_or_create(provider_id=provider_id)
                h.is_healthy = False
                h.status = "unhealthy"
                h.consecutive_failures = CIRCUIT_OPEN_THRESHOLD
                h.last_failure_at = timezone.now()
                h.last_check_at = timezone.now()
                h.save()
                ProviderStateManager.invalidate(provider_id)
            
            await sync_to_async(_force_break, thread_sensitive=False)()

    @classmethod
    async def record_model_success(cls, provider_id: str, model_id: str, latency_ms: int = 0):
        """Record a successful model request (async, batched)."""
        async with cls._lock:
            key = (provider_id, model_id)
            metric = cls._model_metrics.get(key)
            if metric is None:
                metric = HealthMetric()
                cls._model_metrics[key] = metric
            
            metric.success_count += 1
            metric.total_latency_ms += latency_ms
            metric.last_latency_ms = latency_ms
            metric.last_updated = time.monotonic()

    @classmethod
    async def record_model_failure(cls, provider_id: str, model_id: str, error: str = ""):
        """Record a failed model request (async, batched)."""
        async with cls._lock:
            key = (provider_id, model_id)
            metric = cls._model_metrics.get(key)
            if metric is None:
                metric = HealthMetric()
                cls._model_metrics[key] = metric
            
            metric.failure_count += 1
            metric.last_updated = time.monotonic()

    @classmethod
    def is_circuit_open(cls, provider_id: str) -> bool:
        """Check if circuit breaker is open (sync, uses Redis cache)."""
        # Check Redis cache first
        cache_key = f"gateway:health:circuit:{provider_id}"
        cached = safe_get(cache_key)
        if cached == "open":
            return True
        if cached == "closed":
            return False
        
        # Fall back to DB
        try:
            h = ProviderHealth.objects.get(provider_id=provider_id)
            is_open = not h.is_healthy
            # Cache result for 10 seconds
            safe_set(cache_key, "open" if is_open else "closed", ex=10)
            return is_open
        except ProviderHealth.DoesNotExist:
            return False

    @classmethod
    def should_try_provider(cls, provider, recovery_timeout: int = 60) -> bool:
        """Check if provider should be tried (sync, for compatibility)."""
        health = getattr(provider, "health", None)
        if health is None:
            return True

        if health.is_healthy:
            return True

        # Circuit is open — check if it's time for a trial recovery
        if health.last_failure_at is None:
            return False

        elapsed = (timezone.now() - health.last_failure_at).total_seconds()
        return elapsed >= recovery_timeout
