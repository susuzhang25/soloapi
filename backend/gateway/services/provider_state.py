from __future__ import annotations

import threading
import time

from gateway.services.redis_client import cache_version_bump, cache_version_get


class ProviderStateManager:
    """Provider cache with thread-safe access.

    All public methods are safe to call from thread-pool workers (sync_to_async).
    threading.Lock is the correct choice here because:
    - get_enabled_providers() and get_model_latencies() run in thread-pool threads
    - The lock is never held during I/O (DB queries happen outside the lock)
    - The critical section is sub-microsecond (just dict read/write in memory)
    """

    _lock = threading.Lock()
    _providers_cache = []
    _cache_at = 0.0
    _cache_version = "0"
    _ttl = 30
    VERSION_KEY = "gateway:providers:version"

    # Per-model latency cache: {model_id: {provider_id_str: latency_ms}}
    _model_health_lock = threading.Lock()
    _model_health_cache: dict[str, dict[str, int]] = {}
    _model_health_at = 0.0
    _model_health_version = "0"
    MODEL_HEALTH_VERSION_KEY = "gateway:model_health:version"

    @classmethod
    def configure(cls, ttl_seconds: int) -> None:
        cls._ttl = max(1, ttl_seconds)

    @classmethod
    def _version(cls) -> str:
        return cache_version_get(cls.VERSION_KEY)

    @classmethod
    def invalidate(cls, provider_id: str | None = None) -> None:
        """Invalidate the provider cache, forcing a DB reload on next access."""
        with cls._lock:
            cls._providers_cache = []
            cls._cache_at = 0.0
            cls._cache_version = "0"
        cache_version_bump(cls.VERSION_KEY)

    @classmethod
    def get_enabled_providers(cls) -> list:
        """Return cached enabled providers, refreshing from DB if TTL expired."""
        current_version = cls._version()
        now = time.monotonic()
        with cls._lock:
            if (
                cls._providers_cache
                and cls._cache_version == current_version
                and now - cls._cache_at < cls._ttl
            ):
                return list(cls._providers_cache)

        from gateway.models import Provider

        providers = list(
            Provider.objects.filter(is_enabled=True)
            .select_related("health")
            .order_by("-weight", "sort_index", "name")
        )
        with cls._lock:
            cls._providers_cache = providers
            cls._cache_at = now
            cls._cache_version = current_version
        return list(providers)

    # ── Per-model latency cache ────────────────────────────────────────────────

    @classmethod
    def invalidate_model_health(cls, provider_id: str | None = None, model_id: str | None = None) -> None:
        """Bump the model-health version so next read refreshes from DB."""
        cache_version_bump(cls.MODEL_HEALTH_VERSION_KEY)

    @classmethod
    def get_model_latencies(cls, model_id: str) -> dict[str, int]:
        """Return {provider_id_str: latency_ms} for all providers of a model.

        Cached for the same TTL as provider cache, with Redis version invalidation.
        """
        current_version = cache_version_get(cls.MODEL_HEALTH_VERSION_KEY)
        now = time.monotonic()
        with cls._model_health_lock:
            if (
                model_id in cls._model_health_cache
                and cls._model_health_version == current_version
                and now - cls._model_health_at < cls._ttl
            ):
                return dict(cls._model_health_cache.get(model_id, {}))

        from gateway.models import ProviderModelHealth

        rows = ProviderModelHealth.objects.filter(
            model_id=model_id, is_healthy=True, latency_ms__isnull=False
        ).values_list("provider_id", "latency_ms")
        latencies = {str(pid): lat for pid, lat in rows}

        with cls._model_health_lock:
            cls._model_health_cache[model_id] = latencies
            cls._model_health_at = now
            cls._model_health_version = current_version
        return dict(latencies)
