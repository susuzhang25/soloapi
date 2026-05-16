"""User-facing API routes (for normal users).

PORTING NOTE: Update the import paths below to match your project layout.
The ``verify_user_session`` dependency comes from ``routes_auth.py`` in this
same kit. The ``db_session`` dependency and ``ModelPricing`` / ``Provider``
models are project-specific — replace the ``/models`` endpoint with whatever
your project exposes to users, or remove it entirely.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.routes_auth import verify_user_session
from app.core.logger import get_logger
from app.core.security import hash_password, verify_password
from app.db.engine import db_session
from app.models.api_key import ApiKeyCreate
from app.models.provider import ModelPricing, Provider
from app.services.api_key_service import get_api_key_service
from app.services.session_service import SessionData
from app.services.user_service import get_user_service

logger = get_logger(__name__)
router = APIRouter(prefix="/api/user", tags=["User"])


def _get_user_id(session: SessionData) -> str:
    uid = session.metadata.get("user_id")
    if not uid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User ID not found in session")
    return uid


# ── /me — profile + password ─────────────────────────────────────────────────


class ChangePasswordBody(BaseModel):
    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=4)


@router.get("/me", summary="Current user profile")
async def get_me(session: SessionData = Depends(verify_user_session)) -> dict:
    """Return the profile of the user owning this session.

    Used by the layout header to show display name / role and by the
    settings panel to render account info without an extra round-trip
    through ``/api/admin/users/{id}``.
    """
    uid = _get_user_id(session)
    user = await get_user_service().get(uid)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "status": user.status,
        "balance": user.balance,
        "notes": user.notes,
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
    }


@router.post("/me/password", summary="Change my password")
async def change_my_password(
    data: ChangePasswordBody,
    session: SessionData = Depends(verify_user_session),
) -> dict:
    """Verify old password, then write the new hash."""
    uid = _get_user_id(session)
    svc = get_user_service()
    user = await svc.get(uid)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.password_hash or not verify_password(data.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Old password is incorrect")
    await svc.set_password(uid, hash_password(data.new_password))
    return {"message": "Password updated"}


@router.get("/dashboard", summary="My dashboard statistics")
async def my_dashboard(
    session: SessionData = Depends(verify_user_session),
    db: AsyncSession = Depends(db_session),
) -> dict:
    user_id = _get_user_id(session)
    now = int(__import__("time").time())
    today_start = now - (now % 86400)

    balance_sql = text("SELECT CAST(balance AS REAL) FROM users WHERE id = :uid")
    balance = (await db.execute(balance_sql, {"uid": user_id})).scalar() or 0

    key_sql = text("SELECT COUNT(*) FROM api_keys WHERE user_id = :uid AND is_active = 1")
    active_keys = (await db.execute(key_sql, {"uid": user_id})).scalar() or 0

    today_sql = text(
        "SELECT COUNT(*) as cnt,"
        " SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) as ok,"
        " COALESCE(SUM(input_tokens), 0) as inp,"
        " COALESCE(SUM(output_tokens), 0) as outp,"
        " COALESCE(SUM(CAST(total_cost_usd AS REAL)), 0) as cost "
        "FROM request_logs WHERE user_id = :uid AND created_at >= :ts"
    )
    tr = (await db.execute(today_sql, {"uid": user_id, "ts": today_start})).fetchone()

    total_sql = text(
        "SELECT COUNT(*) as cnt,"
        " SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) as ok,"
        " COALESCE(SUM(input_tokens), 0) as inp,"
        " COALESCE(SUM(output_tokens), 0) as outp,"
        " COALESCE(SUM(CAST(total_cost_usd AS REAL)), 0) as cost "
        "FROM request_logs WHERE user_id = :uid"
    )
    ttr = (await db.execute(total_sql, {"uid": user_id})).fetchone()

    today_cnt = tr[0] or 0
    today_ok = tr[1] or 0
    total_cnt = ttr[0] or 0
    total_ok = ttr[1] or 0

    return {
        "balance": round(balance, 4),
        "active_api_keys": active_keys,
        "today": {
            "requests": today_cnt,
            "success": today_ok,
            "errors": today_cnt - today_ok,
            "input_tokens": tr[2] or 0,
            "output_tokens": tr[3] or 0,
            "cost_usd": round(tr[4] or 0, 6),
        },
        "total": {
            "requests": total_cnt,
            "success": total_ok,
            "errors": total_cnt - total_ok,
            "input_tokens": ttr[2] or 0,
            "output_tokens": ttr[3] or 0,
            "cost_usd": round(ttr[4] or 0, 6),
        },
    }


@router.get("/api-keys", summary="List my API keys")
async def list_my_keys(
    session: SessionData = Depends(verify_user_session),
) -> list[dict]:
    user_id = _get_user_id(session)
    keys = await get_api_key_service().list_keys()
    return [
        {
            "id": k.id,
            "name": k.name,
            "key_prefix": k.key_prefix,
            "key_value": k.key_value,
            "is_active": k.is_active,
            "expires_at": k.expires_at,
            "daily_limit_usd": k.daily_limit_usd,
            "total_requests": k.total_requests,
            "total_cost_usd": k.total_cost_usd,
            "created_at": k.created_at,
            "last_used_at": k.last_used_at,
        }
        for k in keys
        if k.user_id == user_id
    ]


@router.post("/api-keys", status_code=status.HTTP_201_CREATED, summary="Create an API key for myself")
async def create_my_key(
    name: str = Query(..., description="Key name"),
    daily_limit_usd: Optional[str] = Query(None, description="Daily USD limit"),
    session: SessionData = Depends(verify_user_session),
) -> dict:
    user_id = _get_user_id(session)
    data = ApiKeyCreate(name=name, user_id=user_id, daily_limit_usd=daily_limit_usd)
    result = await get_api_key_service().create(data)
    return result.model_dump()


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete my API key")
async def delete_my_key(
    key_id: str,
    session: SessionData = Depends(verify_user_session),
) -> None:
    user_id = _get_user_id(session)
    svc = get_api_key_service()
    key = await svc.get_key(key_id)
    if not key or key.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")
    await svc.delete(key_id)


@router.get("/request-logs", summary="List my request logs")
async def list_my_logs(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Items per page"),
    model: Optional[str] = Query(None, description="Filter by model name"),
    sort: str = Query("desc", enum=["asc", "desc"], description="Sort by created_at"),
    session: SessionData = Depends(verify_user_session),
    db_session: AsyncSession = Depends(db_session),
) -> dict:
    user_id = _get_user_id(session)

    conditions = ["rl.user_id = :user_id"]
    params: dict[str, Any] = {"user_id": user_id, "limit": page_size, "offset": (page - 1) * page_size}

    if model:
        conditions.append("rl.model LIKE :model")
        params["model"] = f"%{model}%"

    where = "WHERE " + " AND ".join(conditions)
    order_dir = sort.upper()

    count_sql = text(f"SELECT COUNT(*) FROM request_logs rl LEFT JOIN providers p ON rl.provider_id = p.id LEFT JOIN api_keys ak ON rl.api_key_id = ak.id {where}")
    count_result = await db_session.execute(count_sql, params)
    total = count_result.scalar() or 0

    data_sql = text(f"SELECT rl.*, p.name AS provider_name, ak.name AS api_key_name FROM request_logs rl LEFT JOIN providers p ON rl.provider_id = p.id LEFT JOIN api_keys ak ON rl.api_key_id = ak.id {where} ORDER BY rl.created_at {order_dir} LIMIT :limit OFFSET :offset")
    result = await db_session.execute(data_sql, params)
    rows = [dict(r) for r in result.mappings().all()]

    return {"total": total, "page": page, "page_size": page_size, "items": rows}


@router.get("/models", summary="List available models (read-only)")
async def list_models(
    session: SessionData = Depends(verify_user_session),
    db_session: AsyncSession = Depends(db_session),
) -> list[dict]:
    stmt = select(ModelPricing)
    result = await db_session.exec(stmt)

    seen: dict[str, dict] = {}
    for r in result.all():
        key = r.model_id.lower()
        if key not in seen:
            seen[key] = r.model_dump()
            seen[key]["model_id"] = key

    items = list(seen.values())
    items.sort(key=lambda x: x["model_id"])

    providers_result = await db_session.exec(select(Provider))
    all_providers = providers_result.all()
    model_to_providers: dict[str, list[dict]] = {}
    for p in all_providers:
        models = p.supported_models or []
        if isinstance(models, str):
            models = json.loads(models)
        for m in models:
            k = m.lower()
            if k not in model_to_providers:
                model_to_providers[k] = []
            model_to_providers[k].append({"id": p.id, "name": p.name})

    for item in items:
        item["providers"] = model_to_providers.get(item["model_id"], [])

    return items

