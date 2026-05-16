"""Admin API routes."""
from __future__ import annotations

import secrets
import time
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.url_helpers import openai_chat_completions_url, anthropic_messages_url
from app.api.routes_auth import verify_admin_session
from app.core.config import get_settings
from app.core.failover import get_failover_manager
from app.core.logger import get_logger
from app.db.engine import db_session
from app.models.api_key import ApiKeyCreate, ApiKeyResponse
from app.models.provider import ModelPricing, Provider, ProviderCreate, ProviderUpdate
from app.models.user import User, Transaction
from app.services.user_service import get_user_service
from app.models.provider_key import ProviderKeyCreate, ProviderKeyResponse
from app.models.model_mapping import ModelMappingCreate
from app.services.api_key_service import get_api_key_service
from app.services.key_pool_service import get_key_pool_service
from app.services.metrics_service import get_metrics_service
from app.services.model_mapping_service import get_model_mapping_service
from app.services.provider_pool import get_pool, init_pool  # Admin API routes.
from app.services.rollup_service import rollup_hour

logger = get_logger(__name__)
router = APIRouter(prefix="/admin", tags=["Admin"], dependencies=[Depends(verify_admin_session)])


# ── Mapping / pricing helpers (shared by create/update) ───────────────────────


async def _ensure_pricing(session: AsyncSession, model_id: str, display_name: str, now: int) -> bool:
    """Insert a default ``model_pricing`` row when one does not yet exist.

    Returns True when a row was created.
    """
    stmt = select(ModelPricing).where(ModelPricing.model_id == model_id)
    if (await session.execute(stmt)).first():
        return False
    await session.execute(text(
        """INSERT INTO model_pricing
        (model_id, display_name, input_cost_per_million, output_cost_per_million,
         cache_read_cost_per_million, cache_creation_cost_per_million,
         context_length, max_output_tokens, supports_streaming, supports_vision,
         supports_function_calling, supports_json_mode, is_active, updated_at)
        VALUES (:model_id, :display_name, :input_cost, :output_cost,
                :cache_read, :cache_create, :context_length, :max_output_tokens,
                :streaming, :vision, :function_call, :json_mode, :active, :updated)"""
    ), {
        "model_id": model_id,
        "display_name": display_name,
        "input_cost": "0",
        "output_cost": "0",
        "cache_read": "0",
        "cache_create": "0",
        "context_length": None,
        "max_output_tokens": None,
        "streaming": 1,
        "vision": 0,
        "function_call": 0,
        "json_mode": 0,
        "active": 1,
        "updated": now,
    })
    return True


async def _sync_model_artifacts(
    session: AsyncSession,
    *,
    provider_id: str,
    provider_name: str,
    supported_models: list[str],
    custom_mappings: Optional[dict[str, str]],
    note_prefix: str,
) -> tuple[list[str], list[str]]:
    """Create model_mappings + model_pricing rows for ``supported_models``.

    Existing rows are kept untouched. Returns ``(created_mappings, created_pricings)``.
    """
    from app.models.model_mapping import ModelMapping

    mappings_to_create: dict[str, str] = {}
    if custom_mappings:
        for platform_model, provider_model in custom_mappings.items():
            mappings_to_create[platform_model.lower().strip()] = provider_model.strip()
    for model_name in supported_models:
        platform = model_name.lower().strip()
        if platform and platform not in mappings_to_create:
            mappings_to_create[platform] = model_name.strip()

    now = int(time.time())
    created_mappings: list[str] = []
    created_pricings: list[str] = []

    for platform_model, provider_model in mappings_to_create.items():
        stmt = select(ModelMapping).where(
            ModelMapping.platform_model == platform_model,
            ModelMapping.provider_id == provider_id,
        )
        if not (await session.execute(stmt)).first():
            session.add(ModelMapping(
                platform_model=platform_model,
                provider_id=provider_id,
                provider_model=provider_model,
                is_active=True,
                notes=f"{note_prefix} {provider_name}",
                created_at=now,
            ))
            created_mappings.append(platform_model)

        if await _ensure_pricing(session, platform_model, provider_model, now):
            created_pricings.append(platform_model)

    if created_mappings or created_pricings:
        await session.commit()

    return created_mappings, created_pricings


# ── Provider CRUD ─────────────────────────────────────────────────────────────

@router.get("/providers")
async def list_providers(
    enabled_only: bool = Query(False),
    app_type: Optional[str] = Query(None),
    model: Optional[str] = Query(None, description="Fuzzy filter by model name, such as 'kimi' or 'gpt-4o'."),
    session: AsyncSession = Depends(db_session),
) -> list[dict]:
    """list providers helper."""
    stmt = select(Provider)
    if enabled_only:
        stmt = stmt.where(Provider.is_enabled == True)  # noqa: E712
    if app_type:
        stmt = stmt.where(Provider.app_type == app_type)

    # Admin API routes.
    stmt = stmt.order_by(Provider.sort_index)
    result = await session.exec(stmt)
    rows = result.all()

    providers = [p.model_dump() for p in rows]

    # Admin API routes.
    if model and model.strip():
        model_lower = model.lower().strip()
        filtered = []
        for p in providers:
            supported = p.get("supported_models") or []
            default = p.get("default_model") or ""

            # Admin API routes.
            if isinstance(supported, list):
                for m in supported:
                    if model_lower in m.lower():
                        filtered.append(p)
                        break
            # Admin API routes.
            elif model_lower in default.lower():
                filtered.append(p)

        providers = filtered

    return providers


