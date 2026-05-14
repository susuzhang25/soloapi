"""
Anthropic Provider
直接调用 Anthropic API（Claude Plan）

架构：LiteLLM Adapter 模式
  UnifiedRequest
    → llms.utils.unified_to_openai()  → OpenAI 标准 dict
    → AnthropicConfig.transform_request()  → Anthropic /v1/messages 格式
    → HTTP POST
    → AnthropicConfig.transform_response() → OpenAI 标准 dict
    → llms.utils.openai_to_unified()  → UnifiedResponse
"""
from __future__ import annotations

import time
from typing import AsyncGenerator

import httpx

from app.core.config import get_settings
from app.core.logger import get_logger
from app.llms.anthropic.transformation import AnthropicConfig
from app.llms.utils import openai_to_unified, unified_to_openai
from app.models.provider import Provider
from app.models.request_log import UnifiedRequest, UnifiedResponse
from app.providers.base import BaseProvider

logger = get_logger(__name__)

ANTHROPIC_API_BASE = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider(BaseProvider):
    """调用官方 Anthropic API（AnthropicConfig 负责格式转换）"""

    _config = AnthropicConfig()

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        self._base = self.base_url or ANTHROPIC_API_BASE
        settings = get_settings()
        # 复用连接池，避免每次请求创建客户端导致 TLS/连接握手开销。
        limits = httpx.Limits(
            max_connections=200,
            max_keepalive_connections=64,
            keepalive_expiry=30.0,
        )
        self._request_client = httpx.AsyncClient(
            timeout=settings.request_timeout,
            limits=limits,
            http2=True,
        )
        self._stream_client = httpx.AsyncClient(
            timeout=settings.stream_timeout,
            limits=limits,
            http2=True,
        )
        self._health_client = httpx.AsyncClient(
            timeout=10,
            limits=limits,
            http2=True,
        )

    # ── 内部工具 ──────────────────────────────────────────────────────────────

    def _build_headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
            **self.extra_headers,
        }

    # ── Public API ────────────────────────────────────────────────────────────

    async def chat(self, request: UnifiedRequest) -> UnifiedResponse:
        start = time.monotonic()

        # UnifiedRequest → OpenAI dict → Anthropic body
        openai_dict = unified_to_openai(request)
        body = self._config.transform_request(openai_dict)

        resp = await self._request_client.post(
            f"{self._base}/v1/messages",
            headers=self._build_headers(),
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()

        latency_ms = int((time.monotonic() - start) * 1000)

        # Anthropic 响应 → OpenAI dict → UnifiedResponse
        openai_resp = self._config.transform_response(data)
        return openai_to_unified(openai_resp, request, latency_ms, self.provider_id)

    async def chat_stream(self, request: UnifiedRequest) -> AsyncGenerator[str, None]:
        openai_dict = unified_to_openai(request)
        body = self._config.transform_request(openai_dict)
        body["stream"] = True

        async with self._stream_client.stream(
            "POST",
            f"{self._base}/v1/messages",
            headers=self._build_headers(),
            json=body,
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if line:
                    yield line + "\n"

    async def health_check(self) -> bool:
        try:
            resp = await self._health_client.get(
                f"{self._base}/v1/models",
                headers=self._build_headers(),
            )
            return resp.status_code < 500
        except Exception as e:
            logger.warning("anthropic_health_check_failed", error=str(e))
            return False
