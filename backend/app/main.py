"""FastAPI application setup."""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import routes_anthropic, routes_openai, routes_gemini, routes_admin, routes_auth, routes_user
from app.core.config import get_settings
from app.core.http_client import close_clients
from app.core.logger import get_logger, setup_logging
from app.db.engine import init_engine, create_all_tables, dispose_engine
from app.services.api_key_service import init_api_key_service
from app.services.backup_service import get_backup_service, init_backup_service
from app.services.cost_service import init_cost_service
from app.services.key_pool_service import init_key_pool_service
from app.services.metrics_service import get_metrics_service, init_metrics_service
from app.services.model_mapping_service import init_model_mapping_service
from app.services.model_pool import init_model_pool
from app.services.provider_health_service import init_provider_health_service
from app.services.provider_pool import init_pool
from app.services.quota_service import init_quota_service
from app.services.rollup_service import run_rollup_loop
from app.services.session_service import init_session_service
from app.services.user_service import init_user_service

setup_logging()
logger = get_logger(__name__)

CAPTURE_PATH = Path(__file__).resolve().parents[2] / "request_capture.ndjson"
CAPTURE_ROUTES = {"/v1/messages", "/v1/chat/completions", "/v1/responses", "/v1/response"}
SENSITIVE_HEADERS = {"authorization", "x-api-key", "api-key", "anthropic-api-key"}
SENSITIVE_BODY_KEYS = {"api_key", "apikey", "key", "token", "authorization", "password", "secret"}
MAX_CAPTURE_BODY_BYTES = 512 * 1024