@router.get("/providers/{provider_id}")
async def get_provider(
    provider_id: str,
    session: AsyncSession = Depends(db_session),
) -> dict:
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    return provider.model_dump()


@router.post("/providers", status_code=status.HTTP_201_CREATED)
async def create_provider(
    data: ProviderCreate,
    session: AsyncSession = Depends(db_session),
) -> dict:
    provider_id = secrets.token_hex(16)
    now = int(time.time())
    provider = Provider(
        id=provider_id,
        name=data.name,
        provider_type=data.provider_type,
        app_type="generic",
        api_key=data.api_key,
        base_url=data.base_url,
        default_model=data.default_model,
        supported_models=data.supported_models,
        category=data.category,
        config=data.config,
        created_at=now,
        updated_at=now,
    )
    session.add(provider)
    await session.commit()

    created_mappings, created_pricings = await _sync_model_artifacts(
        session,
        provider_id=provider_id,
        provider_name=data.name,
        supported_models=data.supported_models or [],
        custom_mappings=data.model_mappings,
        note_prefix="Created from provider",
    )

    await get_pool().add_provider_to_pool(provider)

    return {
        "id": provider_id,
        "message": "Provider created",
        "created_mappings": created_mappings,
        "created_pricings": created_pricings,
    }


@router.put("/providers/{provider_id}")
async def update_provider(
    provider_id: str,
    data: ProviderUpdate,
    session: AsyncSession = Depends(db_session),
) -> dict:
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")

    old_supported = set(provider.supported_models or [])
    updates = data.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    for k, v in updates.items():
        setattr(provider, k, v)
    provider.updated_at = int(time.time())
    session.add(provider)
    await session.commit()

    created_mappings: list[str] = []
    created_pricings: list[str] = []

    if "supported_models" in updates and data.supported_models:
        added = list(set(data.supported_models) - old_supported)
        if added:
            created_mappings, created_pricings = await _sync_model_artifacts(
                session,
                provider_id=provider_id,
                provider_name=provider.name,
                supported_models=added,
                custom_mappings=None,
                note_prefix="Auto-created from provider update",
            )

    await get_pool().update_provider_in_pool(provider)

    return {
        "message": "Provider updated",
        "created_mappings": created_mappings,
        "created_pricings": created_pricings,
    }


@router.delete("/providers/{provider_id}")
async def delete_provider(
    provider_id: str,
    session: AsyncSession = Depends(db_session),
) -> dict:
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    for table in (
        "provider_keys",
        "provider_endpoints",
        "model_mappings",
        "api_keys",
        "request_logs",
        "provider_health",
        "provider_model_health",
    ):
        await session.execute(text(f"DELETE FROM {table} WHERE provider_id = :provider_id"), {"provider_id": provider_id})
    await session.delete(provider)
    await session.commit()
    pool = get_pool()
    await pool.remove_provider(provider_id)
    return {"deleted": True, "id": provider_id}


@router.post("/providers/{provider_id}/enable")
async def toggle_provider(
    provider_id: str,
    enabled: bool = Query(...),
    session: AsyncSession = Depends(db_session),
) -> dict:
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    provider.is_enabled = enabled
    provider.updated_at = int(time.time())
    session.add(provider)
    await session.commit()
    # Admin API routes.
    await get_pool().update_provider_in_pool(provider)
    return {"message": f"Provider {'enabled' if enabled else 'disabled'}"}


@router.get("/provider-keys/{key_id}/reveal", summary="Reveal plaintext API key")
async def reveal_provider_key(key_id: str) -> dict:
    svc = get_key_pool_service()
    pk = await svc.get_key(key_id)
    if not pk:
        raise HTTPException(status_code=404, detail="Key not found")
    return {"api_key": pk.api_key}


