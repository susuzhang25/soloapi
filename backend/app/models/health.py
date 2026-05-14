"""Health table models."""
from __future__ import annotations

import time
from typing import Optional

from sqlmodel import Field, SQLModel


class ProviderHealth(SQLModel, table=True):
    __tablename__ = "provider_health"

    provider_id: str = Field(primary_key=True, foreign_key="providers.id")
    app_type: Optional[str] = None
    is_healthy: bool = True
    status: str = "unknown"
    consecutive_failures: int = 0
    failure_rate: float = 0.0
    avg_response_time_ms: Optional[int] = None
    last_response_time_ms: Optional[int] = None
    last_success_at: Optional[int] = None
    last_failure_at: Optional[int] = None
    last_check_at: Optional[int] = None
    updated_at: int = Field(default_factory=lambda: int(time.time()))


class ProviderModelHealth(SQLModel, table=True):
    __tablename__ = "provider_model_health"

    provider_id: str = Field(primary_key=True, foreign_key="providers.id")
    model_id: str = Field(primary_key=True)
    is_healthy: bool = True
    error_message: Optional[str] = None
    latency_ms: Optional[int] = None
    last_check_at: Optional[int] = None
    checked_by: Optional[str] = None
    updated_at: int = Field(default_factory=lambda: int(time.time()))
