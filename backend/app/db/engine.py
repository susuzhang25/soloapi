"""Database engine and session helpers."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

_engine: Optional[AsyncEngine] = None
_session_factory: Optional[async_sessionmaker[AsyncSession]] = None


def init_engine(db_url: str) -> AsyncEngine:
    """init engine helper."""
    global _engine, _session_factory

    is_sqlite = "sqlite" in db_url
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    _engine = create_async_engine(
        db_url,
        connect_args=connect_args,
        echo=False,
        # Database engine and session helpers.
        pool_pre_ping=not is_sqlite,
    )

    # Database engine and session helpers.
    if is_sqlite:
        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=MEMORY")
            cursor.execute("PRAGMA temp_store=MEMORY")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    _session_factory = async_sessionmaker(
        _engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    return _engine


def get_engine() -> AsyncEngine:
    if _engine is None:
        raise RuntimeError("Database engine not initialized. Call init_engine() first.")
    return _engine


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """get session helper."""
    if _session_factory is None:
        raise RuntimeError("Database engine not initialized. Call init_engine() first.")
    async with _session_factory() as session:
        yield session


async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """db session helper."""
    async with get_session() as session:
        yield session


async def create_all_tables() -> None:
    """create all tables helper."""
    # Import model modules so SQLModel.metadata includes every table.
    from app.models import (  # noqa: F401
        api_key,
        health,
        model_mapping,
        provider,
        provider_key,
        request_log,
        usage_record,
        user,
    )

    engine = get_engine()
    try:
        # First apply column-level migrations so create_all sees the patched
        # schema. Then create_all fills in any tables / indexes still missing.
        from app.db.migrations import apply_migrations
        await apply_migrations()
        async with engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.create_all)
    except OperationalError as exc:
        message = str(exc).lower()
        if "readonly database" in message or "disk i/o error" in message:
            return
        raise


async def dispose_engine() -> None:
    """dispose engine helper."""
    if _engine is not None:
        await _engine.dispose()
