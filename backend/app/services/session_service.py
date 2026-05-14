"""
Session Service（会话管理）
- 为多轮对话维护会话 ID
- 可选：持久化会话上下文到数据库 cache 表
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, Optional

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)


class SessionData:
    __slots__ = ("session_id", "created_at", "last_active", "metadata")

    def __init__(self, session_id: str, metadata: Optional[dict] = None) -> None:
        self.session_id = session_id
        self.created_at = time.time()
        self.last_active = time.time()
        self.metadata: dict[str, Any] = metadata or {}

    def touch(self) -> None:
        self.last_active = time.time()


class SessionService:
    """内存会话管理（TTL = 1 小时，到期自动清理）"""

    TTL = 3600  # 秒

    def __init__(self) -> None:
        self._sessions: dict[str, SessionData] = {}
        self._lock = asyncio.Lock()

    async def get_or_create(
        self,
        session_id: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> SessionData:
        async with self._lock:
            if session_id and session_id in self._sessions:
                session = self._sessions[session_id]
                session.touch()
                if metadata:
                    session.metadata.update(metadata)
                return session

            new_id = session_id or str(uuid.uuid4())
            session = SessionData(new_id, metadata)
            self._sessions[new_id] = session
            return session

    async def get(self, session_id: str) -> Optional[SessionData]:
        async with self._lock:
            session = self._sessions.get(session_id)
            if session:
                session.touch()
            return session

    async def delete(self, session_id: str) -> None:
        async with self._lock:
            self._sessions.pop(session_id, None)

    async def cleanup_expired(self) -> int:
        """清理过期会话，返回清理数量"""
        now = time.time()
        async with self._lock:
            expired = [
                sid
                for sid, s in self._sessions.items()
                if now - s.last_active > self.TTL
            ]
            for sid in expired:
                del self._sessions[sid]
        if expired:
            logger.debug("sessions_cleaned", count=len(expired))
        return len(expired)

    async def run_cleanup_loop(self) -> None:
        """后台定期清理"""
        while True:
            await asyncio.sleep(600)  # 每 10 分钟
            await self.cleanup_expired()


_session_service: Optional[SessionService] = None


def get_session_service() -> SessionService:
    if _session_service is None:
        raise RuntimeError("SessionService not initialized")
    return _session_service


def init_session_service() -> SessionService:
    global _session_service
    _session_service = SessionService()
    return _session_service
