"""Base module."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncGenerator

from app.models.provider import Provider
from app.models.request_log import UnifiedRequest, UnifiedResponse


class BaseProvider(ABC):
    """BaseProvider implementation."""

    def __init__(self, provider: Provider) -> None:
        self.provider = provider
        self.provider_id = provider.id
        self.provider_type = provider.provider_type
        self.api_key = provider.api_key or ""
        self.base_url = (provider.base_url or "").rstrip("/")
        self.extra_headers = provider.headers or {}
        self.extra_params = provider.params or {}

    @property
    def name(self) -> str:
        return self.provider.name

    @abstractmethod
    async def chat(self, request: UnifiedRequest) -> UnifiedResponse:
        """chat helper."""
        ...

    @abstractmethod
    async def chat_stream(
        self, request: UnifiedRequest
    ) -> AsyncGenerator[str, None]:
        """chat stream helper."""
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """health check helper."""
        ...

    def with_api_key(self, api_key: str) -> "BaseProvider":
        """with api key helper."""
        clone = object.__new__(self.__class__)
        clone.__dict__ = {**self.__dict__, "api_key": api_key}
        return clone

    def _auth_headers(self) -> dict[str, str]:
        """ auth headers helper."""
        header_name = self.provider.api_key_header or "Authorization"
        if header_name == "Authorization":
            return {"Authorization": f"Bearer {self.api_key}"}
        return {header_name: self.api_key}

    def _merged_headers(self) -> dict[str, str]:
        return {**self._auth_headers(), **self.extra_headers}
