from __future__ import annotations

from decimal import Decimal

from gateway.services.redis_client import safe_delete, safe_get, safe_set


class AccountStateService:
    TTL_SECONDS = 120

    @classmethod
    def _key(cls, user_id: str) -> str:
        return f"gateway:user:balance:{user_id}"

    @classmethod
    def get_balance(cls, user_id: str | None, fallback: Decimal | None = None) -> Decimal:
        if not user_id:
            return fallback or Decimal("0")

        raw = safe_get(cls._key(user_id))
        if raw is not None:
            try:
                return Decimal(str(raw))
            except Exception:
                pass

        if fallback is not None:
            cls.set_balance(user_id, fallback)
            return fallback

        from apps.users.models import User

        balance = User.objects.only("balance").get(pk=user_id).balance
        cls.set_balance(user_id, balance)
        return balance

    @classmethod
    def set_balance(cls, user_id: str | None, balance: Decimal) -> bool:
        if not user_id:
            return False
        return safe_set(cls._key(user_id), str(balance), ex=cls.TTL_SECONDS)

    @classmethod
    def invalidate(cls, user_id: str | None) -> None:
        if not user_id:
            return
        safe_delete(cls._key(user_id))
