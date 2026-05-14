"""
Anthropic Provider Config

双向转换：
  transform_request:  OpenAI /v1/chat/completions → Anthropic /v1/messages
  transform_response: Anthropic /v1/messages 响应 → OpenAI /v1/chat/completions 响应

关键格式差异：
  请求侧：
    - system role 消息 → 顶层 system 字段
    - tools[].function.parameters → tools[].input_schema
    - tool_calls in assistant message → tool_use content blocks
    - role=tool 消息 → role=user + tool_result content block
    - stop (str|list) → stop_sequences (list)
    - max_tokens 必须存在（Anthropic 强制要求）
  响应侧：
    - content[].type=text → choices[0].message.content
    - content[].type=tool_use → choices[0].message.tool_calls
    - stop_reason 映射：end_turn→stop, max_tokens→length, tool_use→tool_calls
    - usage.input_tokens → usage.prompt_tokens
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.llms.base import BaseConfig


class AnthropicConfig(BaseConfig):
    """Anthropic Messages API 格式双向转换器。"""

    # ── transform_request ─────────────────────────────────────────────────────

    def transform_request(self, openai_params: dict[str, Any]) -> dict[str, Any]:
        """OpenAI /v1/chat/completions → Anthropic /v1/messages。"""
        messages_in = openai_params.get("messages", [])
        system_content: str | None = None
        messages_out: list[dict] = []

        for msg in messages_in:
            role = msg.get("role")
            content = msg.get("content", "")

            # ── system ─────────────────────────────────────────────────────────
            if role == "system":
                if isinstance(content, str):
                    system_content = content
                elif isinstance(content, list):
                    texts = [p.get("text", "") for p in content if p.get("type") == "text"]
                    system_content = "\n".join(texts)
                continue

            # ── assistant ──────────────────────────────────────────────────────
            if role == "assistant":
                anthropic_content: list[dict] = []

                # 普通文本
                if isinstance(content, str) and content:
                    anthropic_content.append({"type": "text", "text": content})
                elif isinstance(content, list):
                    for part in content:
                        ptype = part.get("type")
                        if ptype == "text":
                            anthropic_content.append({"type": "text", "text": part.get("text", "")})
                        elif ptype == "tool_use":
                            anthropic_content.append({
                                "type": "tool_use",
                                "id": part.get("id"),
                                "name": part.get("name"),
                                "input": part.get("input", {}),
                            })

                # OpenAI tool_calls → Anthropic tool_use blocks
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    try:
                        args = json.loads(fn.get("arguments", "{}"))
                    except Exception:
                        args = {}
                    anthropic_content.append({
                        "type": "tool_use",
                        "id": tc.get("id") or f"toolu_{uuid.uuid4().hex[:8]}",
                        "name": fn.get("name", ""),
                        "input": args,
                    })

                messages_out.append({
                    "role": "assistant",
                    "content": anthropic_content or "",
                })
                continue

            # ── tool（OpenAI tool role）→ Anthropic user + tool_result ─────────
            if role == "tool":
                messages_out.append({
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": msg.get("tool_call_id", ""),
                            "content": content,
                        }
                    ],
                })
                continue

            # ── user ───────────────────────────────────────────────────────────
            if isinstance(content, str):
                messages_out.append({"role": "user", "content": content})
            elif isinstance(content, list):
                anthropic_parts: list[dict] = []
                for part in content:
                    ptype = part.get("type")
                    if ptype == "text":
                        anthropic_parts.append({"type": "text", "text": part.get("text", "")})
                    elif ptype == "image_url":
                        url = part.get("image_url", {}).get("url", "")
                        if url.startswith("data:"):
                            mime, data = url[5:].split(";base64,", 1)
                            anthropic_parts.append({
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": mime,
                                    "data": data,
                                },
                            })
                        else:
                            anthropic_parts.append({
                                "type": "image",
                                "source": {"type": "url", "url": url},
                            })
                    elif ptype == "tool_result":
                        anthropic_parts.append({
                            "type": "tool_result",
                            "tool_use_id": part.get("tool_use_id", ""),
                            "content": part.get("content"),
                        })
                messages_out.append({"role": "user", "content": anthropic_parts})

        # ── 构建请求 body ──────────────────────────────────────────────────────
        body: dict[str, Any] = {
            "model": openai_params.get("model", ""),
            "messages": messages_out,
            "max_tokens": openai_params.get("max_tokens") or 4096,
            "stream": openai_params.get("stream", False),
        }

        if system_content:
            body["system"] = system_content
        if (temp := openai_params.get("temperature")) is not None:
            body["temperature"] = temp
        if (top_p := openai_params.get("top_p")) is not None:
            body["top_p"] = top_p
        if (top_k := openai_params.get("top_k")) is not None:
            body["top_k"] = top_k

        # stop → stop_sequences（统一为列表）
        if stop := openai_params.get("stop"):
            body["stop_sequences"] = stop if isinstance(stop, list) else [stop]

        # tools：function.parameters → input_schema
        if tools := openai_params.get("tools"):
            body["tools"] = [
                {
                    "name": t["function"]["name"],
                    "description": t["function"].get("description", ""),
                    "input_schema": t["function"].get("parameters", {}),
                }
                for t in tools
                if t.get("type") == "function"
            ]

        if tool_choice := openai_params.get("tool_choice"):
            body["tool_choice"] = tool_choice

        return body

    # ── transform_response ────────────────────────────────────────────────────

    def transform_response(self, raw_response: dict[str, Any]) -> dict[str, Any]:
        """Anthropic /v1/messages 响应 → OpenAI /v1/chat/completions 格式。"""
        content_blocks = raw_response.get("content", [])
        text_parts: list[str] = []
        tool_calls: list[dict] = []

        for block in content_blocks:
            btype = block.get("type")
            if btype == "text":
                text_parts.append(block.get("text", ""))
            elif btype == "tool_use":
                tool_calls.append({
                    "id": block.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                    "type": "function",
                    "function": {
                        "name": block.get("name", ""),
                        "arguments": json.dumps(block.get("input", {})),
                    },
                })

        message: dict[str, Any] = {
            "role": "assistant",
            "content": "\n".join(text_parts) or None,
        }
        if tool_calls:
            message["tool_calls"] = tool_calls

        stop_map = {
            "end_turn": "stop",
            "max_tokens": "length",
            "tool_use": "tool_calls",
            "stop_sequence": "content_filter",
        }
        finish_reason = stop_map.get(raw_response.get("stop_reason", "end_turn"), "stop")

        usage_raw = raw_response.get("usage", {})
        usage = {
            "prompt_tokens": usage_raw.get("input_tokens", 0),
            "completion_tokens": usage_raw.get("output_tokens", 0),
            "total_tokens": usage_raw.get("input_tokens", 0) + usage_raw.get("output_tokens", 0),
            # 保留 Anthropic 缓存扩展字段（openai_to_unified 会读取）
            "cache_read_input_tokens": usage_raw.get("cache_read_input_tokens", 0),
            "cache_creation_input_tokens": usage_raw.get("cache_creation_input_tokens", 0),
        }

        return {
            "id": raw_response.get("id") or f"msg_{uuid.uuid4().hex}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": raw_response.get("model", ""),
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": finish_reason,
                }
            ],
            "usage": usage,
        }
