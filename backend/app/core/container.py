"""
依赖注入容器 - 集中管理所有服务依赖

解决循环导入问题，提供清晰的服务生命周期管理
"""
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
    """
    服务容器 - 集中管理所有服务依赖

    用法：
        async with managed_services() as services:
            pool = services.provider_pool
            metrics = services.metrics
    """

    # 核心服务
    provider_pool: Optional["ProviderPool"] = None
    failover: Optional["FailoverManager"] = None
    metrics: Optional["MetricsService"] = None
    cost: Optional["CostService"] = None
    quota: Optional["QuotaService"] = None
    session: Optional["SessionService"] = None
    key_pool: Optional["KeyPoolService"] = None
    mapping: Optional["ModelMappingService"] = None
    model_health: Optional["ModelHealthService"] = None

    # 状态
    _initialized: bool = field(default=False, repr=False)
    _startup_tasks: list[asyncio.Task] = field(default_factory=list, repr=False)

    async def initialize(self) -> None:
        """初始化所有服务（按依赖顺序）"""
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

        # 1. 基础服务（无依赖）
        self.failover = get_failover_manager()
        self.metrics = init_metrics_service()
        self.cost = init_cost_service()
        self.quota = init_quota_service()
        self.session = init_session_service()

        # 2. 数据库依赖服务
        self.key_pool = init_key_pool_service()
        await self.key_pool.reload()

        self.mapping = init_model_mapping_service()
        await self.mapping.reload()

        # 3. 核心调度服务（依赖上述服务）
        self.provider_pool = await init_pool()

        # 4. 健康检查服务
        self.model_health = init_model_health_service()

        self._initialized = True

    async def start_background_tasks(self) -> None:
        """启动后台任务"""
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
        """优雅关闭所有服务"""
        # 1. 取消后台任务
        for task in self._startup_tasks:
            task.cancel()
        await asyncio.gather(*self._startup_tasks, return_exceptions=True)

        # 2. 停止 metrics
        if self.metrics:
            try:
                await self.metrics.stop()
            except Exception:
                pass

        # 3. 释放数据库连接
        from app.db.engine import dispose_engine

        await dispose_engine()

        self._initialized = False


# ── 全局容器实例（生产用）────────────────────────────────────────────────────────

_container: Optional[ServiceContainer] = None


def get_container() -> ServiceContainer:
    """获取全局容器实例"""
    global _container
    if _container is None:
        raise RuntimeError(
            "ServiceContainer not initialized. "
            "Call init_container() or use managed_services() context manager."
        )
    return _container


def init_container() -> ServiceContainer:
    """初始化全局容器（仅应调用一次）"""
    global _container
    _container = ServiceContainer()
    return _container


async def reset_container() -> None:
    """重置全局容器（用于测试）"""
    global _container
    if _container:
        await _container.shutdown()
    _container = None


# ── 上下文管理器（推荐用法）─────────────────────────────────────────────────────

@asynccontextmanager
async def managed_services() -> AsyncGenerator[ServiceContainer, None]:
    """
    服务生命周期管理上下文

    用法：
        async with managed_services() as services:
            # 使用服务
            pool = services.provider_pool
            ...
        # 自动清理
    """
    container = init_container()
    try:
        await container.initialize()
        await container.start_background_tasks()
        yield container
    finally:
        await container.shutdown()
        await reset_container()


# ── 依赖注入装饰器（可选）──────────────────────────────────────────────────────

def inject(**service_names: str):
    """
    依赖注入装饰器 - 自动从容器获取服务

    用法：
        @inject(pool="provider_pool", metrics="metrics")
        async def my_function(pool, metrics, other_arg):
            ...
    """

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
