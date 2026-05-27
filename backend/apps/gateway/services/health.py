"""Provider health tracking with rolling average latency.

Two levels of health tracking:
- ProviderHealth: provider-level circuit breaker (existing)
- ProviderModelHealth: per-provider-per-model latency for dynamic routing (new)
"""

from django.utils import timezone

from gateway.models import ProviderHealth, ProviderModelHealth
from gateway.services.provider_state import ProviderStateManager

# Unhealthy threshold: mark provider as circuit-open after this many consecutive failures
CIRCUIT_OPEN_THRESHOLD = 5

# EMA alpha for ProviderModelHealth latency updates
MODEL_LATENCY_ALPHA = 0.2


class HealthService:
    @classmethod
    def get_provider_health(cls, provider_id: str) -> dict:
        try:
            h = ProviderHealth.objects.get(provider_id=provider_id)
            return {
                "is_healthy": h.is_healthy,
                "status": h.status,
                "consecutive_failures": h.consecutive_failures,
                "avg_response_time_ms": h.avg_response_time_ms,
                "last_success_at": h.last_success_at.isoformat() if h.last_success_at else None,
                "last_failure_at": h.last_failure_at.isoformat() if h.last_failure_at else None,
            }
        except ProviderHealth.DoesNotExist:
            return {"is_healthy": True, "status": "unknown"}

    @classmethod
    def is_circuit_open(cls, provider_id: str) -> bool:
        """Return True if the provider's circuit breaker is fully open (no recovery yet)."""
        try:
            h = ProviderHealth.objects.get(provider_id=provider_id)
            return not h.is_healthy
        except ProviderHealth.DoesNotExist:
            return False

    @classmethod
    def should_try_provider(cls, provider, recovery_timeout: int = 60) -> bool:
        """Return True if the provider should be tried for this request.

        - Healthy providers: always True.
        - Unhealthy providers: True only if *recovery_timeout* seconds have
          passed since the last failure (half-open trial). If the trial
          succeeds, ``record_success()`` will mark it healthy again.
        """
        health = getattr(provider, "health", None)
        if health is None:
            return True  # no health record → assume healthy

        if health.is_healthy:
            return True

        # Circuit is open — check if it's time for a trial recovery
        if health.last_failure_at is None:
            return False

        elapsed = (timezone.now() - health.last_failure_at).total_seconds()
        return elapsed >= recovery_timeout

    @classmethod
    def record_success(cls, provider_id: str, latency_ms: int = 0) -> None:
        h, created = ProviderHealth.objects.get_or_create(provider_id=provider_id)
        was_unhealthy = not h.is_healthy
        h.is_healthy = True
        h.status = "healthy"
        h.consecutive_failures = 0
        h.last_response_time_ms = latency_ms
        h.last_success_at = timezone.now()
        h.last_check_at = timezone.now()

        # Rolling average: blend new sample with existing average (EMA with alpha=0.2)
        if h.avg_response_time_ms is None:
            h.avg_response_time_ms = latency_ms
        else:
            h.avg_response_time_ms = int(0.8 * h.avg_response_time_ms + 0.2 * latency_ms)

        h.save()
        if created or was_unhealthy:
            ProviderStateManager.invalidate(provider_id)

    @classmethod
    def record_failure(cls, provider_id: str, error: str = "", *, force_circuit_break: bool = False) -> None:
        h, _ = ProviderHealth.objects.get_or_create(provider_id=provider_id)
        h.consecutive_failures += 1
        h.last_failure_at = timezone.now()
        h.last_check_at = timezone.now()

        if force_circuit_break or h.consecutive_failures >= CIRCUIT_OPEN_THRESHOLD:
            h.is_healthy = False
            h.status = "unhealthy"
            h.consecutive_failures = CIRCUIT_OPEN_THRESHOLD if force_circuit_break else h.consecutive_failures
        else:
            h.status = "degraded"

        h.save()
        ProviderStateManager.invalidate(provider_id)

    # ── Per-provider-per-model health tracking ─────────────────────────────────

    @classmethod
    def get_model_latency(cls, provider_id: str, model_id: str) -> int | None:
        """Return the EMA latency (ms) for a provider+model combo, or None if no data."""
        try:
            mh = ProviderModelHealth.objects.get(provider_id=provider_id, model_id=model_id)
            return mh.latency_ms
        except ProviderModelHealth.DoesNotExist:
            return None

    @classmethod
    def get_model_latencies(cls, model_id: str) -> dict[str, int]:
        """Return {provider_id_str: latency_ms} for all providers of a model.

        Used by the routing layer to compute dynamic weights.
        """
        rows = ProviderModelHealth.objects.filter(
            model_id=model_id, is_healthy=True, latency_ms__isnull=False
        ).values_list("provider_id", "latency_ms")
        return {str(pid): lat for pid, lat in rows}

    @classmethod
    def record_model_success(cls, provider_id: str, model_id: str, latency_ms: int = 0) -> None:
        """Record a successful request for a provider+model combo.

        Updates EMA latency and marks the combo as healthy.
        """
        mh, created = ProviderModelHealth.objects.get_or_create(provider_id=provider_id, model_id=model_id)
        was_unhealthy = not mh.is_healthy
        mh.is_healthy = True
        mh.error_message = ""
        mh.last_check_at = timezone.now()
        mh.checked_by = "request"

        # EMA update: new_avg = (1-α) * old + α * sample
        if mh.latency_ms is None:
            mh.latency_ms = latency_ms
        else:
            mh.latency_ms = int((1 - MODEL_LATENCY_ALPHA) * mh.latency_ms + MODEL_LATENCY_ALPHA * latency_ms)

        mh.save()
        if created or was_unhealthy:
            ProviderStateManager.invalidate_model_health(provider_id, model_id)

    @classmethod
    def record_model_failure(cls, provider_id: str, model_id: str, error: str = "") -> None:
        """Record a failed request for a provider+model combo.

        Marks the combo as unhealthy so it gets de-prioritized in routing.
        """
        mh, _ = ProviderModelHealth.objects.get_or_create(provider_id=provider_id, model_id=model_id)
        mh.is_healthy = False
        mh.error_message = (error or "")[:500]
        mh.last_check_at = timezone.now()
        mh.checked_by = "request"
        mh.save()
        ProviderStateManager.invalidate_model_health(provider_id, model_id)
