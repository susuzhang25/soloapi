from __future__ import annotations

import json
import os
import threading
from typing import Any

from django.conf import settings

try:
    import redis
except Exception:  # pragma: no cover - fallback when redis package is unavailable
    redis = None

_client = None
_lock = threading.Lock()


def _redis_url() -> str:
    options = settings.TASKS.get("default", {}).get("OPTIONS", {})
    return options.get("REDIS_URL") or os.getenv("REDIS_URL", "")


def get_redis_client():
    global _client
    if redis is None:
        return None

    with _lock:
        if _client is not None:
            return _client

        url = _redis_url().strip()
        if not url:
            return None

        try:
            candidate = redis.Redis.from_url(url, decode_responses=True)
            candidate.ping()
        except Exception:
            return None

        _client = candidate
        return _client


def safe_get(key: str) -> str | None:
    client = get_redis_client()
    if client is None:
        return None
    try:
        return client.get(key)
    except Exception:
        return None


def safe_set(key: str, value: str, ex: int | None = None) -> bool:
    client = get_redis_client()
    if client is None:
        return False
    try:
        client.set(key, value, ex=ex)
        return True
    except Exception:
        return False


def safe_setnx(key: str, value: str, ex: int | None = None) -> bool:
    client = get_redis_client()
    if client is None:
        return False
    try:
        return bool(client.set(key, value, ex=ex, nx=True))
    except Exception:
        return False


def safe_delete(*keys: str) -> None:
    client = get_redis_client()
    if client is None or not keys:
        return
    try:
        client.delete(*keys)
    except Exception:
        return


def safe_incr(key: str, amount: int = 1) -> int | None:
    client = get_redis_client()
    if client is None:
        return None
    try:
        return int(client.incr(key, amount))
    except Exception:
        return None


def safe_incrbyfloat(key: str, amount: float) -> float | None:
    client = get_redis_client()
    if client is None:
        return None
    try:
        return float(client.incrbyfloat(key, amount))
    except Exception:
        return None


def safe_expire(key: str, seconds: int) -> None:
    client = get_redis_client()
    if client is None:
        return
    try:
        client.expire(key, seconds)
    except Exception:
        return


def safe_get_json(key: str) -> dict[str, Any] | None:
    raw = safe_get(key)
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def safe_set_json(key: str, value: dict[str, Any], ex: int | None = None) -> bool:
    try:
        payload = json.dumps(value)
    except (TypeError, ValueError):
        return False
    return safe_set(key, payload, ex=ex)


# ── Cache version helpers (used by provider_state.py and key_pool.py) ──────────


def cache_version_get(key: str) -> str:
    """Read a cache version from Redis. Returns ``"0"`` on miss or failure."""
    return safe_get(key) or "0"


def cache_version_bump(key: str) -> None:
    """Bump a cache version counter in Redis by 1."""
    safe_incr(key, 1)
