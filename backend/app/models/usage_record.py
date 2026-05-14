"""
用量记录相关模型（对应 usage_daily_rollups 表）
"""
from __future__ import annotations

import time
from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy import UniqueConstraint
from sqlmodel import SQLModel as _SQLModel, Field as _Field


# ── 数据库表模型 ────────────────────────────────────────────────────────────────

class UsageDailyRollup(_SQLModel, table=True):
    """每小时/天用量汇总，对应 usage_daily_rollups 表"""
    __tablename__ = "usage_daily_rollups"
    __table_args__ = (
        UniqueConstraint("date", "hour", "provider_id", "model", name="uq_rollup"),
    )

    id: Optional[int] = _Field(default=None, primary_key=True)
    date: str                       # YYYY-MM-DD
    hour: Optional[int] = None      # 0-23，NULL 表示全天汇总
    provider_id: Optional[str] = None
    api_key_id: Optional[str] = None
    model: Optional[str] = None
    app_type: Optional[str] = None

    request_count: int = 0
    success_count: int = 0
    failure_count: int = 0

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0

    total_cost_usd: str = "0"

    avg_latency_ms: int = 0
    min_latency_ms: Optional[int] = None
    max_latency_ms: Optional[int] = None

    created_at: int = _Field(default_factory=lambda: int(time.time()))


# ── Pydantic Schema（API 响应） ────────────────────────────────────────────────

class UsageRecord(BaseModel):
    """单次用量记录（从 request_logs 聚合）"""
    provider_id: str
    model: str
    app_type: str
    date: str  # YYYY-MM-DD
    hour: Optional[int] = None

    total_requests: int = 0
    success_requests: int = 0
    error_requests: int = 0

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0

    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0


class DailyRollup(BaseModel):
    """每日汇总"""
    date: str
    provider_id: str
    model: str
    app_type: str

    total_requests: int = 0
    success_count: int = 0
    error_count: int = 0

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cache_read_tokens: int = 0

    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0

    updated_at: Optional[int] = None


class UsageSummary(BaseModel):
    """用量摘要（管理 API 返回）"""
    period: str  # "today" | "7d" | "30d"
    total_requests: int = 0
    success_rate: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    top_providers: list[dict] = Field(default_factory=list)
    top_models: list[dict] = Field(default_factory=list)
