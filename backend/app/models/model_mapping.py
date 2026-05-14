"""
ModelMapping SQLModel 模型（表定义 + API Schema）

DB 表：model_mappings
统一平台模型名 → 供应商实际模型名
客户端发 "gpt-4o" → 路由到阿里云时映射为 "qwen-plus"
"""
from __future__ import annotations

import time
from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


# ── 数据库表模型 ────────────────────────────────────────────────

class ModelMapping(SQLModel, table=True):
    """模型映射，对应 model_mappings 表"""
    __tablename__ = "model_mappings"
    __table_args__ = (
        UniqueConstraint("platform_model", "provider_id", name="uq_model_mapping"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    platform_model: str             # 客户端统一模型名（如 "gpt-4o"）
    provider_id: str = Field(foreign_key="providers.id")
    provider_model: str             # 供应商实际模型名（如 "qwen-plus"）
    is_active: bool = True
    notes: Optional[str] = None
    created_at: int = Field(default_factory=lambda: int(time.time()))


# ── API Schema ────────────────────────────────────────────────────

class ModelMappingCreate(SQLModel):
    """创建模型映射请求体"""

    platform_model: str = Field(..., description="客户端统一模型名，如 gpt-4o")
    provider_id: str = Field(..., description="目标供应商 ID")
    provider_model: str = Field(..., description="供应商实际模型名，如 qwen-plus")
    notes: Optional[str] = Field(None, description="备注")


class ModelMappingResponse(SQLModel):
    """API 响应"""

    id: int
    platform_model: str
    provider_id: str
    provider_model: str
    is_active: bool = True
    notes: Optional[str] = None
    created_at: Optional[int] = None
