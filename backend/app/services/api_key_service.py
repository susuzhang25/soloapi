"""
API Key 服务
- 生成、验证、撤销、删除虚拟网关 API Key
- Key 以 SHA-256 哈希存储，原始密钥只在创建时返回一次
"""
from __future__ import annotations

import asyncio
import hashlib
import secrets
import time
import uuid
from typing import Optional

from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.api_key import ApiKey, ApiKeyCreate, ApiKeyCreated, ApiKeyResponse
from app.models.provider import Provider

logger = get_logger(__name__)

KEY_PREFIX = "sk-solo-"


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _generate_raw_key() -> str:
    return f"{KEY_PREFIX}{secrets.token_urlsafe(32)}"


class ApiKeyService:
    def __init__(self) -> None:
        # 验证缓存：hash → (key_dict, ts)，减少 DB 压力（TTL 60 s）
        self._cache: dict[str, tuple[dict, float]] = {}

    # ── 创建 ──────────────────────────────────────────────────────────────────

    async def create(self, data: ApiKeyCreate) -> ApiKeyCreated:
        """生成新 Key 并写入数据库，返回含明文密钥的响应（仅此一次）"""
        raw_key = _generate_raw_key()
        key_hash = _hash_key(raw_key)
        key_prefix = raw_key[:20] + "..."

        provider_id = data.provider_id
        if not provider_id:
            provider_id = await self._default_provider_id()

        now = int(time.time())
        ak = ApiKey(
            id=str(uuid.uuid4()),
            provider_id=provider_id,
            name=data.name,
            key_hash=key_hash,
            key_prefix=key_prefix,
            user_id=data.user_id,
            tags=data.tags,
            expires_at=data.expires_at,
            rate_limit_per_minute=data.rate_limit_per_minute,
            daily_limit_usd=data.daily_limit_usd,
            created_at=now,
        )

        async with get_session() as session:
            session.add(ak)
            await session.commit()
            await session.refresh(ak)

        logger.info("api_key_created", key_id=ak.id, name=ak.name, provider_id=ak.provider_id)
        return ApiKeyCreated(
            id=ak.id,
            provider_id=ak.provider_id,
            name=ak.name,
            key_prefix=key_prefix,
            is_active=True,
            expires_at=ak.expires_at,
            rate_limit_per_minute=ak.rate_limit_per_minute,
            daily_limit_usd=ak.daily_limit_usd,
            total_requests=0,
            total_cost_usd="0",
            created_at=ak.created_at,
            raw_key=raw_key,
        )

    # ── 验证 ──────────────────────────────────────────────────────────────────

    async def verify(self, raw_key: str) -> Optional[dict]:
        """
        验证原始密钥，返回 key 记录字典（不含 key_hash）或 None。
        使用内存缓存（60s TTL）减少 DB 查询。
        """
        key_hash = _hash_key(raw_key)
        now = time.time()

        if key_hash in self._cache:
            cached_row, cached_at = self._cache[key_hash]
            if now - cached_at < 60:
                if self._is_valid(cached_row, int(now)):
                    asyncio.create_task(self._update_usage(cached_row["id"]))
                    return cached_row
                else:
                    del self._cache[key_hash]
                    return None

        async with get_session() as session:
            stmt = select(ApiKey).where(ApiKey.key_hash == key_hash)
            result = await session.exec(stmt)
            ak = result.first()

        if not ak:
            return None

        row_dict = {
            "id": ak.id,
            "provider_id": ak.provider_id,
            "user_id": ak.user_id,
            "name": ak.name,
            "key_prefix": ak.key_prefix,
            "is_active": ak.is_active,
            "expires_at": ak.expires_at,
            "rate_limit_per_minute": ak.rate_limit_per_minute,
            "daily_limit_usd": ak.daily_limit_usd,
            "total_requests": ak.total_requests,
            "total_cost_usd": ak.total_cost_usd,
            "created_at": ak.created_at,
            "last_used_at": ak.last_used_at,
        }

        if not self._is_valid(row_dict, int(now)):
            return None

        self._cache[key_hash] = (row_dict, now)
        asyncio.create_task(self._update_usage(ak.id))
        return row_dict

    @staticmethod
    def _is_valid(row: dict, now: int) -> bool:
        if not row.get("is_active"):
            return False
        expires = row.get("expires_at")
        if expires and expires < now:
            return False
        return True

    async def _update_usage(self, key_id: str) -> None:
        """异步更新使用统计（best-effort）"""
        try:
            now_ts = int(time.time())
            async with get_session() as session:
                ak = await session.get(ApiKey, key_id)
                if ak:
                    ak.last_used_at = now_ts
                    ak.total_requests += 1
                    session.add(ak)
                    await session.commit()
        except Exception as e:
            logger.warning("api_key_usage_update_failed", key_id=key_id, error=str(e))

    # ── 查询 ──────────────────────────────────────────────────────────────────

    async def list_keys(self) -> list[ApiKey]:
        """列出所有 Key（不含 key_hash）"""
        async with get_session() as session:
            stmt = select(ApiKey).order_by(ApiKey.created_at.desc())
            result = await session.exec(stmt)
            return list(result.all())

    async def get_key(self, key_id: str) -> Optional[ApiKey]:
        async with get_session() as session:
            return await session.get(ApiKey, key_id)

    # ── 操作 ──────────────────────────────────────────────────────────────────

    async def revoke(self, key_id: str) -> bool:
        """停用 Key（软删除）"""
        async with get_session() as session:
            ak = await session.get(ApiKey, key_id)
            if not ak:
                return False
            ak.is_active = False
            session.add(ak)
            await session.commit()
        self._invalidate_cache(key_id)
        return True

    async def enable(self, key_id: str) -> bool:
        """重新启用 Key"""
        async with get_session() as session:
            ak = await session.get(ApiKey, key_id)
            if not ak:
                return False
            ak.is_active = True
            session.add(ak)
            await session.commit()
        return True

    async def delete(self, key_id: str) -> bool:
        """硬删除 Key"""
        async with get_session() as session:
            ak = await session.get(ApiKey, key_id)
            if not ak:
                return False
            await session.delete(ak)
            await session.commit()
        self._invalidate_cache(key_id)
        return True

    def _invalidate_cache(self, key_id: str) -> None:
        self._cache = {
            h: (row, ts)
            for h, (row, ts) in self._cache.items()
            if row.get("id") != key_id
        }

    # ── 辅助 ──────────────────────────────────────────────────────────────────

    async def _default_provider_id(self) -> str:
        """返回第一个启用的 provider 的 ID"""
        async with get_session() as session:
            stmt = (
                select(Provider)
                .where(Provider.is_enabled == True)  # noqa: E712
                .order_by(Provider.priority)
                .limit(1)
            )
            result = await session.exec(stmt)
            p = result.first()
        if not p:
            raise RuntimeError("No enabled providers found. Create a provider first.")
        return p.id


# ── 单例 ──────────────────────────────────────────────────────────────────────

_api_key_service: Optional[ApiKeyService] = None


def get_api_key_service() -> ApiKeyService:
    if _api_key_service is None:
        raise RuntimeError("ApiKeyService not initialized. Call init_api_key_service() first.")
    return _api_key_service


def init_api_key_service() -> ApiKeyService:
    global _api_key_service
    _api_key_service = ApiKeyService()
    logger.info("api_key_service_initialized")
    return _api_key_service
