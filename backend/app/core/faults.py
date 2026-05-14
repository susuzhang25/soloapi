"""
统一故障分类（Fault Taxonomy）

用于将上游/网关异常标准化为可观测的 fault_type，便于：
- 日志聚合与报警
- 故障转移策略细化
- 跨项目（CC Switch / LiteLLM / Sub2API 风格）对齐
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Coroutine, Optional

import httpx

from app.core.logger import get_logger

logger = get_logger(__name__)


class FaultType(str, Enum):
    """
    故障类型分类

    参考：
    - LiteLLM: https://docs.litellm.ai/docs/exception_mapping
    - OpenAI: https://platform.openai.com/docs/guides/error-codes
    - Anthropic: https://docs.anthropic.com/claude/reference/errors
    """

    # ── 网络层故障 ────────────────────────────────────────────────────────────────
    NETWORK_ERROR = "network_error"  # DNS 解析失败、TCP 连接失败
    TIMEOUT = "timeout"  # 请求/连接超时
    TLS_ERROR = "tls_error"  # SSL/TLS 握手失败

    # ── HTTP 层故障 ─────────────────────────────────────────────────────────────
    RATE_LIMITED = "rate_limited"  # 429 Too Many Requests
    AUTH_FAILED = "auth_failed"  # 401 Unauthorized / 403 Forbidden
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"  # 503 Service Unavailable
    INTERNAL_ERROR = "internal_error"  # 500 Internal Server Error
    BAD_GATEWAY = "bad_gateway"  # 502 Bad Gateway
    GATEWAY_TIMEOUT = "gateway_timeout"  # 504 Gateway Timeout

    # ── 内容层故障 ──────────────────────────────────────────────────────────────
    POLICY_BLOCKED = "policy_blocked"  # 内容审核不通过
    PROTOCOL_ERROR = "protocol_error"  # 400 Bad Request / 适配错误
    CONTEXT_LENGTH_EXCEEDED = "context_length_exceeded"  # 上下文长度超限

    # ── 资源层故障 ───────────────────────────────────────────────────────────────
    QUOTA_EXCEEDED = "quota_exceeded"  # 额度/配额用完
    MODEL_UNAVAILABLE = "model_unavailable"  # 模型不存在或不可用
    MODEL_OVERLOADED = "model_overloaded"  # 模型过载

    # ── 未知故障 ─────────────────────────────────────────────────────────────────
    UNKNOWN = "unknown"


@dataclass
class FaultAction:
    """故障处理动作配置"""

    # 是否计入供应商故障（触发断路器）
    count_as_failure: bool = True
    # 是否立即切换到下一个供应商
    failover_immediately: bool = False
    # Key 冷却时间（秒），0 表示不冷却
    key_cooldown_seconds: int = 0
    # 是否标记 Key 为无效（需要人工检查）
    mark_key_invalid: bool = False
    # 是否向用户返回错误（不切换供应商）
    return_to_user: bool = False
    # 退避时间（秒）
    backoff_seconds: float = 0.0


# ── 故障处理策略矩阵 ────────────────────────────────────────────────────────────

FAULT_STRATEGIES: dict[FaultType, FaultAction] = {
    # 网络层：熔断供应商，重试下一个
    FaultType.NETWORK_ERROR: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=30,
    ),
    FaultType.TIMEOUT: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=60,
    ),
    FaultType.TLS_ERROR: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=30,
    ),
    # HTTP 429：只换 Key，不熔断供应商
    FaultType.RATE_LIMITED: FaultAction(
        count_as_failure=False,  # 重要：不计入供应商故障
        failover_immediately=False,
        key_cooldown_seconds=120,
        backoff_seconds=1.0,
    ),
    # 认证错误：标记 Key 失效
    FaultType.AUTH_FAILED: FaultAction(
        count_as_failure=False,  # 不是供应商问题，是 Key 问题
        failover_immediately=True,
        key_cooldown_seconds=3600,  # 1小时
        mark_key_invalid=True,
    ),
    # 服务端错误：熔断供应商
    FaultType.UPSTREAM_UNAVAILABLE: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=60,
    ),
    FaultType.INTERNAL_ERROR: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=60,
    ),
    FaultType.BAD_GATEWAY: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=30,
    ),
    FaultType.GATEWAY_TIMEOUT: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=60,
    ),
    # 内容层：返回给用户
    FaultType.POLICY_BLOCKED: FaultAction(
        count_as_failure=False,
        return_to_user=True,
    ),
    FaultType.PROTOCOL_ERROR: FaultAction(
        count_as_failure=False,
        return_to_user=True,
    ),
    FaultType.CONTEXT_LENGTH_EXCEEDED: FaultAction(
        count_as_failure=False,
        return_to_user=True,
    ),
    # 资源层：熔断供应商，尝试下一个
    FaultType.QUOTA_EXCEEDED: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=300,  # 5分钟
    ),
    FaultType.MODEL_UNAVAILABLE: FaultAction(
        count_as_failure=False,
        failover_immediately=True,  # 尝试其他供应商可能支持
    ),
    FaultType.MODEL_OVERLOADED: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=60,
        backoff_seconds=2.0,
    ),
    # 未知错误：保守策略
    FaultType.UNKNOWN: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=30,
    ),
}


def classify_fault(exc: Exception) -> FaultType:
    """
    将异常归类为统一 fault_type。

    增强版：支持更多故障类型和更细粒度的分类
    """
    error_msg = str(exc).lower()

    # 1. 先看 HTTP 状态码（最可靠）
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429:
            return FaultType.RATE_LIMITED
        if code in (401, 403):
            return FaultType.AUTH_FAILED
        if code == 400:
            # 进一步区分 400 类型
            if any(kw in error_msg for kw in ["content filter", "moderation", "safety", "policy"]):
                return FaultType.POLICY_BLOCKED
            if any(kw in error_msg for kw in ["context length", "token limit", "too long", "max tokens"]):
                return FaultType.CONTEXT_LENGTH_EXCEEDED
            return FaultType.PROTOCOL_ERROR
        if code == 404:
            return FaultType.MODEL_UNAVAILABLE
        if code == 408:
            return FaultType.TIMEOUT
        if code == 451:
            return FaultType.POLICY_BLOCKED
        if code == 502:
            return FaultType.BAD_GATEWAY
        if code == 503:
            return FaultType.UPSTREAM_UNAVAILABLE
        if code == 504:
            return FaultType.GATEWAY_TIMEOUT
        if code == 529:  # Anthropic 过载
            return FaultType.MODEL_OVERLOADED
        if 500 <= code < 600:
            return FaultType.INTERNAL_ERROR

    # 2. 再看异常类型
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return FaultType.TIMEOUT
    if isinstance(exc, httpx.TLSError):
        return FaultType.TLS_ERROR
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
        return FaultType.NETWORK_ERROR
    if isinstance(exc, (httpx.ProxyError)):
        return FaultType.NETWORK_ERROR
    if isinstance(exc, (ValueError, TypeError)):
        # 适配/解析异常常见为协议层问题
        return FaultType.PROTOCOL_ERROR

    # 3. 最后看消息关键字兜底
    if any(kw in error_msg for kw in ["ssl", "tls", "certificate", "handshake"]):
        return FaultType.TLS_ERROR
    if any(kw in error_msg for kw in ["dns", "connection refused", "econnrefused", "unreachable"]):
        return FaultType.NETWORK_ERROR
    if "429" in error_msg or "rate limit" in error_msg or "rate_limit" in error_msg:
        return FaultType.RATE_LIMITED
    if "timeout" in error_msg or "timed out" in error_msg:
        return FaultType.TIMEOUT
    if "401" in error_msg or "403" in error_msg or "unauthorized" in error_msg or "forbidden" in error_msg:
        return FaultType.AUTH_FAILED
    if any(kw in error_msg for kw in ["quota", "limit exceeded", "insufficient", "billing", "payment"]):
        return FaultType.QUOTA_EXCEEDED
    if "model" in error_msg and any(kw in error_msg for kw in ["not found", "not support", "unsupported", "invalid model"]):
        return FaultType.MODEL_UNAVAILABLE
    if any(kw in error_msg for kw in ["overloaded", "capacity", "busy", "temporarily unavailable"]):
        return FaultType.MODEL_OVERLOADED
    if any(kw in error_msg for kw in ["content_filter", "safety", "policy", "blocked", "content moderation"]):
        return FaultType.POLICY_BLOCKED
    if any(kw in error_msg for kw in ["json", "decode", "schema", "parse", "invalid request"]):
        return FaultType.PROTOCOL_ERROR
    if any(kw in error_msg for kw in ["context length", "token limit", "too long", "max tokens"]):
        return FaultType.CONTEXT_LENGTH_EXCEEDED
    if any(kw in error_msg for kw in ["503", "502", "504", "upstream", "connect"]):
        return FaultType.UPSTREAM_UNAVAILABLE

    return FaultType.UNKNOWN


def get_fault_action(fault_type: FaultType) -> FaultAction:
    """获取故障处理策略"""
    return FAULT_STRATEGIES.get(fault_type, FAULT_STRATEGIES[FaultType.UNKNOWN])


# ── 便捷函数 ───────────────────────────────────────────────────────────────────

async def should_failover(fault_type: FaultType) -> bool:
    """是否应该故障转移"""
    action = get_fault_action(fault_type)
    return action.failover_immediately


def get_key_cooldown(fault_type: FaultType) -> int:
    """获取 Key 冷却时间"""
    action = get_fault_action(fault_type)
    return action.key_cooldown_seconds


def should_count_as_failure(fault_type: FaultType) -> bool:
    """是否应该计入供应商故障（触发断路器）"""
    action = get_fault_action(fault_type)
    return action.count_as_failure


def should_return_to_user(fault_type: FaultType) -> bool:
    """是否应该直接向用户返回错误"""
    action = get_fault_action(fault_type)
    return action.return_to_user


class FaultHandler:
    """
    故障处理器 - 根据故障类型执行相应策略
    """

    def __init__(self):
        self._handlers: dict[FaultType, Callable[..., Coroutine]] = {
            FaultType.RATE_LIMITED: self._handle_rate_limit,
            FaultType.AUTH_FAILED: self._handle_auth_error,
        }

    async def handle(
        self,
        fault_type: FaultType,
        provider_id: str,
        api_key: Optional[str],
        error: Exception,
    ) -> FaultAction:
        """处理故障"""
        action = get_fault_action(fault_type)

        # 执行特定类型的处理器
        handler = self._handlers.get(fault_type)
        if handler:
            try:
                await handler(provider_id, api_key, error)
            except Exception as e:
                logger.warning(
                    "fault_handler_failed",
                    fault_type=fault_type.value,
                    error=str(e),
                )

        # 退避
        if action.backoff_seconds > 0:
            await asyncio.sleep(action.backoff_seconds)

        return action

    async def _handle_rate_limit(
        self,
        provider_id: str,
        api_key: Optional[str],
        error: Exception,
    ) -> None:
        """处理限流"""
        logger.info(
            "rate_limit_hit",
            provider_id=provider_id,
            key_preview=api_key[:8] + "..." if api_key else None,
        )

    async def _handle_auth_error(
        self,
        provider_id: str,
        api_key: Optional[str],
        error: Exception,
    ) -> None:
        """处理认证错误"""
        logger.warning(
            "auth_error_detected",
            provider_id=provider_id,
            key_preview=api_key[:8] + "..." if api_key else None,
            error=str(error)[:100],
        )
