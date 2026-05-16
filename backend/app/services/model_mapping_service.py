"""Model Mapping Service module."""
from __future__ import annotations

import asyncio
from typing import Optional

from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.model_mapping import ModelMapping, ModelMappingCreate

logger = get_logger(__name__)


class ModelMappingService:
    """ModelMappingService implementation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        # (platform_model, provider_id) → provider_model
        self._cache: dict[tuple[str, str], str] = {}

    # Internal implementation note.

    async def reload(self) -> None:
        """reload helper."""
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

    # Internal implementation note.

    def map_model(self, platform_model: str, provider_id: str) -> str:
        """map model helper."""
        return self._cache.get((platform_model, provider_id), platform_model)

    def has_mapping(self, platform_model: str, provider_id: str) -> bool:
        return (platform_model, provider_id) in self._cache

    # Internal implementation note.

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


# Internal implementation note.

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
