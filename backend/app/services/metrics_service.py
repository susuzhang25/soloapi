"""Metrics Service module."""
from __future__ import annotations

import asyncio
import time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

from sqlalchemy import text

from app.core.config import get_settings
from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.request_log import RequestLog, RequestLogCreate, TokenUsage

logger = get_logger(__name__)


def _calc_cost(
    usage: TokenUsage,
    input_per_million: float,
    output_per_million: float,
    cache_read_per_million: float = 0.0,
    cache_creation_per_million: float = 0.0,
    multiplier: float = 1.0,
) -> dict[str, str]:
    """ calc cost helper."""
    def _fmt(v: float) -> str:
        return str(Decimal(str(v)).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP))

    input_cost = usage.input_tokens / 1_000_000 * input_per_million * multiplier
    output_cost = usage.output_tokens / 1_000_000 * output_per_million * multiplier
    cache_read_cost = usage.cache_read_tokens / 1_000_000 * cache_read_per_million * multiplier
    cache_creation_cost = usage.cache_creation_tokens / 1_000_000 * cache_creation_per_million * multiplier
    total = input_cost + output_cost + cache_read_cost + cache_creation_cost

    return {
        "input_cost_usd": _fmt(input_cost),
        "output_cost_usd": _fmt(output_cost),
        "cache_read_cost_usd": _fmt(cache_read_cost),
        "cache_creation_cost_usd": _fmt(cache_creation_cost),
        "total_cost_usd": _fmt(total),
    }


class MetricsService:
    """MetricsService implementation."""

    # Cap the in-memory queue so a slow database can't blow up the process.
    # Records dropped under back-pressure are logged so it's visible.
    _MAX_QUEUE_SIZE = 10_000

    def __init__(self) -> None:
        self._queue: asyncio.Queue[RequestLogCreate] = asyncio.Queue(
            maxsize=self._MAX_QUEUE_SIZE
        )
        self._dropped = 0
        self._writer_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        """start helper."""
        self._writer_task = asyncio.create_task(self._writer_loop())
        logger.info("metrics_service_started")

    async def stop(self) -> None:
        if self._writer_task:
            self._writer_task.cancel()
            try:
                await self._writer_task
            except asyncio.CancelledError:
                pass
        # Internal implementation note.
        await self._flush()

    async def _writer_loop(self) -> None:
        while True:
            await asyncio.sleep(1)
            await self._flush()

    async def _flush(self) -> None:
        if self._queue.empty():
            return
        records: list[RequestLogCreate] = []
        while not self._queue.empty():
            try:
                records.append(self._queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        if not records:
            return

        try:
            async with get_session() as session:
                for r in records:
                    log = RequestLog(
                        request_id=r.request_id,
                        provider_id=r.provider_id,
                        endpoint_id=r.endpoint_id,
                        api_key_id=r.api_key_id,
                        user_id=r.user_id,
                        app_type=r.app_type,
                        model=r.model,
                        request_model=r.request_model,
                        input_tokens=r.input_tokens,
                        output_tokens=r.output_tokens,
                        cache_read_tokens=r.cache_read_tokens,
                        cache_creation_tokens=r.cache_creation_tokens,
                        input_cost_usd=r.input_cost_usd,
                        output_cost_usd=r.output_cost_usd,
                        cache_read_cost_usd=r.cache_read_cost_usd,
                        cache_creation_cost_usd=r.cache_creation_cost_usd,
                        total_cost_usd=r.total_cost_usd,
                        cost_multiplier=r.cost_multiplier,
                        latency_ms=r.latency_ms,
                        first_token_ms=r.first_token_ms,
                        status_code=r.status_code,
                        error_message=r.error_message,
                        error_type=r.error_type,
                        is_streaming=r.is_streaming,
                        client_ip=r.client_ip,
                        session_id=r.session_id,
                    )
                    session.add(log)
                await session.commit()
        except Exception as e:
            logger.error("metrics_flush_failed", error=str(e), count=len(records))

    def record(self, log: RequestLogCreate) -> None:
        """record helper."""
        try:
            self._queue.put_nowait(log)
        except asyncio.QueueFull:
            self._dropped += 1
            # Throttle the warning — every 100 drops is enough signal that
            # something is wrong without flooding the log.
            if self._dropped == 1 or self._dropped % 100 == 0:
                logger.warning(
                    "metrics_queue_full",
                    request_id=log.request_id,
                    total_dropped=self._dropped,
                )

    # Internal implementation note.

    async def get_stats(
        self,
        start_ts: Optional[int] = None,
        end_ts: Optional[int] = None,
        provider_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> dict[str, Any]:
        conditions = ["1=1"]
        params: dict[str, Any] = {}
        if start_ts:
            conditions.append("created_at >= :start_ts")
            params["start_ts"] = start_ts
        if end_ts:
            conditions.append("created_at <= :end_ts")
            params["end_ts"] = end_ts
        if provider_id:
            conditions.append("provider_id = :provider_id")
            params["provider_id"] = provider_id
        if user_id:
            conditions.append("user_id = :user_id")
            params["user_id"] = user_id

        query = f"""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) as success,
                SUM(input_tokens) as input_tokens,
                SUM(output_tokens) as output_tokens,
                AVG(latency_ms) as avg_latency,
                SUM(CAST(total_cost_usd AS REAL)) as total_cost
            FROM request_logs WHERE {' AND '.join(conditions)}
        """

        async with get_session() as session:
            result = await session.execute(text(query), params)
            row = result.fetchone()

        if not row:
            return {}

        total = row[0] or 0
        success = row[1] or 0
        return {
            "total_requests": total,
            "success_count": success,
            "error_count": total - success,
            "success_rate": round(success / total * 100, 2) if total else 0,
            "total_input_tokens": row[2] or 0,
            "total_output_tokens": row[3] or 0,
            "avg_latency_ms": round(row[4] or 0, 1),
            "total_cost_usd": round(row[5] or 0, 6),
        }


_metrics_service: Optional[MetricsService] = None


def get_metrics_service() -> MetricsService:
    if _metrics_service is None:
        raise RuntimeError("MetricsService not initialized")
    return _metrics_service


async def init_metrics_service() -> MetricsService:
    global _metrics_service
    _metrics_service = MetricsService()
    await _metrics_service.start()
    return _metrics_service
