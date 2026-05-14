"""Provider Key module."""
from __future__ import annotations

import time
import uuid
from typing import Optional

from sqlmodel import Field, SQLModel


# Internal implementation note.

class ProviderKey(SQLModel, table=True):
    """ProviderKey implementation."""
    __tablename__ = "provider_keys"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    provider_id: str = Field(foreign_key="providers.id")
    name: Optional[str] = None
    api_key: str
    is_active: bool = True
    in_cooldown: bool = False
    cooldown_until: Optional[int] = None
    total_requests: int = 0
    total_errors: int = 0
    last_used_at: Optional[int] = None
    last_error_at: Optional[int] = None
    last_error: Optional[str] = None
    weight: int = 100
    notes: Optional[str] = None
    created_at: int = Field(default_factory=lambda: int(time.time()))


# ── API Schema ────────────────────────────────────────────────────────────────

class ProviderKeyCreate(SQLModel):
    """ProviderKeyCreate implementation."""
    provider_id: str = Field(..., description="Provider ID.")
    name: Optional[str] = Field(None, description="Display name or note.")
    api_key: str = Field(..., description="Plaintext API key.")
    weight: int = Field(100, description="Load balancing weight.")
    notes: Optional[str] = Field(None, description="Notes.")


class ProviderKeyResponse(SQLModel):
    """ProviderKeyResponse implementation."""
    id: str
    provider_id: str
    name: Optional[str] = None
    key_preview: str
    is_active: bool = True
    in_cooldown: bool = False
    cooldown_until: Optional[int] = None
    total_requests: int = 0
    total_errors: int = 0
    last_used_at: Optional[int] = None
    last_error_at: Optional[int] = None
    last_error: Optional[str] = None
    weight: int = 100
    notes: Optional[str] = None
    created_at: Optional[int] = None

    @classmethod
    def from_orm(cls, pk: "ProviderKey") -> "ProviderKeyResponse":
        return cls.from_db(pk)

    @classmethod
    def from_db(cls, pk: "ProviderKey") -> "ProviderKeyResponse":
        key = pk.api_key or ""
        if len(key) > 12:
            preview = key[:8] + "..." + key[-4:]
        else:
            preview = key[:4] + "..." if len(key) > 4 else key
        return cls(
            id=pk.id,
            provider_id=pk.provider_id,
            name=pk.name,
            key_preview=preview,
            is_active=pk.is_active,
            in_cooldown=pk.in_cooldown,
            cooldown_until=pk.cooldown_until,
            total_requests=pk.total_requests,
            total_errors=pk.total_errors,
            last_used_at=pk.last_used_at,
            last_error_at=pk.last_error_at,
            last_error=pk.last_error,
            weight=pk.weight,
            notes=pk.notes,
            created_at=pk.created_at,
        )