def _redact_body(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if key_text in SENSITIVE_BODY_KEYS or key_text.endswith("_api_key"):
                redacted[key] = "***redacted***"
            else:
                redacted[key] = _redact_body(item)
        return redacted
    if isinstance(value, list):
        return [_redact_body(item) for item in value]
    return value


def _decode_body(body: bytes, content_type: str | None) -> Any:
    if len(body) > MAX_CAPTURE_BODY_BYTES:
        return {
            "truncated": True,
            "bytes": len(body),
            "preview": body[:MAX_CAPTURE_BODY_BYTES].decode("utf-8", errors="replace"),
        }
    text = body.decode("utf-8", errors="replace")
    if content_type and "application/json" in content_type.lower():
        try:
            return _redact_body(json.loads(text))
        except json.JSONDecodeError:
            return {"invalid_json": True, "raw": text}
    return text


def _write_capture(record: dict[str, Any]) -> None:
    CAPTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False)
    with CAPTURE_PATH.open("a", encoding="utf-8") as capture_file:
        capture_file.write(line + "\n")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """lifespan helper."""
    settings = get_settings()
    logger.info(
        "gateway_starting",
        name=settings.app_name,
        version=settings.app_version,
        db=str(settings.db_abs_path),
    )

    if not settings.require_auth:
        logger.warning(
            "gateway_authentication_disabled",
            hint=(
                "Set REQUIRE_AUTH=true in production. With auth disabled, "
                "any client can use the gateway without an API key."
            ),
        )

    # FastAPI application setup.
    db_url = f"sqlite+aiosqlite:///{settings.db_abs_path.as_posix()}"
    init_engine(db_url)
    await create_all_tables()

    # FastAPI application setup.
    await init_pool()
    await init_metrics_service()
    await init_cost_service()
    init_api_key_service()
    init_quota_service()
    init_user_service()
    session_svc = init_session_service()

    backup_svc = init_backup_service()
    backup_svc.start("weekly")

    key_pool_svc = init_key_pool_service()
    await key_pool_svc.reload()

    mapping_svc = init_model_mapping_service()
    await mapping_svc.reload()

    # Initialize Model Pool (new architecture)
    await init_model_pool()

    # Start provider health monitoring (probes OPEN circuit breakers every 30s)
    health_svc = init_provider_health_service(probe_interval=30)
    health_svc.start()

    # FastAPI application setup.
    tasks = [
        asyncio.create_task(session_svc.run_cleanup_loop(), name="session_cleanup"),
        asyncio.create_task(run_rollup_loop(), name="usage_rollup"),
    ]

    logger.info("gateway_started")
    yield

    # FastAPI application setup.
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    health_svc.stop()

    try:
        await get_metrics_service().stop()
    except Exception:
        pass

    try:
        get_backup_service().stop()
    except Exception:
        pass

    await close_clients()
    await dispose_engine()
    logger.info("gateway_stopped")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="""
**SoloAPI** - unified AI provider proxy gateway.

Supported protocols:
- **Anthropic** Messages API (Claude Code / Claude SDK)
- **OpenAI** Responses API / Chat Completions API (OpenAI SDK / Codex CLI)
- **Google Gemini** API (Gemini CLI)

Admin API: `/api/admin/*`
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

    # FastAPI application setup.
    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        start = time.monotonic()
        capture_record: dict[str, Any] | None = None
        if settings.log_request_body and request.url.path in CAPTURE_ROUTES:
            body = await request.body()
            headers = {
                key: "***redacted***" if key.lower() in SENSITIVE_HEADERS else value
                for key, value in request.headers.items()
            }
            capture_record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "client": request.client.host if request.client else None,
                "method": request.method,
                "path": request.url.path,
                "query": str(request.url.query),
                "headers": headers,
                "body": _decode_body(body, request.headers.get("content-type")),
            }

            async def receive():
                return {"type": "http.request", "body": body, "more_body": False}

            request = Request(request.scope, receive)

        response = await call_next(request)
        latency = int((time.monotonic() - start) * 1000)
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            latency_ms=latency,
        )
        if capture_record is not None:
            capture_record["status"] = response.status_code
            capture_record["latency_ms"] = latency
            try:
                await asyncio.to_thread(_write_capture, capture_record)
            except Exception as exc:
                logger.warning("request_capture_failed", error=str(exc), path=request.url.path)
        return response

    # FastAPI application setup.
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error("unhandled_exception", error=str(exc), path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": {"type": "internal_error", "message": "Internal server error"}},
        )

    # FastAPI application setup - using new ModelPool-based routes
    app.include_router(routes_anthropic.router)   # /v1/messages
    app.include_router(routes_openai.router)      # /v1/responses, /v1/chat/completions
    app.include_router(routes_gemini.router)      # /v1beta/models
    app.include_router(routes_admin.router, prefix="/api")  # /api/admin/*
    app.include_router(routes_auth.router)        # /auth/*
    app.include_router(routes_user.router)       # /api/user/*

    # FastAPI application setup.
    @app.get("/health", tags=["System"])
    async def health():
        return {"status": "ok", "version": settings.app_version}

    def _resolve_frontend_dist() -> Path | None:
        app_dir = Path(__file__).resolve().parent
        for base in (app_dir.parent.parent, app_dir.parent):
            candidate = base / "frontend" / "dist"
            if candidate.exists():
                return candidate
        return None

    frontend_dist = _resolve_frontend_dist()

    @app.get("/", tags=["System"])
    async def root():
        if frontend_dist and (frontend_dist / "index.html").exists():
            return FileResponse(str(frontend_dist / "index.html"))
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "endpoints": {
                "anthropic": "POST /v1/messages",
                "openai": "POST /v1/responses or POST /v1/chat/completions",
                "gemini": "POST /v1beta/models/{model}:generateContent",
                "admin": "/api/admin/*",
            },
        }

    if frontend_dist:
        assets_dir = frontend_dist / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        public_files = ("favicon.svg", "icons.svg", "vite.svg", "vue.svg")
        for file_name in public_files:
            file_path = frontend_dist / file_name
            if file_path.exists():
                @app.get(f"/{file_name}", include_in_schema=False)
                async def frontend_public_file(path: Path = file_path):
                    return FileResponse(str(path))

        @app.get("/admin/{path:path}", include_in_schema=False)
        @app.get("/user/{path:path}", include_in_schema=False)
        async def frontend_app(path: str):
            return FileResponse(str(frontend_dist / "index.html"))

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
