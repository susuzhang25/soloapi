"""
成本自动计算服务
- 从 model_pricing 表加载定价数据，缓存 5 分钟
- 提供同步 calculate() 方法，供路由层在记录日志前调用
"""
from __future__ import annotations

import time
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.provider import ModelPricing
from app.models.request_log import TokenUsage

logger = get_logger(__name__)

# 定价记录结构（来自 model_pricing 表）
_ZERO = "0.0000000001"


def _fmt(v: float) -> str:
    return str(Decimal(str(v)).quantize(Decimal(_ZERO), rounding=ROUND_HALF_UP))


class CostService:
    """
    从数据库读取模型定价，自动计算请求成本。

    定价表字段：
        model_name, input_price_per_million, output_price_per_million,
        cache_read_price_per_million, cache_creation_price_per_million
    """

    _CACHE_TTL = 300  # 5 分钟

    def __init__(self) -> None:
        # model_id → ModelPricing instance
        self._pricing: dict[str, ModelPricing] = {}
        self._loaded_at: float = 0.0

    async def refresh(self) -> None:
        """从 DB 重新加载定价"""
        try:
            async with get_session() as session:
                stmt = select(ModelPricing).where(ModelPricing.is_active == True)  # noqa: E712
                result = await session.exec(stmt)
                rows = result.all()
            self._pricing = {mp.model_id: mp for mp in rows}
            self._loaded_at = time.time()
            logger.debug("cost_pricing_refreshed", count=len(self._pricing))
        except Exception as e:
            logger.warning("cost_pricing_refresh_failed", error=str(e))

    async def _ensure_fresh(self) -> None:
        if time.time() - self._loaded_at > self._CACHE_TTL:
            await self.refresh()

    def calculate_sync(
        self,
        model: str,
        usage: TokenUsage,
        multiplier: float = 1.0,
    ) -> dict[str, str]:
        """
        同步计算成本（需提前调用 refresh 保证数据已加载）。
        未找到定价时全部返回 "0"。
        """
        pricing = self._pricing.get(model)
        if not pricing:
            for key in self._pricing:
                if model.startswith(key) or key.startswith(model.split("-")[0]):
                    pricing = self._pricing[key]
                    break

        if not pricing:
            return {
                "input_cost_usd": "0",
                "output_cost_usd": "0",
                "cache_read_cost_usd": "0",
                "cache_creation_cost_usd": "0",
                "total_cost_usd": "0",
            }

        inp_price = float(pricing.input_cost_per_million or 0)
        out_price = float(pricing.output_cost_per_million or 0)
        cr_price = float(pricing.cache_read_cost_per_million or 0)
        cc_price = float(pricing.cache_creation_cost_per_million or 0)

        inp_cost = usage.input_tokens / 1_000_000 * inp_price * multiplier
        out_cost = usage.output_tokens / 1_000_000 * out_price * multiplier
        cr_cost = usage.cache_read_tokens / 1_000_000 * cr_price * multiplier
        cc_cost = usage.cache_creation_tokens / 1_000_000 * cc_price * multiplier
        total = inp_cost + out_cost + cr_cost + cc_cost

        return {
            "input_cost_usd": _fmt(inp_cost),
            "output_cost_usd": _fmt(out_cost),
            "cache_read_cost_usd": _fmt(cr_cost),
            "cache_creation_cost_usd": _fmt(cc_cost),
            "total_cost_usd": _fmt(total),
        }

    async def calculate(
        self,
        model: str,
        usage: TokenUsage,
        multiplier: float = 1.0,
    ) -> dict[str, str]:
        """异步计算成本（自动刷新缓存）"""
        await self._ensure_fresh()
        return self.calculate_sync(model, usage, multiplier)


# ── 单例 ──────────────────────────────────────────────────────────────────────

_cost_service: Optional[CostService] = None


def get_cost_service() -> CostService:
    if _cost_service is None:
        raise RuntimeError("CostService not initialized. Call init_cost_service() first.")
    return _cost_service


async def init_cost_service() -> CostService:
    global _cost_service
    _cost_service = CostService()
    await _cost_service.refresh()
    logger.info("cost_service_initialized", models=len(_cost_service._pricing))
    return _cost_service
