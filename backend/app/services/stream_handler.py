"""
流式响应处理器

优化的流式响应管理，支持：
- 资源自动清理
- 异常安全处理
- 流状态监控
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import AsyncGenerator, Callable, Optional

from app.core.logger import get_logger
from app.core.tracing import get_trace_id, log_with_trace

logger = get_logger(__name__)


class StreamState(Enum):
    """流状态"""
    INIT = "init"
    ACTIVE = "active"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class StreamMetrics:
    """流式响应指标"""
    request_id: str
    start_time: float = field(default_factory=asyncio.get_event_loop().time)
    end_time: Optional[float] = None
    chunk_count: int = 0
    total_bytes: int = 0
    first_chunk_time: Optional[float] = None
    state: StreamState = StreamState.INIT
    error: Optional[str] = None

    @property
    def duration(self) -> float:
        """流持续时间"""
        if self.end_time:
            return self.end_time - self.start_time
        return asyncio.get_event_loop().time() - self.start_time

    @property
    def ttfb(self) -> Optional[float]:
        """首字节时间（Time To First Byte）"""
        if self.first_chunk_time:
            return self.first_chunk_time - self.start_time
        return None


class StreamHandler:
    """
    流式响应处理器

    功能：
    - 资源自动清理
    - 异常安全处理
    - 流状态监控
    """

    def __init__(self):
        self._active_streams: dict[str, asyncio.Task] = {}
        self._metrics: dict[str, StreamMetrics] = {}
        self._lock = asyncio.Lock()

    async def handle(
        self,
        stream_gen: AsyncGenerator[str, None],
        request_id: str,
        on_chunk: Optional[Callable[[str], None]] = None,
    ) -> AsyncGenerator[str, None]:
        """
        处理流式响应

        Args:
            stream_gen: 原始流生成器
            request_id: 请求 ID
            on_chunk: 每收到一个 chunk 的回调

        Yields:
            str: SSE 格式的 chunk
        """
        metrics = StreamMetrics(request_id=request_id)
        self._metrics[request_id] = metrics
        metrics.state = StreamState.ACTIVE

        try:
            async for chunk in stream_gen:
                # 记录首字节时间
                if metrics.first_chunk_time is None:
                    metrics.first_chunk_time = asyncio.get_event_loop().time()

                metrics.chunk_count += 1
                metrics.total_bytes += len(chunk.encode("utf-8"))

                if on_chunk:
                    try:
                        on_chunk(chunk)
                    except Exception as e:
                        logger.warning(
                            "stream_chunk_callback_failed",
                            request_id=request_id,
                            error=str(e),
                        )

                yield chunk

            # 正常完成
            metrics.end_time = asyncio.get_event_loop().time()
            metrics.state = StreamState.COMPLETED

            log_with_trace(
                "info",
                "stream_completed",
                request_id=request_id,
                chunks=metrics.chunk_count,
                duration_ms=round(metrics.duration * 1000, 2),
                ttfb_ms=round(metrics.ttfb * 1000, 2) if metrics.ttfb else None,
            )

        except asyncio.CancelledError:
            metrics.state = StreamState.CANCELLED
            log_with_trace(
                "warning",
                "stream_cancelled",
                request_id=request_id,
                chunks=metrics.chunk_count,
            )
            raise

        except Exception as e:
            metrics.state = StreamState.ERROR
            metrics.error = str(e)[:200]
            log_with_trace(
                "error",
                "stream_error",
                request_id=request_id,
                error=str(e)[:200],
            )
            raise

        finally:
            await self._cleanup(request_id)

    async def _cleanup(self, request_id: str) -> None:
        """清理流资源"""
        async with self._lock:
            if request_id in self._active_streams:
                task = self._active_streams.pop(request_id)
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass

            # 清理过期的 metrics（保留 1 小时）
            now = asyncio.get_event_loop().time()
            expired = [
                rid
                for rid, m in self._metrics.items()
                if m.end_time and now - m.end_time > 3600
            ]
            for rid in expired:
                del self._metrics[rid]

    async def register_task(self, request_id: str, task: asyncio.Task) -> None:
        """注册后台任务"""
        async with self._lock:
            self._active_streams[request_id] = task

    def get_metrics(self, request_id: str) -> Optional[StreamMetrics]:
        """获取流指标"""
        return self._metrics.get(request_id)

    def get_active_count(self) -> int:
        """获取活跃流数量"""
        return len(self._active_streams)

    async def cancel_stream(self, request_id: str) -> bool:
        """取消指定流"""
        async with self._lock:
            if request_id not in self._active_streams:
                return False

            task = self._active_streams.pop(request_id)
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

            if request_id in self._metrics:
                self._metrics[request_id].state = StreamState.CANCELLED

            return True

    async def cancel_all(self) -> int:
        """取消所有活跃流"""
        count = 0
        async with self._lock:
            for request_id, task in list(self._active_streams.items()):
                if not task.done():
                    task.cancel()
                    count += 1
                if request_id in self._metrics:
                    self._metrics[request_id].state = StreamState.CANCELLED

            self._active_streams.clear()

        return count


# 全局实例
_stream_handler: Optional[StreamHandler] = None


def get_stream_handler() -> StreamHandler:
    """获取全局流处理器"""
    global _stream_handler
    if _stream_handler is None:
        _stream_handler = StreamHandler()
    return _stream_handler
