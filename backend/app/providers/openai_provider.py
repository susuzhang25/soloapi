"""Openai Provider module."""
from __future__ import annotations

import time
from typing import AsyncGenerator

import httpx

from app.core.config import get_settings
from app.core.logger import get_logger
from app.llms.openai.transformation import OpenAIConfig
from app.llms.utils import openai_to_unified, unified_to_openai
from app.models.provider import Provider
from app.models.request_log import UnifiedRequest, UnifiedResponse
from app.providers.base import BaseProvider

logger = get_logger(__name__)

OPENAI_API_BASE = "https://api.openai.com"


class OpenAIProvider(BaseProvider):
    """OpenAIProvider implementation."""

    _config = OpenAIConfig()

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        self._base = self.base_url or OPENAI_API_BASE

    # ── Public API ────────────────────────────────────────────────────────────

    async def chat(self, request: UnifiedRequest) -> UnifiedResponse:
        settings = get_settings()
        start = time.monotonic()

        # Internal implementation note.
        openai_dict = unified_to_openai(request)
        body = self._config.transform_request(openai_dict)

        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            resp = await client.post(
                f"{self._base}/v1/chat/completions",
                headers={**self._merged_headers(), "content-type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        latency_ms = int((time.monotonic() - start) * 1000)
        # Internal implementation note.
        openai_resp = self._config.transform_response(data)
        return openai_to_unified(openai_resp, request, latency_ms, self.provider_id)

    async def chat_stream(self, request: UnifiedRequest) -> AsyncGenerator[str, None]:
        settings = get_settings()
        openai_dict = unified_to_openai(request)
        body = self._config.transform_request(openai_dict)
        body["stream"] = True

        async with httpx.AsyncClient(timeout=settings.stream_timeout) as client:
            async with client.stream(
                "POST",
                f"{self._base}/v1/chat/completions",
                headers={**self._merged_headers(), "content-type": "application/json"},
                json=body,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if line:
                        yield line + "\n"

    async def health_check(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    f"{self._base}/v1/models",
                    headers=self._merged_headers(),
                )
                return resp.status_code < 500
        except Exception as e:
            logger.warning("openai_health_check_failed", error=str(e))
            return False

