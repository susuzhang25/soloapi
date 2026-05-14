"""
Provider SQLModel 模型（表定义 + API Schema）

DB 表：providers, provider_endpoints, model_pricing
"""
from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Optional

from sqlalchemy import Column
from sqlalchemy.types import JSON
from sqlmodel import Field, SQLModel


# ── Enums ─────────────────────────────────────────────────────────────────────

class ProviderType(str, Enum):
    openai = "openai"
    openai_compatible = "openai_compatible"
    anthropic = "anthropic"
    gemini = "gemini"
    azure = "azure"
    custom = "custom"


class AppType(str, Enum):
    claude = "claude"
    codex = "codex"
    gemini = "gemini"
    generic = "generic"


class ProviderCategory(str, Enum):
    official = "official"
    third_party = "third_party"
    cn_official = "cn_official"
    custom = "custom"


class ProviderStatus(str, Enum):
    healthy = "healthy"
    degraded = "degraded"
    unhealthy = "unhealthy"
    unknown = "unknown"


# ── 数据库表模型 ────────────────────────────────────────────────────────────────

class Provider(SQLModel, table=True):
    """供应商配置，对应 providers 表"""
    __tablename__ = "providers"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    name: str
    provider_type: Optional[str] = None
    app_type: str = "generic"

    # 认证
    api_key: Optional[str] = None
    api_key_header: str = "Authorization"
    base_url: Optional[str] = None

    # 模型 — JSON 类型（SQLite 存 TEXT，PostgreSQL 存 JSONB）
    default_model: Optional[str] = None
    supported_models: Optional[list] = Field(default=None, sa_column=Column(JSON))

    # 业务
    category: Optional[str] = None
    website_url: Optional[str] = None
    icon: Optional[str] = None
    icon_color: Optional[str] = None

    # 成本限制（存为 TEXT 保留精度）
    cost_multiplier: str = "1.0"
    limit_daily_usd: Optional[str] = None
    limit_monthly_usd: Optional[str] = None
    limit_requests_per_minute: Optional[int] = None
    limit_tokens_per_minute: Optional[int] = None

    # 状态
    is_enabled: bool = True
    is_current: bool = False
    in_failover_queue: bool = False
    priority: int = 0
    sort_index: Optional[int] = None

    # 扩展 JSON 配置
    config: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    headers: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    params: Optional[dict] = Field(default=None, sa_column=Column(JSON))

    notes: Optional[str] = None
    created_at: int = Field(default_factory=lambda: int(time.time()))
    updated_at: int = Field(default_factory=lambda: int(time.time()))

    @property
    def supported_models_list(self) -> list[str]:
        return self.supported_models or []

    @property
    def cost_multiplier_float(self) -> float:
        try:
            return float(self.cost_multiplier)
        except (TypeError, ValueError):
            return 1.0


class ProviderEndpoint(SQLModel, table=True):
    """供应商端点，对应 provider_endpoints 表"""
    __tablename__ = "provider_endpoints"

    id: Optional[int] = Field(default=None, primary_key=True)
    provider_id: str = Field(foreign_key="providers.id")
    app_type: str
    name: Optional[str] = None
    url: str
    region: Optional[str] = None
    model: Optional[str] = None
    is_official: bool = True
    is_enabled: bool = True
    weight: int = 100
    added_at: int = Field(default_factory=lambda: int(time.time()))


class ModelPricing(SQLModel, table=True):
    """模型定价，对应 model_pricing 表"""
    __tablename__ = "model_pricing"

    id: str = Field(primary_key=True)  # provider_id:model_id
    provider_id: str = Field(foreign_key="providers.id")
    model_id: str
    display_name: str

    input_cost_per_million: str = "0"
    output_cost_per_million: str = "0"
    cache_read_cost_per_million: str = "0"
    cache_creation_cost_per_million: str = "0"

    context_length: Optional[int] = None
    max_output_tokens: Optional[int] = None
    supports_streaming: bool = True
    supports_vision: bool = False
    supports_function_calling: bool = False
    supports_json_mode: bool = False

    is_active: bool = True
    updated_at: int = Field(default_factory=lambda: int(time.time()))

    @property
    def input_cost(self) -> float:
        return float(self.input_cost_per_million)

    @property
    def output_cost(self) -> float:
        return float(self.output_cost_per_million)


# ── API 请求 / 响应 Schema ──────────────────────────────────────────────────────

class ProviderCreate(SQLModel):
    name: str
    provider_type: ProviderType
    app_type: AppType = AppType.generic
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    default_model: Optional[str] = None
    supported_models: list[str] = Field(default_factory=list)
    category: Optional[ProviderCategory] = None
    priority: int = 0
    config: dict[str, Any] = Field(default_factory=dict)


class ProviderUpdate(SQLModel):
    name: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    default_model: Optional[str] = None
    supported_models: Optional[list[str]] = None
    is_enabled: Optional[bool] = None
    priority: Optional[int] = None
    cost_multiplier: Optional[float] = None
    limit_daily_usd: Optional[float] = None
    limit_monthly_usd: Optional[float] = None
    in_failover_queue: Optional[bool] = None
    config: Optional[dict[str, Any]] = None
