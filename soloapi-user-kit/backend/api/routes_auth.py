"""Admin login & session management (no gateway auth required).

PORTING NOTE: This file imports from ``app.core.security`` and
``app.services.session_service``. When copying to a new project, update
these import paths to match your project layout. The session service is
provided in ``soloapi-user-kit/backend/core/session.py`` — you can either
use that file directly or adapt the import below.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.security import hash_password, verify_password
from app.db.engine import db_session
from app.models.user import User
from app.services.session_service import get_session_service

router = APIRouter(tags=["Auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: str
    token: str


class SetupStatusResponse(BaseModel):
    needs_setup: bool


async def _admin_count(session: AsyncSession) -> int:
    result = await session.exec(select(func.count()).select_from(User).where(User.role == "admin"))
    return int(result.one() or 0)


@router.get("/auth/setup-status", summary="Check whether initial admin setup is required")
async def setup_status(session: AsyncSession = Depends(db_session)) -> SetupStatusResponse:
    """Return whether the instance still needs its first admin account."""
    return SetupStatusResponse(needs_setup=(await _admin_count(session)) == 0)


@router.post("/auth/login", summary="User login")
async def login(data: LoginRequest, session: AsyncSession = Depends(db_session)) -> LoginResponse:
    """Authenticate a user with username and password."""
    stmt = select(User).where(User.username == data.username)
    result = await session.exec(stmt)
    user = result.first()

    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    if not user.password_hash:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Password is not set for this account")

    if not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    if user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    user.last_login_at = int(time.time())
    session.add(user)
    await session.commit()

    svc = get_session_service()
    session_data = await svc.get_or_create(
        metadata={"user_id": user.id, "username": user.username, "role": user.role},
    )

    return LoginResponse(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        token=session_data.session_id,
    )


@router.post("/auth/register-admin", summary="Register admin")
async def register_admin(data: LoginRequest, session: AsyncSession = Depends(db_session)) -> LoginResponse:
    """Create an admin account for initial system setup."""
    if await _admin_count(session) > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Initial setup is already complete",
        )

    stmt = select(User).where(User.username == data.username)
    result = await session.exec(stmt)
    existing = result.first()

    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")

    user = User(
        username=data.username,
        display_name=data.username,
        password_hash=hash_password(data.password),
        role="admin",
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return LoginResponse(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        token="",
    )


async def verify_admin_session(request: Request):
    """Verify the bearer session token belongs to an *admin* user.

    Intended as a FastAPI ``Depends`` for endpoints under ``/api/admin/*``.
    """
    session_data = await _verify_session(request)
    if session_data.metadata.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return session_data


async def verify_user_session(request: Request):
    """Verify the bearer session token belongs to *any* authenticated user.

    Used by ``/api/user/*`` endpoints — every logged-in user can manage
    their own keys / view their own logs regardless of role.
    """
    return await _verify_session(request)


async def _verify_session(request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing token",
        )
    token = auth[7:].strip()

    svc = get_session_service()
    session_data = await svc.get(token)
    if not session_data or not session_data.metadata.get("user_id"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )
    return session_data


@router.post("/auth/logout")
async def logout(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        await get_session_service().delete(token)
    return {"message": "Logged out"}
