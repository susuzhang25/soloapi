"""Compatibility provider pool used by admin/health code.

Runtime selection lives in :mod:`app.services.model_pool`. This module is a
thin facade kept around because admin endpoints still reach for a
"provider list" abstraction; under the covers every mutation triggers a
``ModelPool`` rebuild so the runtime view stays in sync.
"""
from __future__ import annotations

from typing import Optional

from sqlmodel import select

from app.db.engine import get_session
from app.models.provider import Provider


async def _reload_runtime_pool() -> None:
    """Rebuild the runtime model pool, swallowing the not-initialised case."""
    try:
        from app.services.model_pool import reload_model_pool

        await reload_model_pool()
    except RuntimeError:
        # ModelPool isn't initialised yet (e.g. during startup mutation tests).
        pass


class ProviderPool:
    """Read-only registry of enabled providers backed by the DB."""

    async def get_all_providers(self) -> list[Provider]:
        async with get_session() as session:
            result = await session.exec(select(Provider).where(Provider.is_enabled == True))  # noqa: E712
            return list(result.all())

    async def add_provider_to_pool(self, provider: Provider) -> None:
        await _reload_runtime_pool()

    async def update_provider_in_pool(self, provider: Provider) -> None:
        await _reload_runtime_pool()

    async def remove_provider(self, provider_id: str) -> None:
        await _reload_runtime_pool()


_pool: Optional[ProviderPool] = None


async def init_pool() -> ProviderPool:
    """Initialise the global provider pool registry."""
    global _pool
    _pool = ProviderPool()
    return _pool


def get_pool() -> ProviderPool:
    """Return the global provider pool registry."""
    if _pool is None:
        raise RuntimeError("ProviderPool not initialized. Call init_pool() first.")
    return _pool
