"""
链路追踪与结构化日志

提供分布式追踪能力，支持：
- 请求链路追踪（trace_id）
- 结构化日志输出
- 性能指标收集
"""
from __future__ import annotations

import contextvars
import functools
import time
import uuid
from typing import Any, Callable, Optional, TypeVar

from app.core.logger import get_logger

logger = get_logger(__name__)

# ── Context Variables ─────────────────────────────────────────────────────────────

# 当前请求的追踪 ID
trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "trace_id", default=""
)

# 当前请求的 Span ID（用于嵌套调用）
span_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "span_id", default=""
)

# 父 Span ID
parent_span_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "parent_span_id", default=""
)

# 请求开始时间
request_start_time_var: contextvars.ContextVar[float] = contextvars.ContextVar(
    "request_start_time", default=0.0
)


# ── 追踪上下文管理 ───────────────────────────────────────────────────────────────

class TracingContext:
    """
    链路追踪上下文管理器

    用法：
        with TracingContext(trace_id="abc-123"):
            # 在这里的代码可以获取到 trace_id
            current_id = get_trace_id()
    """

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
        # 保存上下文变量
        self._tokens = [
            trace_id_var.set(self.trace_id),
            span_id_var.set(self.span_id),
            parent_span_id_var.set(self.parent_span_id),
            request_start_time_var.set(time.time()),
        ]
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # 恢复上下文变量
        for token in reversed(self._tokens):
            trace_id_var.reset(token)


# ── 便捷函数 ───────────────────────────────────────────────────────────────────

def generate_trace_id() -> str:
    """生成追踪 ID"""
    return uuid.uuid4().hex[:16]


def generate_span_id() -> str:
    """生成 Span ID"""
    return uuid.uuid4().hex[:8]


def get_trace_id() -> str:
    """获取当前追踪 ID"""
    return trace_id_var.get() or ""


def get_span_id() -> str:
    """获取当前 Span ID"""
    return span_id_var.get() or ""


def get_parent_span_id() -> str:
    """获取父 Span ID"""
    return parent_span_id_var.get() or ""


def get_request_duration() -> float:
    """获取请求持续时间（秒）"""
    start_time = request_start_time_var.get()
    if start_time:
        return time.time() - start_time
    return 0.0


def get_tracing_headers() -> dict[str, str]:
    """
    获取追踪相关的 HTTP Headers

    用于传递追踪信息到上游服务
    """
    return {
        "X-Trace-ID": get_trace_id(),
        "X-Span-ID": get_span_id(),
        "X-Parent-Span-ID": get_parent_span_id(),
    }


# ── 装饰器 ─────────────────────────────────────────────────────────────────────

F = TypeVar("F", bound=Callable[..., Any])


def traced(
    name: Optional[str] = None,
    extract_args: Optional[list[str]] = None,
    log_result: bool = False,
) -> Callable[[F], F]:
    """
    自动追踪装饰器

    用法：
        @traced(name="chat_completion")
        async def chat(request: UnifiedRequest) -> UnifiedResponse:
            ...

    Args:
        name: Span 名称（默认为函数名）
        extract_args: 要从参数中提取的字段名列表
        log_result: 是否记录返回值
    """

    def decorator(func: F) -> F:
        span_name = name or func.__name__

        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            # 如果已经在追踪上下文中，创建子 Span
            parent_span = get_span_id()

            with TracingContext(
                trace_id=get_trace_id() or generate_trace_id(),
                span_id=generate_span_id(),
                parent_span_id=parent_span,
            ):
                start_time = time.time()

                # 提取关键参数用于日志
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
    """
    注入 trace_id 到函数参数的装饰器

    用法：
        @inject_trace_id
        def my_function(request_id: str, trace_id: str = ""):
            # trace_id 会自动注入
            ...
    """

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if "trace_id" not in kwargs:
            kwargs["trace_id"] = get_trace_id()
        return func(*args, **kwargs)

    return wrapper  # type: ignore


# ── 结构化日志帮助函数 ───────────────────────────────────────────────────────────

def log_with_trace(
    level: str,
    msg: str,
    **kwargs: Any,
) -> None:
    """
    自动添加追踪信息的日志记录

    用法：
        log_with_trace("info", "processing_request", model="gpt-4")
    """
    trace_info = {
        "trace_id": get_trace_id(),
        "span_id": get_span_id(),
        "parent_span_id": get_parent_span_id(),
    }

    # 过滤掉空值
    trace_info = {k: v for k, v in trace_info.items() if v}

    log_func = getattr(logger, level)
    log_func(msg, **{**trace_info, **kwargs})


class TracedLogger:
    """
    自动携带追踪信息的日志记录器

    用法：
        with TracingContext(trace_id="abc"):
            traced_log = TracedLogger()
            traced_log.info("request_started", model="gpt-4")
            # 自动包含 trace_id
    """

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


# ── 性能指标收集 ─────────────────────────────────────────────────────────────────

class MetricsCollector:
    """
    性能指标收集器

    收集关键路径的性能指标
    """

    def __init__(self):
        self._metrics: dict[str, list[float]] = {}

    def record(self, name: str, duration_ms: float) -> None:
        """记录指标"""
        if name not in self._metrics:
            self._metrics[name] = []
        self._metrics[name].append(duration_ms)

    def get_stats(self, name: str) -> dict[str, float]:
        """获取统计信息"""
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
        """清除指标"""
        if name:
            self._metrics.pop(name, None)
        else:
            self._metrics.clear()


# 全局指标收集器
_metrics_collector: Optional[MetricsCollector] = None


def get_metrics_collector() -> MetricsCollector:
    """获取全局指标收集器"""
    global _metrics_collector
    if _metrics_collector is None:
        _metrics_collector = MetricsCollector()
    return _metrics_collector


# ── FastAPI 中间件 ─────────────────────────────────────────────────────────────

async def tracing_middleware(request, call_next):
    """
    FastAPI 追踪中间件

    自动为每个请求添加追踪上下文
    """
    # 从请求头获取 trace_id（如果有）
    trace_id = request.headers.get("X-Trace-ID") or generate_trace_id()

    with TracingContext(trace_id=trace_id):
        # 添加 trace_id 到响应头
        response = await call_next(request)
        response.headers["X-Trace-ID"] = get_trace_id()
        response.headers["X-Response-Time"] = str(get_request_duration())
        return response


# 导入 asyncio 用于装饰器检查
import asyncio
