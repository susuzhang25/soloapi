from __future__ import annotations

import threading
import time

from gateway.services.redis_client import safe_get, safe_incr


class ProviderStateManager:
    _lock = threading.Lock()
    _providers_cache = []
    _cache_at = 0.0
    _cache_version = "0"
    _ttl = 30
    VERSION_KEY = "gateway:providers:version"

    @classmethod
    def configure(cls, ttl_seconds: int) -> None:
        cls._ttl = max(1, ttl_seconds)

    @classmethod
    def _version(cls) -> str:
        return safe_get(cls.VERSION_KEY) or "0"

    @classmethod
    def invalidate(cls, provider_id: str | None = None) -> None:
        with cls._lock:
            cls._providers_cache = []
            cls._cache_at = 0.0
            cls._cache_version = "0"
        safe_incr(cls.VERSION_KEY, 1)

    @classmethod
    def get_enabled_providers(cls) -> list:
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
