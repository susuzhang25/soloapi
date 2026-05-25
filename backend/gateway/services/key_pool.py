"""Key pool service with in-memory cache to avoid per-request DB queries."""
import time

from gateway.models import ProviderKey
from gateway.services.redis_client import cache_version_bump, cache_version_get, safe_incr

# provider_id -> (keys list, cached_at timestamp)
_key_cache: dict[str, tuple[list, float]] = {}
_KEY_CACHE_TTL = 30  # seconds


def _version_key(provider_id: str) -> str:
    return f"gateway:provider_keys:version:{provider_id}"


def _load_keys(provider_id: str) -> list[ProviderKey]:
    """Load active, non-cooldown keys from DB and update cache."""
    from django.utils import timezone

    now = timezone.now()
    keys = list(
        ProviderKey.objects.filter(
            provider_id=provider_id,
            is_active=True,
        ).filter(
            # Either not in cooldown, or cooldown has expired
            in_cooldown=False
        ) | ProviderKey.objects.filter(
            provider_id=provider_id,
            is_active=True,
            in_cooldown=True,
            cooldown_until__lte=now,
        )
    )
    # Auto-clear expired cooldowns in background (best-effort)
    expired = ProviderKey.objects.filter(
        provider_id=provider_id,
        in_cooldown=True,
        cooldown_until__lte=now,
    )
    if expired.exists():
        expired.update(in_cooldown=False, cooldown_until=None)

    _key_cache[provider_id] = (keys, time.monotonic())
    return keys


class KeyPool:
    _round_robin_idx: dict[str, int] = {}
    _cache_version: dict[str, str] = {}

    @classmethod
    def _get_keys(cls, provider_id: str) -> list[ProviderKey]:
        """Return cached key list, refreshing if TTL expired."""
        current_version = cache_version_get(_version_key(provider_id))
        cached = _key_cache.get(provider_id)
        if cached is not None:
            keys, cached_at = cached
            if (
                time.monotonic() - cached_at < _KEY_CACHE_TTL
                and cls._cache_version.get(provider_id) == current_version
            ):
                return keys
        keys = _load_keys(provider_id)
        cls._cache_version[provider_id] = current_version
        return keys

    @classmethod
    def get_key(cls, provider_id: str) -> ProviderKey | None:
        keys = cls._get_keys(provider_id)
        if not keys:
            return None
        shared_idx = safe_incr(f"gateway:key_pool:rr:{provider_id}", 1)
        if shared_idx is None:
            idx = cls._round_robin_idx.get(provider_id, 0) % len(keys)
            cls._round_robin_idx[provider_id] = idx + 1
        else:
            idx = (shared_idx - 1) % len(keys)
        return keys[idx]

    @classmethod
    def invalidate(cls, provider_id: str) -> None:
        """Force cache refresh on next access for this provider."""
        _key_cache.pop(provider_id, None)
        cls._cache_version.pop(provider_id, None)
        cache_version_bump(_version_key(provider_id))

    @classmethod
    def mark_cooldown(cls, key: ProviderKey, seconds: int = 60) -> None:
        from datetime import timedelta

        from django.utils import timezone

        key.in_cooldown = True
        key.cooldown_until = timezone.now() + timedelta(seconds=seconds)
        key.save(update_fields=["in_cooldown", "cooldown_until"])
        cls.invalidate(str(key.provider_id))

    @classmethod
    def mark_success(cls, key: ProviderKey) -> None:
        from django.utils import timezone

        key.total_requests += 1
        key.in_cooldown = False
        key.cooldown_until = None
        key.last_used_at = timezone.now()
        key.save(update_fields=["total_requests", "in_cooldown", "cooldown_until", "last_used_at"])

    @classmethod
    def mark_error(cls, key: ProviderKey, error: str = "") -> None:
        from django.utils import timezone

        key.total_errors += 1
        key.last_error = error[:500]
        key.last_error_at = timezone.now()
        key.save(update_fields=["total_errors", "last_error", "last_error_at"])
