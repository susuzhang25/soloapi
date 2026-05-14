"""Provider pool scheduling logic."""
from __future__ import annotations

import asyncio
import time as _time
from dataclasses import dataclass, field as dc_field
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

POOL_TTL_SECONDS = 300  # Provider pool scheduling logic.


@dataclass
class ModelPoolEntry:
    """ModelPoolEntry implementation."""
    model_key: str
    candidates: list  # Provider pool scheduling logic.
    last_used_at: float = dc_field(default_factory=_time.monotonic)

    def is_warm(self, ttl: int = POOL_TTL_SECONDS) -> bool:
        """is warm helper."""
        return _time.monotonic() - self.last_used_at < ttl

    def touch(self) -> None:
        self.last_used_at = _time.monotonic()


def _make_provider(p: Provider) -> BaseProvider:
    """ make provider helper."""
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
    # Provider pool scheduling logic.
    return OpenAIProvider(p)


class ProviderPool:
    """ProviderPool implementation."""

    def __init__(self) -> None:
        self._failover = get_failover_manager()
        self._lock = asyncio.Lock()
        self._providers: list[Provider] = []
        self._provider_map: dict[str, Provider] = {}
        self._client_map: dict[str, BaseProvider] = {}
        # Provider pool scheduling logic.
        self._model_cache: dict[str, ModelPoolEntry] = {}
        self._model_cache_lock = asyncio.Lock()

    # Provider pool scheduling logic.

    async def load(self) -> None:
        """load helper."""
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

        # Provider pool scheduling logic.
        self._model_cache.clear()
        logger.info("provider_pool_loaded", count=len(self._providers))

    async def get_all_providers(self) -> list[Provider]:
        async with self._lock:
            return list(self._providers)

    async def remove_provider(self, provider_id: str) -> None:
        """remove provider helper."""
        async with self._lock:
            self._providers = [p for p in self._providers if p.id != provider_id]
            self._provider_map.pop(provider_id, None)
            client = self._client_map.pop(provider_id, None)
            if client is not None:
                try:
                    await client.close()
                except Exception:
                    pass
        # Provider pool scheduling logic.
        self.invalidate_model_cache(provider_id)

    async def add_provider_to_pool(self, provider: Provider) -> None:
        """add provider to pool helper."""
        if not provider.is_enabled:
            return
        client = _make_provider(provider)
        async with self._lock:
            if provider.id not in self._provider_map:
                self._providers.append(provider)
                # Provider pool scheduling logic.
                self._providers.sort(key=lambda p: (p.priority or 0, p.sort_index or 0))
            else:
                # Provider pool scheduling logic.
                self._providers = [provider if p.id == provider.id else p for p in self._providers]
            self._provider_map[provider.id] = provider
            self._client_map[provider.id] = client
        # Provider pool scheduling logic.
        self.invalidate_model_cache()
        logger.info("provider_added_to_pool", provider_id=provider.id)

    async def update_provider_in_pool(self, provider: Provider) -> None:
        """update provider in pool helper."""
        await self.remove_provider(provider.id)
        await self.add_provider_to_pool(provider)
        logger.info("provider_updated_in_pool", provider_id=provider.id)

    def invalidate_model_cache(self, provider_id: Optional[str] = None) -> None:
        """invalidate model cache helper."""
        if provider_id is None:
            self._model_cache.clear()
        else:
            stale = [
                k for k, e in self._model_cache.items()
                if any(p.id == provider_id for p in e.candidates)
            ]
            for k in stale:
                del self._model_cache[k]

    async def get_provider(self, provider_id: str) -> Optional[Provider]:
        async with self._lock:
            return self._provider_map.get(provider_id)

    # Provider pool scheduling logic.

    def _select_candidates(
        self,
        app_type: Optional[str] = None,
        model: Optional[str] = None,
        exclude: Optional[set[str]] = None,
        mapping_svc=None,
    ) -> list[Provider]:
        """ select candidates helper."""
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
                # Provider pool scheduling logic.
                matched = model_lower in supported_lower or model_lower == default_lower
                # Provider pool scheduling logic.
                if not matched and mapping_svc is not None:
                    matched = mapping_svc.has_mapping(model, p.id)
                if not matched:
                    continue
            if not self._failover.is_available(p.id):
                continue
            candidates.append(p)

        return candidates

    def _filter_by_model(
        self,
        model: Optional[str],
        app_type: Optional[str],
        mapping_svc,
    ) -> list[Provider]:
        """ filter by model helper."""
        from app.services.model_normalizer import models_match

        candidates: list[Provider] = []
        for p in self._providers:
            if app_type and p.app_type and p.app_type != app_type:
                continue
            if model and p.supported_models:
                matched = any(models_match(model, m) for m in p.supported_models)
                if not matched and p.default_model:
                    matched = models_match(model, p.default_model)
                if not matched and mapping_svc is not None:
                    matched = mapping_svc.has_mapping(model, p.id)
                if not matched:
                    continue
            candidates.append(p)
        return candidates

    async def _get_candidates_for_model(
        self,
        model: str,
        app_type: Optional[str],
        mapping_svc,
    ) -> list[Provider]:
        """ get candidates for model helper."""
        from app.services.model_normalizer import normalize_model

        cache_key = f"{normalize_model(model)}|{app_type or ''}"

        async with self._model_cache_lock:
            entry = self._model_cache.get(cache_key)
            if entry and entry.is_warm():
                entry.touch()
                return entry.candidates

        # Provider pool scheduling logic.
        async with self._lock:
            candidates = self._filter_by_model(model, app_type, mapping_svc)

        new_entry = ModelPoolEntry(model_key=cache_key, candidates=list(candidates))
        async with self._model_cache_lock:
            self._model_cache[cache_key] = new_entry

        logger.info("model_pool_built", model_key=cache_key, count=len(candidates))
        return candidates

    # Provider pool scheduling logic.

    def _get_services(self):
        """ get services helper."""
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
        """ apply model mapping helper."""
        # Provider pool scheduling logic.
        if mapping_svc is not None:
            provider_model = mapping_svc.map_model(request.model, provider_id)
            if provider_model != request.model:
                return request.model_copy(update={
                    "model": provider_model,
                    "original_model": request.original_model or request.model,
                })

        # Provider pool scheduling logic.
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
        """ restore model helper."""
        if original_model and resp.model != original_model:
            return resp.model_copy(update={"model": original_model})
        return resp

    @staticmethod
    def _is_rate_limit(exc: Exception) -> bool:
        """ is rate limit helper."""
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code == 429
        return "429" in str(exc) or "rate_limit" in str(exc).lower()

    async def execute(
        self,
        request: UnifiedRequest,
        app_type: Optional[str] = None,
        provider_id: Optional[str] = None,
    ) -> UnifiedResponse:
        """execute helper."""
        settings = get_settings()
        max_attempts = settings.failover_max_attempts if settings.failover_enabled else 1
        tried: set[str] = set()
        last_fault_type: FaultType = FaultType.INTERNAL_ERROR
        last_error_msg: str = ""

        key_pool, mapping_svc = self._get_services()

        # Provider pool scheduling logic.
        base_candidates = await self._get_candidates_for_model(request.model, app_type, mapping_svc)

        for attempt in range(max_attempts):
            # Provider pool scheduling logic.
            if provider_id and provider_id not in tried:
                async with self._lock:
                    client = self._client_map.get(provider_id)
                target_id = provider_id
            else:
                # Provider pool scheduling logic.
                available = [
                    p for p in base_candidates
                    if p.id not in tried and self._failover.is_available(p.id)
                ]
                if not available:
                    break
                target = available[0]
                target_id = target.id
                async with self._lock:
                    client = self._client_map.get(target_id)

            if not client:
                tried.add(target_id)
                continue

            # Provider pool scheduling logic.
            pool_key: Optional[str] = None
            if key_pool:
                pool_key = await key_pool.pick_key(target_id)
            effective_client = client.with_api_key(pool_key) if pool_key else client

            # Provider pool scheduling logic.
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

                # Provider pool scheduling logic.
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
        """execute stream helper."""
        settings = get_settings()
        max_attempts = settings.failover_max_attempts if settings.failover_enabled else 1
        tried: set[str] = set()
        last_fault_type: FaultType = FaultType.INTERNAL_ERROR
        last_error_msg: str = ""

        key_pool, mapping_svc = self._get_services()

        # Provider pool scheduling logic.
        base_candidates = await self._get_candidates_for_model(request.model, app_type, mapping_svc)

        for attempt in range(max_attempts):
            if provider_id and provider_id not in tried:
                async with self._lock:
                    client = self._client_map.get(provider_id)
                target_id = provider_id
            else:
                # Provider pool scheduling logic.
                available = [
                    p for p in base_candidates
                    if p.id not in tried and self._failover.is_available(p.id)
                ]
                if not available:
                    break
                target = available[0]
                target_id = target.id
                async with self._lock:
                    client = self._client_map.get(target_id)

            if not client:
                tried.add(target_id)
                continue

            # Provider pool scheduling logic.
            pool_key: Optional[str] = None
            if key_pool:
                pool_key = await key_pool.pick_key(target_id)
            effective_client = client.with_api_key(pool_key) if pool_key else client

            # Provider pool scheduling logic.
            exec_req = self._apply_model_mapping(request, target_id, mapping_svc)

            try:
                gen = effective_client.chat_stream(exec_req)
                await self._failover.record_success(target_id)
                # Provider pool scheduling logic.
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

    # Provider pool scheduling logic.

    async def update_health(
        self, provider_id: str, success: bool, response_time_ms: int = 0
    ) -> None:
        if success:
            await self._failover.record_success(provider_id)
        else:
            await self._failover.record_failure(provider_id)

        # Provider pool scheduling logic.
        try:
            from sqlalchemy import text as _text
            import time as _time
            now = int(_time.time())
            p = self._provider_map.get(provider_id)
            app_type = p.app_type if p else "generic"
            sql = _text("""
                INSERT INTO provider_health
                    (provider_id, app_type, is_healthy, status,
                     consecutive_failures, failure_rate, avg_response_time_ms,
                     last_response_time_ms, last_success_at, last_failure_at,
                     last_check_at, updated_at)
                VALUES (:provider_id, :app_type, :is_healthy, :status,
                        :consecutive_failures, :failure_rate, :avg_response_time_ms,
                        :last_response_time_ms, :last_success_at, :last_failure_at,
                        :now, :now)
                ON CONFLICT(provider_id) DO UPDATE SET
                    app_type = excluded.app_type,
                    is_healthy = excluded.is_healthy,
                    status = excluded.status,
                    consecutive_failures = excluded.consecutive_failures,
                    failure_rate = excluded.failure_rate,
                    avg_response_time_ms = excluded.avg_response_time_ms,
                    last_response_time_ms = excluded.last_response_time_ms,
                    last_success_at = excluded.last_success_at,
                    last_failure_at = excluded.last_failure_at,
                    last_check_at = excluded.last_check_at,
                    updated_at = excluded.updated_at
            """)
            async with get_session() as session:
                await session.execute(sql, {
                    "provider_id": provider_id,
                    "app_type": app_type,
                    "is_healthy": 1 if success else 0,
                    "status": "healthy" if success else "unhealthy",
                    "consecutive_failures": 0 if success else 1,
                    "failure_rate": 0.0 if success else 1.0,
                    "avg_response_time_ms": response_time_ms,
                    "last_response_time_ms": response_time_ms,
                    "last_success_at": now if success else None,
                    "last_failure_at": None if success else now,
                    "now": now,
                })
                await session.commit()
        except Exception as e:
            logger.warning("health_db_update_failed", provider_id=provider_id, error=str(e))


# Provider pool scheduling logic.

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
