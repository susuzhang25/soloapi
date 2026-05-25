"""ASGI config for soloapi project.

Run with:
    uvicorn soloapi.asgi:application --host 0.0.0.0 --port 2026 --workers 4
"""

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

application = ASGIHandler()
