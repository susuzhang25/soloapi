"""
Provider Pool（Provider 调度层）
- 从数据库加载所有启用的 Provider
- 根据 app_type / model 匹配候选列表
- 结合 FailoverManager 选出可用 Provider
- 提供 execute() 方法：自动故障转移发起请求
"""
from __future__ import annotations

import asyncio
from typing import AsyncGenerator, Optional

import httpx

from app.core.config import get_settings
from app.core.failover import FailoverManager, get_failover_manager
from app.core.faults import FaultType, classify_fault
from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.provider import AppType, Provider, ProviderType
from app.models.request_log import UnifiedRequest, UnifiedResponse
from app.providers.base import BaseProvider

logger = get_logger(__name__)


def _make_provider(p: Provider) -> BaseProvider:
    """根据 provider_type 实例化对应的 Provider 客户端"""
    from app.providers.anthropic_provider import AnthropicProvider
    from app.providers.gemini_provider import GeminiProvider
    from app.providers.newapi_provider import NewAPIProvider
    from app.providers.openai_provider import OpenAIProvider
    from app.providers.openrouter_provider import OpenRouterProvider

    ptype = (p.provider_type or "").lower()
    name = (p.name or "").lower()

    if ptype == "anthropic":
        return AnthropicProvider(p)
    if ptype == "gemini":
        return GeminiProvider(p)
    if "newapi" in name or "new-api" in name:
        return NewAPIProvider(p)
    if "openrouter" in name:
        return OpenRouterProvider(p)
    # 默认 OpenAI 兼容
    return OpenAIProvider(p)


