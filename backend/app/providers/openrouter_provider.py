"""
OpenRouter Provider
OpenRouter 提供统一 OpenAI 兼容接口，支持数百种模型
复用 OpenAIProvider，添加 OpenRouter 特定请求头
"""
from __future__ import annotations

from app.models.provider import Provider
from app.providers.openai_provider import OpenAIProvider

OPENROUTER_API_BASE = "https://openrouter.ai/api"


class OpenRouterProvider(OpenAIProvider):
    """OpenRouter 聚合路由（OpenAI 兼容协议）"""

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        if not self.base_url:
            self._base = OPENROUTER_API_BASE

    def _merged_headers(self) -> dict[str, str]:
        headers = super()._merged_headers()
        # OpenRouter 推荐携带 HTTP-Referer 和 X-Title
        config = self.provider.config or {}
        if site_url := config.get("site_url", ""):
            headers["HTTP-Referer"] = site_url
        if app_name := config.get("app_name", "SoloAPI"):
            headers["X-Title"] = app_name
        return headers
