"""Admin login & session management (no gateway auth required)."""
from __future__ import annotations

import hashlib
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.db.engine import db_session
from app.models.user import User
from app.services.session_service import get_session_service

router = APIRouter(tags=["Auth"])


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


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

    if _hash_password(data.password) != user.password_hash:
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
        password_hash=_hash_password(data.password),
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
    """Admin session auth dependency. Verifies the session token in Authorization header."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing token",
        )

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
