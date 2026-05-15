"""Compatibility provider pool for admin and health services."""
from __future__ import annotations

from typing import Optional

from sqlmodel import select

from app.db.engine import get_session
from app.models.provider import Provider


class ProviderPool:
    """Small provider registry backed by the database.

    Runtime model selection is handled by `model_pool`. This class keeps older
    admin and health code paths working while the project migrates.
    """

    async def get_all_providers(self) -> list[Provider]:
        async with get_session() as session:
            result = await session.exec(select(Provider).where(Provider.is_enabled == True))  # noqa: E712
            return list(result.all())

    async def add_provider_to_pool(self, provider: Provider) -> None:
        await self._reload_model_pool()

    async def update_provider_in_pool(self, provider: Provider) -> None:
        await self._reload_model_pool()

    async def remove_provider(self, provider_id: str) -> None:
        await self._reload_model_pool()

    async def _reload_model_pool(self) -> None:
        try:
            from app.services.model_pool import reload_model_pool

            await reload_model_pool()
        except RuntimeError:
            pass


_pool: Optional[ProviderPool] = None


async def init_pool() -> ProviderPool:
    global _pool
    _pool = ProviderPool()
    return _pool


def get_pool() -> ProviderPool:
    if _pool is None:
        raise RuntimeError("ProviderPool not initialized. Call init_pool() first.")
    return _pool
