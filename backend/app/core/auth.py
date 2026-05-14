"""
网关 API Key 认证依赖
- require_auth=False 时直接放行（开发模式）
- require_auth=True 时验证 Authorization: Bearer <key> 或 x-api-key 请求头
  先检查 .env GATEWAY_API_KEYS 静态列表，再查 api_keys 数据库表
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)


@dataclass
class Principal:
    """认证身份"""
    key_id: Optional[str] = None
    user_id: Optional[str] = None
    auth_method: str = "none"  # none | static | project_key


def _extract_raw_key(request: Request) -> str:
    """从请求头提取原始密钥字符串"""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-api-key", "").strip()


async def verify_gateway_key(request: Request) -> Principal:
    """
    FastAPI Dependency：验证网关 API Key。

    Returns:
        Principal 对象（key_id, user_id, auth_method）
    Raises:
        HTTP 401 — 无效或过期的 key
    """
    settings = get_settings()

    if not settings.require_auth:
        return Principal()

    raw_key = _extract_raw_key(request)
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key. Use 'Authorization: Bearer <key>' or 'x-api-key' header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 1. 检查 .env 静态 key
    static_keys = settings.gateway_api_keys_set
    if static_keys and raw_key in static_keys:
        return Principal(auth_method="static")

    # 2. 检查数据库动态 key
    from app.services.api_key_service import get_api_key_service
    try:
        key_service = get_api_key_service()
    except RuntimeError:
        logger.error("api_key_service_not_initialized")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Auth service unavailable.",
        )

    key_data = await key_service.verify(raw_key)
    if not key_data:
        client = request.client.host if request.client else "unknown"
        logger.warning("invalid_api_key_attempt", client_ip=client)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return Principal(
        key_id=key_data["id"],
        user_id=key_data.get("user_id"),
        auth_method="project_key",
    )


async def optional_gateway_key(request: Request) -> Principal:
    """
    不要求认证，但如果请求携带有效 Key 也解析 Principal。
    require_auth=False 时使用，便于日志记录。
    """
    raw_key = _extract_raw_key(request)
    if not raw_key:
        return Principal()

    settings = get_settings()
    static_keys = settings.gateway_api_keys_set
    if static_keys and raw_key in static_keys:
        return Principal(auth_method="static")

    from app.services.api_key_service import get_api_key_service
    try:
        key_service = get_api_key_service()
        key_data = await key_service.verify(raw_key)
        if key_data:
            return Principal(
                key_id=key_data["id"],
                user_id=key_data.get("user_id"),
                auth_method="project_key",
            )
    except RuntimeError:
        pass

    return Principal()
