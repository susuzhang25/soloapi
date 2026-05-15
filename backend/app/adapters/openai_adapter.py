"""Openai Adapter module."""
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
    """OpenAIAdapter implementation."""

    # Internal implementation note.

    @staticmethod
    def responses_to_chat(body: dict[str, Any]) -> dict[str, Any]:
        """Convert OpenAI Responses API input to chat completions."""
        messages: list[dict[str, Any]] = []

        instructions = body.get("instructions")
        if isinstance(instructions, str) and instructions.strip():
            messages.append({"role": "system", "content": instructions})

        input_value = body.get("input", "")
        if isinstance(input_value, str):
            messages.append({"role": "user", "content": input_value})
        elif isinstance(input_value, list):
            for item in input_value:
                if not isinstance(item, dict):
                    continue
                item_type = item.get("type")
                role = item.get("role", "user")
                content = item.get("content", "")
                if item_type == "message" or "role" in item:
                    if role in {"developer", "system"}:
                        messages.append({
                            "role": "system",
                            "content": OpenAIAdapter._responses_content_to_text(content),
                        })
                        continue
                    messages.append({
                        "role": role,
                        "content": OpenAIAdapter._responses_content_to_chat(content),
                    })
                elif item_type in {"input_text", "text"}:
                    messages.append({"role": "user", "content": item.get("text", "")})

        payload: dict[str, Any] = {
            "model": body["model"],
            "messages": messages,
            "stream": body.get("stream", False),
        }
        max_tokens = body.get("max_output_tokens", body.get("max_tokens"))
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if "temperature" in body:
            payload["temperature"] = body["temperature"]
        if "top_p" in body:
            payload["top_p"] = body["top_p"]
        if "stop" in body:
            payload["stop"] = body["stop"]
        return payload

    @staticmethod
    def _responses_content_to_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if not isinstance(content, list):
            return ""

        text_parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                text_parts.append(part)
            elif isinstance(part, dict) and part.get("type") in {"input_text", "output_text", "text"}:
                text_parts.append(part.get("text", ""))
        return "\n".join(part for part in text_parts if part)

    @staticmethod
    def _responses_content_to_chat(content: Any) -> Any:
        if isinstance(content, str):
            return content
        if not isinstance(content, list):
            return ""

        chat_parts: list[dict[str, Any]] = []
        for part in content:
            if not isinstance(part, dict):
                continue
            part_type = part.get("type")
            if part_type in {"input_text", "output_text", "text"}:
                chat_parts.append({"type": "text", "text": part.get("text", "")})
            elif part_type == "input_image":
                image_url = part.get("image_url") or part.get("file_id") or ""
                if image_url:
                    chat_parts.append({"type": "image_url", "image_url": {"url": image_url}})
        return chat_parts or ""

    @staticmethod
    def chat_to_response(chat_response: dict[str, Any], original_body: dict[str, Any]) -> dict[str, Any]:
        """Convert chat completion response to a minimal Responses API object."""
        response_id = f"resp_{uuid.uuid4().hex}"
        created_at = int(time.time())
        choice = (chat_response.get("choices") or [{}])[0]
        message = choice.get("message", {}) or {}
        text = message.get("content") or ""
        usage = chat_response.get("usage", {}) or {}
        input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0))
        output_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0))

        return {
            "id": response_id,
            "object": "response",
            "created_at": created_at,
            "status": "completed",
            "error": None,
            "incomplete_details": None,
            "instructions": original_body.get("instructions"),
            "max_output_tokens": original_body.get("max_output_tokens", original_body.get("max_tokens")),
            "model": chat_response.get("model", original_body.get("model", "unknown")),
            "output": [{
                "id": f"msg_{uuid.uuid4().hex[:24]}",
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [{
                    "type": "output_text",
                    "text": text,
                    "annotations": [],
                }],
            }],
            "output_text": text,
            "parallel_tool_calls": True,
            "previous_response_id": original_body.get("previous_response_id"),
            "reasoning": original_body.get("reasoning"),
            "store": original_body.get("store", True),
            "temperature": original_body.get("temperature"),
            "top_p": original_body.get("top_p"),
            "truncation": original_body.get("truncation", "disabled"),
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
        }

    @staticmethod
    async def stream_chat_as_responses(
        stream: AsyncGenerator[str, None],
        model: str,
        original_body: dict[str, Any],
    ) -> AsyncGenerator[str, None]:
        """Convert chat completion SSE chunks to Responses API SSE events."""
        response_id = f"resp_{uuid.uuid4().hex}"
        item_id = f"msg_{uuid.uuid4().hex[:24]}"
        created_at = int(time.time())
        text_parts: list[str] = []

        response = {
            "id": response_id,
            "object": "response",
            "created_at": created_at,
            "status": "in_progress",
            "model": model,
            "output": [],
            "usage": None,
        }
        yield f"event: response.created\ndata: {json.dumps({'type': 'response.created', 'response': response})}\n\n"
        yield f"event: response.in_progress\ndata: {json.dumps({'type': 'response.in_progress', 'response': response})}\n\n"

        item = {"id": item_id, "type": "message", "status": "in_progress", "role": "assistant", "content": []}
        yield f"event: response.output_item.added\ndata: {json.dumps({'type': 'response.output_item.added', 'output_index': 0, 'item': item})}\n\n"
        part = {"type": "output_text", "text": "", "annotations": []}
        yield f"event: response.content_part.added\ndata: {json.dumps({'type': 'response.content_part.added', 'item_id': item_id, 'output_index': 0, 'content_index': 0, 'part': part})}\n\n"

        final_usage: dict[str, Any] = {}
        async for line in stream:
            line = line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue

            if chunk.get("usage"):
                final_usage = chunk["usage"]
            for choice in chunk.get("choices", []):
                delta = choice.get("delta", {}) or {}
                text = delta.get("content") or ""
                if text:
                    text_parts.append(text)
                    event = {
                        "type": "response.output_text.delta",
                        "response_id": response_id,
                        "item_id": item_id,
                        "output_index": 0,
                        "content_index": 0,
                        "delta": text,
                    }
                    yield f"event: response.output_text.delta\ndata: {json.dumps(event)}\n\n"

        full_text = "".join(text_parts)
        done_event = {
            "type": "response.output_text.done",
            "response_id": response_id,
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "text": full_text,
        }
        yield f"event: response.output_text.done\ndata: {json.dumps(done_event)}\n\n"
        completed_part = {"type": "output_text", "text": full_text, "annotations": []}
        yield f"event: response.content_part.done\ndata: {json.dumps({'type': 'response.content_part.done', 'item_id': item_id, 'output_index': 0, 'content_index': 0, 'part': completed_part})}\n\n"
        completed_item = {"id": item_id, "type": "message", "status": "completed", "role": "assistant", "content": [completed_part]}
        yield f"event: response.output_item.done\ndata: {json.dumps({'type': 'response.output_item.done', 'output_index': 0, 'item': completed_item})}\n\n"

        input_tokens = final_usage.get("prompt_tokens", final_usage.get("input_tokens", 0))
        output_tokens = final_usage.get("completion_tokens", final_usage.get("output_tokens", 0))
        response.update({
            "status": "completed",
            "output": [completed_item],
            "output_text": full_text,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
            "instructions": original_body.get("instructions"),
            "max_output_tokens": original_body.get("max_output_tokens", original_body.get("max_tokens")),
            "parallel_tool_calls": True,
            "previous_response_id": original_body.get("previous_response_id"),
            "reasoning": original_body.get("reasoning"),
            "store": original_body.get("store", True),
            "temperature": original_body.get("temperature"),
            "top_p": original_body.get("top_p"),
            "truncation": original_body.get("truncation", "disabled"),
        })
        yield f"event: response.completed\ndata: {json.dumps({'type': 'response.completed', 'response': response})}\n\n"

    @staticmethod
    def to_anthropic(body: dict[str, Any]) -> dict[str, Any]:
        """Convert OpenAI chat completions request to Anthropic Messages."""
        messages = []
        system_parts: list[str] = []

        for msg in body.get("messages", []):
            role = msg.get("role", "user")
            content = msg.get("content", "")

            if role == "system":
                if isinstance(content, str):
                    system_parts.append(content)
                elif isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "text":
                            system_parts.append(part.get("text", ""))
                continue

            if isinstance(content, str):
                messages.append({"role": role, "content": content})
            elif isinstance(content, list):
                blocks = []
                for part in content:
                    if part.get("type") == "text":
                        blocks.append({"type": "text", "text": part.get("text", "")})
                    elif part.get("type") == "image_url":
                        image_url = part.get("image_url", {})
                        url = image_url.get("url", "") if isinstance(image_url, dict) else ""
                        if url.startswith("data:") and ";base64," in url:
                            mime, data = url[5:].split(";base64,", 1)
                            blocks.append({
                                "type": "image",
                                "source": {"type": "base64", "media_type": mime, "data": data},
                            })
                messages.append({"role": role, "content": blocks or ""})

        payload: dict[str, Any] = {
            "model": body["model"],
            "messages": messages,
            "max_tokens": body.get("max_tokens", 4096),
            "stream": body.get("stream", False),
        }
        if system_parts:
            payload["system"] = "\n".join(part for part in system_parts if part)
        if "temperature" in body:
            payload["temperature"] = body["temperature"]
        if "top_p" in body:
            payload["top_p"] = body["top_p"]
        if "stop" in body:
            payload["stop_sequences"] = [body["stop"]] if isinstance(body["stop"], str) else body["stop"]
        return payload

    @staticmethod
    def from_anthropic(resp: dict[str, Any]) -> dict[str, Any]:
        """Convert Anthropic Messages response to OpenAI chat completion."""
        text_parts: list[str] = []
        tool_calls = []

        for block in resp.get("content", []):
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "text":
                text_parts.append(block.get("text", ""))
            elif block_type == "tool_use":
                tool_calls.append({
                    "id": block.get("id") or f"call_{uuid.uuid4().hex[:16]}",
                    "type": "function",
                    "function": {
                        "name": block.get("name", ""),
                        "arguments": json.dumps(block.get("input") or {}),
                    },
                })

        message: dict[str, Any] = {"role": "assistant", "content": "".join(text_parts)}
        if tool_calls:
            message["content"] = None
            message["tool_calls"] = tool_calls

        stop_reason = resp.get("stop_reason") or "end_turn"
        finish_map = {
            "end_turn": "stop",
            "max_tokens": "length",
            "tool_use": "tool_calls",
            "stop_sequence": "stop",
        }
        usage = resp.get("usage", {}) or {}
        prompt_tokens = usage.get("input_tokens", 0)
        completion_tokens = usage.get("output_tokens", 0)

        return {
            "id": resp.get("id") or f"chatcmpl-{uuid.uuid4().hex[:24]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": resp.get("model", "unknown"),
            "choices": [{
                "index": 0,
                "message": message,
                "finish_reason": finish_map.get(stop_reason, "stop"),
            }],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }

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

    # Internal implementation note.

    @staticmethod
    def from_unified(resp: UnifiedResponse) -> dict[str, Any]:
        # Internal implementation note.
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

    # Internal implementation note.

    @staticmethod
    async def stream_from_anthropic(
        stream: AsyncGenerator[str, None],
        model: str,
        completion_id: str,
    ) -> AsyncGenerator[str, None]:
        """stream from anthropic helper."""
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
