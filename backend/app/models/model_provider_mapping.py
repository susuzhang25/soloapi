"""Model Provider Mapping - 模型-供应商映射表."""
from __future__ import annotations

import time
from typing import Optional

from sqlmodel import Field, SQLModel


class ModelProviderMapping(SQLModel, table=True):
    """模型-供应商映射表.
    
    用于配置平台模型名到供应商模型名的映射关系。
    """
    __tablename__ = "model_provider_mappings"
    
    id: Optional[int] = Field(default=None, primary_key=True)
    
    # 平台模型名（用户看到的）
    platform_model: str = Field(index=True)
    
    # 供应商ID
    provider_id: str = Field(foreign_key="providers.id", index=True)
    
    # 供应商侧的模型名（发送给供应商的）
    provider_model_name: Optional[str] = None
    
    # 该映射的权重（覆盖供应商默认权重）
    weight: Optional[int] = None
    
    # 协议URL覆盖（可选）
    anthropic_url: Optional[str] = None
    openai_url: Optional[str] = None
    gemini_url: Optional[str] = None
    
    # 状态
    is_enabled: bool = Field(default=True, index=True)
    
    # 备注
    notes: Optional[str] = None
    
    # 时间戳
    created_at: int = Field(default_factory=lambda: int(time.time()))
    updated_at: int = Field(default_factory=lambda: int(time.time()))


class ModelProviderMappingCreate(SQLModel):
    """创建模型-供应商映射的请求."""
    platform_model: str
    provider_id: str
    provider_model_name: Optional[str] = None
    weight: Optional[int] = None
    anthropic_url: Optional[str] = None
    openai_url: Optional[str] = None
    gemini_url: Optional[str] = None
    is_enabled: bool = True
    notes: Optional[str] = None


class ModelProviderMappingUpdate(SQLModel):
    """更新模型-供应商映射的请求."""
    provider_model_name: Optional[str] = None
    weight: Optional[int] = None
    anthropic_url: Optional[str] = None
    openai_url: Optional[str] = None
    gemini_url: Optional[str] = None
    is_enabled: Optional[bool] = None
    notes: Optional[str] = None


class ModelProviderMappingResponse(SQLModel):
    """模型-供应商映射响应."""
    id: int
    platform_model: str
    provider_id: str
    provider_name: Optional[str] = None  # 关联查询
    provider_model_name: Optional[str] = None
    weight: Optional[int] = None
    is_enabled: bool
    created_at: int
