"""Stream Handler module."""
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
    """StreamState implementation."""
    INIT = "init"
    ACTIVE = "active"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class StreamMetrics:
    """StreamMetrics implementation."""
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
        """duration helper."""
        if self.end_time:
            return self.end_time - self.start_time
        return asyncio.get_event_loop().time() - self.start_time

    @property
    def ttfb(self) -> Optional[float]:
        """ttfb helper."""
        if self.first_chunk_time:
            return self.first_chunk_time - self.start_time
        return None


class StreamHandler:
    """StreamHandler implementation."""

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
        """handle helper."""
        metrics = StreamMetrics(request_id=request_id)
        self._metrics[request_id] = metrics
        metrics.state = StreamState.ACTIVE

        try:
            async for chunk in stream_gen:
                # Internal implementation note.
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

            # Internal implementation note.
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
        """ cleanup helper."""
        async with self._lock:
            if request_id in self._active_streams:
                task = self._active_streams.pop(request_id)
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass

            # Internal implementation note.
            now = asyncio.get_event_loop().time()
            expired = [
                rid
                for rid, m in self._metrics.items()
                if m.end_time and now - m.end_time > 3600
            ]
            for rid in expired:
                del self._metrics[rid]

    async def register_task(self, request_id: str, task: asyncio.Task) -> None:
        """register task helper."""
        async with self._lock:
            self._active_streams[request_id] = task

    def get_metrics(self, request_id: str) -> Optional[StreamMetrics]:
        """get metrics helper."""
        return self._metrics.get(request_id)

    def get_active_count(self) -> int:
        """get active count helper."""
        return len(self._active_streams)

    async def cancel_stream(self, request_id: str) -> bool:
        """cancel stream helper."""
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
        """cancel all helper."""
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


# Internal implementation note.
_stream_handler: Optional[StreamHandler] = None


def get_stream_handler() -> StreamHandler:
    """get stream handler helper."""
    global _stream_handler
    if _stream_handler is None:
        _stream_handler = StreamHandler()
    return _stream_handler
