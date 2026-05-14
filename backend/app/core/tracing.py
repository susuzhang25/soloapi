"""Tracing module."""
from __future__ import annotations

import contextvars
import functools
import time
import uuid
from typing import Any, Callable, Optional, TypeVar

from app.core.logger import get_logger

logger = get_logger(__name__)

# ── Context Variables ─────────────────────────────────────────────────────────────

# Internal implementation note.
trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "trace_id", default=""
)

# Internal implementation note.
span_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "span_id", default=""
)

# Internal implementation note.
parent_span_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "parent_span_id", default=""
)

# Internal implementation note.
request_start_time_var: contextvars.ContextVar[float] = contextvars.ContextVar(
    "request_start_time", default=0.0
)


# Internal implementation note.

class TracingContext:
    """TracingContext implementation."""

    def __init__(
        self,
        trace_id: Optional[str] = None,
        span_id: Optional[str] = None,
        parent_span_id: Optional[str] = None,
    ):
        self.trace_id = trace_id or generate_trace_id()
        self.span_id = span_id or generate_span_id()
        self.parent_span_id = parent_span_id or ""
        self._tokens: list[contextvars.Token] = []

    def __enter__(self) -> "TracingContext":
        # Internal implementation note.
        self._tokens = [
            trace_id_var.set(self.trace_id),
            span_id_var.set(self.span_id),
            parent_span_id_var.set(self.parent_span_id),
            request_start_time_var.set(time.time()),
        ]
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # Internal implementation note.
        for token in reversed(self._tokens):
            trace_id_var.reset(token)


# Internal implementation note.

def generate_trace_id() -> str:
    """generate trace id helper."""
    return uuid.uuid4().hex[:16]


def generate_span_id() -> str:
    """generate span id helper."""
    return uuid.uuid4().hex[:8]


def get_trace_id() -> str:
    """get trace id helper."""
    return trace_id_var.get() or ""


def get_span_id() -> str:
    """get span id helper."""
    return span_id_var.get() or ""


def get_parent_span_id() -> str:
    """get parent span id helper."""
    return parent_span_id_var.get() or ""


def get_request_duration() -> float:
    """get request duration helper."""
    start_time = request_start_time_var.get()
    if start_time:
        return time.time() - start_time
    return 0.0


def get_tracing_headers() -> dict[str, str]:
    """get tracing headers helper."""
    return {
        "X-Trace-ID": get_trace_id(),
        "X-Span-ID": get_span_id(),
        "X-Parent-Span-ID": get_parent_span_id(),
    }


# Internal implementation note.

F = TypeVar("F", bound=Callable[..., Any])


def traced(
    name: Optional[str] = None,
    extract_args: Optional[list[str]] = None,
    log_result: bool = False,
) -> Callable[[F], F]:
    """traced helper."""

    def decorator(func: F) -> F:
        span_name = name or func.__name__

        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            # Internal implementation note.
            parent_span = get_span_id()

            with TracingContext(
                trace_id=get_trace_id() or generate_trace_id(),
                span_id=generate_span_id(),
                parent_span_id=parent_span,
            ):
                start_time = time.time()

                # Internal implementation note.
                extra = {}
                if extract_args:
                    for arg_name in extract_args:
                        if arg_name in kwargs:
                            extra[arg_name] = str(kwargs[arg_name])[:100]

                logger.info(
                    f"span_start",
                    span_name=span_name,
                    **extra,
                )

                try:
                    result = await func(*args, **kwargs)
                    duration = (time.time() - start_time) * 1000

                    log_data = {
                        "span_name": span_name,
                        "duration_ms": round(duration, 2),
                        "status": "success",
                    }
                    if log_result:
                        log_data["result"] = str(result)[:200]

                    logger.info("span_end", **log_data)
                    return result

                except Exception as e:
                    duration = (time.time() - start_time) * 1000
                    logger.error(
                        "span_error",
                        span_name=span_name,
                        duration_ms=round(duration, 2),
                        error=str(e)[:200],
                    )
                    raise

        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            with TracingContext():
                start_time = time.time()
                logger.info(f"span_start", span_name=span_name)

                try:
                    result = func(*args, **kwargs)
                    duration = (time.time() - start_time) * 1000
                    logger.info(
                        "span_end",
                        span_name=span_name,
                        duration_ms=round(duration, 2),
                    )
                    return result
                except Exception as e:
                    logger.error(
                        "span_error",
                        span_name=span_name,
                        error=str(e)[:200],
                    )
                    raise

        return async_wrapper if asyncio.iscoroutinefunction(func) else sync_wrapper  # type: ignore

    return decorator


