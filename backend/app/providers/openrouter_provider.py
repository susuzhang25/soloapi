"""Openrouter Provider module."""
from __future__ import annotations

from app.models.provider import Provider
from app.providers.openai_provider import OpenAIProvider

OPENROUTER_API_BASE = "https://openrouter.ai/api"


class OpenRouterProvider(OpenAIProvider):
    """OpenRouterProvider implementation."""

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        if not self.base_url:
            self._base = OPENROUTER_API_BASE

    def _merged_headers(self) -> dict[str, str]:
        headers = super()._merged_headers()
        # Internal implementation note.
        config = self.provider.config or {}
        if site_url := config.get("site_url", ""):
            headers["HTTP-Referer"] = site_url
        if app_name := config.get("app_name", "SoloAPI"):
            headers["X-Title"] = app_name
        return headers
