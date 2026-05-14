"""
User 和 Transaction SQLModel 表定义
"""
from __future__ import annotations

import time
import uuid
from typing import Optional

from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    username: str = Field(unique=True)
    email: Optional[str] = None
    display_name: str
    password_hash: Optional[str] = None
    role: str = "user"  # admin | user
    status: str = "active"  # active | disabled | suspended
    balance: str = "0"  # Decimal string
    notes: Optional[str] = None
    created_at: int = Field(default_factory=lambda: int(time.time()))
    updated_at: int = Field(default_factory=lambda: int(time.time()))
    last_login_at: Optional[int] = None


class Transaction(SQLModel, table=True):
    __tablename__ = "transactions"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: str = Field(foreign_key="users.id")
    type: str  # recharge | admin_grant | system_reward | usage_deduction
    amount: str  # positive=credit, negative=debit
    balance_before: str
    balance_after: str
    description: Optional[str] = None
    operator_id: Optional[str] = None
    reference_type: Optional[str] = None
    reference_id: Optional[str] = None
    created_at: int = Field(default_factory=lambda: int(time.time()))
