"""
OpenAI 协议适配器
职责：
  1. 将 OpenAI Chat Completions 请求解析为 UnifiedRequest
  2. 将 UnifiedResponse 序列化为 OpenAI 格式响应
  3. 将 Anthropic SSE 流转换为 OpenAI SSE 流
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncGenerator

from app.models.request_log import (
    ContentBlock,
    Message,
    ToolDefinition,
    TokenUsage,
    UnifiedRequest,
    UnifiedResponse,
)


class OpenAIAdapter:
    """OpenAI Chat Completions API ↔ Unified 格式转换"""

    # ── 请求：OpenAI → Unified ───────────────────────────────────────────────

    @staticmethod
    def to_unified(body: dict[str, Any], client_type: str = "openai") -> UnifiedRequest:
        raw_messages = body.get("messages", [])
        system_content = None
        messages: list[Message] = []

        for msg in raw_messages:
            role = msg["role"]
            content = msg.get("content", "")

            if role == "system":
                if isinstance(content, str):
                    system_content = content
                continue

            if isinstance(content, str):
                messages.append(Message(role=role, content=content))
            elif isinstance(content, list):
                blocks = []
                for part in content:
                    if part.get("type") == "text":
                        blocks.append(ContentBlock(type="text", text=part["text"]))
                    elif part.get("type") == "image_url":
                        url = part["image_url"]["url"]
                        if url.startswith("data:"):
                            # data:image/jpeg;base64,xxxx
                            mime, data = url[5:].split(";base64,", 1)
                            blocks.append(ContentBlock(
                                type="image",
                                source={"type": "base64", "media_type": mime, "data": data},
                            ))
                        else:
                            blocks.append(ContentBlock(
                                type="image",
                                source={"type": "url", "url": url},
                            ))
                messages.append(Message(role=role, content=blocks))

        tools = None
        if raw_tools := body.get("tools"):
            tools = []
            for t in raw_tools:
                fn = t.get("function", {})
                tools.append(ToolDefinition(
                    name=fn["name"],
                    description=fn.get("description"),
                    input_schema=fn.get("parameters", {}),
                ))

        return UnifiedRequest(
            model=body["model"],
            messages=messages,
            system=system_content,
            max_tokens=body.get("max_tokens", 4096),
            temperature=body.get("temperature"),
            top_p=body.get("top_p"),
            stream=body.get("stream", False),
            tools=tools,
            tool_choice=body.get("tool_choice"),
            stop_sequences=([body["stop"]] if isinstance(body.get("stop"), str) else body.get("stop")),
            client_type=client_type,
            original_model=body["model"],
        )

    # ── 响应：Unified → OpenAI ───────────────────────────────────────────────

    @staticmethod
    def from_unified(resp: UnifiedResponse) -> dict[str, Any]:
        # 提取文本和工具调用
        text = ""
        tool_calls = []
        content_data = resp.content

        if isinstance(content_data, str):
            text = content_data
        else:
            for block in content_data:
                b = block if isinstance(block, ContentBlock) else ContentBlock(**block)
                if b.type == "text":
                    text += (b.text or "")
                elif b.type == "tool_use":
                    tool_calls.append({
                        "id": b.id or f"call_{uuid.uuid4().hex[:16]}",
                        "type": "function",
                        "function": {
                            "name": b.name or "",
                            "arguments": json.dumps(b.input or {}),
                        },
                    })

        message: dict[str, Any] = {"role": "assistant", "content": text or None}
        if tool_calls:
            message["tool_calls"] = tool_calls
            message["content"] = None

        finish_map = {
            "end_turn": "stop",
            "max_tokens": "length",
            "tool_use": "tool_calls",
            "stop_sequence": "content_filter",
        }
        finish_reason = finish_map.get(resp.stop_reason or "end_turn", "stop")

        result = {
            "id": resp.id,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": resp.model,
            "provider_id": resp.provider_id,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": finish_reason,
                }
            ],
            "usage": {
                "prompt_tokens": resp.usage.input_tokens,
                "completion_tokens": resp.usage.output_tokens,
                "total_tokens": resp.usage.total_tokens,
            },
        }
        return result

    # ── 流式：Anthropic SSE → OpenAI SSE ────────────────────────────────────

    @staticmethod
    async def stream_from_anthropic(
        stream: AsyncGenerator[str, None],
        model: str,
        completion_id: str,
    ) -> AsyncGenerator[str, None]:
        """
        将 Anthropic SSE 流转换为 OpenAI SSE 流
        """
        created = int(time.time())

        async for line in stream:
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload:
                continue

            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                continue

            etype = event.get("type", "")

            if etype == "content_block_delta":
                delta = event.get("delta", {})
                dtype = delta.get("type", "")
                if dtype == "text_delta":
                    chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model,
                        "choices": [{"index": 0, "delta": {"content": delta.get("text", "")}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(chunk)}\n\n"
                elif dtype == "input_json_delta":
                    # tool args chunk
                    chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model,
                        "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": delta.get("partial_json", "")}}]}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(chunk)}\n\n"

            elif etype == "message_delta":
                delta = event.get("delta", {})
                stop_reason = delta.get("stop_reason", "end_turn")
                finish_map = {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls"}
                finish_reason = finish_map.get(stop_reason, "stop")
                usage = event.get("usage", {})
                chunk = {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason}],
                    "usage": {
                        "prompt_tokens": 0,
                        "completion_tokens": usage.get("output_tokens", 0),
                        "total_tokens": usage.get("output_tokens", 0),
                    },
                }
                yield f"data: {json.dumps(chunk)}\n\n"

            elif etype == "message_stop":
                yield "data: [DONE]\n\n"
                return
