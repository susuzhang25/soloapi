"""
Provider 抽象基类
所有上游供应商客户端必须继承此类
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncGenerator

from app.models.provider import Provider
from app.models.request_log import UnifiedRequest, UnifiedResponse


class BaseProvider(ABC):
    """上游 AI 供应商基类"""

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
        """
        发送非流式请求，返回完整响应
        """
        ...

    @abstractmethod
    async def chat_stream(
        self, request: UnifiedRequest
    ) -> AsyncGenerator[str, None]:
        """
        发送流式请求，逐块 yield SSE 字符串（data: ...\n\n）
        """
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """检查供应商可达性"""
        ...

    def with_api_key(self, api_key: str) -> "BaseProvider":
        """
        返回一个使用指定 api_key 的轻量副本（号池调度用）。
        Provider 实例是无状态的（每次请求创建新的 httpx 客户端），
        副本仅覆盖 api_key，不影响原始实例的并发请求。
        """
        clone = object.__new__(self.__class__)
        clone.__dict__ = {**self.__dict__, "api_key": api_key}
        return clone

    def _auth_headers(self) -> dict[str, str]:
        """构造认证头"""
        header_name = self.provider.api_key_header or "Authorization"
        if header_name == "Authorization":
            return {"Authorization": f"Bearer {self.api_key}"}
        return {header_name: self.api_key}

    def _merged_headers(self) -> dict[str, str]:
        return {**self._auth_headers(), **self.extra_headers}
