"""User Service module."""
from __future__ import annotations

import time
from decimal import Decimal
from typing import Optional

from sqlalchemy import delete
from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.api_key import ApiKey
from app.models.request_log import RequestLog
from app.models.user import Transaction, User

logger = get_logger(__name__)


class UserService:

    # Internal implementation note.

    async def create(self, username: str, display_name: str, email: Optional[str] = None,
                     role: str = "user", notes: Optional[str] = None,
                     password_hash: Optional[str] = None) -> User:
        now = int(time.time())
        user = User(
            username=username,
            display_name=display_name,
            email=email,
            role=role,
            notes=notes,
            password_hash=password_hash,
            created_at=now,
            updated_at=now,
        )
        async with get_session() as session:
            session.add(user)
            await session.commit()
            await session.refresh(user)
        logger.info("user_created", user_id=user.id, username=username, role=role)
        return user

    async def set_password(self, user_id: str, password_hash: str) -> bool:
        """Force a new password hash on the user.

        Used by admin password resets and by the user's own change-password
        flow once the old password has been verified by the caller.
        """
        async with get_session() as session:
            user = await session.get(User, user_id)
            if not user:
                return False
            user.password_hash = password_hash
            user.updated_at = int(time.time())
            session.add(user)
            await session.commit()
        logger.info("user_password_updated", user_id=user_id)
        return True

    async def get(self, user_id: str) -> Optional[User]:
        async with get_session() as session:
            return await session.get(User, user_id)

    async def get_by_username(self, username: str) -> Optional[User]:
        async with get_session() as session:
            stmt = select(User).where(User.username == username)
            result = await session.exec(stmt)
            return result.first()

    async def update(self, user_id: str, **kwargs) -> Optional[User]:
        async with get_session() as session:
            user = await session.get(User, user_id)
            if not user:
                return None
            for k, v in kwargs.items():
                if v is not None and hasattr(user, k):
                    setattr(user, k, v)
            user.updated_at = int(time.time())
            session.add(user)
            await session.commit()
            await session.refresh(user)
        return user

    async def delete(self, user_id: str) -> bool:
        async with get_session() as session:
            user = await session.get(User, user_id)
            if not user:
                return False
            await session.execute(delete(ApiKey).where(ApiKey.user_id == user_id))
            await session.execute(delete(RequestLog).where(RequestLog.user_id == user_id))
            await session.execute(delete(Transaction).where(Transaction.user_id == user_id))
            await session.delete(user)
            await session.commit()
        logger.info("user_deleted", user_id=user_id)
        return True

    async def list_users(self) -> list[User]:
        async with get_session() as session:
            stmt = select(User).order_by(User.created_at.desc())
            result = await session.exec(stmt)
            return list(result.all())

    # Internal implementation note.

    async def add_balance(
        self,
        user_id: str,
        amount: str,
        txn_type: str,
        description: Optional[str] = None,
        operator_id: Optional[str] = None,
        reference_id: Optional[str] = None,
    ) -> tuple[User, Transaction]:
        """add balance helper."""
        async with get_session() as session:
            user = await session.get(User, user_id)
            if not user:
                raise ValueError(f"User {user_id} not found")

            balance_before = Decimal(user.balance)
            delta = Decimal(amount)
            balance_after = balance_before + delta

            user.balance = str(balance_after)
            user.updated_at = int(time.time())
            session.add(user)

            txn = Transaction(
                user_id=user_id,
                type=txn_type,
                amount=amount,
                balance_before=str(balance_before),
                balance_after=str(balance_after),
                description=description,
                operator_id=operator_id,
                reference_type="balance_adjust",
                reference_id=reference_id,
            )
            session.add(txn)
            await session.commit()
            await session.refresh(user)
            await session.refresh(txn)

        logger.info(
            "balance_added",
            user_id=user_id,
            amount=amount,
            txn_type=txn_type,
            balance_after=str(balance_after),
        )
        return user, txn

    async def deduct_balance(
        self,
        user_id: str,
        amount: str,
        description: Optional[str] = None,
        reference_type: Optional[str] = None,
        reference_id: Optional[str] = None,
    ) -> tuple[User, Transaction]:
        """deduct balance helper."""
        async with get_session() as session:
            user = await session.get(User, user_id)
            if not user:
                raise ValueError(f"User {user_id} not found")

            balance_before = Decimal(user.balance)
            delta = Decimal(amount)
            balance_after = balance_before - delta

            user.balance = str(balance_after)
            user.updated_at = int(time.time())
            session.add(user)

            txn = Transaction(
                user_id=user_id,
                type="usage_deduction",
                amount=f"-{amount}",
                balance_before=str(balance_before),
                balance_after=str(balance_after),
                description=description,
                reference_type=reference_type,
                reference_id=reference_id,
            )
            session.add(txn)
            await session.commit()
            await session.refresh(user)
            await session.refresh(txn)

        logger.info(
            "balance_deducted",
            user_id=user_id,
            amount=amount,
            balance_after=str(balance_after),
        )
        return user, txn

    # Internal implementation note.

    async def check_balance(self, user_id: str, min_amount: str = "0") -> bool:
        """check balance helper."""
        async with get_session() as session:
            user = await session.get(User, user_id)
            if not user:
                return False
            if user.status != "active":
                return False
            return Decimal(user.balance) >= Decimal(min_amount)

    # Internal implementation note.

    async def get_transactions(self, user_id: str, limit: int = 50) -> list[Transaction]:
        async with get_session() as session:
            stmt = (
                select(Transaction)
                .where(Transaction.user_id == user_id)
                .order_by(Transaction.created_at.desc())
                .limit(limit)
            )
            result = await session.exec(stmt)
            return list(result.all())


# Internal implementation note.

_user_service: Optional[UserService] = None


def get_user_service() -> UserService:
    if _user_service is None:
        raise RuntimeError("UserService not initialized. Call init_user_service() first.")
    return _user_service


def init_user_service() -> UserService:
    global _user_service
    _user_service = UserService()
    logger.info("user_service_initialized")
    return _user_service
