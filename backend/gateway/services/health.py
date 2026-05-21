"""Provider health tracking with rolling average latency."""
from django.utils import timezone

from gateway.models import ProviderHealth
from gateway.services.provider_state import ProviderStateManager

# Unhealthy threshold: mark provider as circuit-open after this many consecutive failures
CIRCUIT_OPEN_THRESHOLD = 5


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
        """Return True if the provider's circuit breaker is open (too many failures)."""
        try:
            h = ProviderHealth.objects.get(provider_id=provider_id)
            return not h.is_healthy
        except ProviderHealth.DoesNotExist:
            return False

    @classmethod
    def record_success(cls, provider_id: str, latency_ms: int = 0) -> None:
        h, _ = ProviderHealth.objects.get_or_create(provider_id=provider_id)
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
        ProviderStateManager.invalidate(provider_id)

    @classmethod
    def record_failure(cls, provider_id: str, error: str = "") -> None:
        h, _ = ProviderHealth.objects.get_or_create(provider_id=provider_id)
        h.consecutive_failures += 1
        h.last_failure_at = timezone.now()
        h.last_check_at = timezone.now()

        if h.consecutive_failures >= CIRCUIT_OPEN_THRESHOLD:
            h.is_healthy = False
            h.status = "unhealthy"
        else:
            h.status = "degraded"

        h.save()
        ProviderStateManager.invalidate(provider_id)

