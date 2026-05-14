"""Api Key module."""
from __future__ import annotations

import time
import uuid
from typing import Optional

from pydantic import BaseModel
from sqlmodel import Field, SQLModel


class ApiKey(SQLModel, table=True):
    __tablename__ = "api_keys"
    """Full api_keys table fields."""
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
    # Internal implementation note.
    user_id: Optional[str] = None
    tags: str = "[]"  # JSON array string


class ApiKeyCreate(SQLModel):
    """ApiKeyCreate implementation."""
    name: str = Field(..., description="Key display name or note.")
    user_id: Optional[str] = Field(None, description="Owner user ID; uses the default user when omitted.")
    provider_id: Optional[str] = Field(None, description="Bound provider ID; uses the default provider when omitted.")
    expires_at: Optional[int] = Field(None, description="Expiration time as a Unix timestamp; never expires when omitted.")
    rate_limit_per_minute: Optional[int] = Field(None, description="Requests allowed per minute.")
    daily_limit_usd: Optional[str] = Field(None, description="Daily USD limit.")
    tags: str = Field("[]", description="JSON array of tags.")


class ApiKeyResponse(BaseModel):
    """ApiKeyResponse implementation."""
    id: str
    provider_id: Optional[str] = None
    name: Optional[str] = None
    key_prefix: Optional[str] = Field(None, description="Key prefix for display only, for example sk-solo-abc1...")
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

    @classmethod
    def from_db(cls, ak: ApiKey) -> "ApiKeyResponse":
        return cls(
            id=ak.id,
            provider_id=ak.provider_id,
            name=ak.name,
            key_prefix=ak.key_prefix,
            user_id=ak.user_id,
            tags=ak.tags,
            is_active=ak.is_active,
            expires_at=ak.expires_at,
            rate_limit_per_minute=ak.rate_limit_per_minute,
            daily_limit_usd=ak.daily_limit_usd,
            total_requests=ak.total_requests,
            total_cost_usd=ak.total_cost_usd,
            created_at=ak.created_at,
            last_used_at=ak.last_used_at,
        )


class ApiKeyCreated(ApiKeyResponse):
    """ApiKeyCreated implementation."""
    raw_key: str = Field(..., description="Plaintext API key; store it securely because it cannot be viewed again.")
