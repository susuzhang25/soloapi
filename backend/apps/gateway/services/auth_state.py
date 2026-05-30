from __future__ import annotations

from typing import Any

from gateway.services.redis_client import safe_delete, safe_get_json, safe_set_json


class AuthStateService:
    TTL_SECONDS = 300

    @classmethod
    def _key(cls, key_hash: str) -> str:
        return f"gateway:auth:{key_hash}"

    @classmethod
    def get(cls, key_hash: str) -> dict[str, Any] | None:
        return safe_get_json(cls._key(key_hash))

    @classmethod
    def set_valid(cls, key_hash: str, *, api_key_id: str, user_id: str | None, balance=None) -> None:
        payload = {"valid": True, "api_key_id": api_key_id, "user_id": user_id}
        if balance is not None:
            payload["balance"] = str(balance)
        safe_set_json(
            cls._key(key_hash),
            payload,
            ex=cls.TTL_SECONDS,
        )

    @classmethod
    def set_invalid(cls, key_hash: str) -> None:
        safe_set_json(cls._key(key_hash), {"valid": False}, ex=cls.TTL_SECONDS)

    @classmethod
    def invalidate(cls, key_hash: str | None = None) -> None:
        if not key_hash:
            return
        safe_delete(cls._key(key_hash))
