from __future__ import annotations

import json
from typing import Any


class OpenAIAdapter:
    @staticmethod
    def to_anthropic(body: dict) -> dict:
        messages = []
        system = None
        for msg in body.get("messages", []):
            role = msg["role"]
            content = msg.get("content", "")
            if role == "system":
                system = content if isinstance(content, str) else str(content)
            elif role == "assistant":
                messages.append({"role": "assistant", "content": content})
            elif role == "user":
                messages.append({"role": "user", "content": content})

        result = {"messages": messages, "max_tokens": body.get("max_tokens", 4096)}
        if system:
            result["system"] = system
        if "model" in body:
            result["model"] = body["model"]
        if body.get("stream") is not None:
            result["stream"] = body["stream"]
        if "temperature" in body:
            result["temperature"] = body["temperature"]
        if "top_p" in body:
            result["top_p"] = body["top_p"]
        if "stop" in body:
            v = body["stop"]
            result["stop_sequences"] = v if isinstance(v, list) else [v]
        return result

    @staticmethod
    def from_anthropic(resp: dict) -> dict:
        content = resp.get("content", [])
        text_parts = [c for c in content if c.get("type") == "text"]
        text = text_parts[0]["text"] if text_parts else ""
        tool_use = [c for c in content if c.get("type") == "tool_use"]

        message = {"role": "assistant", "content": text}
        if tool_use:
            message["tool_calls"] = [
                {
                    "id": t["id"],
                    "type": "function",
                    "function": {"name": t["name"], "arguments": str(t.get("input", {}))},
                }
                for t in tool_use
            ]

        stop_reason = resp.get("stop_reason", "end_turn")
        finish_map = {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls", "stop_sequence": "stop"}
        finish_reason = finish_map.get(stop_reason, "stop")

        usage = resp.get("usage", {})
        return {
            "id": resp.get("id", ""),
            "object": "chat.completion",
            "created": resp.get("created", 0),
            "model": resp.get("model", ""),
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": finish_reason,
                }
            ],
            "usage": {
                "prompt_tokens": usage.get("input_tokens", 0),
                "completion_tokens": usage.get("output_tokens", 0),
                "total_tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
            },
        }

    @staticmethod
    async def stream_from_anthropic(
        stream: AsyncGenerator[str, None],
        model: str,
        completion_id: str,
    ) -> AsyncGenerator[str, None]:
        """Convert an Anthropic streaming SSE to OpenAI chat completion SSE events."""
        import time as _time

        started = False
        finished = False
        output_tokens = 0

        try:
            async for line in stream:
                line = line.strip()
                if not line or not line.startswith("data:"):
                    # Skip event: lines, blank lines, etc.
                    continue
                payload = line[5:].strip()
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                event_type = data.get("type", "")

                if not started:
                    started = True
                    yield f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': ''}, 'finish_reason': None}]})}\n\n"

                if event_type == "content_block_delta":
                    delta = data.get("delta", {})
                    text = delta.get("text", "")
                    if text:
                        output_tokens += 1
                        yield f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'content': text}, 'finish_reason': None}]})}\n\n"

                elif event_type == "message_delta":
                    stop_reason = data.get("delta", {}).get("stop_reason", "end_turn")
                    finish_map = {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls", "stop_sequence": "stop"}
                    finish_reason = finish_map.get(stop_reason, "stop")
                    usage_delta = data.get("usage", {})
                    finished = True
                    chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": int(_time.time()),
                        "model": model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": finish_reason}],
                    }
                    if usage_delta:
                        chunk["usage"] = {"prompt_tokens": 0, "completion_tokens": usage_delta.get("output_tokens", output_tokens), "total_tokens": usage_delta.get("output_tokens", output_tokens)}
                    yield f"data: {json.dumps(chunk)}\n\n"
                    yield "data: [DONE]\n\n"
                    return

        finally:
            if started and not finished:
                yield "data: [DONE]\n\n"

    @staticmethod
    def responses_to_chat(body: dict) -> dict:
        from gateway.adapters.anthropic_adapter import AnthropicAdapter
        messages = []
        if "instructions" in body:
            messages.append({"role": "system", "content": body["instructions"]})
        for item in body.get("input", []):
            if isinstance(item, dict):
                if item.get("role"):
                    item["content"] = AnthropicAdapter._normalize_content(item.get("content", ""))
                    messages.append(item)
                elif item.get("type") == "message":
                    messages.append({"role": item.get("role", "user"), "content": AnthropicAdapter._normalize_content(item.get("content", ""))})
            elif isinstance(item, str):
                messages.append({"role": "user", "content": item})
        if "messages" in body:
            for msg in body["messages"]:
                msg["content"] = AnthropicAdapter._normalize_content(msg.get("content", ""))
                messages.append(msg)
        result = {"messages": messages, "model": body.get("model", "")}
        for key in ("temperature", "top_p", "stream", "max_output_tokens"):
            if key in body:
                result[key] = body[key]
        if "max_output_tokens" in result:
            result["max_tokens"] = result.pop("max_output_tokens")
        return result

    @staticmethod
    def chat_to_response(chat_resp: dict, original: dict) -> dict:
        choice = chat_resp.get("choices", [{}])[0]
        msg = choice.get("message", {})
        return {
            "id": chat_resp.get("id", ""),
            "object": "response",
            "created_at": chat_resp.get("created", 0),
            "model": chat_resp.get("model", ""),
            "output": [
                {
                    "type": "message",
                    "id": f"msg_{chat_resp.get('id', '')}",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": msg.get("content", "")}],
                }
            ],
            "status": "completed",
            "usage": {
                "input_tokens": chat_resp.get("usage", {}).get("prompt_tokens", 0),
                "output_tokens": chat_resp.get("usage", {}).get("completion_tokens", 0),
            },
        }
