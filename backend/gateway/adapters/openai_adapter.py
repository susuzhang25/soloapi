from __future__ import annotations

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
    def responses_to_chat(body: dict) -> dict:
        messages = []
        if "instructions" in body:
            messages.append({"role": "system", "content": body["instructions"]})
        for item in body.get("input", []):
            if isinstance(item, dict):
                if item.get("role"):
                    messages.append(item)
                elif item.get("type") == "message":
                    messages.append({"role": item.get("role", "user"), "content": item.get("content", "")})
            elif isinstance(item, str):
                messages.append({"role": "user", "content": item})
        if "messages" in body:
            messages.extend(body["messages"])
        result = {"messages": messages, "model": body.get("model", "")}
        for key in ("temperature", "top_p", "max_output_tokens"):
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
