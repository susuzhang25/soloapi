"""Transformation module."""
from __future__ import annotations

from typing import Any

from app.llms.base import BaseConfig


class OpenAIConfig(BaseConfig):
    """OpenAIConfig implementation."""

    # Internal implementation note.
    _UNSUPPORTED_FIELDS: frozenset[str] = frozenset({"top_k"})

    def transform_request(self, openai_params: dict[str, Any]) -> dict[str, Any]:
        """transform request helper."""
        return {k: v for k, v in openai_params.items() if k not in self._UNSUPPORTED_FIELDS}

    def transform_response(self, raw_response: dict[str, Any]) -> dict[str, Any]:
        """transform response helper."""
        return raw_response