class ProviderPool:
    """Provider 池，负责调度与健康管理"""

    def __init__(self) -> None:
        self._failover = get_failover_manager()
        self._lock = asyncio.Lock()
        self._providers: list[Provider] = []
        self._provider_map: dict[str, Provider] = {}
        self._client_map: dict[str, BaseProvider] = {}

    # ── 数据加载 ──────────────────────────────────────────────────────────────

    async def load(self) -> None:
        """从数据库加载所有启用的 Provider"""
        from sqlmodel import select
        async with get_session() as session:
            stmt = (
                select(Provider)
                .where(Provider.is_enabled == True)  # noqa: E712
                .order_by(Provider.priority, Provider.sort_index)
            )
            result = await session.exec(stmt)
            providers = result.all()

        async with self._lock:
            self._providers = []
            self._provider_map = {}
            self._client_map = {}
            for p in providers:
                self._providers.append(p)
                self._provider_map[p.id] = p
                self._client_map[p.id] = _make_provider(p)

        logger.info("provider_pool_loaded", count=len(self._providers))

    async def get_all_providers(self) -> list[Provider]:
        async with self._lock:
            return list(self._providers)

    async def get_provider(self, provider_id: str) -> Optional[Provider]:
        async with self._lock:
            return self._provider_map.get(provider_id)

    # ── 选择 Provider ─────────────────────────────────────────────────────────

    def _select_candidates(
        self,
        app_type: Optional[str] = None,
        model: Optional[str] = None,
        exclude: Optional[set[str]] = None,
        mapping_svc=None,
    ) -> list[Provider]:
        """选择符合条件的候选 provider（已按 priority/sort_index 排序）

        匹配规则（优先级递减）：
        1. supported_models 大小写不敏感包含 model
        2. default_model 大小写不敏感等于 model
        3. model_mappings 表中存在该 (model, provider_id) 的显式映射
        未设置 supported_models 的供应商对任何 model 均接受。
        """
        candidates = []
        exclude = exclude or set()
        model_lower = model.lower() if model else None

        for p in self._providers:
            if p.id in exclude:
                continue
            if app_type and p.app_type and p.app_type != app_type:
                continue
            if model and p.supported_models:
                supported_lower = [m.lower() for m in p.supported_models]
                default_lower = (p.default_model or "").lower()
                # 大小写不敏感匹配 supported_models / default_model
                matched = model_lower in supported_lower or model_lower == default_lower
                # 或者 model_mappings 表中有显式映射
                if not matched and mapping_svc is not None:
                    matched = mapping_svc.has_mapping(model, p.id)
                if not matched:
                    continue
            if not self._failover.is_available(p.id):
                continue
            candidates.append(p)

        return candidates

    # ── 执行请求（含故障转移）────────────────────────────────────────────────

    def _get_services(self):
        """延迟获取号池和模型映射服务（避免循环导入）"""
        from app.services.key_pool_service import get_key_pool_service
        from app.services.model_mapping_service import get_model_mapping_service
        try:
            key_pool = get_key_pool_service()
        except RuntimeError:
            key_pool = None
        try:
            mapping_svc = get_model_mapping_service()
        except RuntimeError:
            mapping_svc = None
        return key_pool, mapping_svc

    def _apply_model_mapping(
        self,
        request: UnifiedRequest,
        provider_id: str,
        mapping_svc,
    ) -> UnifiedRequest:
        """应用模型映射，返回新的请求对象（无映射时返回原对象）。

        优先级：
        1. model_mappings 表中的显式映射（平台名 → 供应商实际名）
        2. supported_models 中大小写不敏感匹配的实际名称（修正大小写）
        """
        # 1. 优先查 model_mappings 表
        if mapping_svc is not None:
            provider_model = mapping_svc.map_model(request.model, provider_id)
            if provider_model != request.model:
                return request.model_copy(update={
                    "model": provider_model,
                    "original_model": request.original_model or request.model,
                })

        # 2. 无显式映射时：从 supported_models 回落到大小写匹配的实际名称
        provider = self._provider_map.get(provider_id)
        if provider and provider.supported_models:
            model_lower = request.model.lower()
            for m in provider.supported_models:
                if m.lower() == model_lower and m != request.model:
                    return request.model_copy(update={
                        "model": m,
                        "original_model": request.original_model or request.model,
                    })
            if (
                provider.default_model
                and provider.default_model.lower() == model_lower
                and provider.default_model != request.model
            ):
                return request.model_copy(update={
                    "model": provider.default_model,
                    "original_model": request.original_model or request.model,
                })

        return request

    @staticmethod
    def _restore_model(resp: UnifiedResponse, original_model: Optional[str]) -> UnifiedResponse:
        """将响应中的供应商模型名恢复为平台统一模型名"""
        if original_model and resp.model != original_model:
            return resp.model_copy(update={"model": original_model})
        return resp

    @staticmethod
    def _is_rate_limit(exc: Exception) -> bool:
        """判断是否为 429 限流错误"""
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code == 429
        return "429" in str(exc) or "rate_limit" in str(exc).lower()

    async def execute(
        self,
        request: UnifiedRequest,
        app_type: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> UnifiedResponse:
        """
        执行非流式请求，自动故障转移。
        集成号池（Key 轮转 + 冷却）和模型映射（平台名 → 供应商名）。
        """
        settings = get_settings()
        max_attempts = settings.failover_max_attempts if settings.failover_enabled else 1
        tried: set[str] = set()
        last_fault_type: FaultType = FaultType.INTERNAL_ERROR
        last_error_msg: str = ""

        key_pool, mapping_svc = self._get_services()

        for attempt in range(max_attempts):
            # 选择目标 Provider
            if provider_id and provider_id not in tried:
                async with self._lock:
                    client = self._client_map.get(provider_id)
                target_id = provider_id
            else:
                async with self._lock:
                    candidates = self._select_candidates(
                        app_type=app_type,
                        model=request.model,
                        exclude=tried,
                        mapping_svc=mapping_svc,
                    )
                if not candidates:
                    break
                target = candidates[0]
                target_id = target.id
                async with self._lock:
                    client = self._client_map.get(target_id)

            if not client:
                tried.add(target_id)
                continue

            # 号池：选下一个可用 Key
            pool_key: Optional[str] = None
            if key_pool:
                pool_key = await key_pool.pick_key(target_id)
            effective_client = client.with_api_key(pool_key) if pool_key else client

            # 模型映射
            platform_model = request.original_model or request.model
            exec_req = self._apply_model_mapping(request, target_id, mapping_svc)

            try:
                resp = await effective_client.chat(exec_req)
                await self._failover.record_success(target_id)

                if pool_key and key_pool:
                    await key_pool.mark_success(target_id, pool_key)

                resp = self._restore_model(resp, platform_model if exec_req.model != request.model else None)
                resp.provider_id = target_id
                return resp

            except Exception as e:
                is_rl = self._is_rate_limit(e)
                fault_type = classify_fault(e)
                last_fault_type = fault_type
                last_error_msg = str(e)[:200]
                logger.warning(
                    "provider_request_failed",
                    provider_id=target_id,
                    attempt=attempt + 1,
                    is_rate_limit=is_rl,
                    fault_type=fault_type.value,
                    error=str(e)[:200],
                )

                if pool_key and key_pool:
                    cooldown = 120 if is_rl else 30
                    await key_pool.mark_error(target_id, pool_key, str(e)[:200], cooldown)

                # 429 只换 Key 不计入供应商故障；其他错误计入供应商故障
                if not is_rl:
                    await self._failover.record_failure(target_id)

                tried.add(target_id)

        from fastapi import HTTPException, status
        logger.error(
            "all_providers_failed",
            request_model=request.model,
            app_type=app_type,
            tried=list(tried),
            last_fault_type=last_fault_type.value,
            last_error=last_error_msg,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="All providers failed or unavailable",
            headers={"X-Fault-Type": last_fault_type.value},
        )

    async def execute_stream(
        self,
        request: UnifiedRequest,
        app_type: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> tuple[str, AsyncGenerator[str, None]]:
        """
        执行流式请求，返回 (selected_provider_id, sse_generator)。
        集成号池（Key 选择）和模型映射（平台名 → 供应商名）。
        注：流式请求的 Key 成功/失败反馈发生在生成器内部，此处仅做 Key 选择。
        """
        settings = get_settings()
        max_attempts = settings.failover_max_attempts if settings.failover_enabled else 1
        tried: set[str] = set()
        last_fault_type: FaultType = FaultType.INTERNAL_ERROR
        last_error_msg: str = ""

        key_pool, mapping_svc = self._get_services()

        for attempt in range(max_attempts):
            if provider_id and provider_id not in tried:
                async with self._lock:
                    client = self._client_map.get(provider_id)
                target_id = provider_id
            else:
                async with self._lock:
                    candidates = self._select_candidates(
                        app_type=app_type,
                        model=request.model,
                        exclude=tried,
                        mapping_svc=mapping_svc,
                    )
                if not candidates:
                    break
                target = candidates[0]
                target_id = target.id
                async with self._lock:
                    client = self._client_map.get(target_id)

            if not client:
                tried.add(target_id)
                continue

            # 号池：选 Key
            pool_key: Optional[str] = None
            if key_pool:
                pool_key = await key_pool.pick_key(target_id)
            effective_client = client.with_api_key(pool_key) if pool_key else client

            # 模型映射
            exec_req = self._apply_model_mapping(request, target_id, mapping_svc)

            try:
                gen = effective_client.chat_stream(exec_req)
                await self._failover.record_success(target_id)
                # 异步标记 Key 使用（best-effort）
                if pool_key and key_pool:
                    asyncio.ensure_future(key_pool.mark_success(target_id, pool_key))
                return target_id, gen
            except Exception as e:
                is_rl = self._is_rate_limit(e)
                fault_type = classify_fault(e)
                last_fault_type = fault_type
                last_error_msg = str(e)[:200]
                logger.warning(
                    "provider_stream_failed",
                    provider_id=target_id,
                    attempt=attempt + 1,
                    is_rate_limit=is_rl,
                    fault_type=fault_type.value,
                    error=str(e)[:200],
                )
                if pool_key and key_pool:
                    cooldown = 120 if is_rl else 30
                    asyncio.ensure_future(
                        key_pool.mark_error(target_id, pool_key, str(e)[:200], cooldown)
                    )
                if not is_rl:
                    await self._failover.record_failure(target_id)
                tried.add(target_id)

        from fastapi import HTTPException, status
        logger.error(
            "all_providers_stream_failed",
            request_model=request.model,
            app_type=app_type,
            tried=list(tried),
            last_fault_type=last_fault_type.value,
            last_error=last_error_msg,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="All providers failed or unavailable",
            headers={"X-Fault-Type": last_fault_type.value},
        )

    # ── 健康管理 ──────────────────────────────────────────────────────────────

    async def update_health(
        self, provider_id: str, success: bool, response_time_ms: int = 0
    ) -> None:
        if success:
            await self._failover.record_success(provider_id)
        else:
            await self._failover.record_failure(provider_id)

        # 同步写入数据库（best effort）
        try:
            from sqlalchemy import text as _text
            import time as _time
            now = int(_time.time())
            p = self._provider_map.get(provider_id)
            app_type = p.app_type if p else "generic"
            sql = _text("""
                INSERT INTO provider_health
                    (provider_id, app_type, is_healthy, status,
                     last_response_time_ms, last_check_at, updated_at)
                VALUES (:provider_id, :app_type, :is_healthy, :status,
                        :last_response_time_ms, :now, :now)
                ON CONFLICT(provider_id) DO UPDATE SET
                    app_type = excluded.app_type,
                    is_healthy = excluded.is_healthy,
                    status = excluded.status,
                    last_response_time_ms = excluded.last_response_time_ms,
                    last_check_at = excluded.last_check_at,
                    updated_at = excluded.updated_at
            """)
            async with get_session() as session:
                await session.execute(sql, {
                    "provider_id": provider_id,
                    "app_type": app_type,
                    "is_healthy": 1 if success else 0,
                    "status": "healthy" if success else "unhealthy",
                    "last_response_time_ms": response_time_ms,
                    "now": now,
                })
                await session.commit()
        except Exception as e:
            logger.warning("health_db_update_failed", provider_id=provider_id, error=str(e))


# ── 应用级单例 ────────────────────────────────────────────────────────────────

_pool: Optional[ProviderPool] = None


def get_pool() -> ProviderPool:
    if _pool is None:
        raise RuntimeError("ProviderPool not initialized. Call init_pool() first.")
    return _pool


async def init_pool() -> ProviderPool:
    global _pool
    _pool = ProviderPool()
    await _pool.load()
    return _pool
