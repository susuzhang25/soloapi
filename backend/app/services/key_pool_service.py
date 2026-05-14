"""
KeyPoolService — 号池服务

功能：
- 每个供应商可配置多个后端 API Key（provider_keys 表）
- 按轮询（round-robin）在 active Key 之间调度，跳过冷却中的 Key
- 请求失败（429/5xx）→ Key 进入冷却期，暂不参与调度
- 成功响应 → 重置冷却状态
- 启动时从 DB 加载，支持热重载（add/delete/toggle 后自动 reload）
"""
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
    """内存中的单个 Key 状态（轻量，只存运行时需要的字段）"""
    key_id: str
    api_key: str
    is_active: bool
    cooldown_until: float = 0.0  # monotonic 时间，0 = 不在冷却

    def is_available(self, now: float) -> bool:
        return self.is_active and now >= self.cooldown_until


class KeyPoolService:
    """号池服务单例"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        # provider_id → list[_KeySlot]
        self._slots: dict[str, list[_KeySlot]] = {}
        # provider_id → 当前轮询游标
        self._cursors: dict[str, int] = {}

    # ── 初始化 ────────────────────────────────────────────────────────────────

    async def reload(self) -> None:
        """从 DB 重新加载所有 active Key 到内存"""
        async with get_session() as session:
            stmt = select(ProviderKey).where(ProviderKey.is_active == True)  # noqa: E712
            result = await session.exec(stmt)
            rows = result.all()

        now_mono = time.monotonic()
        now_ts = time.time()
        new_slots: dict[str, list[_KeySlot]] = {}

        for pk in rows:
            pid = pk.provider_id
            db_cooldown = pk.cooldown_until or 0
            if db_cooldown and db_cooldown > now_ts:
                mono_until = now_mono + (db_cooldown - now_ts)
            else:
                mono_until = 0.0

            slot = _KeySlot(
                key_id=pk.id,
                api_key=pk.api_key,
                is_active=pk.is_active,
                cooldown_until=mono_until,
            )
            new_slots.setdefault(pid, []).append(slot)

        async with self._lock:
            self._slots = new_slots
            for pid in new_slots:
                if pid not in self._cursors:
                    self._cursors[pid] = 0

        total = sum(len(v) for v in new_slots.values())
        logger.info("key_pool_reloaded", providers=len(new_slots), total_keys=total)

    # ── Key 选择（轮询）────────────────────────────────────────────────────────

    async def pick_key(self, provider_id: str) -> Optional[str]:
        """为指定供应商选择下一个可用 Key（轮询）。无可用 Key → None"""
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

    # ── 反馈（成功/失败）─────────────────────────────────────────────────────

    async def mark_success(self, provider_id: str, api_key: str) -> None:
        """记录请求成功，清除该 Key 的冷却状态"""
        now_ts = int(time.time())

        async with self._lock:
            for slot in self._slots.get(provider_id, []):
                if slot.api_key == api_key:
                    slot.cooldown_until = 0.0
                    break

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

    async def mark_error(
        self,
        provider_id: str,
        api_key: str,
        error: str,
        cooldown_seconds: int = _DEFAULT_COOLDOWN_SECONDS,
    ) -> None:
        """记录请求失败，Key 进入冷却期"""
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

    # ── DB CRUD（供 Admin API 调用）──────────────────────────────────────────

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
        """添加新 Key 并热重载"""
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


# ── 单例管理 ──────────────────────────────────────────────────────────────────

_instance: Optional[KeyPoolService] = None


def init_key_pool_service() -> KeyPoolService:
    global _instance
    _instance = KeyPoolService()
    return _instance


def get_key_pool_service() -> KeyPoolService:
    if _instance is None:
        raise RuntimeError("KeyPoolService not initialized; call init_key_pool_service() first")
    return _instance
