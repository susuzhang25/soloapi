"""
Admin Routes（后台管理接口）
  GET  /admin/providers              - 列出所有供应商
  POST /admin/providers              - 新增供应商
  GET  /admin/providers/{id}         - 获取单个供应商
  PUT  /admin/providers/{id}         - 更新供应商
  DELETE /admin/providers/{id}       - 删除供应商
  POST /admin/providers/{id}/enable  - 启用/禁用
  GET  /admin/stats                  - 请求统计
  GET  /admin/health                 - 供应商健康状态
  POST /admin/reload                 - 重新加载 Provider Pool
  ---
  GET  /admin/api-keys               - 列出所有虚拟 Key
  POST /admin/api-keys               - 创建虚拟 Key
  GET  /admin/api-keys/{id}          - 查询单个 Key
  POST /admin/api-keys/{id}/revoke   - 停用 Key
  POST /admin/api-keys/{id}/enable   - 重新启用 Key
  DELETE /admin/api-keys/{id}        - 删除 Key
  ---
  GET  /admin/usage-rollups          - 查询每小时汇总数据
  POST /admin/usage-rollups/trigger  - 手动触发补跑汇总
  ---
  GET  /admin/model-health           - 查看所有供应商各模型的健康状态
  GET  /admin/model-health/broken    - 只看有问题的模型
  POST /admin/model-health/check     - 立即触发全量检查
  POST /admin/model-health/check/{provider_id} - 只检查某个供应商
  ---
  GET  /admin/provider-keys                   - 查看号池 Key 列表（?provider_id=小）
  POST /admin/provider-keys                   - 添加 Key 到号池
  DELETE /admin/provider-keys/{key_id}        - 删除 Key
  POST /admin/provider-keys/{key_id}/enable   - 启用 Key
  POST /admin/provider-keys/{key_id}/disable  - 禁用 Key
  ---
  GET  /admin/model-mappings                  - 查看模型映射（?provider_id=小）
  POST /admin/model-mappings                  - 创建模型映射
  PUT  /admin/model-mappings/{mapping_id}     - 更新模型映射
  DELETE /admin/model-mappings/{mapping_id}   - 删除模型映射
"""
from __future__ import annotations

import secrets
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import text
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.core.failover import get_failover_manager
from app.core.logger import get_logger
from app.db.engine import db_session
from app.models.api_key import ApiKeyCreate
from app.models.provider import Provider, ProviderCreate, ProviderUpdate
from app.models.provider_key import ProviderKeyCreate, ProviderKeyResponse
from app.models.model_mapping import ModelMappingCreate
from app.services.api_key_service import get_api_key_service
from app.services.key_pool_service import get_key_pool_service
from app.services.metrics_service import get_metrics_service
from app.services.model_health_service import get_model_health_service
from app.services.model_mapping_service import get_model_mapping_service
from app.services.provider_pool import get_pool, init_pool
from app.services.rollup_service import rollup_hour

logger = get_logger(__name__)
router = APIRouter(prefix="/admin", tags=["Admin"])


# ── Provider CRUD ─────────────────────────────────────────────────────────────

@router.get("/providers")
async def list_providers(
    enabled_only: bool = Query(False),
    app_type: Optional[str] = Query(None),
    model: Optional[str] = Query(None, description="按模型名称模糊筛选，如 'kimi'、'gpt-4o'"),
    session: AsyncSession = Depends(db_session),
) -> list[dict]:
    """
    列出供应商，支持按模型名称模糊查询。

    示例：
    - GET /admin/providers?model=kimi-k2.5
    - GET /admin/providers?model=gpt&enabled_only=true
    """
    stmt = select(Provider)
    if enabled_only:
        stmt = stmt.where(Provider.is_enabled == True)  # noqa: E712
    if app_type:
        stmt = stmt.where(Provider.app_type == app_type)

    # 按优先级排序
    stmt = stmt.order_by(Provider.priority, Provider.sort_index)
    result = await session.exec(stmt)
    rows = result.all()

    providers = [p.model_dump() for p in rows]

    # 按模型名称模糊筛选（JSON 字段跨数据库兼容处理）
    if model and model.strip():
        model_lower = model.lower().strip()
        filtered = []
        for p in providers:
            supported = p.get("supported_models") or []
            default = p.get("default_model") or ""

            # 检查 supported_models 列表
            if isinstance(supported, list):
                for m in supported:
                    if model_lower in m.lower():
                        filtered.append(p)
                        break
            # 检查 default_model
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
        app_type=data.app_type,
        api_key=data.api_key,
        base_url=data.base_url,
        default_model=data.default_model,
        supported_models=data.supported_models,
        category=data.category,
        priority=data.priority,
        config=data.config,
        created_at=now,
        updated_at=now,
    )
    session.add(provider)
    await session.commit()
    return {"id": provider_id, "message": "Provider created"}


