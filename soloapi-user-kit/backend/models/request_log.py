"""Request Log module."""
from __future__ import annotations

import time
import uuid
from typing import Any, Optional, Union

from pydantic import BaseModel, Field
from sqlmodel import SQLModel as _SQLModel, Field as _Field


# Internal implementation note.

class ContentBlock(BaseModel):
    """ContentBlock implementation."""
    type: str  # "text" | "image" | "tool_use" | "tool_result"
    text: Optional[str] = None
    # image
    source: Optional[dict[str, Any]] = None
    # tool_use
    id: Optional[str] = None
    name: Optional[str] = None
    input: Optional[dict[str, Any]] = None
    # tool_result
    tool_use_id: Optional[str] = None
    content: Optional[Any] = None


class Message(BaseModel):
    role: str  # "user" | "assistant" | "system"
    content: Union[str, list[ContentBlock]]

    def text_content(self) -> str:
        """text content helper."""
        if isinstance(self.content, str):
            return self.content
        parts = []
        for block in self.content:
            if block.type == "text" and block.text:
                parts.append(block.text)
        return "\n".join(parts)


class ToolDefinition(BaseModel):
    name: str
    description: Optional[str] = None
    input_schema: dict[str, Any] = Field(default_factory=dict)


class UnifiedRequest(BaseModel):
    """UnifiedRequest implementation."""
    model: str
    messages: list[Message]
    system: Optional[Union[str, list[ContentBlock]]] = None
    max_tokens: int = 4096
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    top_k: Optional[int] = None
    stream: bool = False
    tools: Optional[list[ToolDefinition]] = None
    tool_choice: Optional[Any] = None
    stop_sequences: Optional[list[str]] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    # Internal implementation note.
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_type: Optional[str] = None  # "anthropic" | "openai" | "gemini"
    original_model: Optional[str] = None  # Internal implementation note.


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class UnifiedResponse(BaseModel):
    """UnifiedResponse implementation."""
    id: str = Field(default_factory=lambda: f"msg_{uuid.uuid4().hex[:24]}")
    model: str
    role: str = "assistant"
    content: Union[str, list[ContentBlock]]
    stop_reason: Optional[str] = None  # "end_turn" | "max_tokens" | "tool_use" | "stop_sequence"
    usage: TokenUsage = Field(default_factory=TokenUsage)
    provider_id: Optional[str] = None
    latency_ms: Optional[int] = None

    def text_content(self) -> str:
        if isinstance(self.content, str):
            return self.content
        parts = []
        for block in self.content:
            if isinstance(block, ContentBlock) and block.type == "text" and block.text:
                parts.append(block.text)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(parts)


class StreamChunk(BaseModel):
    """StreamChunk implementation."""
    type: str  # "message_start" | "content_block_delta" | "message_delta" | "message_stop"
    index: Optional[int] = None
    delta: Optional[dict[str, Any]] = None
    usage: Optional[TokenUsage] = None
    message: Optional[dict[str, Any]] = None


# Internal implementation note.

class RequestLog(_SQLModel, table=True):
    """RequestLog implementation."""
    __tablename__ = "request_logs"

    id: Optional[int] = _Field(default=None, primary_key=True)
    request_id: Optional[str] = _Field(default=None, unique=True)
    provider_id: Optional[str] = None
    endpoint_id: Optional[int] = None
    api_key_id: Optional[str] = None
    user_id: Optional[str] = None
    app_type: Optional[str] = None
    model: Optional[str] = None
    request_model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    input_cost_usd: str = "0"
    output_cost_usd: str = "0"
    cache_read_cost_usd: str = "0"
    cache_creation_cost_usd: str = "0"
    total_cost_usd: str = "0"
    cost_multiplier: str = "1.0"
    latency_ms: Optional[int] = None
    first_token_ms: Optional[int] = None
    status_code: int = 200
    error_message: Optional[str] = None
    error_type: Optional[str] = None
    is_streaming: bool = False
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None
    session_id: Optional[str] = None
    created_at: int = _Field(default_factory=lambda: int(time.time()))
    completed_at: Optional[int] = None


# Internal implementation note.

class RequestLogCreate(BaseModel):
    """RequestLogCreate implementation."""
    request_id: str
    provider_id: Optional[str] = None
    endpoint_id: Optional[int] = None
    api_key_id: Optional[str] = None
    user_id: Optional[str] = None
    app_type: Optional[str] = None
    model: Optional[str] = None
    request_model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    input_cost_usd: str = "0"
    output_cost_usd: str = "0"
    cache_read_cost_usd: str = "0"
    cache_creation_cost_usd: str = "0"
    total_cost_usd: str = "0"
    cost_multiplier: str = "1.0"
    latency_ms: Optional[int] = None
    first_token_ms: Optional[int] = None
    status_code: int = 200
    error_message: Optional[str] = None
    error_type: Optional[str] = None
    is_streaming: bool = False
    is_cache_hit: bool = False
    client_ip: Optional[str] = None
    session_id: Optional[str] = None
