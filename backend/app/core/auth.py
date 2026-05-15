"""Auth module."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.logger import get_logger

logger = get_logger(__name__)


@dataclass
class Principal:
    """Principal implementation."""
    key_id: Optional[str] = None
    user_id: Optional[str] = None
    auth_method: str = "none"  # none | project_key


def _extract_raw_key(request: Request) -> str:
    """ extract raw key helper."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-api-key", "").strip()


async def verify_gateway_key(request: Request) -> Principal:
    """verify gateway key helper."""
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
    """optional gateway key helper."""
    raw_key = _extract_raw_key(request)
    if not raw_key:
        return Principal()

    settings = get_settings()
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
