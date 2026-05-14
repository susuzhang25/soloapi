"""Rollup Service module."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text

from app.core.logger import get_logger
from app.db.engine import get_session

logger = get_logger(__name__)

_ROLLUP_SQL = """
    INSERT OR REPLACE INTO usage_daily_rollups
        (date, hour, provider_id, model, app_type,
         request_count, success_count, failure_count,
         input_tokens, output_tokens,
         cache_read_tokens, cache_creation_tokens,
         total_cost_usd,
         avg_latency_ms, min_latency_ms, max_latency_ms,
         created_at)
    SELECT
        :date        AS date,
        :hour        AS hour,
        provider_id,
        model,
        app_type,
        COUNT(*)                                                             AS request_count,
        SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END)                  AS success_count,
        SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END)                 AS failure_count,
        COALESCE(SUM(input_tokens), 0)                                       AS input_tokens,
        COALESCE(SUM(output_tokens), 0)                                      AS output_tokens,
        COALESCE(SUM(cache_read_tokens), 0)                                  AS cache_read_tokens,
        COALESCE(SUM(cache_creation_tokens), 0)                              AS cache_creation_tokens,
        CAST(COALESCE(SUM(CAST(total_cost_usd AS REAL)), 0) AS TEXT)         AS total_cost_usd,
        CAST(COALESCE(AVG(latency_ms), 0) AS INTEGER)                        AS avg_latency_ms,
        MIN(latency_ms)                                                      AS min_latency_ms,
        MAX(latency_ms)                                                      AS max_latency_ms,
        :created_at                                                          AS created_at
    FROM request_logs
    WHERE created_at >= :start_ts AND created_at < :end_ts
    GROUP BY provider_id, model, app_type
"""


async def rollup_hour(date_str: str, hour: int) -> int:
    """rollup hour helper."""
    dt = datetime.strptime(f"{date_str} {hour:02d}:00:00", "%Y-%m-%d %H:%M:%S")
    dt = dt.replace(tzinfo=timezone.utc)
    start_ts = int(dt.timestamp())
    end_ts = start_ts + 3600

    try:
        async with get_session() as session:
            result = await session.execute(
                text(_ROLLUP_SQL),
                {
                    "date": date_str,
                    "hour": hour,
                    "start_ts": start_ts,
                    "end_ts": end_ts,
                    "created_at": int(time.time()),
                },
            )
            await session.commit()
            count = result.rowcount
        logger.info("rollup_completed", date=date_str, hour=hour, rows=count)
        return count
    except Exception as e:
        logger.error("rollup_failed", date=date_str, hour=hour, error=str(e))
        return 0


async def rollup_day(date_str: str) -> int:
    """rollup day helper."""
    total = 0
    for h in range(24):
        total += await rollup_hour(date_str, h)
    return total


async def run_rollup_loop() -> None:
    """run rollup loop helper."""
    logger.info("rollup_service_started")

    # Internal implementation note.
    now_ts = time.time()
    prev_hour_ts = (int(now_ts) // 3600) * 3600 - 3600
    prev = datetime.fromtimestamp(prev_hour_ts, tz=timezone.utc)
    await rollup_hour(prev.strftime("%Y-%m-%d"), prev.hour)

    while True:
        # Internal implementation note.
        now_ts = time.time()
        next_hour_ts = (int(now_ts) // 3600 + 1) * 3600
        sleep_secs = next_hour_ts - now_ts
        await asyncio.sleep(sleep_secs)

        # Internal implementation note.
        target_ts = next_hour_ts - 3600
        target = datetime.fromtimestamp(target_ts, tz=timezone.utc)
        await rollup_hour(target.strftime("%Y-%m-%d"), target.hour)
