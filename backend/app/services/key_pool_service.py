"""Key Pool Service module."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Optional

from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.provider_key import ProviderKey, ProviderKeyCreate

logger = get_logger(__name__)

_DEFAULT_COOLDOWN_SECONDS = 60


@dataclass
class _KeySlot:
    """_KeySlot implementation."""
    key_id: str
    api_key: str
    is_active: bool
    cooldown_until: float = 0.0  # Internal implementation note.

    def is_available(self, now: float) -> bool:
        return self.is_active and now >= self.cooldown_until


class KeyPoolService:
    """KeyPoolService implementation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        # provider_id → list[_KeySlot]
        self._slots: dict[str, list[_KeySlot]] = {}
        # Internal implementation note.
        self._cursors: dict[str, int] = {}

    # Internal implementation note.

    async def reload(self) -> None:
        """Rebuild the in-memory key pool from ``provider_keys`` + ``providers.api_key``.

        Every provider whose ``api_key`` column is set gets a synthetic slot so
        that the cooldown mechanism works even when no explicit ``provider_keys``
        rows exist.  Explicit pool keys always take precedence over the synthetic
        slot (they are listed first).
        """
        from app.models.provider import Provider

        async with get_session() as session:
            pool_keys_result = await session.exec(
                select(ProviderKey).where(ProviderKey.is_active == True)  # noqa: E712
            )
            pool_keys = pool_keys_result.all()

            providers_result = await session.exec(select(Provider).where(Provider.is_enabled == True))  # noqa: E712
            providers = providers_result.all()

        now_mono = time.monotonic()
        now_ts = time.time()
        new_slots: dict[str, list[_KeySlot]] = {}

        # 1. Explicit pool keys (from provider_keys table)
        pool_key_providers: set[str] = set()
        for pk in pool_keys:
            pid = pk.provider_id
            pool_key_providers.add(pid)
            db_cooldown = pk.cooldown_until or 0
            mono_until = now_mono + (db_cooldown - now_ts) if db_cooldown and db_cooldown > now_ts else 0.0
            slot = _KeySlot(
                key_id=pk.id,
                api_key=pk.api_key,
                is_active=pk.is_active,
                cooldown_until=mono_until,
            )
            new_slots.setdefault(pid, []).append(slot)

        # 2. Synthetic slot for providers that only have provider.api_key
        for p in providers:
            if p.api_key and p.id not in pool_key_providers:
                # Use a synthetic key_id so mark_error/mark_success can find it.
                synthetic_id = f"__builtin__{p.id}"
                # Preserve existing cooldown from the current pool if present.
                existing_cooldown = 0.0
                async with self._lock:
                    for slot in self._slots.get(p.id, []):
                        if slot.key_id == synthetic_id:
                            existing_cooldown = slot.cooldown_until
                            break
                new_slots.setdefault(p.id, []).append(
                    _KeySlot(
                        key_id=synthetic_id,
                        api_key=p.api_key,
                        is_active=True,
                        cooldown_until=existing_cooldown,
                    )
                )

        async with self._lock:
            self._slots = new_slots
            for pid in new_slots:
                if pid not in self._cursors:
                    self._cursors[pid] = 0

        total = sum(len(v) for v in new_slots.values())
        logger.info("key_pool_reloaded", providers=len(new_slots), total_keys=total)

    # Internal implementation note.

    async def pick_key(self, provider_id: str) -> Optional[str]:
        """pick key helper."""
        async with self._lock:
            slots = self._slots.get(provider_id)
            if not slots:
                return None

            now = time.monotonic()
            start = self._cursors.get(provider_id, 0)
            n = len(slots)

            for i in range(n):
                idx = (start + i) % n
                slot = slots[idx]
                if slot.is_available(now):
                    self._cursors[provider_id] = (idx + 1) % n
                    return slot.api_key

        return None

    # Internal implementation note.

    async def mark_success(self, provider_id: str, api_key: str) -> None:
        """mark success helper."""
        now_ts = int(time.time())

        async with self._lock:
            for slot in self._slots.get(provider_id, []):
                if slot.api_key == api_key:
                    slot.cooldown_until = 0.0
                    break

        # Only persist to DB for real provider_keys rows.
        # Use asyncio.shield so the DB write isn't cancelled when the HTTP
        # request scope closes (Starlette BaseHTTPMiddleware cancel scope).
        async def _persist():
            try:
                async with get_session() as session:
                    stmt = select(ProviderKey).where(
                        ProviderKey.provider_id == provider_id,
                        ProviderKey.api_key == api_key,
                    )
                    result = await session.exec(stmt)
                    pk = result.first()
                    if pk:
                        pk.total_requests += 1
                        pk.last_used_at = now_ts
                        pk.in_cooldown = False
                        pk.cooldown_until = None
                        session.add(pk)
                        await session.commit()
            except Exception:
                pass

        try:
            await asyncio.shield(_persist())
        except asyncio.CancelledError:
            pass

    async def mark_error(
        self,
        provider_id: str,
        api_key: str,
        error: str,
        cooldown_seconds: int = _DEFAULT_COOLDOWN_SECONDS,
    ) -> None:
        """mark error helper."""
        now_ts = int(time.time())
        now_mono = time.monotonic()
        cooldown_until_ts = now_ts + cooldown_seconds
        cooldown_until_mono = now_mono + cooldown_seconds

        async with self._lock:
            for slot in self._slots.get(provider_id, []):
                if slot.api_key == api_key:
                    slot.cooldown_until = cooldown_until_mono
                    break

        logger.warning(
            "key_entering_cooldown",
            provider_id=provider_id,
            cooldown_seconds=cooldown_seconds,
            error=error[:100],
        )

        # Only persist to DB for real provider_keys rows (not synthetic slots).
        # Use asyncio.shield so the DB write isn't cancelled when the HTTP
        # request scope closes.
        async def _persist():
            try:
                async with get_session() as session:
                    stmt = select(ProviderKey).where(
                        ProviderKey.provider_id == provider_id,
                        ProviderKey.api_key == api_key,
                    )
                    result = await session.exec(stmt)
                    pk = result.first()
                    if pk:
                        pk.total_errors += 1
                        pk.last_error_at = now_ts
                        pk.last_error = error[:200]
                        pk.in_cooldown = True
                        pk.cooldown_until = cooldown_until_ts
                        session.add(pk)
                        await session.commit()
            except Exception:
                pass

        try:
            await asyncio.shield(_persist())
        except asyncio.CancelledError:
            pass

    # Internal implementation note.

    async def get_slot_summary(self, provider_id: str) -> dict[str, int]:
        """Return ``{total, available, in_cooldown}`` from in-memory slots.

        Includes both explicit pool keys and the synthetic slot for
        ``provider.api_key``. Used by the health monitoring service.
        """
        async with self._lock:
            slots = self._slots.get(provider_id, [])
            if not slots:
                return {"total": 0, "available": 0, "in_cooldown": 0}
            now = time.monotonic()
            total = len(slots)
            in_cooldown = sum(1 for s in slots if not s.is_available(now))
            return {"total": total, "available": total - in_cooldown, "in_cooldown": in_cooldown}

    async def list_keys(self, provider_id: Optional[str] = None) -> list[ProviderKey]:
        async with get_session() as session:
            if provider_id:
                stmt = (
                    select(ProviderKey)
                    .where(ProviderKey.provider_id == provider_id)
                    .order_by(ProviderKey.created_at)
                )
            else:
                stmt = select(ProviderKey).order_by(
                    ProviderKey.provider_id, ProviderKey.created_at
                )
            result = await session.exec(stmt)
            return list(result.all())

    async def get_key(self, key_id: str) -> Optional[ProviderKey]:
        async with get_session() as session:
            return await session.get(ProviderKey, key_id)

    async def add_key(self, data: ProviderKeyCreate) -> ProviderKey:
        """add key helper."""
        pk = ProviderKey(
            provider_id=data.provider_id,
            name=data.name,
            api_key=data.api_key,
            weight=data.weight,
            notes=data.notes,
        )
        async with get_session() as session:
            session.add(pk)
            await session.commit()
            await session.refresh(pk)
        await self.reload()
        logger.info("provider_key_added", key_id=pk.id, provider_id=pk.provider_id)
        return pk

    async def delete_key(self, key_id: str) -> bool:
        async with get_session() as session:
            pk = await session.get(ProviderKey, key_id)
            if not pk:
                return False
            await session.delete(pk)
            await session.commit()
        await self.reload()
        return True

    async def toggle_key(self, key_id: str, is_active: bool) -> bool:
        async with get_session() as session:
            pk = await session.get(ProviderKey, key_id)
            if not pk:
                return False
            pk.is_active = is_active
            session.add(pk)
            await session.commit()
        await self.reload()
        return True


# Internal implementation note.

_instance: Optional[KeyPoolService] = None


def init_key_pool_service() -> KeyPoolService:
    global _instance
    _instance = KeyPoolService()
    return _instance


def get_key_pool_service() -> KeyPoolService:
    if _instance is None:
        raise RuntimeError("KeyPoolService not initialized; call init_key_pool_service() first")
    return _instance
