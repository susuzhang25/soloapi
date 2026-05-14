"""
Gemini Provider
调用 Google Gemini API（generateContent / streamGenerateContent）

架构：LiteLLM Adapter 模式
  UnifiedRequest
    → llms.utils.unified_to_openai()  → OpenAI 标准 dict
    → GeminiConfig.transform_request()  → Gemini generateContent 格式
    → HTTP POST /v1beta/models/{model}:generateContent
    → GeminiConfig.transform_response() → OpenAI 标准 dict
    → llms.utils.openai_to_unified()  → UnifiedResponse
"""
from __future__ import annotations

import time
from typing import AsyncGenerator

import httpx

from app.core.config import get_settings
from app.core.logger import get_logger
from app.llms.gemini.transformation import GeminiConfig
from app.llms.utils import openai_to_unified, unified_to_openai
from app.models.provider import Provider
from app.models.request_log import UnifiedRequest, UnifiedResponse
from app.providers.base import BaseProvider

logger = get_logger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com"


class GeminiProvider(BaseProvider):
    """Google Gemini API 供应商（GeminiConfig 负责格式转换）"""

    _config = GeminiConfig()

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        self._base = self.base_url or GEMINI_API_BASE

    # ── 内部工具 ──────────────────────────────────────────────────────────────

    def _endpoint(self, model: str, stream: bool) -> str:
        action = "streamGenerateContent" if stream else "generateContent"
        return f"{self._base}/v1beta/models/{model}:{action}?key={self.api_key}"

    # ── Public API ────────────────────────────────────────────────────────────

    async def chat(self, request: UnifiedRequest) -> UnifiedResponse:
        settings = get_settings()
        start = time.monotonic()

        # UnifiedRequest → OpenAI dict → Gemini body
        openai_dict = unified_to_openai(request)
        body = self._config.transform_request(openai_dict)

        async with httpx.AsyncClient(timeout=settings.request_timeout) as client:
            resp = await client.post(
                self._endpoint(request.model, stream=False),
                headers={"content-type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        latency_ms = int((time.monotonic() - start) * 1000)

        # Gemini 响应 → OpenAI dict → UnifiedResponse
        openai_resp = self._config.transform_response(data)
        return openai_to_unified(openai_resp, request, latency_ms, self.provider_id)

    async def chat_stream(self, request: UnifiedRequest) -> AsyncGenerator[str, None]:
        settings = get_settings()
        openai_dict = unified_to_openai(request)
        body = self._config.transform_request(openai_dict)

        async with httpx.AsyncClient(timeout=settings.stream_timeout) as client:
            async with client.stream(
                "POST",
                self._endpoint(request.model, stream=True),
                headers={"content-type": "application/json"},
                json=body,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if line:
                        yield line + "\n"

    async def health_check(self) -> bool:
        try:
            url = f"{self._base}/v1beta/models?key={self.api_key}"
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url)
                return resp.status_code < 500
        except Exception as e:
            logger.warning("gemini_health_check_failed", error=str(e))
            return False


