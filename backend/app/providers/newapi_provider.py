"""
NewAPI Provider
NewAPI 是 OpenAI 兼容的聚合代理，复用 OpenAIProvider 逻辑
支持 claude-3-5-sonnet、gemini、gpt 等多模型统一转发
"""
from __future__ import annotations

from app.models.provider import Provider
from app.providers.openai_provider import OpenAIProvider

NEW_API_BASE = "https://api.newapi.ai"


class NewAPIProvider(OpenAIProvider):
    """NewAPI 聚合代理（OpenAI 兼容协议）"""

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        # 如果未配置 base_url 则使用默认地址
        if not self.base_url:
            self._base = NEW_API_BASE