@router.post("/providers/{provider_id}/test", summary="Test provider with a quick request")
async def test_provider(
    provider_id: str,
    model: Optional[str] = Query(None, description="Model to test; if omitted, tests all supported_models"),
    session: AsyncSession = Depends(db_session),
) -> dict:
    import asyncio
    import httpx

    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")

    svc = get_key_pool_service()
    api_key = await svc.pick_key(provider_id) or provider.api_key
    if not api_key:
        raise HTTPException(status_code=400, detail="No API key configured")

    base_url = provider.base_url or "https://api.openai.com/v1"
    ptype = (provider.provider_type or "").lower()
    cfg = provider.config or {}
    if isinstance(cfg, str):
        try:
            import json as _json
            cfg = _json.loads(cfg)
        except Exception:
            cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}

    config_openai_url = cfg.get("openai_url")
    config_anthropic_url = cfg.get("anthropic_url")

    # Determine which protocols to test.
    # Priority: explicit config URLs > provider_type > URL heuristics.
    is_anthropic_type = ptype == "anthropic" or "anthropic" in (base_url or "").lower()
    is_openai_type = ptype in ("openai", "openai_compatible", "azure") or not is_anthropic_type

    has_anthropic = bool(config_anthropic_url or (is_anthropic_type and base_url))
    has_openai = bool(config_openai_url or (is_openai_type and base_url))

    if model:
        models_to_test = [model]
    elif provider.supported_models:
        models_to_test = list(provider.supported_models)
    elif provider.default_model:
        models_to_test = [provider.default_model]
    else:
        raise HTTPException(status_code=400, detail="No model available to test")

    async def _test_one(test_model: str) -> dict:
        start = time.time()
        all_results: list[dict] = []

        for proto in ("anthropic", "openai"):
            if proto == "anthropic" and not (has_anthropic or config_anthropic_url):
                continue
            if proto == "openai" and not (has_openai or config_openai_url):
                continue

            if proto == "anthropic":
                test_url = anthropic_messages_url(config_anthropic_url or base_url)
                test_headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
                payload = {"model": test_model, "max_tokens": 16, "messages": [{"role": "user", "content": "Hi"}]}
            else:
                test_url = openai_chat_completions_url(config_openai_url or base_url)
                key_header = provider.api_key_header or "Authorization"
                # Only wrap with "Bearer " for Authorization header; custom headers
                # like x-api-key take the raw key value.
                key_value = f"Bearer {api_key}" if key_header.lower() == "authorization" else api_key
                test_headers = {key_header: key_value, "content-type": "application/json"}
                payload = {"model": test_model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 16, "stream": False}

            try:
                async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
                    resp = await client.post(test_url, json=payload, headers=test_headers)
                latency_ms = int((time.time() - start) * 1000)
                ok = resp.status_code < 400
                body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                if ok:
                    if proto == "anthropic":
                        content_blocks = body.get("content", [])
                        msg = content_blocks[0].get("text", "") if content_blocks else ""
                    else:
                        msg = body.get("choices", [{}])[0].get("message", {}).get("content", "")
                else:
                    msg = body.get("error", {}).get("message", resp.text[:200])
                r = {"success": ok, "status_code": resp.status_code, "latency_ms": latency_ms, "model": test_model, "message": msg, "protocol": proto}
                if ok:
                    return r
                all_results.append(r)
            except Exception as e:
                latency_ms = int((time.time() - start) * 1000)
                all_results.append({"success": False, "status_code": 0, "latency_ms": latency_ms, "model": test_model, "message": str(e), "protocol": proto})

        return all_results[0] if all_results else {"success": False, "status_code": 0, "latency_ms": int((time.time() - start) * 1000), "model": test_model, "message": "No URL configured", "protocol": ""}

    results = await asyncio.gather(*[_test_one(m) for m in models_to_test])

    if len(results) == 1:
        return results[0]
    return {"results": results}


# Admin API routes.

@router.get("/stats")
async def get_stats(
    hours: int = Query(24, ge=1, le=720),
    provider_id: Optional[str] = Query(None),
) -> dict:
    metrics = get_metrics_service()
    start_ts = int(time.time()) - hours * 3600
    return await metrics.get_stats(start_ts=start_ts, provider_id=provider_id)


@router.get("/health")
async def get_health() -> dict:
    """Return rich health status for every provider.

    Each entry includes:
    - ``status``: ok | degraded | open | no_keys | disabled
    - ``circuit_breaker``: state, consecutive_failures, recovery_remaining_s
    - ``keys``: total / available / in_cooldown counts
    - ``last_probe``: last background probe result from provider_health table
    """
    from app.services.provider_health_service import get_provider_health_service
    try:
        svc = get_provider_health_service()
        providers = await svc.get_health_snapshot()
    except RuntimeError:
        # Fallback if service not yet initialised (e.g. during tests)
        failover = get_failover_manager()
        pool = get_pool()
        raw = await pool.get_all_providers()
        states = failover.get_all_states()
        providers = [
            {
                "id": p.id,
                "name": p.name,
                "is_enabled": p.is_enabled,
                "status": "open" if states.get(p.id) == "open" else "ok",
                "circuit_breaker": {"state": states.get(p.id, "closed")},
                "keys": {"total": 0, "available": 0, "in_cooldown": 0},
                "last_probe": None,
            }
            for p in raw
        ]
    return {"providers": providers}


@router.post("/reload")
async def reload_providers() -> dict:
    """reload providers helper."""
    pool = await init_pool()
    providers = await pool.get_all_providers()
    return {"message": "Providers reloaded", "count": len(providers)}


@router.post("/circuit-breakers/reset")
async def reset_circuit_breakers(provider_id: str | None = None) -> dict:
    """reset circuit breakers helper."""
    failover = get_failover_manager()
    reset_ids = failover.reset(provider_id)
    return {"message": "Circuit breakers reset", "reset": reset_ids}


# Admin API routes.