def inject_trace_id(func: F) -> F:
    """inject trace id helper."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if "trace_id" not in kwargs:
            kwargs["trace_id"] = get_trace_id()
        return func(*args, **kwargs)

    return wrapper  # type: ignore


# Internal implementation note.

def log_with_trace(
    level: str,
    msg: str,
    **kwargs: Any,
) -> None:
    """log with trace helper."""
    trace_info = {
        "trace_id": get_trace_id(),
        "span_id": get_span_id(),
        "parent_span_id": get_parent_span_id(),
    }

    # Internal implementation note.
    trace_info = {k: v for k, v in trace_info.items() if v}

    log_func = getattr(logger, level)
    log_func(msg, **{**trace_info, **kwargs})


class TracedLogger:
    """TracedLogger implementation."""

    def debug(self, msg: str, **kwargs: Any) -> None:
        log_with_trace("debug", msg, **kwargs)

    def info(self, msg: str, **kwargs: Any) -> None:
        log_with_trace("info", msg, **kwargs)

    def warning(self, msg: str, **kwargs: Any) -> None:
        log_with_trace("warning", msg, **kwargs)

    def error(self, msg: str, **kwargs: Any) -> None:
        log_with_trace("error", msg, **kwargs)

    def exception(self, msg: str, **kwargs: Any) -> None:
        kwargs["trace_id"] = get_trace_id()
        kwargs["span_id"] = get_span_id()
        logger.exception(msg, **kwargs)


# Internal implementation note.

class MetricsCollector:
    """MetricsCollector implementation."""

    def __init__(self):
        self._metrics: dict[str, list[float]] = {}

    def record(self, name: str, duration_ms: float) -> None:
        """record helper."""
        if name not in self._metrics:
            self._metrics[name] = []
        self._metrics[name].append(duration_ms)

    def get_stats(self, name: str) -> dict[str, float]:
        """get stats helper."""
        if name not in self._metrics or not self._metrics[name]:
            return {"count": 0, "avg": 0, "min": 0, "max": 0, "p95": 0}

        values = sorted(self._metrics[name])
        count = len(values)
        return {
            "count": count,
            "avg": sum(values) / count,
            "min": values[0],
            "max": values[-1],
            "p95": values[int(count * 0.95)] if count > 1 else values[0],
        }

    def clear(self, name: Optional[str] = None) -> None:
        """clear helper."""
        if name:
            self._metrics.pop(name, None)
        else:
            self._metrics.clear()


# Internal implementation note.
_metrics_collector: Optional[MetricsCollector] = None


def get_metrics_collector() -> MetricsCollector:
    """get metrics collector helper."""
    global _metrics_collector
    if _metrics_collector is None:
        _metrics_collector = MetricsCollector()
    return _metrics_collector


# Internal implementation note.

async def tracing_middleware(request, call_next):
    """tracing middleware helper."""
    # Internal implementation note.
    trace_id = request.headers.get("X-Trace-ID") or generate_trace_id()

    with TracingContext(trace_id=trace_id):
        # Internal implementation note.
        response = await call_next(request)
        response.headers["X-Trace-ID"] = get_trace_id()
        response.headers["X-Response-Time"] = str(get_request_duration())
        return response


# Internal implementation note.
import asyncio
