"""
ApiKey SQLModel 模型（表定义 + API Schema）

DB 表：api_keys
"""
from __future__ import annotations

import time
import uuid
from typing import Optional

from pydantic import BaseModel
from sqlmodel import Field, SQLModel


class ApiKey(SQLModel, table=True):
    __tablename__ = "api_keys"
    """数据库 api_keys 表完整字段"""
    id: str = Field(primary_key=True)
    provider_id: Optional[str] = None
    name: Optional[str] = None
    key_hash: str
    key_prefix: Optional[str] = None
    is_active: bool = True
    expires_at: Optional[int] = None
    rate_limit_per_minute: Optional[int] = None
    daily_limit_usd: Optional[str] = None
    total_requests: int = 0
    total_cost_usd: str = "0"
    created_at: Optional[int] = None
    last_used_at: Optional[int] = None
    # 用户系统扩展字段
    user_id: Optional[str] = None
    tags: str = "[]"  # JSON array string


class ApiKeyCreate(SQLModel):
    """创建 API Key 请求体"""
    name: str = Field(..., description="Key 备注名称")
    user_id: Optional[str] = Field(None, description="归属用户 ID，不填则使用默认用户")
    provider_id: Optional[str] = Field(None, description="绑定的供应商 ID，不填则使用默认供应商")
    expires_at: Optional[int] = Field(None, description="过期时间（Unix 时间戳），不填永不过期")
    rate_limit_per_minute: Optional[int] = Field(None, description="每分钟请求限制")
    daily_limit_usd: Optional[str] = Field(None, description="每日 USD 限额")
    tags: str = Field("[]", description="标签 JSON 数组")


class ApiKeyResponse(BaseModel):
    """API 响应模型 —— 不含 key_hash，不暴露原始密钥"""
    id: str
    provider_id: Optional[str] = None
    name: Optional[str] = None
    key_prefix: Optional[str] = Field(None, description="Key 前缀（仅用于展示，如 sk-solo-abc1...）")
    user_id: Optional[str] = None
    tags: str = "[]"
    is_active: bool = True
    expires_at: Optional[int] = None
    rate_limit_per_minute: Optional[int] = None
    daily_limit_usd: Optional[str] = None
    total_requests: int = 0
    total_cost_usd: str = "0"
    created_at: Optional[int] = None
    last_used_at: Optional[int] = None


class ApiKeyCreated(ApiKeyResponse):
    """仅在创建时返回 —— 包含明文密钥（仅出现一次，之后不可查询）"""
    raw_key: str = Field(..., description="明文 API Key，请妥善保存，此后无法再次查看")
