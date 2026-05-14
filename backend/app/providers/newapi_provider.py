"""Newapi Provider module."""
from __future__ import annotations

from app.models.provider import Provider
from app.providers.openai_provider import OpenAIProvider

NEW_API_BASE = "https://api.newapi.ai"


class NewAPIProvider(OpenAIProvider):
    """NewAPIProvider implementation."""

    def __init__(self, provider: Provider) -> None:
        super().__init__(provider)
        # Internal implementation note.
        if not self.base_url:
            self._base = NEW_API_BASE
