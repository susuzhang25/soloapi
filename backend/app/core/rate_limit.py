"""
滑动窗口限流器（基于内存，单进程适用）
生产环境多进程场景可替换为 Redis 后端
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import Optional

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)


def _parse_rate(rate_str: str) -> tuple[int, int]:
    """
    解析 "60/minute" → (60, 60)
    解析 "100/hour"  → (100, 3600)
    """
    count_str, period_str = rate_str.split("/")
    count = int(count_str.strip())
    period_map = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
    period = period_map.get(period_str.strip().lower(), 60)
    return count, period


class SlidingWindowLimiter:
    """单键滑动窗口限流"""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self._limit = limit
        self._window = window_seconds
        self._windows: dict[str, deque] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def is_allowed(self, key: str) -> bool:
        async with self._lock:
            now = time.monotonic()
            window = self._windows[key]

            # 清除过期时间戳
            while window and window[0] <= now - self._window:
                window.popleft()

            if len(window) >= self._limit:
                return False

            window.append(now)
            return True

    async def remaining(self, key: str) -> int:
        async with self._lock:
            now = time.monotonic()
            window = self._windows[key]
            while window and window[0] <= now - self._window:
                window.popleft()
            return max(0, self._limit - len(window))


class RateLimitManager:
    """多策略限流管理器"""

    def __init__(self) -> None:
        settings = get_settings()
        default_limit, default_window = _parse_rate(settings.rate_limit_default)
        stream_limit, stream_window = _parse_rate(settings.rate_limit_stream)

        self._default = SlidingWindowLimiter(default_limit, default_window)
        self._stream = SlidingWindowLimiter(stream_limit, stream_window)
        # per-provider 限流：provider_id → limiter
        self._provider_limiters: dict[str, SlidingWindowLimiter] = {}

    async def check(
        self,
        key: str,
        is_stream: bool = False,
        provider_id: Optional[str] = None,
        rpm_limit: Optional[int] = None,
    ) -> None:
        """
        检查限流，超限时抛出 429
        :param key: 限流标识（IP 或 API Key）
        :param is_stream: 是否流式请求
        :param provider_id: 供应商 ID（可选，做供应商级限流）
        :param rpm_limit: 供应商配置的 RPM 限额
        """
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return

        limiter = self._stream if is_stream else self._default
        if not await limiter.is_allowed(key):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
            )

        # 供应商级限流
        if provider_id and rpm_limit:
            pl = self._provider_limiters.get(provider_id)
            if pl is None:
                pl = SlidingWindowLimiter(rpm_limit, 60)
                self._provider_limiters[provider_id] = pl
            if not await pl.is_allowed(provider_id):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Provider rate limit exceeded: {provider_id}",
                )


def get_client_key(request: Request) -> str:
    """从请求提取限流 key（优先使用 API Key，其次用 IP）"""
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
        # 截取前 16 字符避免泄露完整 key
        return f"apikey:{token[:16]}"
    # 从 X-Forwarded-For 或直接连接 IP
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return f"ip:{forwarded.split(',')[0].strip()}"
    if request.client:
        return f"ip:{request.client.host}"
    return "ip:unknown"


# 单例
_rate_limit_manager: Optional[RateLimitManager] = None


def get_rate_limit_manager() -> RateLimitManager:
    global _rate_limit_manager
    if _rate_limit_manager is None:
        _rate_limit_manager = RateLimitManager()
    return _rate_limit_manager
