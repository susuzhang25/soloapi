"""Base module."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseConfig(ABC):
    """BaseConfig implementation."""

    @abstractmethod
    def transform_request(self, openai_params: dict[str, Any]) -> dict[str, Any]:
        """transform request helper."""

    @abstractmethod
    def transform_response(self, raw_response: dict[str, Any]) -> dict[str, Any]:
        """transform response helper."""

    def transform_stream_chunk(self, chunk_data: dict[str, Any]) -> dict[str, Any] | None:
        """transform stream chunk helper."""
        return chunk_data
