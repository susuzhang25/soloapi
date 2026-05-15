"""Utils module."""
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
    """unified to openai helper."""
    messages: list[dict] = []

    # Internal implementation note.
    if req.system:
        if isinstance(req.system, str):
            messages.append({"role": "system", "content": req.system})
        else:
            parts = [b.text for b in req.system if b.type == "text" and b.text]
            messages.append({"role": "system", "content": "\n".join(parts)})

    for msg in req.messages:
        if isinstance(msg.content, str):
            messages.append({"role": msg.role, "content": msg.content})
        else:
            # Internal implementation note.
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
                    # Internal implementation note.
                    tool_calls.append({
                        "id": block.id or f"call_{block.name}",
                        "type": "function",
                        "function": {
                            "name": block.name or "",
                            "arguments": json.dumps(block.input or {}),
                        },
                    })

                elif block.type == "tool_result":
                    # Internal implementation note.
                    parts.append({
                        "type": "tool_result",
                        "tool_use_id": block.tool_use_id,
                        "content": block.content,
                    })

            # Internal implementation note.
            openai_msg: dict[str, Any] = {"role": msg.role}
            if tool_calls and msg.role == "assistant":
                # Internal implementation note.
                openai_msg["content"] = "\n".join(
                    p["text"] for p in parts if p.get("type") == "text"
                ) or None
                openai_msg["tool_calls"] = tool_calls
            elif parts:
                # Internal implementation note.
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
        params["top_k"] = req.top_k  # Internal implementation note.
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
    """openai to unified helper."""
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