@router.get("/api-keys", summary="List virtual API keys")
async def list_api_keys(
    user_id: str | None = Query(None, description="Filter by user ID."),
    tag: str | None = Query(None, description="Filter by tag."),
) -> list[dict]:
    keys = await get_api_key_service().list_keys()
    if user_id:
        keys = [k for k in keys if k.user_id == user_id]
    if tag:
        import json
        keys = [k for k in keys if tag in json.loads(k.tags or "[]")]
    return [ApiKeyResponse.from_db(k).model_dump() for k in keys]


@router.post("/api-keys", status_code=status.HTTP_201_CREATED, summary="Create a virtual API key")
async def create_api_key(data: ApiKeyCreate) -> dict:
    """create api key helper."""
    result = await get_api_key_service().create(data)
    return result.model_dump()


@router.get("/api-keys/{key_id}", summary="Get one API key")
async def get_api_key(key_id: str) -> dict:
    key = await get_api_key_service().get_key(key_id)
    if not key:
        raise HTTPException(status_code=404, detail="API key not found")
    return ApiKeyResponse.from_db(key).model_dump()


@router.post("/api-keys/{key_id}/revoke", summary="Revoke an API key")
async def revoke_api_key(key_id: str) -> dict:
    ok = await get_api_key_service().revoke(key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API key not found")
    return {"message": "API key revoked"}


@router.post("/api-keys/{key_id}/enable", summary="Enable an API key")
async def enable_api_key(key_id: str) -> dict:
    ok = await get_api_key_service().enable(key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API key not found")
    return {"message": "API key enabled"}


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an API key")
async def delete_api_key(key_id: str) -> None:
    ok = await get_api_key_service().delete(key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API key not found")


# ── Usage Rollup ──────────────────────────────────────────────────────────────

@router.get("/usage-rollups", summary="Query hourly usage rollups")
async def get_usage_rollups(
    date: Optional[str] = Query(None, description="Date in YYYY-MM-DD format; defaults to today."),
    provider_id: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
    session: AsyncSession = Depends(db_session),
) -> list[dict]:
    if not date:
        from datetime import datetime, timezone
        date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    conditions = ["date = :date"]
    params: dict = {"date": date}
    if provider_id:
        conditions.append("provider_id = :provider_id")
        params["provider_id"] = provider_id
    if model:
        conditions.append("model = :model")
        params["model"] = model
    sql = text(
        f"SELECT * FROM usage_daily_rollups WHERE {' AND '.join(conditions)}"
        " ORDER BY hour, provider_id, model"
    )
    result = await session.execute(sql, params)
    return [dict(r) for r in result.mappings().all()]


@router.post("/usage-rollups/trigger", summary="Trigger an hourly usage rollup")
async def trigger_rollup(
    date: str = Query(..., description="Date in YYYY-MM-DD format."),
    hour: int = Query(..., ge=0, le=23, description="Hour from 0 to 23."),
) -> dict:
    count = await rollup_hour(date, hour)
    return {"message": "Rollup completed", "date": date, "hour": hour, "rows": count}


# Admin API routes.

@router.get("/provider-keys", summary="List provider pool keys")
async def list_provider_keys(
    provider_id: Optional[str] = Query(None, description="Filter by provider."),
) -> list[ProviderKeyResponse]:
    svc = get_key_pool_service()
    rows = await svc.list_keys(provider_id=provider_id)
    return [ProviderKeyResponse.from_db(r) for r in rows]


@router.post("/provider-keys", status_code=status.HTTP_201_CREATED, summary="Add a provider pool key")
async def add_provider_key(
    data: ProviderKeyCreate,
    session: AsyncSession = Depends(db_session),
) -> ProviderKeyResponse:
    # Admin API routes.
    provider = await session.get(Provider, data.provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{data.provider_id}' not found",
        )

    svc = get_key_pool_service()
    row = await svc.add_key(data)
    return ProviderKeyResponse.from_db(row)


@router.delete("/provider-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a provider pool key")
async def delete_provider_key(key_id: str) -> None:
    svc = get_key_pool_service()
    deleted = await svc.delete_key(key_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")


@router.post("/provider-keys/{key_id}/enable", summary="Enable a provider pool key")
async def enable_provider_key(key_id: str) -> ProviderKeyResponse:
    svc = get_key_pool_service()
    ok = await svc.toggle_key(key_id, True)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")
    row = await svc.get_key(key_id)
    return ProviderKeyResponse.from_db(row)


@router.post("/provider-keys/{key_id}/disable", summary="Disable a provider pool key")
async def disable_provider_key(key_id: str) -> ProviderKeyResponse:
    svc = get_key_pool_service()
    ok = await svc.toggle_key(key_id, False)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")
    row = await svc.get_key(key_id)
    return ProviderKeyResponse.from_db(row)


# Admin API routes.

@router.get("/model-mappings", summary="List model mappings")
async def list_model_mappings(
    provider_id: Optional[str] = Query(None, description="Filter by provider."),
) -> list[dict]:
    svc = get_model_mapping_service()
    rows = await svc.list_mappings(provider_id=provider_id)
    return [r.model_dump() for r in rows]


@router.post("/model-mappings", status_code=status.HTTP_201_CREATED, summary="Create a model mapping")
async def create_model_mapping(
    data: ModelMappingCreate,
    session: AsyncSession = Depends(db_session),
) -> dict:
    # Admin API routes.
    provider = await session.get(Provider, data.provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{data.provider_id}' not found",
        )

    svc = get_model_mapping_service()
    try:
        row = await svc.create_mapping(data)
        return row.model_dump()
    except Exception as e:
        if "UNIQUE constraint" in str(e):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Mapping for ({data.platform_model}, {data.provider_id}) already exists",
            )
        raise


@router.put("/model-mappings/{mapping_id}", summary="Update a model mapping")
async def update_model_mapping(
    mapping_id: int,
    provider_model: Optional[str] = None,
    notes: Optional[str] = None,
    is_active: Optional[bool] = None,
) -> dict:
    svc = get_model_mapping_service()
    result = await svc.update_mapping(mapping_id, provider_model=provider_model, notes=notes, is_active=is_active)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")
    return result.model_dump()


@router.delete("/model-mappings/{mapping_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a model mapping")
async def delete_model_mapping(mapping_id: int) -> None:
    svc = get_model_mapping_service()
    deleted = await svc.delete_mapping(mapping_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")


# ── Model Pricing ─────────────────────────────────────────────────────────────


class ModelPricingUpsertBody(BaseModel):
    """ModelPricingUpsertBody implementation."""
    display_name: str | None = None
    input_cost_per_million: str | None = None
    output_cost_per_million: str | None = None
    cache_read_cost_per_million: str | None = None
    cache_creation_cost_per_million: str | None = None
    context_length: int | None = None
    max_output_tokens: int | None = None
    supports_streaming: bool | None = None
    supports_vision: bool | None = None
    supports_function_calling: bool | None = None
    supports_json_mode: bool | None = None
    is_active: bool | None = None


@router.get("/model-pricing", summary="List model pricing")
async def list_model_pricing(
    session: AsyncSession = Depends(db_session),
) -> list[dict]:
    stmt = select(ModelPricing)
    result = await session.exec(stmt)

    # Deduplicate by lowercase model_id (old DB may have duplicate rows)
    seen: dict[str, dict] = {}
    for r in result.all():
        key = r.model_id.lower()
        if key not in seen:
            data = r.model_dump()
            data["model_id"] = key
            seen[key] = data

    items = list(seen.values())
    items.sort(key=lambda x: x["model_id"])

    # Build reverse index: model_id → providers
    providers_result = await session.exec(select(Provider))
    all_providers = providers_result.all()
    model_to_providers: dict[str, list[dict]] = {}
    for p in all_providers:
        models = p.supported_models or []
        if isinstance(models, str):
            import json
            models = json.loads(models)
        for m in models:
            key = m.lower()
            if key not in model_to_providers:
                model_to_providers[key] = []
            model_to_providers[key].append({
                "id": p.id,
                "name": p.name,
            })

    for item in items:
        item["providers"] = model_to_providers.get(item["model_id"], [])

    return items


@router.put("/model-pricing/{model_id}", summary="Update model pricing")
async def update_model_pricing(
    model_id: str,
    data: ModelPricingUpsertBody,
    session: AsyncSession = Depends(db_session),
) -> dict:
    pricing = await session.get(ModelPricing, model_id)
    if not pricing:
        raise HTTPException(status_code=404, detail="Model pricing not found")
    updates = data.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    for k, v in updates.items():
        setattr(pricing, k, v)
    pricing.updated_at = int(time.time())
    session.add(pricing)
    await session.commit()
    await session.refresh(pricing)
    return pricing.model_dump()


@router.post("/model-pricing/sync", summary="Sync model pricing from provider supported_models")
async def sync_model_pricing(
    session: AsyncSession = Depends(db_session),
) -> dict:
    """Create a ``model_pricing`` row for every distinct supported model.

    Existing rows are left intact. Duplicates that differ only by case are
    collapsed first (keep the lowest ``rowid``).
    """
    import json as _json

    try:
        # Collapse case-only duplicates left over from previous schemas.
        await session.execute(text(
            "DELETE FROM model_pricing WHERE rowid NOT IN ("
            "SELECT MIN(rowid) FROM model_pricing GROUP BY LOWER(model_id))"
        ))

        result = await session.exec(select(Provider))
        providers = result.all()

        unique_models: set[str] = set()
        for provider in providers:
            models = provider.supported_models or []
            if isinstance(models, str):
                models = _json.loads(models)
            for model_name in models:
                unique_models.add(model_name.lower())

        existing_rows = await session.exec(select(ModelPricing))
        existing_ids = {row.model_id.lower() for row in existing_rows}

        created = 0
        now = int(time.time())
        for model_id in sorted(unique_models):
            if model_id in existing_ids:
                continue
            await session.execute(text(
                """INSERT INTO model_pricing
                (model_id, display_name, input_cost_per_million, output_cost_per_million,
                 cache_read_cost_per_million, cache_creation_cost_per_million,
                 supports_streaming, supports_vision, supports_function_calling, supports_json_mode,
                 is_active, updated_at)
                VALUES (:model_id, :display_name, :input_cost, :output_cost,
                        :cache_read, :cache_create, :streaming, :vision, :function_call, :json_mode,
                        :active, :updated)"""
            ), {
                "model_id": model_id,
                "display_name": model_id,
                "input_cost": "0",
                "output_cost": "0",
                "cache_read": "0",
                "cache_create": "0",
                "streaming": 1,
                "vision": 0,
                "function_call": 0,
                "json_mode": 0,
                "active": 1,
                "updated": now,
            })
            created += 1

        await session.commit()
        logger.info("model_pricing_synced", created=created)
        return {"message": "Model pricing synced", "created": created}
    except Exception as exc:
        await session.rollback()
        logger.error("model_pricing_sync_failed", error=str(exc))
        raise HTTPException(status_code=500, detail=f"Sync failed: {exc}") from exc


@router.delete("/model-pricing/{model_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete model pricing")
async def delete_model_pricing(model_id: str, session: AsyncSession = Depends(db_session)) -> None:
    pricing = await session.get(ModelPricing, model_id)
    if not pricing:
        raise HTTPException(status_code=404, detail="Model pricing not found")
    await session.delete(pricing)
    await session.commit()


@router.get("/model-pricing/summary", summary="Get model pricing summary")
async def get_model_pricing_summary(
    session: AsyncSession = Depends(db_session),
) -> dict:
    """Return aggregate info about model pricing."""
    result = await session.exec(select(ModelPricing))
    rows = result.all()
    providers = await session.exec(select(Provider))
    all_providers = providers.all()
    return {
        "total": len(rows),
        "active": sum(1 for r in rows if r.is_active),
        "provider_count": len(all_providers),
    }


# Admin API routes.


class UserCreateBody(BaseModel):
    """UserCreateBody implementation."""
    username: str
    display_name: str
    password: str = Field(..., min_length=4, description="Initial login password.")
    email: str | None = None
    role: str = "user"
    notes: str | None = None


class PasswordResetBody(BaseModel):
    """Body for admin password resets and user change-password requests."""
    new_password: str = Field(..., min_length=4)
    # Only required for the user-self-service path; admins can omit it.
    old_password: str | None = None


class BalanceAdjustBody(BaseModel):
    """BalanceAdjustBody implementation."""
    amount: str = Field(..., description="Amount; positive values add balance and negative values deduct balance.")
    description: str | None = None


@router.get("/users", summary="List users")
async def list_users() -> list[dict]:
    svc = get_user_service()
    users = await svc.list_users()
    return [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "display_name": u.display_name,
            "role": u.role,
            "status": u.status,
            "balance": u.balance,
            "notes": u.notes,
            "created_at": u.created_at,
            "updated_at": u.updated_at,
            "last_login_at": u.last_login_at,
        }
        for u in users
    ]


@router.post("/users", status_code=status.HTTP_201_CREATED, summary="Create a user")
async def create_user(data: UserCreateBody) -> dict:
    from app.core.security import hash_password

    svc = get_user_service()
    try:
        user = await svc.create(
            username=data.username,
            display_name=data.display_name,
            email=data.email,
            role=data.role,
            notes=data.notes,
            password_hash=hash_password(data.password),
        )
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(status_code=409, detail=f"Username '{data.username}' already exists")
        raise HTTPException(status_code=500, detail=str(e))

    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "email": user.email,
        "role": user.role,
        "status": user.status,
        "balance": user.balance,
        "notes": user.notes,
        "created_at": user.created_at,
    }


@router.post("/users/{user_id}/reset-password", summary="Reset user password (admin)")
async def admin_reset_password(user_id: str, data: PasswordResetBody) -> dict:
    """Force-set a new password for any user.

    Use sparingly — does not require the old password, since this is for
    admin recovery flows. The user is forced to log in again because every
    existing session is keyed on the previous password unlock.
    """
    from app.core.security import hash_password

    svc = get_user_service()
    if not await svc.get(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    await svc.set_password(user_id, hash_password(data.new_password))
    return {"message": "Password reset"}


@router.get("/users/{user_id}", summary="Get user details")
async def get_user(user_id: str) -> dict:
    svc = get_user_service()
    user = await svc.get(user_id)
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
        "updated_at": user.updated_at,
        "last_login_at": user.last_login_at,
    }


@router.put("/users/{user_id}", summary="Update a user")
async def update_user(
    user_id: str,
    display_name: str | None = None,
    email: str | None = None,
    role: str | None = None,
    status: str | None = None,
    notes: str | None = None,
) -> dict:
    svc = get_user_service()
    kwargs = {k: v for k, v in {"display_name": display_name, "email": email, "role": role, "status": status, "notes": notes}.items() if v is not None}
    user = await svc.update(user_id, **kwargs)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {"message": "User updated"}


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a user")
async def delete_user(user_id: str) -> None:
    svc = get_user_service()
    ok = await svc.delete(user_id)
    if not ok:
        raise HTTPException(status_code=404, detail="User not found")


@router.post("/users/{user_id}/balance", summary="Adjust user balance")
async def adjust_balance(user_id: str, data: BalanceAdjustBody) -> dict:
    svc = get_user_service()
    amount = data.amount
    # Admin API routes.
    if amount.startswith("-"):
        # Admin API routes.
        abs_amount = amount[1:]
        user, txn = await svc.deduct_balance(
            user_id=user_id,
            amount=abs_amount,
            description=data.description or "Admin deduction",
        )
    else:
        user, txn = await svc.add_balance(
            user_id=user_id,
            amount=amount,
            txn_type="admin_grant",
            description=data.description or "Admin grant",
        )
    return {
        "balance": user.balance,
        "transaction": {
            "id": txn.id,
            "type": txn.type,
            "amount": txn.amount,
            "balance_before": txn.balance_before,
            "balance_after": txn.balance_after,
            "created_at": txn.created_at,
        },
    }


@router.get("/request-logs", summary="List request logs")
async def list_request_logs(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Items per page"),
    provider_id: Optional[str] = Query(None, description="Filter by provider ID"),
    provider_name: Optional[str] = Query(None, description="Filter by provider name (LIKE)"),
    model: Optional[str] = Query(None, description="Filter by model name"),
    user_id: Optional[str] = Query(None, description="Filter by user ID"),
    app_type: Optional[str] = Query(None, description="Filter by app type"),
    status_code: Optional[int] = Query(None, description="Filter by HTTP status code"),
    is_streaming: Optional[bool] = Query(None, description="Filter by streaming mode"),
    key_name: Optional[str] = Query(None, description="Filter by API key name (LIKE)"),
    start_time: Optional[int] = Query(None, description="Start unix timestamp"),
    end_time: Optional[int] = Query(None, description="End unix timestamp"),
    sort: str = Query("desc", enum=["asc", "desc"], description="Sort by created_at"),
    session: AsyncSession = Depends(db_session),
) -> dict:
    conditions = []
    params: dict[str, Any] = {"limit": page_size, "offset": (page - 1) * page_size}

    if provider_id:
        conditions.append("rl.provider_id = :provider_id")
        params["provider_id"] = provider_id
    if provider_name:
        conditions.append("p.name LIKE :provider_name")
        params["provider_name"] = f"%{provider_name}%"
    if model:
        conditions.append("rl.model LIKE :model")
        params["model"] = f"%{model}%"
    if user_id:
        conditions.append("rl.user_id = :user_id")
        params["user_id"] = user_id
    if app_type:
        conditions.append("rl.app_type = :app_type")
        params["app_type"] = app_type
    if status_code:
        conditions.append("rl.status_code = :status_code")
        params["status_code"] = status_code
    if is_streaming is not None:
        conditions.append("rl.is_streaming = :is_streaming")
        params["is_streaming"] = int(is_streaming)
    if key_name:
        conditions.append("ak.name LIKE :key_name")
        params["key_name"] = f"%{key_name}%"
    if start_time:
        conditions.append("rl.created_at >= :start_time")
        params["start_time"] = start_time
    if end_time:
        conditions.append("rl.created_at <= :end_time")
        params["end_time"] = end_time

    where = ""
    if conditions:
        where = "WHERE " + " AND ".join(conditions)

    # Total count
    count_sql = text(f"SELECT COUNT(*) FROM request_logs rl LEFT JOIN providers p ON rl.provider_id = p.id LEFT JOIN api_keys ak ON rl.api_key_id = ak.id LEFT JOIN users u ON rl.user_id = u.id {where}")
    count_result = await session.execute(count_sql, params)
    total = count_result.scalar() or 0

    # Paginated rows
    order_dir = sort.upper()
    data_sql = text(
        f"SELECT rl.*, p.name AS provider_name, ak.name AS api_key_name, u.username AS username"
        f" FROM request_logs rl"
        f" LEFT JOIN providers p ON rl.provider_id = p.id"
        f" LEFT JOIN api_keys ak ON rl.api_key_id = ak.id"
        f" LEFT JOIN users u ON rl.user_id = u.id"
        f" {where} ORDER BY rl.created_at {order_dir} LIMIT :limit OFFSET :offset"
    )
    result = await session.execute(data_sql, params)
    rows = [dict(r) for r in result.mappings().all()]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": rows,
    }


@router.get("/users/{user_id}/transactions", summary="List user transactions")
async def get_user_transactions(
    user_id: str,
    limit: int = Query(50, ge=1, le=200),
) -> list[dict]:
    svc = get_user_service()
    txns = await svc.get_transactions(user_id, limit=limit)
    return [
        {
            "id": t.id,
            "type": t.type,
            "amount": t.amount,
            "balance_before": t.balance_before,
            "balance_after": t.balance_after,
            "description": t.description,
            "created_at": t.created_at,
        }
        for t in txns
    ]


@router.get("/users/{user_id}/usage", summary="List user usage records")
async def get_user_usage(
    user_id: str,
    hours: int = Query(24, ge=1, le=720),
) -> dict:
    metrics = get_metrics_service()
    start_ts = int(time.time()) - hours * 3600
    return await metrics.get_stats(start_ts=start_ts, user_id=user_id)


# ── Dashboard ──────────────────────────────────────────────────────────────────

@router.get("/dashboard", summary="Admin dashboard statistics")
async def admin_dashboard(
    db: AsyncSession = Depends(db_session),
) -> dict:
    now = int(time.time())
    today_start = now - (now % 86400)

    user_count_sql = text("SELECT COUNT(*) FROM users WHERE status = 'active'")
    total_users = (await db.execute(user_count_sql)).scalar() or 0

    admin_count_sql = text("SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'")
    admin_users = (await db.execute(admin_count_sql)).scalar() or 0

    total_balance_sql = text("SELECT COALESCE(SUM(CAST(balance AS REAL)), 0) FROM users")
    total_balance = (await db.execute(total_balance_sql)).scalar() or 0

    key_count_sql = text("SELECT COUNT(*) FROM api_keys WHERE is_active = 1")
    active_keys = (await db.execute(key_count_sql)).scalar() or 0

    provider_count_sql = text("SELECT COUNT(*) FROM providers WHERE is_enabled = 1")
    active_providers = (await db.execute(provider_count_sql)).scalar() or 0

    today_sql = text(
        "SELECT COUNT(*) as cnt,"
        " SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) as ok,"
        " COALESCE(SUM(input_tokens), 0) as inp,"
        " COALESCE(SUM(output_tokens), 0) as outp,"
        " COALESCE(SUM(CAST(total_cost_usd AS REAL)), 0) as cost "
        "FROM request_logs WHERE created_at >= :ts"
    )
    tr = (await db.execute(today_sql, {"ts": today_start})).fetchone()

    total_sql = text(
        "SELECT COUNT(*) as cnt,"
        " SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) as ok,"
        " COALESCE(SUM(input_tokens), 0) as inp,"
        " COALESCE(SUM(output_tokens), 0) as outp,"
        " COALESCE(SUM(CAST(total_cost_usd AS REAL)), 0) as cost,"
        " COALESCE(AVG(latency_ms), 0) as lat "
        "FROM request_logs"
    )
    ttr = (await db.execute(total_sql)).fetchone()

    today_cnt = tr[0] or 0
    today_ok = tr[1] or 0
    total_cnt = ttr[0] or 0
    total_ok = ttr[1] or 0

    return {
        "total_users": total_users,
        "admin_users": admin_users,
        "total_balance": round(total_balance, 2),
        "active_api_keys": active_keys,
        "active_providers": active_providers,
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
            "avg_latency_ms": round(ttr[5] or 0, 1),
        },
    }


