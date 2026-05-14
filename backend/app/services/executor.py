"""Executor module."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, AsyncGenerator, Optional

if TYPE_CHECKING:
    from app.core.failover import FailoverManager
    from app.core.faults import FaultType
    from app.models.request_log import UnifiedRequest, UnifiedResponse
    from app.providers.base import BaseProvider
    from app.services.key_pool_service import KeyPoolService
    from app.services.model_mapping_service import ModelMappingService


class RequestExecutor:
    """RequestExecutor implementation."""

    def __init__(
        self,
        failover: "FailoverManager",
        key_pool: Optional["KeyPoolService"] = None,
        mapping_svc: Optional["ModelMappingService"] = None,
        max_attempts: int = 3,
    ):
        self._failover = failover
        self._key_pool = key_pool
        self._mapping_svc = mapping_svc
        self._max_attempts = max_attempts

    async def execute(
        self,
        request: "UnifiedRequest",
        client: "BaseProvider",
        provider_id: str,
    ) -> "UnifiedResponse":
        """execute helper."""
        from app.core.faults import classify_fault, get_fault_action

        start_time = time.monotonic()
        last_error: Optional[Exception] = None
        fault_type: Optional["FaultType"] = None

        for attempt in range(self._max_attempts):
            try:
                # Internal implementation note.
                pool_key: Optional[str] = None
                if self._key_pool:
                    pool_key = await self._key_pool.pick_key(provider_id)
                effective_client = client.with_api_key(pool_key) if pool_key else client

                # Internal implementation note.
                exec_req = self._apply_model_mapping(request, provider_id)

                # Internal implementation note.
                resp = await effective_client.chat(exec_req)

                # Internal implementation note.
                await self._failover.record_success(provider_id)
                if pool_key and self._key_pool:
                    await self._key_pool.mark_success(provider_id, pool_key)

                # Internal implementation note.
                resp = self._restore_model(resp, request)
                resp.provider_id = provider_id

                return resp

            except Exception as e:
                last_error = e
                fault_type = classify_fault(e)
                action = get_fault_action(fault_type)

                # Internal implementation note.
                if pool_key and self._key_pool:
                    await self._key_pool.mark_error(
                        provider_id,
                        pool_key,
                        str(e)[:200],
                        action.key_cooldown_seconds,
                    )

                # Internal implementation note.
                if action.count_as_failure:
                    await self._failover.record_failure(provider_id)

                # Internal implementation note.
                if not action.failover_immediately or attempt == self._max_attempts - 1:
                    raise

                # Internal implementation note.
                if action.backoff_seconds > 0:
                    await asyncio.sleep(action.backoff_seconds)

        raise last_error or Exception("All attempts failed")

    async def execute_stream(
        self,
        request: "UnifiedRequest",
        client: "BaseProvider",
        provider_id: str,
    ) -> tuple[str, AsyncGenerator[str, None]]:
        """execute stream helper."""
        from app.core.faults import classify_fault, get_fault_action

        for attempt in range(self._max_attempts):
            try:
                # Internal implementation note.
                pool_key: Optional[str] = None
                if self._key_pool:
                    pool_key = await self._key_pool.pick_key(provider_id)
                effective_client = client.with_api_key(pool_key) if pool_key else client

                # Internal implementation note.
                exec_req = self._apply_model_mapping(request, provider_id)

                # Internal implementation note.
                gen = effective_client.chat_stream(exec_req)

                # Internal implementation note.
                await self._failover.record_success(provider_id)
                if pool_key and self._key_pool:
                    await self._key_pool.mark_success(provider_id, pool_key)

                return provider_id, gen

            except Exception as e:
                fault_type = classify_fault(e)
                action = get_fault_action(fault_type)

                # Internal implementation note.
                if pool_key and self._key_pool:
                    await self._key_pool.mark_error(
                        provider_id,
                        pool_key,
                        str(e)[:200],
                        action.key_cooldown_seconds,
                    )

                # Internal implementation note.
                if action.count_as_failure:
                    await self._failover.record_failure(provider_id)

                # Internal implementation note.
                if not action.failover_immediately or attempt == self._max_attempts - 1:
                    raise

                # Internal implementation note.
                if action.backoff_seconds > 0:
                    await asyncio.sleep(action.backoff_seconds)

        raise Exception("All stream attempts failed")

    def _apply_model_mapping(
        self,
        request: "UnifiedRequest",
        provider_id: str,
    ) -> "UnifiedRequest":
        """ apply model mapping helper."""
        if not self._mapping_svc:
            return request

        provider_model = self._mapping_svc.map_model(request.model, provider_id)
        if provider_model != request.model:
            return request.model_copy(update={
                "model": provider_model,
                "original_model": request.original_model or request.model,
            })
        return request

    def _restore_model(
        self,
        resp: "UnifiedResponse",
        original_request: "UnifiedRequest",
    ) -> "UnifiedResponse":
        """ restore model helper."""
        if original_request.original_model and resp.model != original_request.original_model:
            return resp.model_copy(update={"model": original_request.original_model})
        return resp


# Internal implementation note.
import asyncio
