"""
故障转移与熔断器 (Failover + Circuit Breaker)

Circuit Breaker 状态机：
  CLOSED  → 正常调用
  OPEN    → 熔断，拒绝请求，等待恢复超时
  HALF_OPEN → 恢复探测，允许一次试探性请求
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreaker:
    provider_id: str
    failure_threshold: int = 5
    recovery_timeout: int = 60  # 秒

    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    last_failure_time: float = 0.0
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    async def record_success(self) -> None:
        async with self._lock:
            self.consecutive_failures = 0
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.CLOSED
                logger.info(
                    "circuit_breaker_closed",
                    provider_id=self.provider_id,
                )

    async def record_failure(self) -> None:
        async with self._lock:
            self.consecutive_failures += 1
            self.last_failure_time = time.monotonic()

            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.OPEN
                logger.warning(
                    "circuit_breaker_reopened",
                    provider_id=self.provider_id,
                )
            elif (
                self.state == CircuitState.CLOSED
                and self.consecutive_failures >= self.failure_threshold
            ):
                self.state = CircuitState.OPEN
                logger.warning(
                    "circuit_breaker_opened",
                    provider_id=self.provider_id,
                    consecutive_failures=self.consecutive_failures,
                )

    def is_available(self) -> bool:
        """检查是否可以发送请求"""
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            elapsed = time.monotonic() - self.last_failure_time
            if elapsed >= self.recovery_timeout:
                self.state = CircuitState.HALF_OPEN
                logger.info(
                    "circuit_breaker_half_open",
                    provider_id=self.provider_id,
                )
                return True
            return False
        # HALF_OPEN: 允许一次探测
        return True


class FailoverManager:
    """
    管理所有 Provider 的熔断器，提供故障转移逻辑
    """

    def __init__(self) -> None:
        settings = get_settings()
        self._threshold = settings.circuit_breaker_failure_threshold
        self._recovery = settings.circuit_breaker_recovery_timeout
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = asyncio.Lock()

    def _get_breaker(self, provider_id: str) -> CircuitBreaker:
        if provider_id not in self._breakers:
            self._breakers[provider_id] = CircuitBreaker(
                provider_id=provider_id,
                failure_threshold=self._threshold,
                recovery_timeout=self._recovery,
            )
        return self._breakers[provider_id]

    def is_available(self, provider_id: str) -> bool:
        return self._get_breaker(provider_id).is_available()

    async def record_success(self, provider_id: str) -> None:
        await self._get_breaker(provider_id).record_success()

    async def record_failure(self, provider_id: str) -> None:
        await self._get_breaker(provider_id).record_failure()

    def get_state(self, provider_id: str) -> CircuitState:
        return self._get_breaker(provider_id).state

    def get_all_states(self) -> dict[str, str]:
        return {pid: cb.state.value for pid, cb in self._breakers.items()}

    def filter_available(self, provider_ids: list[str]) -> list[str]:
        """过滤掉熔断的 provider"""
        return [pid for pid in provider_ids if self.is_available(pid)]

    def reset(self, provider_id: str | None = None) -> list[str]:
        """重置断路器；不传 provider_id 则重置全部"""
        if provider_id:
            targets = [provider_id]
        else:
            targets = list(self._breakers.keys())
        for pid in targets:
            if pid in self._breakers:
                cb = self._breakers[pid]
                cb.state = CircuitState.CLOSED
                cb.consecutive_failures = 0
                cb.last_failure_time = 0.0
        return targets


# 单例
_failover_manager: Optional[FailoverManager] = None


def get_failover_manager() -> FailoverManager:
    global _failover_manager
    if _failover_manager is None:
        _failover_manager = FailoverManager()
    return _failover_manager
