from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator


class AnthropicAdapter:
    @staticmethod
    def _openai_image_to_anthropic_part(image_url: str) -> dict | None:
        if not isinstance(image_url, str) or not image_url.startswith("data:") or ";base64," not in image_url:
            return None
        header, data = image_url.split(",", 1)
        media_type = header[5:].split(";", 1)[0] or "image/png"
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": media_type,
                "data": data,
            },
        }

    @staticmethod
    def _normalize_content(content):
        """Normalize non-standard content blocks into plain text or Anthropic blocks."""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            if all(isinstance(block, dict) for block in content):
                normalized = []
                for block in content:
                    block_type = block.get("type")
                    if block_type == "input_text":
                        normalized.append({"type": "text", "text": block.get("text", "")})
                    else:
                        normalized.append(block)
                return normalized
            parts = []
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict):
                    text = block.get("text", "")
                    if text:
                        parts.append(text)
            if parts:
                return " ".join(parts)
        return str(content)

    @staticmethod
    def normalize_request(body: dict) -> dict:
        messages = body.get("messages", [])
        system_parts = []
        cleaned = []
        for msg in messages:
            content = msg.get("content", "")
            if msg.get("role") == "system":
                if isinstance(content, list):
                    system_parts.extend(c.get("text", "") for c in content if c.get("type") in ("text", "input_text"))
                else:
                    system_parts.append(str(content))
            else:
                msg["content"] = AnthropicAdapter._normalize_content(content)
                cleaned.append(msg)
        if system_parts and "system" not in body:
            body["system"] = "\n".join(system_parts)
        body["messages"] = cleaned
        return body

    @staticmethod
    def to_openai(body: dict) -> dict:
        messages = []
        if "system" in body:
            sys = body["system"]
            if isinstance(sys, list):
                text = " ".join(s.get("text", "") for s in sys if s.get("type") == "text")
            else:
                text = str(sys)
            messages.append({"role": "system", "content": text})

        for msg in body.get("messages", []):
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if isinstance(content, list):
                text_parts = []
                content_parts = []
                tool_calls = []
                tool_messages = []
                for c in content:
                    if c.get("type") == "text":
                        text = c.get("text", "")
                        text_parts.append(text)
                        content_parts.append({"type": "text", "text": text})
                    elif c.get("type") == "image" and c.get("source", {}).get("type") == "base64":
                        content_parts.append(
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:{c['source'].get('media_type', 'image/png')};base64,{c['source']['data']}"
                                },
                            }
                        )
                    elif c.get("type") == "image" and c.get("source", {}).get("type") == "url":
                        url = c.get("source", {}).get("url")
                        if url:
                            content_parts.append({"type": "image_url", "image_url": {"url": url}})
                    elif c.get("type") == "tool_use" and role == "assistant":
                        tool_calls.append(
                            {
                                "id": c.get("id", ""),
                                "type": "function",
                                "function": {
                                    "name": c.get("name", ""),
                                    "arguments": json.dumps(c.get("input", {}), ensure_ascii=False),
                                },
                            }
                        )
                    elif c.get("type") == "tool_result" and role == "user":
                        tool_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": c.get("tool_use_id", ""),
                                "content": AnthropicAdapter._normalize_content(c.get("content", "")),
                            }
                        )
                if role == "assistant":
                    message = {"role": "assistant", "content": "\n".join(part for part in text_parts if part)}
                    if tool_calls:
                        message["tool_calls"] = tool_calls
                    messages.append(message)
                elif role == "user" and tool_messages:
                    if content_parts:
                        messages.append({"role": "user", "content": content_parts})
                    messages.extend(tool_messages)
                else:
                    messages.append({"role": role, "content": content_parts})
            else:
                messages.append({"role": role, "content": str(content)})

        result = {"messages": messages, "model": body.get("model", "")}
        if "max_tokens" in body:
            result["max_tokens"] = body["max_tokens"]
        if "temperature" in body:
            result["temperature"] = body["temperature"]
        if "top_p" in body:
            result["top_p"] = body["top_p"]
        if "stop_sequences" in body:
            result["stop"] = body["stop_sequences"]
        if "tools" in body:
            result["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.get("name", ""),
                        "description": tool.get("description", ""),
                        "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
                    },
                }
                for tool in body.get("tools", [])
            ]
        if "tool_choice" in body:
            tool_choice = body["tool_choice"]
            if tool_choice == {"type": "any"}:
                result["tool_choice"] = "required"
            elif tool_choice == {"type": "auto"}:
                result["tool_choice"] = "auto"
            elif isinstance(tool_choice, dict) and tool_choice.get("type") == "tool":
                result["tool_choice"] = {
                    "type": "function",
                    "function": {"name": tool_choice.get("name", "")},
                }
        return result

    @staticmethod
    def from_openai(resp: dict) -> dict:
        choice = resp.get("choices", [{}])[0]
        msg = choice.get("message", {})
        content = msg.get("content", "")
        if isinstance(content, list):
            text = "".join(part.get("text", "") for part in content if part.get("type") in {"text", "output_text"})
        else:
            text = content

        stop_reason_map = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use"}
        stop_reason = stop_reason_map.get(choice.get("finish_reason", "stop"), "end_turn")

        usage = resp.get("usage", {})
        result = {
            "id": resp.get("id", ""),
            "type": "message",
            "role": "assistant",
            "content": ([{"type": "text", "text": text}] if text else []),
            "model": resp.get("model", ""),
            "stop_reason": stop_reason,
            "usage": {
                "input_tokens": usage.get("prompt_tokens", 0),
                "output_tokens": usage.get("completion_tokens", 0),
            },
        }
        if msg.get("tool_calls"):
            for tc in msg["tool_calls"]:
                raw_arguments = tc["function"].get("arguments", {})
                if isinstance(raw_arguments, str):
                    try:
                        arguments = json.loads(raw_arguments) if raw_arguments else {}
                    except json.JSONDecodeError:
                        arguments = raw_arguments
                else:
                    arguments = raw_arguments
                result["content"].append(
                    {
                        "type": "tool_use",
                        "id": tc["id"],
                        "name": tc["function"]["name"],
                        "input": arguments,
                    }
                )
        return result

    @staticmethod
    async def stream_from_openai(
        stream: AsyncGenerator[str, None],
        model: str,
        message_id: str,
    ) -> AsyncGenerator[str, None]:
        """Convert an OpenAI streaming chat completion SSE to Anthropic SSE events.

        Consumes raw SSE *lines* (e.g. ``data: {...}``) from *stream* and yields
        Anthropic-format SSE event strings (each includes ``event:`` + ``data:``
        lines and a trailing blank line).

        OpenAI sends the final ``usage`` chunk at stream end, so ``input_tokens``
        is unknown at ``message_start`` time. Both ``input_tokens`` and
        ``output_tokens`` are included in the final ``message_delta`` event;
        Anthropic SDKs accumulate usage across events correctly.
        """
        input_tokens = 0
        output_tokens = 0
        next_block_index = 0
        text_block_index: int | None = None
        open_tool_blocks: dict[int, int] = {}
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
                        f"data: {json.dumps({'type': 'message_start', 'message': {'id': message_id, 'type': 'message', 'role': 'assistant', 'model': model, 'content': [], 'stop_reason': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}}})}\n\n"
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
                    if text_block_index is None:
                        text_block_index = next_block_index
                        next_block_index += 1
                        yield (
                            "event: content_block_start\n"
                            f"data: {json.dumps({'type': 'content_block_start', 'index': text_block_index, 'content_block': {'type': 'text', 'text': ''}})}\n\n"
                        )
                    output_tokens += 1
                    yield (
                        "event: content_block_delta\n"
                        f"data: {json.dumps({'type': 'content_block_delta', 'index': text_block_index, 'delta': {'type': 'text_delta', 'text': content}})}\n\n"
                    )

                for tc in tool_calls:
                    upstream_tool_index = int(tc.get("index", len(open_tool_blocks)))
                    fn = tc.get("function", {})
                    if upstream_tool_index not in open_tool_blocks:
                        tool_block_index = next_block_index
                        next_block_index += 1
                        open_tool_blocks[upstream_tool_index] = tool_block_index
                        yield (
                            "event: content_block_start\n"
                            f"data: {json.dumps({'type': 'content_block_start', 'index': tool_block_index, 'content_block': {'type': 'tool_use', 'id': tc.get('id') or f'toolu_{uuid.uuid4().hex}', 'name': fn.get('name') or 'tool', 'input': {}}})}\n\n"
                        )
                    tool_block_index = open_tool_blocks[upstream_tool_index]
                    args_chunk = fn.get("arguments", "")
                    if args_chunk:
                        output_tokens += 1
                        yield (
                            "event: content_block_delta\n"
                            f"data: {json.dumps({'type': 'content_block_delta', 'index': tool_block_index, 'delta': {'type': 'input_json_delta', 'partial_json': args_chunk}})}\n\n"
                        )

                finish = choice.get("finish_reason")
                if finish:
                    finished = True
                    if text_block_index is not None:
                        yield (
                            "event: content_block_stop\n"
                            f"data: {json.dumps({'type': 'content_block_stop', 'index': text_block_index})}\n\n"
                        )
                    for tool_block_index in open_tool_blocks.values():
                        yield (
                            "event: content_block_stop\n"
                            f"data: {json.dumps({'type': 'content_block_stop', 'index': tool_block_index})}\n\n"
                        )
                    stop_reason = (
                        "end_turn" if finish == "stop" else ("max_tokens" if finish == "length" else "tool_use")
                    )
                    yield (
                        "event: message_delta\n"
                        f"data: {json.dumps({'type': 'message_delta', 'delta': {'stop_reason': stop_reason, 'stop_sequence': None}, 'usage': {'input_tokens': input_tokens, 'output_tokens': output_tokens}})}\n\n"
                    )
                    yield (f"event: message_stop\ndata: {json.dumps({'type': 'message_stop'})}\n\n")
                    return

        finally:
            if started and not finished:
                if text_block_index is not None:
                    yield (
                        "event: content_block_stop\n"
                        f"data: {json.dumps({'type': 'content_block_stop', 'index': text_block_index})}\n\n"
                    )
                for tool_block_index in open_tool_blocks.values():
                    yield (
                        "event: content_block_stop\n"
                        f"data: {json.dumps({'type': 'content_block_stop', 'index': tool_block_index})}\n\n"
                    )
                yield (
                    "event: message_delta\n"
                    f"data: {json.dumps({'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None}, 'usage': {'input_tokens': input_tokens, 'output_tokens': output_tokens}})}\n\n"
                )
                yield (f"event: message_stop\ndata: {json.dumps({'type': 'message_stop'})}\n\n")