# ── Backup ─────────────────────────────────────────────────────────────────────

@router.get("/backup/status", summary="Get backup status")
async def get_backup_status() -> dict:
    from app.services.backup_service import get_backup_service
    svc = get_backup_service()
    return svc.get_status()


@router.post("/backup/now", summary="Create backup now")
async def create_backup_now() -> dict:
    from app.services.backup_service import get_backup_service
    svc = get_backup_service()
    return await svc.backup_now("manual")


@router.put("/backup/frequency", summary="Set backup frequency")
async def set_backup_frequency(
    frequency: str = Query(..., description="daily / weekly / monthly"),
) -> dict:
    from app.services.backup_service import get_backup_service
    svc = get_backup_service()
    await svc.set_frequency(frequency)
    return {"frequency": frequency}


@router.get("/backup/list", summary="List backups")
async def list_backups() -> list[dict]:
    from app.services.backup_service import get_backup_service
    return await get_backup_service().list_backups()


@router.get("/backup/database/download", summary="Download current database")
async def download_current_database() -> FileResponse:
    from app.services.backup_service import get_backup_service

    try:
        db_path = get_backup_service().current_database_path()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Database not found") from None
    return FileResponse(
        path=str(db_path),
        media_type="application/octet-stream",
        filename=db_path.name,
    )


