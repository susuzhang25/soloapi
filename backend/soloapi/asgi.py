"""ASGI config for soloapi project.

Run with:
    uvicorn soloapi.asgi:application --host 0.0.0.0 --port 2026 --workers 4
"""

import asyncio
import logging
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "soloapi.settings")


# Suppress the noisy Windows ProactorEventLoop ConnectionResetError (WinError 10054).
# This is a known asyncio bug on Windows where client disconnects trigger an
# unhandled exception in the event loop callback. It does not affect functionality.
class _SuppressWinError10054(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "WinError 10054" not in msg and "ConnectionResetError" not in msg


logging.getLogger("asyncio").addFilter(_SuppressWinError10054())

# Django setup must happen before importing ASGIHandler
import django

django.setup()

from django.core.handlers.asgi import ASGIHandler

# Start AsyncHealthService background flush task
from gateway.services.health_async import AsyncHealthService

async def lifespan_startup():
    """Start background tasks on application startup."""
    await AsyncHealthService.start_background_flush()
    logging.getLogger(__name__).info("AsyncHealthService background flush started")

# 创建Django ASGI应用
django_application = ASGIHandler()

# 包装应用以支持lifespan事件
async def application(scope, receive, send):
    """ASGI application with lifespan support."""
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                try:
                    await lifespan_startup()
                    await send({"type": "lifespan.startup.complete"})
                except Exception as e:
                    logging.getLogger(__name__).error(f"Lifespan startup failed: {e}")
                    await send({"type": "lifespan.startup.failed", "message": str(e)})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    else:
        await django_application(scope, receive, send)
