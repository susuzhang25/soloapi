"""Application configuration helpers."""
from __future__ import annotations

import asyncio
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.logger import get_logger

logger = get_logger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application configuration helpers.
    app_name: str = "SoloAPI"
    app_version: str = "0.1.0"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8000
    workers: int = 1

    # Application configuration helpers.
    db_path: str = Field(
        default="./api_gateway.db",
        description="SQLite database path relative to the backend directory.",
    )

    # Application configuration helpers.
    gateway_api_keys: str = Field(
        default="",
        description="Deprecated. Runtime requests are authenticated by database-backed API keys.",
    )
    require_auth: bool = False

    # Application configuration helpers.
    rate_limit_enabled: bool = True
    rate_limit_default: str = "60/minute"
    rate_limit_stream: str = "20/minute"

    # Application configuration helpers.
    failover_enabled: bool = True
    failover_max_attempts: int = 3
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_recovery_timeout: int = 60

    # Application configuration helpers.
    health_check_interval: int = 60
    health_check_timeout: int = 10
    model_health_check_interval: int = 300
    model_health_check_timeout: int = 30

    # Application configuration helpers.
    request_timeout: int = 120
    stream_timeout: int = 300

    # Granular timeouts (seconds) — see :mod:`app.core.timeouts`.
    upstream_connect_timeout: int = 10
    stream_idle_timeout: int = 300

    # Per-request retry budget — bounds the failover loop.
    max_provider_attempts: int = 4
    max_key_attempts_per_provider: int = 3

    # Connection pool reuse for upstream HTTP/1.1 / HTTP/2 calls.
    upstream_pool_max_connections: int = 200
    upstream_pool_max_keepalive: int = 50
    upstream_keepalive_expiry: int = 30

    # Application configuration helpers.
    log_level: str = "INFO"
    log_format: str = "json"
    log_request_body: bool = False

    # Application configuration helpers.
    cache_enabled: bool = False
    cache_ttl: int = 3600

    # Application configuration helpers.
    config_reload_interval: int = 60  # Application configuration helpers.

    @property
    def db_abs_path(self) -> Path:
        """db abs path helper."""
        p = Path(self.db_path)
        if p.is_absolute():
            return p
        return (Path(__file__).parent.parent.parent / self.db_path).resolve()

    @property
    def gateway_api_keys_set(self) -> set[str]:
        if not self.gateway_api_keys.strip():
            return set()
        return {k.strip() for k in self.gateway_api_keys.split(",") if k.strip()}


class DynamicSettings:
    """DynamicSettings implementation."""

    def __init__(self, reload_interval: int = 60):
        self._settings: Optional[Settings] = None
        self._last_loaded: float = 0
        self._reload_interval = reload_interval
        self._callbacks: dict[str, list[Callable[[Any, Any], None]]] = {}
        self._lock = asyncio.Lock()
        self._monitor_task: Optional[asyncio.Task] = None

    def get(self) -> Settings:
        """get helper."""
        now = time.time()
        if self._settings is None:
            self._settings = Settings()
            self._last_loaded = now
        elif self._reload_interval > 0 and now - self._last_loaded > self._reload_interval:
            # Application configuration helpers.
            try:
                self._settings = Settings()
                self._last_loaded = now
                logger.debug("config_reloaded")
            except Exception as e:
                logger.warning("config_reload_failed", error=str(e))
        return self._settings

    def get_current(self) -> Settings:
        """get current helper."""
        if self._settings is None:
            return self.get()
        return self._settings

    async def reload(self) -> None:
        """reload helper."""
        async with self._lock:
            old_settings = self._settings
            new_settings = Settings()

            # Application configuration helpers.
            if old_settings:
                self._trigger_callbacks(old_settings, new_settings)

            self._settings = new_settings
            self._last_loaded = time.time()
            logger.info("config_reloaded_manually")

    def on_change(
        self,
        field: str,
        callback: Callable[[Any, Any], None],
    ) -> None:
        """on change helper."""
        if field not in self._callbacks:
            self._callbacks[field] = []
        self._callbacks[field].append(callback)

    def _trigger_callbacks(self, old: Settings, new: Settings) -> None:
        """ trigger callbacks helper."""
        for field, callbacks in self._callbacks.items():
            try:
                old_value = getattr(old, field, None)
                new_value = getattr(new, field, None)
                if old_value != new_value:
                    for callback in callbacks:
                        try:
                            callback(new_value, old_value)
                        except Exception as e:
                            logger.warning(
                                "config_callback_failed",
                                field=field,
                                error=str(e),
                            )
            except Exception as e:
                logger.warning("config_callback_error", field=field, error=str(e))

    async def start_monitor(self) -> None:
        """start monitor helper."""
        if self._reload_interval <= 0 or self._monitor_task:
            return

        async def _monitor():
            while True:
                await asyncio.sleep(self._reload_interval)
                try:
                    async with self._lock:
                        old = self._settings
                        self._settings = Settings()
                        self._last_loaded = time.time()
                        if old:
                            self._trigger_callbacks(old, self._settings)
                        logger.debug("config_auto_reloaded")
                except Exception as e:
                    logger.warning("config_auto_reload_failed", error=str(e))

        self._monitor_task = asyncio.create_task(_monitor())
        logger.info("config_monitor_started", interval=self._reload_interval)

    async def stop_monitor(self) -> None:
        """stop monitor helper."""
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None
            logger.info("config_monitor_stopped")


# Application configuration helpers.

_dynamic_settings: Optional[DynamicSettings] = None


def get_dynamic_settings() -> DynamicSettings:
    """get dynamic settings helper."""
    global _dynamic_settings
    if _dynamic_settings is None:
        # Application configuration helpers.
        _dynamic_settings = DynamicSettings(
            reload_interval=get_settings().config_reload_interval
        )
    return _dynamic_settings


@lru_cache
def get_settings() -> Settings:
    """get settings helper."""
    return Settings()


# Application configuration helpers.

async def reload_config() -> None:
    """reload config helper."""
    await get_dynamic_settings().reload()


def on_config_change(field: str, callback: Callable[[Any, Any], None]) -> None:
    """on config change helper."""
    get_dynamic_settings().on_change(field, callback)


# Application configuration helpers.
if __name__ == "__main__":
    # Application configuration helpers.
    def on_rate_limit_change(new_val, old_val):
        print(f"Rate limit enabled changed: {old_val} -> {new_val}")

    on_config_change("rate_limit_enabled", on_rate_limit_change)
