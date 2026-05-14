"""
数据库连接池管理

优化的数据库连接池，支持：
- 连接池大小管理
- 连接健康检查
- 自动重连
"""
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
    """
    数据库连接池管理器

    功能：
    - 连接池大小管理
    - 连接健康检查
    - 连接池统计
    """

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
        """初始化数据库引擎"""
        is_sqlite = "sqlite" in self.db_url
        connect_args = {"check_same_thread": False} if is_sqlite else {}

        pool_config = {}
        if not is_sqlite:
            # PostgreSQL 使用连接池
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

        # SQLite 外键约束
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
        """
        数据库会话上下文

        自动处理提交、回滚和关闭
        """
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
        """数据库健康检查"""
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
        """获取连接池统计"""
        if self._engine is None:
            return {}

        pool = self._engine.pool
        return {
            "size": pool.size() if hasattr(pool, "size") else -1,
            "checked_in": pool.checkedin() if hasattr(pool, "checkedin") else -1,
            "checked_out": pool.checkedout() if hasattr(pool, "checkedout") else -1,
        }

    async def create_tables(self) -> None:
        """创建所有表"""
        if self._engine is None:
            raise RuntimeError("Database not initialized")

        async with self._engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.create_all)
        logger.info("database_tables_created")

    async def dispose(self) -> None:
        """释放连接池"""
        if self._engine:
            await self._engine.dispose()
            logger.info("database_disposed")


# 全局实例
_db_manager: Optional[DatabaseManager] = None


def get_db_manager() -> DatabaseManager:
    """获取数据库管理器"""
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


# 便捷函数
@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """获取数据库会话"""
    manager = get_db_manager()
    async with manager.session() as session:
        yield session


async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖注入用的会话"""
    async with get_session() as session:
        yield session
