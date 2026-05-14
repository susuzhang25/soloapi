"""Faults module."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Coroutine, Optional

import httpx

from app.core.logger import get_logger

logger = get_logger(__name__)


class FaultType(str, Enum):
    """FaultType implementation."""

    # Internal implementation note.
    NETWORK_ERROR = "network_error"  # Internal implementation note.
    TIMEOUT = "timeout"  # Internal implementation note.
    TLS_ERROR = "tls_error"  # Internal implementation note.

    # Internal implementation note.
    RATE_LIMITED = "rate_limited"  # 429 Too Many Requests
    AUTH_FAILED = "auth_failed"  # 401 Unauthorized / 403 Forbidden
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"  # 503 Service Unavailable
    INTERNAL_ERROR = "internal_error"  # 500 Internal Server Error
    BAD_GATEWAY = "bad_gateway"  # 502 Bad Gateway
    GATEWAY_TIMEOUT = "gateway_timeout"  # 504 Gateway Timeout

    # Internal implementation note.
    POLICY_BLOCKED = "policy_blocked"  # Internal implementation note.
    PROTOCOL_ERROR = "protocol_error"  # Internal implementation note.
    CONTEXT_LENGTH_EXCEEDED = "context_length_exceeded"  # Internal implementation note.

    # Internal implementation note.
    QUOTA_EXCEEDED = "quota_exceeded"  # Internal implementation note.
    MODEL_UNAVAILABLE = "model_unavailable"  # Internal implementation note.
    MODEL_OVERLOADED = "model_overloaded"  # Internal implementation note.

    # Internal implementation note.
    UNKNOWN = "unknown"


@dataclass
class FaultAction:
    """FaultAction implementation."""

    # Internal implementation note.
    count_as_failure: bool = True
    # Internal implementation note.
    failover_immediately: bool = False
    # Internal implementation note.
    key_cooldown_seconds: int = 0
    # Internal implementation note.
    mark_key_invalid: bool = False
    # Internal implementation note.
    return_to_user: bool = False
    # Internal implementation note.
    backoff_seconds: float = 0.0


# Internal implementation note.

FAULT_STRATEGIES: dict[FaultType, FaultAction] = {
    # Internal implementation note.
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
    # Internal implementation note.
    FaultType.RATE_LIMITED: FaultAction(
        count_as_failure=False,  # Internal implementation note.
        failover_immediately=False,
        key_cooldown_seconds=120,
        backoff_seconds=1.0,
    ),
    # Internal implementation note.
    FaultType.AUTH_FAILED: FaultAction(
        count_as_failure=False,  # Internal implementation note.
        failover_immediately=True,
        key_cooldown_seconds=3600,  # Internal implementation note.
        mark_key_invalid=True,
    ),
    # Internal implementation note.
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
    # Internal implementation note.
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
    # Internal implementation note.
    FaultType.QUOTA_EXCEEDED: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=300,  # Internal implementation note.
    ),
    FaultType.MODEL_UNAVAILABLE: FaultAction(
        count_as_failure=False,
        failover_immediately=True,  # Internal implementation note.
    ),
    FaultType.MODEL_OVERLOADED: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=60,
        backoff_seconds=2.0,
    ),
    # Internal implementation note.
    FaultType.UNKNOWN: FaultAction(
        count_as_failure=True,
        failover_immediately=True,
        key_cooldown_seconds=30,
    ),
}


def classify_fault(exc: Exception) -> FaultType:
    """classify fault helper."""
    error_msg = str(exc).lower()

    # Internal implementation note.
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429:
            return FaultType.RATE_LIMITED
        if code in (401, 403):
            return FaultType.AUTH_FAILED
        if code == 400:
            # Internal implementation note.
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
        if code == 529:  # Internal implementation note.
            return FaultType.MODEL_OVERLOADED
        if 500 <= code < 600:
            return FaultType.INTERNAL_ERROR

    # Internal implementation note.
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return FaultType.TIMEOUT
    tls_error = getattr(httpx, "TLSError", ())
    if tls_error and isinstance(exc, tls_error):
        return FaultType.TLS_ERROR
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
        return FaultType.NETWORK_ERROR
    if isinstance(exc, (httpx.ProxyError)):
        return FaultType.NETWORK_ERROR
    if isinstance(exc, (ValueError, TypeError)):
        # Internal implementation note.
        return FaultType.PROTOCOL_ERROR

    # Internal implementation note.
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
    """get fault action helper."""
    return FAULT_STRATEGIES.get(fault_type, FAULT_STRATEGIES[FaultType.UNKNOWN])


# Internal implementation note.

async def should_failover(fault_type: FaultType) -> bool:
    """should failover helper."""
    action = get_fault_action(fault_type)
    return action.failover_immediately


def get_key_cooldown(fault_type: FaultType) -> int:
    """get key cooldown helper."""
    action = get_fault_action(fault_type)
    return action.key_cooldown_seconds


def should_count_as_failure(fault_type: FaultType) -> bool:
    """should count as failure helper."""
    action = get_fault_action(fault_type)
    return action.count_as_failure


def should_return_to_user(fault_type: FaultType) -> bool:
    """should return to user helper."""
    action = get_fault_action(fault_type)
    return action.return_to_user


class FaultHandler:
    """FaultHandler implementation."""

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
        """handle helper."""
        action = get_fault_action(fault_type)

        # Internal implementation note.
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

        # Internal implementation note.
        if action.backoff_seconds > 0:
            await asyncio.sleep(action.backoff_seconds)

        return action

    async def _handle_rate_limit(
        self,
        provider_id: str,
        api_key: Optional[str],
        error: Exception,
    ) -> None:
        """ handle rate limit helper."""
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
        """ handle auth error helper."""
        logger.warning(
            "auth_error_detected",
            provider_id=provider_id,
            key_preview=api_key[:8] + "..." if api_key else None,
            error=str(error)[:100],
        )