@router.put("/providers/{provider_id}")
async def update_provider(
    provider_id: str,
    data: ProviderUpdate,
    session: AsyncSession = Depends(db_session),
) -> dict:
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    updates = data.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    for k, v in updates.items():
        setattr(provider, k, v)
    provider.updated_at = int(time.time())
    session.add(provider)
    await session.commit()
    # 重新加载 pool
    await init_pool()
    return {"message": "Provider updated"}


@router.delete("/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: str,
    session: AsyncSession = Depends(db_session),
) -> None:
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    await session.delete(provider)
    await session.commit()
    await init_pool()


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
    await init_pool()
    return {"message": f"Provider {'enabled' if enabled else 'disabled'}"}


# ── 统计与健康 ────────────────────────────────────────────────────────────────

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
    failover = get_failover_manager()
    pool = get_pool()
    providers = await pool.get_all_providers()
    states = failover.get_all_states()

    result = []
    for p in providers:
        result.append({
            "id": p.id,
            "name": p.name,
            "is_enabled": p.is_enabled,
            "circuit_state": states.get(p.id, "closed"),
        })
    return {"providers": result}


@router.post("/reload")
async def reload_providers() -> dict:
    """重新从数据库加载 Provider 配置"""
    pool = await init_pool()
    providers = await pool.get_all_providers()
    return {"message": "Providers reloaded", "count": len(providers)}


@router.post("/circuit-breakers/reset")
async def reset_circuit_breakers(provider_id: str | None = None) -> dict:
    """重置断路器状态（不传 provider_id 则重置全部）"""
    failover = get_failover_manager()
    reset_ids = failover.reset(provider_id)
    return {"message": "Circuit breakers reset", "reset": reset_ids}


# ── API Key 管理 ──────────────────────────────────────────────────────────────

@router.get("/api-keys", summary="列出所有虚拟 API Key")
async def list_api_keys() -> list[dict]:
    return await get_api_key_service().list_keys()


@router.post("/api-keys", status_code=status.HTTP_201_CREATED, summary="创建虚拟 API Key")
async def create_api_key(data: ApiKeyCreate) -> dict:
    """
    创建新虚拟 Key。**raw_key 仅在此响应中出现一次，请妥善保存。**
    """
    result = await get_api_key_service().create(data)
    return result.model_dump()


@router.get("/api-keys/{key_id}", summary="查询单个 API Key")
async def get_api_key(key_id: str) -> dict:
    key = await get_api_key_service().get_key(key_id)
    if not key:
        raise HTTPException(status_code=404, detail="API key not found")
    return key