@router.post("/backup/upload", summary="Upload database as backup")
async def upload_database_backup(
    request: Request,
    filename: str = Query("uploaded.db", description="Original database filename"),
) -> dict:
    from app.services.backup_service import get_backup_service

    content = await request.body()
    try:
        return await get_backup_service().save_uploaded_database(filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/backup/{filename}/download", summary="Download a backup")
async def download_backup(filename: str) -> FileResponse:
    from app.services.backup_service import get_backup_service

    try:
        backup_path = get_backup_service().backup_file_path(filename)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Backup not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return FileResponse(
        path=str(backup_path),
        media_type="application/octet-stream",
        filename=backup_path.name,
    )


@router.delete("/backup/{filename}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a backup")
async def delete_backup(filename: str) -> None:
    from app.services.backup_service import get_backup_service
    ok = await get_backup_service().delete_backup(filename)
    if not ok:
        raise HTTPException(status_code=404, detail="Backup not found")


@router.post("/backup/{filename}/restore", summary="Restore a backup")
async def restore_backup(filename: str) -> dict:
    from app.services.backup_service import get_backup_service

    try:
        return await get_backup_service().restore_backup(filename)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Backup not found") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception as exc:
        logger.error("backup_restore_failed", filename=filename, error=str(exc))
        raise HTTPException(status_code=500, detail=f"Restore failed: {exc}") from None
