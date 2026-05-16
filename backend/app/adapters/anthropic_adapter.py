"""Anthropic Messages API <-> OpenAI chat completions adapter.

Only the protocol-direct conversions are implemented here; the historical
``UnifiedRequest``-based bridge has been removed as part of the gateway
refactor and was never wired into the runtime path.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, AsyncGenerator


class AnthropicAdapter:
    """Static helpers for converting Anthropic ↔ OpenAI request/response shapes."""

    @staticmethod
    def normalize_request(body: dict[str, Any]) -> dict[str, Any]:
        """Return an Anthropic-compatible body.

        Some clients put a system prompt inside ``messages``. Anthropic expects
        system instructions in the top-level ``system`` field, so we move them
        out of ``messages`` and concatenate any pre-existing system content.
        """
        result = body.copy()
        messages: list[dict[str, Any]] = []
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
        messages: list[dict[str, Any]] = []

        system = normalized.get("system")
        if isinstance(system, str) and system.strip():
            messages.append({"role": "system", "content": system})

        for msg in normalized.get("messages", []):
            content = msg.get("content", "")
            if isinstance(content, list):
                text_parts: list[str] = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                    elif isinstance(block, str):
                        text_parts.append(block)
                content = "\n".join(part for part in text_parts if part)
            messages.append({"role": msg.get("role", "user"), "content": content})

        payload: dict[str, Any] = {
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
    def from_openai(openai_response: dict[str, Any]) -> dict[str, Any]:
        """Convert an OpenAI chat completion response to Anthropic Messages shape."""
        msg_id = f"msg_{uuid.uuid4().hex[:24]}"

        choices = openai_response.get("choices") or []
        if not choices:
            return {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "model": openai_response.get("model", "unknown"),
                "content": [{"type": "text", "text": ""}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 0, "output_tokens": 0},
            }

        choice = choices[0]
        message = choice.get("message", {}) or {}
        content = message.get("content", "") or ""
        finish_reason = choice.get("finish_reason", "stop")

        stop_reason_map = {
            "stop": "end_turn",
            "length": "max_tokens",
            "content_filter": "content_filter",
            "tool_calls": "tool_use",
        }
        stop_reason = stop_reason_map.get(finish_reason, "end_turn")

        usage = openai_response.get("usage", {}) or {}
        input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0))
        output_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0))

        return {
            "id": msg_id,
            "type": "message",
            "role": "assistant",
            "model": openai_response.get("model", "unknown"),
            "content": [{"type": "text", "text": content}],
            "stop_reason": stop_reason,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            },
        }

    @staticmethod
    async def stream_from_openai(
        stream: AsyncGenerator[str, None],
        model: str,
        message_id: str,
    ) -> AsyncGenerator[str, None]:
        """Convert an OpenAI streaming chat completion to Anthropic SSE events."""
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
                    yield (
                        "event: message_start\n"
                        f"data: {json.dumps({'type':'message_start','message':{'id':message_id,'type':'message','role':'assistant','model':model,'content':[],'stop_reason':None,'usage':{'input_tokens':input_tokens,'output_tokens':0}}})}\n\n"
                    )
                    yield (
                        "event: content_block_start\n"
                        f"data: {json.dumps({'type':'content_block_start','index':block_index,'content_block':{'type':'text','text':''}})}\n\n"
                    )
                    yield 'event: ping\ndata: {"type":"ping"}\n\n'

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
                tool_calls = delta.get("tool_calls", []) or []

                if content:
                    output_tokens += 1
                    yield (
                        "event: content_block_delta\n"
                        f"data: {json.dumps({'type':'content_block_delta','index':block_index,'delta':{'type':'text_delta','text':content}})}\n\n"
                    )

                for tc in tool_calls:
                    fn = tc.get("function", {})
                    args_chunk = fn.get("arguments", "")
                    if args_chunk:
                        yield (
                            "event: content_block_delta\n"
                            f"data: {json.dumps({'type':'content_block_delta','index':block_index,'delta':{'type':'input_json_delta','partial_json':args_chunk}})}\n\n"
                        )

                finish = choice.get("finish_reason")
                if finish:
                    finished = True
                    yield (
                        "event: content_block_stop\n"
                        f"data: {json.dumps({'type':'content_block_stop','index':block_index})}\n\n"
                    )
                    stop_reason = (
                        "end_turn"
                        if finish == "stop"
                        else ("max_tokens" if finish == "length" else "tool_use")
                    )
                    yield (
                        "event: message_delta\n"
                        f"data: {json.dumps({'type':'message_delta','delta':{'stop_reason':stop_reason,'stop_sequence':None},'usage':{'output_tokens':output_tokens}})}\n\n"
                    )
                    yield (
                        "event: message_stop\n"
                        f"data: {json.dumps({'type':'message_stop'})}\n\n"
                    )
                    return

        finally:
            if started and not finished:
                yield (
                    "event: content_block_stop\n"
                    f"data: {json.dumps({'type':'content_block_stop','index':block_index})}\n\n"
                )
                yield (
                    "event: message_delta\n"
                    f"data: {json.dumps({'type':'message_delta','delta':{'stop_reason':'end_turn','stop_sequence':None},'usage':{'output_tokens':output_tokens}})}\n\n"
                )
                yield (
                    "event: message_stop\n"
                    f"data: {json.dumps({'type':'message_stop'})}\n\n"
                )
