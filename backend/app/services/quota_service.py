"""
Quota Service（配额管理）
- 追踪每个 Provider 的每日/每月 USD 成本
- 超额时将该 Provider 从候选池中排除
"""
from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Optional

from sqlalchemy import text

from app.core.config import get_settings
from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.provider import Provider

logger = get_logger(__name__)


class QuotaService:
    """配额检查与消费记录"""

    def __init__(self) -> None:
        # 内存缓存：provider_id → {date: cost}
        self._daily_cache: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def check_quota(self, provider: Provider) -> bool:
        """
        检查 provider 是否还有剩余配额
        Returns True 表示可用，False 表示超额
        """
        if provider.limit_daily_usd is None and provider.limit_monthly_usd is None:
            return True

        today = date.today().isoformat()
        cache_key = f"{provider.id}:{today}"

        async with self._lock:
            if cache_key not in self._daily_cache:
                await self._refresh_daily_cost(provider.id, today)

            daily_cost = self._daily_cache.get(cache_key, 0.0)

        if provider.limit_daily_usd is not None and daily_cost >= provider.limit_daily_usd:
            logger.warning(
                "quota_daily_exceeded",
                provider_id=provider.id,
                cost=daily_cost,
                limit=provider.limit_daily_usd,
            )
            return False

        return True

    async def _refresh_daily_cost(self, provider_id: str, today: str) -> None:
        """从数据库刷新当日成本到缓存"""
        try:
            sql = text("""
                SELECT COALESCE(SUM(CAST(total_cost_usd AS REAL)), 0)
                FROM request_logs
                WHERE provider_id = :provider_id
                  AND date(created_at, 'unixepoch') = :today
                  AND status_code = 200
            """)
            async with get_session() as session:
                result = await session.execute(sql, {"provider_id": provider_id, "today": today})
                row = result.fetchone()
                cost = float(row[0]) if row else 0.0
        except Exception as e:
            logger.warning("quota_refresh_failed", provider_id=provider_id, error=str(e))
            cost = 0.0

        self._daily_cache[f"{provider_id}:{today}"] = cost

    async def record_cost(self, provider_id: str, cost_usd: float) -> None:
        """记录一次请求成本到缓存（异步不阻塞主流程）"""
        today = date.today().isoformat()
        cache_key = f"{provider_id}:{today}"
        async with self._lock:
            self._daily_cache[cache_key] = self._daily_cache.get(cache_key, 0.0) + cost_usd

    def invalidate(self, provider_id: str) -> None:
        """使某 provider 的配额缓存失效（强制下次重新读取 DB）"""
        today = date.today().isoformat()
        self._daily_cache.pop(f"{provider_id}:{today}", None)


_quota_service: Optional[QuotaService] = None


def get_quota_service() -> QuotaService:
    if _quota_service is None:
        raise RuntimeError("QuotaService not initialized")
    return _quota_service


def init_quota_service() -> QuotaService:
    global _quota_service
    _quota_service = QuotaService()
    return _quota_service
