"""
数据库引擎与会话管理

支持 SQLite（开发）和 PostgreSQL（生产）。
所有服务通过 get_session() 上下文管理器获取 AsyncSession，
FastAPI 路由通过 Depends(db_session) 注入。

切换数据库只需修改 DB_URL 环境变量：
  SQLite:      sqlite+aiosqlite:///./api_gateway.db
  PostgreSQL:  postgresql+asyncpg://user:pass@host/dbname
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

from sqlalchemy import event, text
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
    """
    初始化全局异步引擎。应在应用启动时调用一次。

    :param db_url: 数据库连接串，如
        "sqlite+aiosqlite:///./api_gateway.db"
        "postgresql+asyncpg://user:pass@localhost/dbname"
    """
    global _engine, _session_factory

    is_sqlite = "sqlite" in db_url
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    _engine = create_async_engine(
        db_url,
        connect_args=connect_args,
        echo=False,
        # SQLite 不支持连接池；PostgreSQL 使用默认池
        pool_pre_ping=not is_sqlite,
    )

    # SQLite 需要每个连接开启外键约束
    if is_sqlite:
        @event.listens_for(_engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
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
    """
    服务层使用的异步会话上下文管理器。

    用法：
        async with get_session() as session:
            result = await session.exec(select(Provider))
    """
    if _session_factory is None:
        raise RuntimeError("Database engine not initialized. Call init_engine() first.")
    async with _session_factory() as session:
        yield session


async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI 路由依赖注入用的会话生成器。

    用法：
        @router.get("/providers")
        async def list_providers(session: AsyncSession = Depends(db_session)):
            ...
    """
    async with get_session() as session:
        yield session


async def create_all_tables() -> None:
    """
    创建所有 SQLModel 定义的表（仅用于开发环境）。
    生产环境应使用 Alembic 迁移。
    """
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def dispose_engine() -> None:
    """应用关闭时释放连接池"""
    if _engine is not None:
        await _engine.dispose()
