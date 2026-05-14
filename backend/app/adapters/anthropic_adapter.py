"""
Anthropic 协议适配器
职责：
  1. 将 Anthropic Messages API 请求体解析为 UnifiedRequest
  2. 将 UnifiedResponse 序列化为 Anthropic 格式响应
  3. 将 UnifiedResponse 流转换为 Anthropic SSE 流
"""
from __future__ import annotations

import json
import uuid
from typing import Any, AsyncGenerator

from app.models.request_log import (
    ContentBlock,
    Message,
    StreamChunk,
    ToolDefinition,
    TokenUsage,
    UnifiedRequest,
    UnifiedResponse,
)


class AnthropicAdapter:
    """Anthropic Messages API ↔ Unified 格式转换"""

    # ── 请求：Anthropic → Unified ────────────────────────────────────────────

    @staticmethod
    def to_unified(body: dict[str, Any], client_type: str = "anthropic") -> UnifiedRequest:
        messages: list[Message] = []
        for msg in body.get("messages", []):
            content = msg["content"]
            if isinstance(content, str):
                messages.append(Message(role=msg["role"], content=content))
            elif isinstance(content, list):
                blocks = []
                for block in content:
                    blocks.append(ContentBlock(**block))
                messages.append(Message(role=msg["role"], content=blocks))

        tools = None
        if raw_tools := body.get("tools"):
            tools = [
                ToolDefinition(
                    name=t["name"],
                    description=t.get("description"),
                    input_schema=t.get("input_schema", {}),
                )
                for t in raw_tools
            ]

        return UnifiedRequest(
            model=body["model"],
            messages=messages,
            system=body.get("system"),
            max_tokens=body.get("max_tokens", 4096),
            temperature=body.get("temperature"),
            top_p=body.get("top_p"),
            top_k=body.get("top_k"),
            stream=body.get("stream", False),
            tools=tools,
            tool_choice=body.get("tool_choice"),
            stop_sequences=body.get("stop_sequences"),
            metadata=body.get("metadata", {}),
            client_type=client_type,
            original_model=body["model"],
        )

    # ── 响应：Unified → Anthropic ────────────────────────────────────────────

    @staticmethod
    def from_unified(resp: UnifiedResponse) -> dict[str, Any]:
        content: list[dict] = []
        if isinstance(resp.content, str):
            content = [{"type": "text", "text": resp.content}]
        else:
            for block in resp.content:
                if isinstance(block, ContentBlock):
                    content.append(block.model_dump(exclude_none=True))
                elif isinstance(block, dict):
                    content.append(block)

        return {
            "id": resp.id,
            "type": "message",
            "role": "assistant",
            "model": resp.model,
            "content": content,
            "stop_reason": resp.stop_reason or "end_turn",
            "stop_sequence": None,
            "usage": {
                "input_tokens": resp.usage.input_tokens,
                "output_tokens": resp.usage.output_tokens,
                "cache_read_input_tokens": resp.usage.cache_read_tokens,
                "cache_creation_input_tokens": resp.usage.cache_creation_tokens,
            },
        }

    # ── 流式响应：Unified SSE → Anthropic SSE ────────────────────────────────

    @staticmethod
    async def stream_from_unified(
        stream: AsyncGenerator[str, None],
        model: str,
        message_id: str,
    ) -> AsyncGenerator[str, None]:
        """
        将后端 SSE 流透传给客户端（已经是 Anthropic 格式时直接转发）
        """
        async for line in stream:
            yield line

    @staticmethod
    async def stream_from_openai(
        stream: AsyncGenerator[str, None],
        model: str,
        message_id: str,
    ) -> AsyncGenerator[str, None]:
        """
        将 OpenAI SSE 流转换为 Anthropic SSE 流
        OpenAI: data: {"choices":[{"delta":{"content":"hi"},...}],...}
        Anthropic: data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"hi"},...}
        """
        input_tokens = 0
        output_tokens = 0
        block_index = 0
        started = False

        async for line in stream:
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                # 发送 message_delta + message_stop
                yield f"data: {json.dumps({'type':'message_delta','delta':{'stop_reason':'end_turn','stop_sequence':None},'usage':{'output_tokens':output_tokens}})}\n\n"
                yield f"data: {json.dumps({'type':'message_stop'})}\n\n"
                return

            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue

            # 首条消息：发送 message_start
            if not started:
                started = True
                yield f"data: {json.dumps({'type':'message_start','message':{'id':message_id,'type':'message','role':'assistant','model':model,'content':[],'stop_reason':None,'usage':{'input_tokens':input_tokens,'output_tokens':0}}})}\n\n"
                yield f"data: {json.dumps({'type':'content_block_start','index':block_index,'content_block':{'type':'text','text':''}})}\n\n"
                yield "data: {\"type\":\"ping\"}\n\n"

            choices = data.get("choices", [])
            if not choices:
                # 可能是 usage chunk
                usage = data.get("usage", {})
                if usage:
                    input_tokens = usage.get("prompt_tokens", input_tokens)
                    output_tokens = usage.get("completion_tokens", output_tokens)
                continue

            choice = choices[0]
            delta = choice.get("delta", {})
            content = delta.get("content", "")
            tool_calls = delta.get("tool_calls", [])

            if content:
                output_tokens += 1  # 粗略估计
                yield f"data: {json.dumps({'type':'content_block_delta','index':block_index,'delta':{'type':'text_delta','text':content}})}\n\n"

            for tc in tool_calls:
                fn = tc.get("function", {})
                args_chunk = fn.get("arguments", "")
                if args_chunk:
                    yield f"data: {json.dumps({'type':'content_block_delta','index':block_index,'delta':{'type':'input_json_delta','partial_json':args_chunk}})}\n\n"

            finish = choice.get("finish_reason")
            if finish:
                yield f"data: {json.dumps({'type':'content_block_stop','index':block_index})}\n\n"
                stop_reason = "end_turn" if finish == "stop" else ("max_tokens" if finish == "length" else "tool_use")
                yield f"data: {json.dumps({'type':'message_delta','delta':{'stop_reason':stop_reason,'stop_sequence':None},'usage':{'output_tokens':output_tokens}})}\n\n"
                yield f"data: {json.dumps({'type':'message_stop'})}\n\n"
                return
