"""Anthropic Adapter module."""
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
    """AnthropicAdapter implementation."""

    # Internal implementation note.

    @staticmethod
    def normalize_request(body: dict[str, Any]) -> dict[str, Any]:
        """Return an Anthropic-compatible body.

        Some clients put a system prompt inside messages. Anthropic expects
        system instructions in the top-level `system` field.
        """
        result = body.copy()
        messages = []
        system_parts: list[str] = []

        existing_system = result.get("system")
        if isinstance(existing_system, str) and existing_system.strip():
            system_parts.append(existing_system)
        elif isinstance(existing_system, list):
            for block in existing_system:
                if isinstance(block, dict) and block.get("type") == "text":
                    system_parts.append(block.get("text", ""))
                elif isinstance(block, str):
                    system_parts.append(block)

        for msg in body.get("messages", []):
            if msg.get("role") == "system":
                content = msg.get("content", "")
                if isinstance(content, str):
                    system_parts.append(content)
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            system_parts.append(block.get("text", ""))
                        elif isinstance(block, str):
                            system_parts.append(block)
                continue
            messages.append(msg)

        result["messages"] = messages
        if system_parts:
            result["system"] = "\n".join(part for part in system_parts if part)
        return result

    @staticmethod
    def to_openai(body: dict[str, Any]) -> dict[str, Any]:
        """Convert an Anthropic Messages request to OpenAI chat completions."""
        normalized = AnthropicAdapter.normalize_request(body)
        messages = []

        system = normalized.get("system")
        if isinstance(system, str) and system.strip():
            messages.append({"role": "system", "content": system})

        for msg in normalized.get("messages", []):
            content = msg.get("content", "")
            if isinstance(content, list):
                text_parts = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                    elif isinstance(block, str):
                        text_parts.append(block)
                content = "\n".join(part for part in text_parts if part)
            messages.append({"role": msg.get("role", "user"), "content": content})

        payload = {
            "model": normalized["model"],
            "messages": messages,
            "stream": normalized.get("stream", False),
        }
        if "max_tokens" in normalized:
            payload["max_tokens"] = normalized["max_tokens"]
        if "temperature" in normalized:
            payload["temperature"] = normalized["temperature"]
        if "top_p" in normalized:
            payload["top_p"] = normalized["top_p"]
        if "stop_sequences" in normalized:
            payload["stop"] = normalized["stop_sequences"]
        return payload

    @staticmethod
    def to_unified(body: dict[str, Any], client_type: str = "anthropic") -> UnifiedRequest:
        messages: list[Message] = []
        system_parts: list[str] = []

        for msg in body.get("messages", []):
            role = msg.get("role", "")
            content = msg.get("content", "")

            if role == "system":
                if isinstance(content, str):
                    system_parts.append(content)
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            system_parts.append(block.get("text", ""))
                        elif isinstance(block, str):
                            system_parts.append(block)
                continue

            if isinstance(content, str):
                messages.append(Message(role=role, content=content))
            elif isinstance(content, list):
                blocks = []
                for block in content:
                    blocks.append(ContentBlock(**block))
                messages.append(Message(role=role, content=blocks))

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

        raw_system = body.get("system")
        if isinstance(raw_system, list):
            for block in raw_system:
                if isinstance(block, dict) and block.get("type") == "text":
                    system_parts.append(block.get("text", ""))
                elif isinstance(block, str):
                    system_parts.append(block)
            raw_system = None

        if system_parts:
            raw_system = "\n".join(system_parts)

        return UnifiedRequest(
            model=body["model"],
            messages=messages,
            system=raw_system,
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

    # Internal implementation note.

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

    # Internal implementation note.

    @staticmethod
    def from_openai(openai_response: dict[str, Any]) -> dict[str, Any]:
        """Convert OpenAI response to Anthropic format.
        
        OpenAI format:
        {
            "id": "chatcmpl-...",
            "object": "chat.completion",
            "created": 1234567890,
            "model": "gpt-4",
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "..."},
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20}
        }
        
        Anthropic format:
        {
            "id": "msg_...",
            "type": "message",
            "role": "assistant",
            "model": "claude-3-...",
            "content": [{"type": "text", "text": "..."}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 20}
        }
        """
        # Generate Anthropic-style message ID
        msg_id = f"msg_{uuid.uuid4().hex[:24]}"
        
        # Extract content from OpenAI response
        choices = openai_response.get("choices", [])
        if not choices:
            # Empty response
            return {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "model": openai_response.get("model", "unknown"),
                "content": [{"type": "text", "text": ""}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 0, "output_tokens": 0}
            }
        
        choice = choices[0]
        message = choice.get("message", {})
        content = message.get("content", "")
        finish_reason = choice.get("finish_reason", "stop")
        
        # Map finish_reason
        stop_reason_map = {
            "stop": "end_turn",
            "length": "max_tokens",
            "content_filter": "content_filter",
            "tool_calls": "tool_use"
        }
        stop_reason = stop_reason_map.get(finish_reason, "end_turn")
        
        # Extract usage
        usage = openai_response.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)
        
        return {
            "id": msg_id,
            "type": "message",
            "role": "assistant",
            "model": openai_response.get("model", "unknown"),
            "content": [{"type": "text", "text": content}],
            "stop_reason": stop_reason,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens
            }
        }

    @staticmethod
    async def stream_from_unified(
        stream: AsyncGenerator[str, None],
        model: str,
        message_id: str,
    ) -> AsyncGenerator[str, None]:
        """stream from unified helper."""
        async for line in stream:
            yield line

    @staticmethod
    async def stream_from_openai(
        stream: AsyncGenerator[str, None],
        model: str,
        message_id: str,
    ) -> AsyncGenerator[str, None]:
        """stream from openai helper."""
        input_tokens = 0
        output_tokens = 0
        block_index = 0
        started = False
        finished = False

        try:
            async for line in stream:
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break

                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                if not started:
                    started = True
                    yield f"event: message_start\ndata: {json.dumps({'type':'message_start','message':{'id':message_id,'type':'message','role':'assistant','model':model,'content':[],'stop_reason':None,'usage':{'input_tokens':input_tokens,'output_tokens':0}}})}\n\n"
                    yield f"event: content_block_start\ndata: {json.dumps({'type':'content_block_start','index':block_index,'content_block':{'type':'text','text':''}})}\n\n"
                    yield "event: ping\ndata: {\"type\":\"ping\"}\n\n"

                choices = data.get("choices", [])
                if not choices:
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
                    output_tokens += 1
                    yield f"event: content_block_delta\ndata: {json.dumps({'type':'content_block_delta','index':block_index,'delta':{'type':'text_delta','text':content}})}\n\n"

                for tc in tool_calls:
                    fn = tc.get("function", {})
                    args_chunk = fn.get("arguments", "")
                    if args_chunk:
                        yield f"event: content_block_delta\ndata: {json.dumps({'type':'content_block_delta','index':block_index,'delta':{'type':'input_json_delta','partial_json':args_chunk}})}\n\n"

                finish = choice.get("finish_reason")
                if finish:
                    finished = True
                    yield f"event: content_block_stop\ndata: {json.dumps({'type':'content_block_stop','index':block_index})}\n\n"
                    stop_reason = "end_turn" if finish == "stop" else ("max_tokens" if finish == "length" else "tool_use")
                    yield f"event: message_delta\ndata: {json.dumps({'type':'message_delta','delta':{'stop_reason':stop_reason,'stop_sequence':None},'usage':{'output_tokens':output_tokens}})}\n\n"
                    yield f"event: message_stop\ndata: {json.dumps({'type':'message_stop'})}\n\n"
                    return

        finally:
            if started and not finished:
                yield f"event: content_block_stop\ndata: {json.dumps({'type':'content_block_stop','index':block_index})}\n\n"
                yield f"event: message_delta\ndata: {json.dumps({'type':'message_delta','delta':{'stop_reason':'end_turn','stop_sequence':None},'usage':{'output_tokens':output_tokens}})}\n\n"
                yield f"event: message_stop\ndata: {json.dumps({'type':'message_stop'})}\n\n"
