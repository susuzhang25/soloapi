"""
后台健康检查任务，定期 ping 每个启用的 Provider
"""
from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

import httpx

from app.core.config import get_settings
from app.core.logger import get_logger

if TYPE_CHECKING:
    from app.services.provider_pool import ProviderPool

logger = get_logger(__name__)


async def _check_provider(provider_id: str, base_url: str, api_key: str, timeout: int) -> bool:
    """
    发送轻量 OPTIONS / HEAD 请求验证端点可达性
    大多数 LLM 端点不支持 HEAD，使用 GET 检查 /v1/models 或根路径
    """
    probe_urls = [
        f"{base_url.rstrip('/')}/v1/models",
        f"{base_url.rstrip('/')}/models",
        base_url.rstrip("/"),
    ]
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async with httpx.AsyncClient(timeout=timeout) as client:
        for url in probe_urls:
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code < 500:
                    return True
            except Exception:
                continue
    return False


async def run_health_checks(pool: "ProviderPool") -> None:
    """定期健康检查循环"""
    settings = get_settings()
    interval = settings.health_check_interval
    timeout = settings.health_check_timeout

    logger.info("health_check_started", interval=interval)

    while True:
        await asyncio.sleep(interval)

        providers = await pool.get_all_providers()
        tasks = []
        for p in providers:
            if not p.is_enabled or not p.base_url:
                continue
            tasks.append(
                _probe_and_update(
                    pool=pool,
                    provider_id=p.id,
                    base_url=p.base_url,
                    api_key=p.api_key or "",
                    timeout=timeout,
                )
            )

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


async def _probe_and_update(
    pool: "ProviderPool",
    provider_id: str,
    base_url: str,
    api_key: str,
    timeout: int,
) -> None:
    start = time.monotonic()
    success = False
    try:
        success = await _check_provider(provider_id, base_url, api_key, timeout)
    except Exception as e:
        logger.warning("health_check_error", provider_id=provider_id, error=str(e))

    elapsed_ms = int((time.monotonic() - start) * 1000)
    await pool.update_health(provider_id, success=success, response_time_ms=elapsed_ms)

    logger.debug(
        "health_check_result",
        provider_id=provider_id,
        success=success,
        latency_ms=elapsed_ms,
    )
