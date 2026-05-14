"""Database manager helpers."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)


class DatabaseManager:
    """DatabaseManager implementation."""

    def __init__(
        self,
        db_url: str,
        pool_size: int = 20,
        max_overflow: int = 10,
        pool_timeout: int = 30,
        pool_recycle: int = 3600,
    ):
        self.db_url = db_url
        self._pool_size = pool_size
        self._max_overflow = max_overflow
        self._pool_timeout = pool_timeout
        self._pool_recycle = pool_recycle

        self._engine: Optional[AsyncEngine] = None
        self._session_factory: Optional[async_sessionmaker] = None

    def initialize(self) -> AsyncEngine:
        """initialize helper."""
        is_sqlite = "sqlite" in self.db_url
        connect_args = {"check_same_thread": False} if is_sqlite else {}

        pool_config = {}
        if not is_sqlite:
            # Database manager helpers.
            pool_config = {
                "pool_size": self._pool_size,
                "max_overflow": self._max_overflow,
                "pool_timeout": self._pool_timeout,
                "pool_recycle": self._pool_recycle,
                "pool_pre_ping": True,
            }

        self._engine = create_async_engine(
            self.db_url,
            connect_args=connect_args,
            echo=False,
            **pool_config,
        )

        # Database manager helpers.
        if is_sqlite:
            @event.listens_for(self._engine.sync_engine, "connect")
            def _set_sqlite_pragma(dbapi_conn, _connection_record):
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        self._session_factory = async_sessionmaker(
            self._engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )

        logger.info(
            "database_initialized",
            db_type="sqlite" if is_sqlite else "postgresql",
            pool_size=self._pool_size,
        )

        return self._engine

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """session helper."""
        if self._session_factory is None:
            raise RuntimeError("Database not initialized. Call initialize() first.")

        async with self._session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()

    async def health_check(self) -> bool:
        """health check helper."""
        if self._engine is None:
            return False

        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception as e:
            logger.warning("database_health_check_failed", error=str(e))
            return False

    async def get_stats(self) -> dict:
        """get stats helper."""
        if self._engine is None:
            return {}

        pool = self._engine.pool
        return {
            "size": pool.size() if hasattr(pool, "size") else -1,
            "checked_in": pool.checkedin() if hasattr(pool, "checkedin") else -1,
            "checked_out": pool.checkedout() if hasattr(pool, "checkedout") else -1,
        }

    async def create_tables(self) -> None:
        """create tables helper."""
        if self._engine is None:
            raise RuntimeError("Database not initialized")

        async with self._engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.create_all)
        logger.info("database_tables_created")

    async def dispose(self) -> None:
        """dispose helper."""
        if self._engine:
            await self._engine.dispose()
            logger.info("database_disposed")


# Database manager helpers.
_db_manager: Optional[DatabaseManager] = None


def get_db_manager() -> DatabaseManager:
    """get db manager helper."""
    global _db_manager
    if _db_manager is None:
        settings = get_settings()
        db_url = f"sqlite+aiosqlite:///{settings.db_abs_path}"
        _db_manager = DatabaseManager(
            db_url=db_url,
            pool_size=20,
            max_overflow=10,
        )
    return _db_manager


# Database manager helpers.
@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """get session helper."""
    manager = get_db_manager()
    async with manager.session() as session:
        yield session


async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """db session helper."""
    async with get_session() as session:
        yield session
