"""
UnifiedRequest ↔ OpenAI /v1/chat/completions 互转工具

以 OpenAI format dict 作为所有 ProviderConfig 的标准输入/输出格式：
  - unified_to_openai: UnifiedRequest → OpenAI dict（交给各 Config.transform_request）
  - openai_to_unified: OpenAI 响应 dict → UnifiedResponse（来自各 Config.transform_response）
"""
from __future__ import annotations

import json
from typing import Any

from app.models.request_log import (
    ContentBlock,
    TokenUsage,
    UnifiedRequest,
    UnifiedResponse,
)


def unified_to_openai(req: UnifiedRequest) -> dict[str, Any]:
    """
    UnifiedRequest → OpenAI /v1/chat/completions 请求格式 dict。

    转换规则：
    - req.system      → messages 中 role=system 的第一条消息
    - req.messages    → messages（ContentBlock 列表转为 OpenAI parts）
    - req.tools       → tools[].function（input_schema → parameters）
    - req.stop_sequences → stop
    - req.top_k       → top_k（保留，由各 Config 决定是否去除）
    """
    messages: list[dict] = []

    # system prompt → 第一条 system 消息
    if req.system:
        messages.append({"role": "system", "content": req.system})

    for msg in req.messages:
        if isinstance(msg.content, str):
            messages.append({"role": msg.role, "content": msg.content})
        else:
            # 内容块 → OpenAI parts
            parts: list[dict] = []
            tool_calls: list[dict] = []

            for block in msg.content:
                if block.type == "text":
                    parts.append({"type": "text", "text": block.text or ""})

                elif block.type == "image" and block.source:
                    src = block.source
                    if src.get("type") == "base64":
                        parts.append({
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{src['media_type']};base64,{src['data']}"
                            },
                        })
                    else:
                        parts.append({
                            "type": "image_url",
                            "image_url": {"url": src.get("url", "")},
                        })

                elif block.type == "tool_use":
                    # assistant 消息中的 tool_use → OpenAI tool_calls
                    tool_calls.append({
                        "id": block.id or f"call_{block.name}",
                        "type": "function",
                        "function": {
                            "name": block.name or "",
                            "arguments": json.dumps(block.input or {}),
                        },
                    })

                elif block.type == "tool_result":
                    # tool result 消息（来自用户侧）
                    parts.append({
                        "type": "tool_result",
                        "tool_use_id": block.tool_use_id,
                        "content": block.content,
                    })

            # 构建消息对象
            openai_msg: dict[str, Any] = {"role": msg.role}
            if tool_calls and msg.role == "assistant":
                # assistant 有 tool_calls 时 content 可为 None
                openai_msg["content"] = "\n".join(
                    p["text"] for p in parts if p.get("type") == "text"
                ) or None
                openai_msg["tool_calls"] = tool_calls
            elif parts:
                # 单纯文本时简化为字符串
                if len(parts) == 1 and parts[0].get("type") == "text":
                    openai_msg["content"] = parts[0]["text"]
                else:
                    openai_msg["content"] = parts
            else:
                openai_msg["content"] = ""

            messages.append(openai_msg)

    params: dict[str, Any] = {
        "model": req.model,
        "messages": messages,
        "stream": req.stream,
        "max_tokens": req.max_tokens,
    }

    if req.temperature is not None:
        params["temperature"] = req.temperature
    if req.top_p is not None:
        params["top_p"] = req.top_p
    if req.top_k is not None:
        params["top_k"] = req.top_k  # 供各 Config 自行决定是否保留
    if req.stop_sequences:
        params["stop"] = req.stop_sequences

    if req.tools:
        params["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": t.input_schema,
                },
            }
            for t in req.tools
        ]

    if req.tool_choice is not None:
        params["tool_choice"] = req.tool_choice

    return params


def openai_to_unified(
    data: dict[str, Any],
    req: UnifiedRequest,
    latency_ms: int,
    provider_id: str,
) -> UnifiedResponse:
    """
    OpenAI /v1/chat/completions 响应 dict → UnifiedResponse。

    兼容两种 usage 键名：
    - OpenAI 原生: prompt_tokens / completion_tokens
    - Anthropic 扩展（经 AnthropicConfig.transform_response 后）: prompt_tokens +
      cache_read_input_tokens / cache_creation_input_tokens
    """
    choice = data.get("choices", [{}])[0]
    msg = choice.get("message", {})
    text = msg.get("content") or ""

    content_blocks: list[ContentBlock] = []

    # tool_calls → tool_use ContentBlock
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function", {})
        try:
            args = json.loads(fn.get("arguments", "{}"))
        except Exception:
            args = {}
        content_blocks.append(
            ContentBlock(
                type="tool_use",
                id=tc.get("id"),
                name=fn.get("name"),
                input=args,
            )
        )

    if text:
        content_blocks.insert(0, ContentBlock(type="text", text=text))
    if not content_blocks:
        content_blocks = [ContentBlock(type="text", text="")]

    usage_data = data.get("usage", {})
    usage = TokenUsage(
        input_tokens=usage_data.get("prompt_tokens", usage_data.get("input_tokens", 0)),
        output_tokens=usage_data.get("completion_tokens", usage_data.get("output_tokens", 0)),
        cache_read_tokens=usage_data.get("cache_read_input_tokens", 0),
        cache_creation_tokens=usage_data.get("cache_creation_input_tokens", 0),
    )

    finish = choice.get("finish_reason", "stop")
    stop_reason_map = {
        "stop": "end_turn",
        "length": "max_tokens",
        "tool_calls": "tool_use",
        "content_filter": "stop_sequence",
    }

    return UnifiedResponse(
        id=data.get("id", req.request_id),
        model=data.get("model", req.model),
        role="assistant",
        content=content_blocks,
        stop_reason=stop_reason_map.get(finish, "end_turn"),
        usage=usage,
        provider_id=provider_id,
        latency_ms=latency_ms,
    )