@router.post("/api-keys/{key_id}/revoke", summary="停用 API Key")
async def revoke_api_key(key_id: str) -> dict:
    ok = await get_api_key_service().revoke(key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API key not found")
    return {"message": "API key revoked"}


@router.post("/api-keys/{key_id}/enable", summary="重新启用 API Key")
async def enable_api_key(key_id: str) -> dict:
    ok = await get_api_key_service().enable(key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API key not found")
    return {"message": "API key enabled"}


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除 API Key")
async def delete_api_key(key_id: str) -> None:
    ok = await get_api_key_service().delete(key_id)
    if not ok:
        raise HTTPException(status_code=404, detail="API key not found")


# ── Usage Rollup ──────────────────────────────────────────────────────────────

@router.get("/usage-rollups", summary="查询每小时汇总数据")
async def get_usage_rollups(
    date: Optional[str] = Query(None, description="日期 YYYY-MM-DD，默认今天"),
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


@router.post("/usage-rollups/trigger", summary="手动触发指定小时的汇总")
async def trigger_rollup(
    date: str = Query(..., description="日期 YYYY-MM-DD"),
    hour: int = Query(..., ge=0, le=23, description="小时 0-23"),
) -> dict:
    count = await rollup_hour(date, hour)
    return {"message": "Rollup completed", "date": date, "hour": hour, "rows": count}


# ── 模型级健康检查 ─────────────────────────────────────────────────────────────

@router.get("/model-health", summary="查看所有供应商各模型的健康状态")
async def get_model_health(
    provider_id: Optional[str] = Query(None, description="按供应商过滤"),
) -> list[dict]:
    svc = get_model_health_service()
    return await svc.get_health(provider_id=provider_id)


@router.get("/model-health/broken", summary="只返回有问题（不健康）的模型")
async def get_broken_models() -> list[dict]:
    svc = get_model_health_service()
    return await svc.get_broken()


@router.post("/model-health/check", summary="立即触发全量模型健康检查")
async def check_all_model_health() -> dict:
    svc = get_model_health_service()
    result = await svc.check_all(triggered_by="manual")
    return {"message": "Check completed", **result}


@router.post("/model-health/check/{provider_id}", summary="只检查指定供应商的所有模型")
async def check_provider_model_health(provider_id: str) -> dict:
    svc = get_model_health_service()
    try:
        results = await svc.check_provider(provider_id, triggered_by="manual")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    ok = sum(1 for v in results.values() if v["healthy"])
    return {
        "provider_id": provider_id,
        "total": len(results),
        "ok": ok,
        "fail": len(results) - ok,
        "models": results,
    }


# ── 号池管理（Provider Keys） ────────────────────────────────────────────────

@router.get("/provider-keys", summary="号池 Key 列表")
async def list_provider_keys(
    provider_id: Optional[str] = Query(None, description="按供应商过滤"),
) -> list[ProviderKeyResponse]:
    svc = get_key_pool_service()
    rows = await svc.list_keys(provider_id=provider_id)
    return [ProviderKeyResponse.from_db(r) for r in rows]


@router.post("/provider-keys", status_code=status.HTTP_201_CREATED, summary="添加 Key 到号池")
async def add_provider_key(
    data: ProviderKeyCreate,
    session: AsyncSession = Depends(db_session),
) -> ProviderKeyResponse:
    # 验证供应商存在
    provider = await session.get(Provider, data.provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{data.provider_id}' not found",
        )

    svc = get_key_pool_service()
    key_id = await svc.add_key(
        provider_id=data.provider_id,
        api_key=data.api_key,
        name=data.name,
        weight=data.weight,
        notes=data.notes,
    )
    row = await svc.get_key(key_id)
    return ProviderKeyResponse.from_db(row)


@router.delete("/provider-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除号池 Key")
async def delete_provider_key(key_id: str) -> None:
    svc = get_key_pool_service()
    deleted = await svc.delete_key(key_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")


@router.post("/provider-keys/{key_id}/enable", summary="启用号池 Key")
async def enable_provider_key(key_id: str) -> ProviderKeyResponse:
    svc = get_key_pool_service()
    ok = await svc.toggle_key(key_id, True)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")
    row = await svc.get_key(key_id)
    return ProviderKeyResponse.from_db(row)


@router.post("/provider-keys/{key_id}/disable", summary="禁用号池 Key")
async def disable_provider_key(key_id: str) -> ProviderKeyResponse:
    svc = get_key_pool_service()
    ok = await svc.toggle_key(key_id, False)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")
    row = await svc.get_key(key_id)
    return ProviderKeyResponse.from_db(row)


# ── 模型映射管理（Model Mappings） ─────────────────────────────────────────

@router.get("/model-mappings", summary="模型映射列表")
async def list_model_mappings(
    provider_id: Optional[str] = Query(None, description="按供应商过滤"),
) -> list[dict]:
    svc = get_model_mapping_service()
    rows = await svc.list_mappings(provider_id=provider_id)
    return [r.model_dump() for r in rows]


@router.post("/model-mappings", status_code=status.HTTP_201_CREATED, summary="创建模型映射")
async def create_model_mapping(
    data: ModelMappingCreate,
    session: AsyncSession = Depends(db_session),
) -> dict:
    # 验证供应商存在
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


@router.put("/model-mappings/{mapping_id}", summary="更新模型映射")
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


@router.delete("/model-mappings/{mapping_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除模型映射")
async def delete_model_mapping(mapping_id: int) -> None:
    svc = get_model_mapping_service()
    deleted = await svc.delete_mapping(mapping_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found")
