"""
ModelMappingService — 模型映射服务

功能：
- 维护"平台统一模型名 → 供应商实际模型名"映射表（model_mappings DB 表）
- 内存缓存，启动时从 DB 加载，CRUD 操作后自动重载
- map_model(platform_model, provider_id) → 供应商模型名
  无映射时透传原始模型名（零侵入，无需配置即可使用）
"""
from __future__ import annotations

import asyncio
from typing import Optional

from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.model_mapping import ModelMapping, ModelMappingCreate

logger = get_logger(__name__)


class ModelMappingService:
    """模型映射服务单例"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        # (platform_model, provider_id) → provider_model
        self._cache: dict[tuple[str, str], str] = {}

    # ── 初始化 ────────────────────────────────────────────────────────────────

    async def reload(self) -> None:
        """从 DB 重新加载映射缓存"""
        async with get_session() as session:
            stmt = select(ModelMapping).where(ModelMapping.is_active == True)  # noqa: E712
            result = await session.exec(stmt)
            rows = result.all()

        new_cache: dict[tuple[str, str], str] = {}
        for mm in rows:
            new_cache[(mm.platform_model, mm.provider_id)] = mm.provider_model

        async with self._lock:
            self._cache = new_cache

        logger.info("model_mappings_loaded", count=len(new_cache))

    # ── 映射查询（同步，热路径）───────────────────────────────────────────────

    def map_model(self, platform_model: str, provider_id: str) -> str:
        """返回该供应商对应的实际模型名。无映射 → 透传 platform_model。"""
        return self._cache.get((platform_model, provider_id), platform_model)

    def has_mapping(self, platform_model: str, provider_id: str) -> bool:
        return (platform_model, provider_id) in self._cache

    # ── DB CRUD（供 Admin API 调用）──────────────────────────────────────────

    async def list_mappings(self, provider_id: Optional[str] = None) -> list[ModelMapping]:
        async with get_session() as session:
            if provider_id:
                stmt = (
                    select(ModelMapping)
                    .where(ModelMapping.provider_id == provider_id)
                    .order_by(ModelMapping.platform_model)
                )
            else:
                stmt = select(ModelMapping).order_by(
                    ModelMapping.platform_model, ModelMapping.provider_id
                )
            result = await session.exec(stmt)
            return list(result.all())

    async def get_mapping(self, mapping_id: int) -> Optional[ModelMapping]:
        async with get_session() as session:
            return await session.get(ModelMapping, mapping_id)

    async def create_mapping(self, data: ModelMappingCreate) -> ModelMapping:
        mm = ModelMapping(
            platform_model=data.platform_model,
            provider_id=data.provider_id,
            provider_model=data.provider_model,
            notes=data.notes,
        )
        async with get_session() as session:
            session.add(mm)
            await session.commit()
            await session.refresh(mm)
        await self.reload()
        logger.info(
            "model_mapping_created",
            platform_model=mm.platform_model,
            provider_id=mm.provider_id,
            provider_model=mm.provider_model,
        )
        return mm

    async def update_mapping(
        self,
        mapping_id: int,
        provider_model: Optional[str] = None,
        notes: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> Optional[ModelMapping]:
        async with get_session() as session:
            mm = await session.get(ModelMapping, mapping_id)
            if not mm:
                return None
            if provider_model is not None:
                mm.provider_model = provider_model
            if notes is not None:
                mm.notes = notes
            if is_active is not None:
                mm.is_active = is_active
            session.add(mm)
            await session.commit()
            await session.refresh(mm)
        await self.reload()
        return mm

    async def delete_mapping(self, mapping_id: int) -> bool:
        async with get_session() as session:
            mm = await session.get(ModelMapping, mapping_id)
            if not mm:
                return False
            await session.delete(mm)
            await session.commit()
        await self.reload()
        return True


# ── 单例管理 ──────────────────────────────────────────────────────────────────

_instance: Optional[ModelMappingService] = None


def init_model_mapping_service() -> ModelMappingService:
    global _instance
    _instance = ModelMappingService()
    return _instance


def get_model_mapping_service() -> ModelMappingService:
    if _instance is None:
        raise RuntimeError(
            "ModelMappingService not initialized; call init_model_mapping_service() first"
        )
    return _instance

    # ── 初始化 ────────────────────────────────────────────────────────────────

    async def ensure_table(self) -> None:
        """幂等建表，兼容旧数据库"""
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS model_mappings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform_model TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    provider_model TEXT NOT NULL,
                    is_active BOOLEAN DEFAULT 1,
                    notes TEXT,
                    created_at INTEGER DEFAULT (strftime('%s', 'now')),
                    UNIQUE(platform_model, provider_id),
                    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
                )
            """)
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_model_mappings_platform "
                "ON model_mappings(platform_model)"
            )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_model_mappings_provider "
                "ON model_mappings(provider_id)"
            )
            await db.commit()
        logger.info("model_mapping_table_ready")

    async def reload(self) -> None:
        """从 DB 重新加载映射缓存"""
        async with aiosqlite.connect(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT platform_model, provider_id, provider_model "
                "FROM model_mappings WHERE is_active = 1"
            ) as cur:
                rows = await cur.fetchall()

        new_cache: dict[tuple[str, str], str] = {}
        for row in rows:
            new_cache[(row["platform_model"], row["provider_id"])] = row["provider_model"]

        async with self._lock:
            self._cache = new_cache

        logger.info("model_mappings_loaded", count=len(new_cache))

    # ── 映射查询（同步，热路径）───────────────────────────────────────────────

    def map_model(self, platform_model: str, provider_id: str) -> str:
        """
        返回该供应商对应的实际模型名。
        无映射 → 透传 platform_model（零配置兼容）。
        使用内存缓存，同步调用，无 I/O。
        """
        return self._cache.get((platform_model, provider_id), platform_model)

    def has_mapping(self, platform_model: str, provider_id: str) -> bool:
        return (platform_model, provider_id) in self._cache

    # ── DB CRUD（供 Admin API 调用）──────────────────────────────────────────

    async def list_mappings(self, provider_id: Optional[str] = None) -> list[dict]:
        async with aiosqlite.connect(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            if provider_id:
                async with db.execute(
                    "SELECT * FROM model_mappings WHERE provider_id = ? "
                    "ORDER BY platform_model",
                    (provider_id,),
                ) as cur:
                    rows = await cur.fetchall()
            else:
                async with db.execute(
                    "SELECT * FROM model_mappings ORDER BY platform_model, provider_id"
                ) as cur:
                    rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_mapping(self, mapping_id: int) -> Optional[dict]:
        async with aiosqlite.connect(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM model_mappings WHERE id = ?", (mapping_id,)
            ) as cur:
                row = await cur.fetchone()
        return dict(row) if row else None

    async def create_mapping(
        self,
        platform_model: str,
        provider_id: str,
        provider_model: str,
        notes: Optional[str] = None,
    ) -> dict:
        now = int(time.time())
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                "INSERT INTO model_mappings "
                "(platform_model, provider_id, provider_model, notes, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (platform_model, provider_id, provider_model, notes, now),
            )
            await db.commit()
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM model_mappings WHERE platform_model=? AND provider_id=?",
                (platform_model, provider_id),
            ) as cur:
                row = await cur.fetchone()

        await self.reload()
        logger.info(
            "model_mapping_created",
            platform_model=platform_model,
            provider_id=provider_id,
            provider_model=provider_model,
        )
        return dict(row)

    async def update_mapping(
        self,
        mapping_id: int,
        provider_model: Optional[str] = None,
        notes: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> Optional[dict]:
        parts = []
        values: list = []
        if provider_model is not None:
            parts.append("provider_model = ?")
            values.append(provider_model)
        if notes is not None:
            parts.append("notes = ?")
            values.append(notes)
        if is_active is not None:
            parts.append("is_active = ?")
            values.append(1 if is_active else 0)
        if not parts:
            return await self.get_mapping(mapping_id)

        values.append(mapping_id)
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                f"UPDATE model_mappings SET {', '.join(parts)} WHERE id = ?", values
            )
            await db.commit()

        await self.reload()
        return await self.get_mapping(mapping_id)

    async def delete_mapping(self, mapping_id: int) -> bool:
        async with aiosqlite.connect(self._db_path) as db:
            async with db.execute(
                "DELETE FROM model_mappings WHERE id = ?", (mapping_id,)
            ) as cur:
                deleted = cur.rowcount > 0
            await db.commit()
        if deleted:
            await self.reload()
        return deleted
