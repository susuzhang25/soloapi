"""Container module."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, AsyncGenerator, Optional

if TYPE_CHECKING:
    from app.core.failover import FailoverManager
    from app.services.cost_service import CostService
    from app.services.key_pool_service import KeyPoolService
    from app.services.metrics_service import MetricsService
    from app.services.model_health_service import ModelHealthService
    from app.services.model_mapping_service import ModelMappingService
    from app.services.provider_pool import ProviderPool
    from app.services.quota_service import QuotaService
    from app.services.session_service import SessionService


@dataclass
class ServiceContainer:
    """ServiceContainer implementation."""

    # Internal implementation note.
    provider_pool: Optional["ProviderPool"] = None
    failover: Optional["FailoverManager"] = None
    metrics: Optional["MetricsService"] = None
    cost: Optional["CostService"] = None
    quota: Optional["QuotaService"] = None
    session: Optional["SessionService"] = None
    key_pool: Optional["KeyPoolService"] = None
    mapping: Optional["ModelMappingService"] = None
    model_health: Optional["ModelHealthService"] = None

    # Internal implementation note.
    _initialized: bool = field(default=False, repr=False)
    _startup_tasks: list[asyncio.Task] = field(default_factory=list, repr=False)

    async def initialize(self) -> None:
        """initialize helper."""
        if self._initialized:
            return

        from app.core.failover import get_failover_manager
        from app.services.cost_service import init_cost_service
        from app.services.key_pool_service import init_key_pool_service
        from app.services.metrics_service import init_metrics_service
        from app.services.model_health_service import init_model_health_service
        from app.services.model_mapping_service import init_model_mapping_service
        from app.services.provider_pool import init_pool
        from app.services.quota_service import init_quota_service
        from app.services.session_service import init_session_service

        # Internal implementation note.
        self.failover = get_failover_manager()
        self.metrics = init_metrics_service()
        self.cost = init_cost_service()
        self.quota = init_quota_service()
        self.session = init_session_service()

        # Internal implementation note.
        self.key_pool = init_key_pool_service()
        await self.key_pool.reload()

        self.mapping = init_model_mapping_service()
        await self.mapping.reload()

        # Internal implementation note.
        self.provider_pool = await init_pool()

        # Internal implementation note.
        self.model_health = init_model_health_service()

        self._initialized = True

    async def start_background_tasks(self) -> None:
        """start background tasks helper."""
        from app.core.healthcheck import run_health_checks
        from app.services.rollup_service import run_rollup_loop

        self._startup_tasks = [
            asyncio.create_task(
                run_health_checks(self.provider_pool), name="health_check"
            ),
            asyncio.create_task(
                self.session.run_cleanup_loop(), name="session_cleanup"
            ),
            asyncio.create_task(run_rollup_loop(), name="usage_rollup"),
            asyncio.create_task(
                self.model_health.run_loop(), name="model_health_check"
            ),
        ]

    async def shutdown(self) -> None:
        """shutdown helper."""
        # Internal implementation note.
        for task in self._startup_tasks:
            task.cancel()
        await asyncio.gather(*self._startup_tasks, return_exceptions=True)

        # Internal implementation note.
        if self.metrics:
            try:
                await self.metrics.stop()
            except Exception:
                pass

        # Internal implementation note.
        from app.db.engine import dispose_engine

        await dispose_engine()

        self._initialized = False


# Internal implementation note.

_container: Optional[ServiceContainer] = None


def get_container() -> ServiceContainer:
    """get container helper."""
    global _container
    if _container is None:
        raise RuntimeError(
            "ServiceContainer not initialized. "
            "Call init_container() or use managed_services() context manager."
        )
    return _container


def init_container() -> ServiceContainer:
    """init container helper."""
    global _container
    _container = ServiceContainer()
    return _container


async def reset_container() -> None:
    """reset container helper."""
    global _container
    if _container:
        await _container.shutdown()
    _container = None


# Internal implementation note.

@asynccontextmanager
async def managed_services() -> AsyncGenerator[ServiceContainer, None]:
    """managed services helper."""
    container = init_container()
    try:
        await container.initialize()
        await container.start_background_tasks()
        yield container
    finally:
        await container.shutdown()
        await reset_container()


# Internal implementation note.

def inject(**service_names: str):
    """inject helper."""

    def decorator(func):
        async def wrapper(*args, **kwargs):
            container = get_container()
            for param_name, svc_name in service_names.items():
                if param_name not in kwargs:
                    service = getattr(container, svc_name)
                    if service is None:
                        raise RuntimeError(f"Service '{svc_name}' not initialized")
                    kwargs[param_name] = service
            return await func(*args, **kwargs)

        return wrapper

    return decorator
