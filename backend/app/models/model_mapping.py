"""Model Mapping module."""
from __future__ import annotations

import time
from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


# Internal implementation note.

class ModelMapping(SQLModel, table=True):
    """ModelMapping implementation."""
    __tablename__ = "model_mappings"
    __table_args__ = (
        UniqueConstraint("platform_model", "provider_id", name="uq_model_mapping"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    platform_model: str             # Internal implementation note.
    provider_id: str = Field(foreign_key="providers.id")
    provider_model: str             # Internal implementation note.
    is_active: bool = True
    notes: Optional[str] = None
    created_at: int = Field(default_factory=lambda: int(time.time()))


# ── API Schema ────────────────────────────────────────────────────

class ModelMappingCreate(SQLModel):
    """ModelMappingCreate implementation."""

    platform_model: str = Field(..., description="Client-facing platform model name, for example gpt-4o.")
    provider_id: str = Field(..., description="Target provider ID.")
    provider_model: str = Field(..., description="Provider-specific model name, for example qwen-plus.")
    notes: Optional[str] = Field(None, description="Notes.")


class ModelMappingResponse(SQLModel):
    """ModelMappingResponse implementation."""

    id: int
    platform_model: str
    provider_id: str
    provider_model: str
    is_active: bool = True
    notes: Optional[str] = None
    created_at: Optional[int] = None
