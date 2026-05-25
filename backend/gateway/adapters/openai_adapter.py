from __future__ import annotations

import json
from typing import Any


class OpenAIAdapter:
    @staticmethod
    def _parse_json_arguments(value: Any) -> Any:
        if not isinstance(value, str):
            return value if value is not None else {}
        if not value:
            return {}
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value

    @staticmethod
    def _json_arguments(value: Any) -> str:
        if isinstance(value, str):
            return value
        return json.dumps(value if value is not None else {}, ensure_ascii=False)

    @staticmethod
    def _tools_to_anthropic(tools: list[dict]) -> list[dict]:
        converted = []
        for tool in tools or []:
            if tool.get("type") != "function":
                continue
            fn = tool.get("function") or {}
            name = fn.get("name")
            if not name:
                continue
            converted.append(
                {
                    "name": name,
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        return converted

    @staticmethod
    def _tool_choice_to_anthropic(tool_choice: Any) -> dict | None:
        if tool_choice in (None, "none"):
            return None
        if tool_choice == "auto":
            return {"type": "auto"}
        if tool_choice == "required":
            return {"type": "any"}
        if isinstance(tool_choice, dict):
            if tool_choice.get("type") == "function":
                name = (tool_choice.get("function") or {}).get("name")
                if name:
                    return {"type": "tool", "name": name}
        return None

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
                blocks = []
                if content:
                    blocks.append({"type": "text", "text": content if isinstance(content, str) else str(content)})
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.get("id", ""),
                            "name": fn.get("name", ""),
                            "input": OpenAIAdapter._parse_json_arguments(fn.get("arguments", {})),
                        }
                    )
                messages.append({"role": "assistant", "content": blocks or content})
            elif role == "tool":
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.get("tool_call_id", ""),
                                "content": content if isinstance(content, str) else str(content),
                            }
                        ],
                    }
                )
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
        tools = OpenAIAdapter._tools_to_anthropic(body.get("tools") or [])
        if tools:
            result["tools"] = tools
        tool_choice = OpenAIAdapter._tool_choice_to_anthropic(body.get("tool_choice"))
        if tool_choice:
            result["tool_choice"] = tool_choice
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
                    "function": {"name": t["name"], "arguments": OpenAIAdapter._json_arguments(t.get("input", {}))},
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
        tool_blocks: dict[int, int] = {}
        tool_call_count = 0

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
                    args_chunk = delta.get("partial_json", "")
                    block_index = data.get("index")
                    if args_chunk and block_index in tool_blocks:
                        yield f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'tool_calls': [{'index': tool_blocks[block_index], 'function': {'arguments': args_chunk}}]}, 'finish_reason': None}]})}\n\n"

                elif event_type == "content_block_start":
                    content_block = data.get("content_block") or {}
                    if content_block.get("type") == "tool_use":
                        block_index = data.get("index")
                        tool_index = tool_call_count
                        tool_call_count += 1
                        tool_blocks[block_index] = tool_index
                        tool_call = {
                            "index": tool_index,
                            "id": content_block.get("id", ""),
                            "type": "function",
                            "function": {
                                "name": content_block.get("name", ""),
                                "arguments": OpenAIAdapter._json_arguments(content_block.get("input", {})),
                            },
                        }
                        yield f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'tool_calls': [tool_call]}, 'finish_reason': None}]})}\n\n"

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
