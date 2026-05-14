"""
LiteLLM 风格 ProviderConfig 抽象基类

架构：任何格式请求 ──► normalize() ──► OpenAI 标准格式 ──► config.transform_request()
      ──► 供应商原生格式 ──► HTTP ──► config.transform_response() ──► OpenAI 标准格式

每个供应商实现两个核心方法：
  - transform_request:  OpenAI /v1/chat/completions dict → 供应商请求 dict
  - transform_response: 供应商响应 dict → OpenAI /v1/chat/completions 响应 dict

可选方法：
  - transform_stream_chunk: 供应商流式 SSE data chunk → OpenAI 流式 chunk
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseConfig(ABC):
    """供应商格式转换基类（LiteLLM Provider Config 模式）"""

    @abstractmethod
    def transform_request(self, openai_params: dict[str, Any]) -> dict[str, Any]:
        """
        将 OpenAI /v1/chat/completions 格式 dict 转换为该供应商的请求 dict。

        输入保证包含：model, messages（OpenAI 格式）
        输出：该供应商 API 接受的完整请求 body
        """

    @abstractmethod
    def transform_response(self, raw_response: dict[str, Any]) -> dict[str, Any]:
        """
        将该供应商的响应 dict 转换为 OpenAI /v1/chat/completions 响应格式。

        输出应包含：id, object, created, model, choices, usage
        """

    def transform_stream_chunk(self, chunk_data: dict[str, Any]) -> dict[str, Any] | None:
        """
        将单个 SSE data chunk 从供应商格式转换为 OpenAI 流式格式。
        返回 None 表示跳过该 chunk。

        默认实现：直接透传（适用于已是 OpenAI SSE 格式的供应商）。
        子类可 override 实现流式格式转换。
        """
        return chunk_data
