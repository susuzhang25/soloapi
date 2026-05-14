"""
OpenAI Provider Config

OpenAI /v1/chat/completions 几乎不需要格式转换，直通即可。
仅移除下游不兼容字段（如 top_k）。
"""
from __future__ import annotations

from typing import Any

from app.llms.base import BaseConfig


class OpenAIConfig(BaseConfig):
    """
    OpenAI Chat Completions 格式转换（近直通）。

    transform_request: 移除 OpenAI 不支持的字段（top_k 等），其余直通
    transform_response: 直通（已是 OpenAI 标准格式）
    """

    # OpenAI 官方 API 不接受的扩展字段
    _UNSUPPORTED_FIELDS: frozenset[str] = frozenset({"top_k"})

    def transform_request(self, openai_params: dict[str, Any]) -> dict[str, Any]:
        """移除 OpenAI 不支持的字段，其余字段直通。"""
        return {k: v for k, v in openai_params.items() if k not in self._UNSUPPORTED_FIELDS}

    def transform_response(self, raw_response: dict[str, Any]) -> dict[str, Any]:
        """OpenAI 响应直通（已是标准格式）。"""
        return raw_response
