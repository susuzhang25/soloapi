"""Runtime gateway configuration with three-tier resolution: DB → env → default.

``GatewayConfigService.get(key)`` returns the first defined value from:
  1. ``GatewaySettings`` model (DB – admin editable via Web UI)
  2. ``settings.GATEWAY_SETTINGS`` (environment variables)
  3. Hard-coded fallback
"""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings

logger = logging.getLogger(__name__)

_DEFAULTS: dict[str, Any] = {
    "thinking_mode": "force_disable",
    "provider_selection_mode": "load_balance",
    "provider_cache_enabled": True,
    "provider_cache_ttl": 30,
    "max_provider_attempts": 4,
    "max_key_attempts_per_provider": 3,
    "failover_enabled": True,
    "failover_max_attempts": 3,
    "request_timeout": 120,
    "stream_timeout": 300,
    "upstream_connect_timeout": 10,
    "cb_failure_threshold": 5,
    "cb_recovery_timeout": 60,
    "cooldown_auth_error": 600,
    "cooldown_rate_limit": 30,
    "cooldown_server_error": 120,
    "cooldown_quota_exhausted": 3600,
    "cooldown_timeout": 60,
    "prompt_caching_enabled": False,
    "max_tokens_cap": 4096,
    "default_max_tokens": 2048,
    "log_level": "INFO",
    "request_trace_enabled": True,
    "log_request_body": False,
}


class GatewayConfigService:
    """Unified config resolution.

    Usage::

        from gateway.services.gateway_config import GatewayConfigService
        timeout = GatewayConfigService.get("request_timeout", 120)
        thinking_mode = GatewayConfigService.get("thinking_mode")
    """

    _db_values: dict[str, Any] | None = None

    @classmethod
    def _load_db(cls) -> dict[str, Any]:
        """Load all settings from the singleton GatewaySettings row (lazy)."""
        if cls._db_values is not None:
            return cls._db_values
        try:
            from gateway.models import GatewaySettings

            gs = GatewaySettings.load()
            cls._db_values = {
                f.name: getattr(gs, f.name) for f in gs._meta.fields if f.name not in ("id", "updated_at")
            }
        except Exception:
            cls._db_values = {}
        return cls._db_values

    @classmethod
    def invalidate_cache(cls) -> None:
        """Clear the in-memory cache so the next call re-reads from DB."""
        cls._db_values = None

    @classmethod
    def get(cls, key: str, default: Any = None) -> Any:
        """Return the effective value for *key*."""
        # 1. DB
        db = cls._load_db()
        val = db.get(key)
        if val is not None and val != "":
            return val

        # 2. settings.GATEWAY_SETTINGS (env vars)
        gw = settings.GATEWAY_SETTINGS
        if key in gw:
            return gw[key]

        # 3. Hard-coded default
        return _DEFAULTS.get(key, default)

    @classmethod
    def get_thinking_mode(cls) -> str:
        return cls.get("thinking_mode", "force_disable")
