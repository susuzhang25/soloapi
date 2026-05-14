"""
全局配置，使用 pydantic-settings 从环境变量 / .env 文件读取
支持热更新
"""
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

    # ── 服务配置 ──────────────────────────────────────────────────────────────
    app_name: str = "SoloAPI"
    app_version: str = "0.1.0"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8000
    workers: int = 1

    # ── 数据库 ─────────────────────────────────────────────────────────────────
    db_path: str = Field(
        default="./api_gateway.db",
        description="SQLite 数据库路径（相对于 backend/ 目录）",
    )

    # ── 安全 ───────────────────────────────────────────────────────────────────
    gateway_api_keys: str = Field(
        default="",
        description="允许访问网关的 API Key 列表，逗号分隔字符串",
    )
    require_auth: bool = False

    # ── 限流 ───────────────────────────────────────────────────────────────────
    rate_limit_enabled: bool = True
    rate_limit_default: str = "60/minute"
    rate_limit_stream: str = "20/minute"

    # ── 故障转移 ───────────────────────────────────────────────────────────────
    failover_enabled: bool = True
    failover_max_attempts: int = 3
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_recovery_timeout: int = 60

    # ── 健康检查 ───────────────────────────────────────────────────────────────
    health_check_interval: int = 60
    health_check_timeout: int = 10
    model_health_check_interval: int = 300
    model_health_check_timeout: int = 30

    # ── 请求超时 ───────────────────────────────────────────────────────────────
    request_timeout: int = 120
    stream_timeout: int = 300

    # ── 日志 ───────────────────────────────────────────────────────────────────
    log_level: str = "INFO"
    log_format: str = "json"
    log_request_body: bool = False

    # ── 缓存 ───────────────────────────────────────────────────────────────────
    cache_enabled: bool = False
    cache_ttl: int = 3600

    # ── 热更新配置 ─────────────────────────────────────────────────────────────
    config_reload_interval: int = 60  # 秒，0 表示不自动刷新

    @property
    def db_abs_path(self) -> Path:
        """返回绝对路径"""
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
    """
    动态配置管理器 - 支持热更新

    用法：
        settings = get_dynamic_settings()
        current_value = settings.get().some_field

        # 注册回调
        settings.on_change("rate_limit_enabled", lambda new, old: print(f"changed: {old} -> {new}"))
    """

    def __init__(self, reload_interval: int = 60):
        self._settings: Optional[Settings] = None
        self._last_loaded: float = 0
        self._reload_interval = reload_interval
        self._callbacks: dict[str, list[Callable[[Any, Any], None]]] = {}
        self._lock = asyncio.Lock()
        self._monitor_task: Optional[asyncio.Task] = None

    def get(self) -> Settings:
        """获取当前配置（自动检查刷新）"""
        now = time.time()
        if self._settings is None:
            self._settings = Settings()
            self._last_loaded = now
        elif self._reload_interval > 0 and now - self._last_loaded > self._reload_interval:
            # 触发刷新
            try:
                self._settings = Settings()
                self._last_loaded = now
                logger.debug("config_reloaded")
            except Exception as e:
                logger.warning("config_reload_failed", error=str(e))
        return self._settings

    def get_current(self) -> Settings:
        """获取当前配置（不触发刷新）"""
        if self._settings is None:
            return self.get()
        return self._settings

    async def reload(self) -> None:
        """强制重新加载配置"""
        async with self._lock:
            old_settings = self._settings
            new_settings = Settings()

            # 触发变更回调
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
        """
        注册配置变更回调

        Args:
            field: 字段名，如 "rate_limit_enabled"
            callback: 回调函数，接收 (new_value, old_value)
        """
        if field not in self._callbacks:
            self._callbacks[field] = []
        self._callbacks[field].append(callback)

    def _trigger_callbacks(self, old: Settings, new: Settings) -> None:
        """触发变更回调"""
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
        """启动配置监控（自动刷新）"""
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
        """停止配置监控"""
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None
            logger.info("config_monitor_stopped")


# ── 全局实例 ─────────────────────────────────────────────────────────────────

_dynamic_settings: Optional[DynamicSettings] = None


def get_dynamic_settings() -> DynamicSettings:
    """获取动态配置管理器"""
    global _dynamic_settings
    if _dynamic_settings is None:
        # 从当前配置读取刷新间隔
        _dynamic_settings = DynamicSettings(
            reload_interval=get_settings().config_reload_interval
        )
    return _dynamic_settings


@lru_cache
def get_settings() -> Settings:
    """获取静态配置（向后兼容）"""
    return Settings()


# ── 便捷函数 ─────────────────────────────────────────────────────────────────

async def reload_config() -> None:
    """强制重新加载配置"""
    await get_dynamic_settings().reload()


def on_config_change(field: str, callback: Callable[[Any, Any], None]) -> None:
    """注册配置变更回调"""
    get_dynamic_settings().on_change(field, callback)


# 示例用法
if __name__ == "__main__":
    # 注册回调示例
    def on_rate_limit_change(new_val, old_val):
        print(f"Rate limit enabled changed: {old_val} -> {new_val}")

    on_config_change("rate_limit_enabled", on_rate_limit_change)

