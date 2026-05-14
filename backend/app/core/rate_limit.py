"""Rate Limit module."""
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
    """ parse rate helper."""
    count_str, period_str = rate_str.split("/")
    count = int(count_str.strip())
    period_map = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
    period = period_map.get(period_str.strip().lower(), 60)
    return count, period


class SlidingWindowLimiter:
    """SlidingWindowLimiter implementation."""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self._limit = limit
        self._window = window_seconds
        self._windows: dict[str, deque] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def is_allowed(self, key: str) -> bool:
        async with self._lock:
            now = time.monotonic()
            window = self._windows[key]

            # Internal implementation note.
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
    """RateLimitManager implementation."""

    def __init__(self) -> None:
        settings = get_settings()
        default_limit, default_window = _parse_rate(settings.rate_limit_default)
        stream_limit, stream_window = _parse_rate(settings.rate_limit_stream)

        self._default = SlidingWindowLimiter(default_limit, default_window)
        self._stream = SlidingWindowLimiter(stream_limit, stream_window)
        # Internal implementation note.
        self._provider_limiters: dict[str, SlidingWindowLimiter] = {}

    async def check(
        self,
        key: str,
        is_stream: bool = False,
        provider_id: Optional[str] = None,
        rpm_limit: Optional[int] = None,
    ) -> None:
        """check helper."""
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return

        limiter = self._stream if is_stream else self._default
        if not await limiter.is_allowed(key):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
            )

        # Internal implementation note.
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
    """get client key helper."""
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
        # Internal implementation note.
        return f"apikey:{token[:16]}"
    # Internal implementation note.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return f"ip:{forwarded.split(',')[0].strip()}"
    if request.client:
        return f"ip:{request.client.host}"
    return "ip:unknown"


# Internal implementation note.
_rate_limit_manager: Optional[RateLimitManager] = None


def get_rate_limit_manager() -> RateLimitManager:
    global _rate_limit_manager
    if _rate_limit_manager is None:
        _rate_limit_manager = RateLimitManager()
    return _rate_limit_manager
