"""Provider-level spend quota enforcement.

The runtime path checks whether a given ``provider_id`` has already burnt its
configured daily / monthly USD budget before sending the request. Costs are
tracked in-memory with a 60-second refresh window backed by ``request_logs``.

Limit values are passed in directly from :class:`app.services.model_pool.ProviderEndpoint`,
so the hot path avoids a DB round-trip per request.
"""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import text

from app.core.logger import get_logger
from app.db.engine import get_session

logger = get_logger(__name__)

_REFRESH_INTERVAL_SECONDS = 60.0


def _to_decimal(value: Optional[str]) -> Optional[Decimal]:
    if value in (None, "", "0", "0.0"):
        # Treat 0 / blank as "no limit" — admin UIs use empty inputs to clear.
        return None if value in (None, "") else Decimal(value)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


class QuotaService:
    """In-memory daily / monthly spend tracker per provider."""

    def __init__(self) -> None:
        # ``provider_id -> (daily_usd, monthly_usd, refreshed_at_monotonic)``
        self._cache: dict[str, tuple[Decimal, Decimal, float]] = {}
        self._lock = asyncio.Lock()

    async def is_allowed(
        self,
        provider_id: str,
        *,
        daily_limit: Optional[str] = None,
        monthly_limit: Optional[str] = None,
    ) -> bool:
        """Return True when ``provider_id`` is within its configured limits.

        Providers without any configured limit pass through immediately.
        """
        d_limit = _to_decimal(daily_limit)
        m_limit = _to_decimal(monthly_limit)
        if d_limit is None and m_limit is None:
            return True

        daily_cost, monthly_cost = await self._costs(provider_id)

        if d_limit is not None and daily_cost >= d_limit:
            logger.warning(
                "quota_daily_exceeded",
                provider_id=provider_id, cost=str(daily_cost), limit=str(d_limit),
            )
            return False
        if m_limit is not None and monthly_cost >= m_limit:
            logger.warning(
                "quota_monthly_exceeded",
                provider_id=provider_id, cost=str(monthly_cost), limit=str(m_limit),
            )
            return False
        return True

    async def add_cost(self, provider_id: str, cost_usd: str) -> None:
        """Increment the in-memory daily + monthly counters after a success."""
        amount = _to_decimal(cost_usd)
        if amount is None or amount <= 0:
            return
        async with self._lock:
            entry = self._cache.get(provider_id)
            if entry is None:
                # We don't know the baseline yet — let the next ``_costs`` call
                # populate it from the database.
                return
            daily, monthly, ts = entry
            self._cache[provider_id] = (daily + amount, monthly + amount, ts)

    def invalidate(self, provider_id: Optional[str] = None) -> None:
        if provider_id is None:
            self._cache.clear()
        else:
            self._cache.pop(provider_id, None)

    # ── Internal ─────────────────────────────────────────────────────────────

    async def _costs(self, provider_id: str) -> tuple[Decimal, Decimal]:
        async with self._lock:
            entry = self._cache.get(provider_id)
            now = time.monotonic()
            if entry is not None and now - entry[2] < _REFRESH_INTERVAL_SECONDS:
                return entry[0], entry[1]

        daily, monthly = await self._fetch_costs(provider_id)
        async with self._lock:
            self._cache[provider_id] = (daily, monthly, time.monotonic())
        return daily, monthly

    @staticmethod
    async def _fetch_costs(provider_id: str) -> tuple[Decimal, Decimal]:
        today = date.today().isoformat()
        month_start_dt = datetime.now(timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0,
        )
        month_start_ts = int(month_start_dt.timestamp())

        try:
            async with get_session() as session:
                row = (await session.execute(
                    text(
                        "SELECT "
                        "  COALESCE(SUM(CASE WHEN date(created_at, 'unixepoch') = :today "
                        "                    THEN CAST(total_cost_usd AS REAL) ELSE 0 END), 0) AS daily, "
                        "  COALESCE(SUM(CASE WHEN created_at >= :month_start "
                        "                    THEN CAST(total_cost_usd AS REAL) ELSE 0 END), 0) AS monthly "
                        "FROM request_logs "
                        "WHERE provider_id = :provider_id AND status_code = 200"
                    ),
                    {"provider_id": provider_id, "today": today, "month_start": month_start_ts},
                )).fetchone()
            if not row:
                return Decimal("0"), Decimal("0")
            return Decimal(str(row[0])), Decimal(str(row[1]))
        except Exception as exc:
            logger.warning("quota_fetch_failed", provider_id=provider_id, error=str(exc))
            return Decimal("0"), Decimal("0")


_quota_service: Optional[QuotaService] = None


def get_quota_service() -> QuotaService:
    if _quota_service is None:
        raise RuntimeError("QuotaService not initialized")
    return _quota_service


def init_quota_service() -> QuotaService:
    global _quota_service
    _quota_service = QuotaService()
    return _quota_service
