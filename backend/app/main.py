"""
FastAPI 应用入口
架构流向：
  Claude Code / Codex CLI / Gemini CLI
    ↓ 统一入口 API（routes_anthropic / routes_openai / routes_gemini）
    ↓ 请求识别层（core/router.py → ClientType）
    ↓ 协议适配层（adapters/*_adapter.py → UnifiedRequest）
    ↓ Provider 调度层（services/provider_pool.py + core/failover.py）
    ↓ 上游协议适配（providers/*_provider.py）
    ↓ Claude Plan / Codex Plan / Gemini Plan / NewAPI / OpenRouter / 自建模型
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import routes_anthropic, routes_openai, routes_gemini, routes_admin
from app.core.config import get_settings
from app.core.healthcheck import run_health_checks
from app.core.logger import get_logger, setup_logging
from app.db.engine import init_engine, create_all_tables, dispose_engine
from app.services.api_key_service import init_api_key_service
from app.services.cost_service import init_cost_service
from app.services.key_pool_service import init_key_pool_service
from app.services.metrics_service import init_metrics_service
from app.services.model_health_service import init_model_health_service
from app.services.model_mapping_service import init_model_mapping_service
from app.services.provider_pool import get_pool, init_pool
from app.services.quota_service import init_quota_service
from app.services.rollup_service import run_rollup_loop
from app.services.session_service import init_session_service, get_session_service

setup_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """应用生命周期：启动 & 关闭"""
    settings = get_settings()
    logger.info(
        "gateway_starting",
        name=settings.app_name,
        version=settings.app_version,
        db=str(settings.db_abs_path),
    )

    # 初始化数据库引擎
    db_url = f"sqlite+aiosqlite:///{settings.db_abs_path}"
    init_engine(db_url)
    await create_all_tables()

    # 初始化各服务
    await init_pool()
    await init_metrics_service()
    await init_cost_service()
    init_api_key_service()
    init_quota_service()
    session_svc = init_session_service()
    model_health_svc = init_model_health_service()

    key_pool_svc = init_key_pool_service()
    await key_pool_svc.reload()

    mapping_svc = init_model_mapping_service()
    await mapping_svc.reload()

    pool = get_pool()

    # 启动后台任务
    tasks = [
        asyncio.create_task(run_health_checks(pool), name="health_check"),
        asyncio.create_task(session_svc.run_cleanup_loop(), name="session_cleanup"),
        asyncio.create_task(run_rollup_loop(), name="usage_rollup"),
        asyncio.create_task(model_health_svc.run_loop(), name="model_health_check"),
    ]

    logger.info("gateway_started")
    yield

    # 关闭时清理
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    from app.services.metrics_service import get_metrics_service
    try:
        await get_metrics_service().stop()
    except Exception:
        pass

    await dispose_engine()
    logger.info("gateway_stopped")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="""
**SoloAPI** — 统一 AI 供应商代理网关

支持协议：
- **Anthropic** Messages API（Claude Code / Claude SDK）
- **OpenAI** Chat Completions API（Codex CLI / OpenAI SDK）
- **Google Gemini** API（Gemini CLI）

管理接口：`/admin/*`
""",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # ── CORS ─────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── 请求日志中间件 ────────────────────────────────────────────────────────
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        start = time.monotonic()
        response = await call_next(request)
        latency = int((time.monotonic() - start) * 1000)
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            latency_ms=latency,
        )
        return response

    # ── 全局异常处理 ──────────────────────────────────────────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error("unhandled_exception", error=str(exc), path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": {"type": "internal_error", "message": "Internal server error"}},
        )

    # ── 路由注册 ──────────────────────────────────────────────────────────────
    app.include_router(routes_anthropic.router)  # /v1/messages
    app.include_router(routes_openai.router)      # /v1/chat/completions
    app.include_router(routes_gemini.router)      # /v1beta/models
    app.include_router(routes_admin.router)       # /admin/*

    # ── 健康检查端点 ──────────────────────────────────────────────────────────
    @app.get("/health", tags=["System"])
    async def health():
        return {"status": "ok", "version": settings.app_version}

    @app.get("/", tags=["System"])
    async def root():
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "endpoints": {
                "anthropic": "POST /v1/messages",
                "openai": "POST /v1/chat/completions",
                "gemini": "POST /v1beta/models/{model}:generateContent",
                "admin": "/admin/*",
            },
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        workers=settings.workers if not settings.debug else 1,
    )
