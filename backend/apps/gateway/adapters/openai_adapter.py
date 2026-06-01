from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator
from typing import Any


class OpenAIAdapter:
    _TEXT_TOOL_NAME_ALIASES = {
        "bash": "exec_command",
        "default_shell": "exec_command",
        "shell": "exec_command",
        "functions.bash": "exec_command",
        "functions.default_shell": "exec_command",
        "functions.shell": "exec_command",
        "functions.system": "exec_command",
        "system": "exec_command",
    }
    _XML_TOOL_RE = re.compile(
        r"<tool>\s*(?P<name>[^<]+?)\s*</tool>(?P<body>.*?)(?=(?:<tool>|$))",
        re.DOTALL,
    )
    _XML_PARAM_RE = re.compile(
        r"<parameter>\s*(?P<name>[^<]+?)\s*</parameter>\s*<value>\s*(?P<value>.*?)\s*</value>",
        re.DOTALL,
    )
    _INVOKE_TOOL_RE = re.compile(
        r"<invoke\s+name=[\"'](?P<name>[^\"']+)[\"']\s*>(?P<body>.*?)</invoke>",
        re.DOTALL,
    )
    _INVOKE_PARAM_RE = re.compile(
        r"<parameter\s+name=[\"'](?P<name>[^\"']+)[\"']\s*>(?P<value>.*?)</parameter>",
        re.DOTALL,
    )
    _EQUALS_TOOL_RE = re.compile(
        r"<function=(?P<name>[^>\s]+)\s*>(?P<body>.*?)</function>",
        re.DOTALL,
    )
    _EQUALS_PARAM_RE = re.compile(
        r"<parameter=(?P<name>[^>\s]+)\s*>(?P<value>.*?)</parameter>",
        re.DOTALL,
    )
    _SECTION_TOOL_RE = re.compile(
        r"<\|tool_call_begin\|>\s*(?P<name>.*?)\s*<\|tool_call_argument_begin\|>\s*(?P<args>\{.*?\})\s*<\|tool_call_end\|>",
        re.DOTALL,
    )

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
    def _normalize_text_tool_name(raw_name: str, fallback: str) -> str:
        name = (raw_name or "").strip()
        if ":" in name:
            name = name.rsplit(":", 1)[0]
        if "." in name and not name.startswith("functions."):
            name = name.split(".")[-1]
        alias = OpenAIAdapter._TEXT_TOOL_NAME_ALIASES.get(name.lower())
        if alias:
            return alias
        if re.fullmatch(r"call_section_\d+", name.lower()):
            return "exec_command"
        return name or fallback

    @staticmethod
    def _normalize_text_tool_arguments(name: str, args: Any) -> Any:
        if name != "exec_command" or not isinstance(args, dict):
            return args
        normalized = dict(args)
        if "cmd" not in normalized and "command" in normalized:
            normalized["cmd"] = normalized.pop("command")
        if "cmd" not in normalized and "arguments" in normalized:
            normalized["cmd"] = normalized.pop("arguments")
        normalized.pop("description", None)
        return normalized

    @staticmethod
    def _normalize_tool_call(tool_call: dict, index: int = 0) -> dict:
        fn = tool_call.get("function") or {}
        name = OpenAIAdapter._normalize_text_tool_name(fn.get("name", ""), f"tool_{index}")
        args = OpenAIAdapter._normalize_text_tool_arguments(
            name,
            OpenAIAdapter._parse_json_arguments(fn.get("arguments", {})),
        )
        return {
            **tool_call,
            "function": {
                **fn,
                "name": name,
                "arguments": OpenAIAdapter._json_arguments(args),
            },
        }

    @staticmethod
    def _contains_text_tool_marker(text: str) -> bool:
        markers = (
            "<antThinking>",
            "<antThinking",
            "<tool>",
            "<function_calls>",
            "<function_calls",
            "<function=",
            "<invoke ",
            "<|tool_calls_section_begin|>",
            '{"cmd"',
            '{"command"',
        )
        return any(marker in (text or "") for marker in markers)

    @staticmethod
    def _data_url_to_anthropic_image(url: str) -> dict | None:
        if not isinstance(url, str):
            return None
        if url.startswith(("http://", "https://")):
            return {
                "type": "image",
                "source": {
                    "type": "url",
                    "url": url,
                },
            }
        if not url.startswith("data:") or ";base64," not in url:
            return None
        header, data = url.split(",", 1)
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
    def _openai_content_to_anthropic_blocks(content: Any) -> list[dict] | str:
        if isinstance(content, str):
            return content
        if not isinstance(content, list):
            return str(content)
        blocks: list[dict] = []
        for part in content:
            if not isinstance(part, dict):
                blocks.append({"type": "text", "text": str(part)})
                continue
            part_type = part.get("type")
            if part_type in {"text", "input_text", "output_text"}:
                blocks.append({"type": "text", "text": part.get("text", "")})
            elif part_type == "image_url":
                image_url = (part.get("image_url") or {}).get("url", "")
                image_block = OpenAIAdapter._data_url_to_anthropic_image(image_url)
                if image_block:
                    blocks.append(image_block)
            elif part_type == "image":
                source = part.get("source") or {}
                if source.get("type") == "base64":
                    blocks.append(part)
        return blocks or ""

    @staticmethod
    def _responses_content_to_chat_content(content: Any, *, text_only: bool = False) -> Any:
        if isinstance(content, str):
            return content
        if not isinstance(content, list):
            return str(content)
        parts: list[dict] = []
        text_parts: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                text = str(part)
                text_parts.append(text)
                parts.append({"type": "text", "text": text})
                continue
            part_type = part.get("type")
            if part_type in {"text", "input_text", "output_text"}:
                text = part.get("text", "")
                text_parts.append(text)
                parts.append({"type": "text", "text": text})
            elif part_type in {"image_url", "input_image"}:
                image_url = part.get("image_url") or part.get("url") or part.get("file_url")
                image_detail = part.get("detail")
                if isinstance(image_url, dict):
                    image_detail = image_detail or image_url.get("detail")
                    image_url = image_url.get("url")
                if image_url:
                    image_part: dict[str, Any] = {
                        "type": "image_url",
                        "image_url": {"url": image_url},
                    }
                    if image_detail:
                        image_part["image_url"]["detail"] = image_detail
                    parts.append(image_part)
            else:
                parts.append(part)
        if text_only:
            return "\n".join(text for text in text_parts if text)
        if parts and all(part.get("type") == "text" for part in parts):
            return "\n".join(part.get("text", "") for part in parts if part.get("text"))
        return parts or ""

    @staticmethod
    def _responses_role_to_chat_role(role: str) -> str:
        return "system" if role == "developer" else role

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
    def _responses_tools_to_chat(tools: list[dict]) -> list[dict]:
        converted = []
        for tool in tools or []:
            if not isinstance(tool, dict):
                continue
            if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
                converted.append(tool)
                continue
            if tool.get("type") == "function":
                name = tool.get("name")
                if not name:
                    continue
                function: dict[str, Any] = {
                    "name": name,
                    "parameters": tool.get("parameters") or {"type": "object", "properties": {}},
                }
                if "description" in tool:
                    function["description"] = tool.get("description") or ""
                if "strict" in tool:
                    function["strict"] = tool["strict"]
                converted.append({"type": "function", "function": function})
                continue
            converted.append(tool)
        return converted

    @staticmethod
    def _responses_tool_choice_to_chat(tool_choice: Any) -> Any:
        if isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
            name = tool_choice.get("name") or (tool_choice.get("function") or {}).get("name")
            if name:
                return {"type": "function", "function": {"name": name}}
        return tool_choice

    @staticmethod
    def to_anthropic(body: dict) -> dict:
        messages = []
        system = None
        for msg in body.get("messages", []):
            role = msg["role"]
            content = msg.get("content", "")
            if role == "system":
                if isinstance(content, list):
                    text_parts = []
                    for part in OpenAIAdapter._openai_content_to_anthropic_blocks(content) or []:
                        if isinstance(part, dict) and part.get("type") == "text":
                            text_parts.append(part.get("text", ""))
                    system = "\n".join(text_parts)
                else:
                    system = content if isinstance(content, str) else str(content)
            elif role == "assistant":
                blocks = []
                anthropic_content = OpenAIAdapter._openai_content_to_anthropic_blocks(content)
                if isinstance(anthropic_content, list):
                    blocks.extend(anthropic_content)
                elif anthropic_content:
                    blocks.append({"type": "text", "text": anthropic_content})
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
                messages.append({"role": "assistant", "content": blocks or anthropic_content})
            elif role == "tool":
                tool_content = OpenAIAdapter._openai_content_to_anthropic_blocks(content)
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg.get("tool_call_id", ""),
                                "content": tool_content if isinstance(tool_content, str) else tool_content or "",
                            }
                        ],
                    }
                )
            elif role == "user":
                messages.append({"role": "user", "content": OpenAIAdapter._openai_content_to_anthropic_blocks(content)})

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
    def _extract_tool_calls_from_text(text: str) -> tuple[list[dict], str]:
        stripped = (text or "").strip()
        if not stripped:
            return [], text

        tool_calls: list[dict] = []
        json_command_calls: list[dict] = []
        for index, match in enumerate(re.finditer(r"\{[^{}]*(?:\"cmd\"|\"command\")[^{}]*\}", stripped, re.DOTALL)):
            try:
                args = json.loads(match.group(0))
            except json.JSONDecodeError:
                continue
            if not isinstance(args, dict):
                continue
            args = OpenAIAdapter._normalize_text_tool_arguments("exec_command", args)
            if not isinstance(args.get("cmd"), str) or not args["cmd"].strip():
                continue
            json_command_calls.append(
                {
                    "id": f"call_json_cmd_{index}",
                    "type": "function",
                    "function": {
                        "name": "exec_command",
                        "arguments": OpenAIAdapter._json_arguments(args),
                    },
                }
            )
        if json_command_calls:
            return json_command_calls, ""

        if "<tool>" in stripped and "</tool>" in stripped:
            for index, match in enumerate(OpenAIAdapter._XML_TOOL_RE.finditer(stripped)):
                name = OpenAIAdapter._normalize_text_tool_name(match.group("name"), f"tool_{index}")
                args = {
                    param.group("name").strip(): param.group("value").strip()
                    for param in OpenAIAdapter._XML_PARAM_RE.finditer(match.group("body"))
                }
                args = OpenAIAdapter._normalize_text_tool_arguments(name, args)
                if name:
                    tool_calls.append(
                        {
                            "id": f"call_xml_{index}",
                            "type": "function",
                            "function": {"name": name, "arguments": OpenAIAdapter._json_arguments(args)},
                        }
                    )
            if tool_calls:
                return tool_calls, ""

        if "<invoke " in stripped and "</invoke>" in stripped:
            for index, match in enumerate(OpenAIAdapter._INVOKE_TOOL_RE.finditer(stripped)):
                name = OpenAIAdapter._normalize_text_tool_name(match.group("name"), f"tool_{index}")
                args = {
                    param.group("name").strip(): param.group("value").strip()
                    for param in OpenAIAdapter._INVOKE_PARAM_RE.finditer(match.group("body"))
                }
                args = OpenAIAdapter._normalize_text_tool_arguments(name, args)
                if name:
                    tool_calls.append(
                        {
                            "id": f"call_invoke_{index}",
                            "type": "function",
                            "function": {"name": name, "arguments": OpenAIAdapter._json_arguments(args)},
                        }
                    )
            if tool_calls:
                return tool_calls, ""

        if "<function=" in stripped and "</function>" in stripped:
            for tool_index, match in enumerate(OpenAIAdapter._EQUALS_TOOL_RE.finditer(stripped)):
                name = OpenAIAdapter._normalize_text_tool_name(match.group("name"), f"tool_{tool_index}")
                params = [
                    (param.group("name").strip(), param.group("value").strip())
                    for param in OpenAIAdapter._EQUALS_PARAM_RE.finditer(match.group("body"))
                ]
                if name == "exec_command" and params:
                    for param_index, (param_name, param_value) in enumerate(params):
                        args = OpenAIAdapter._normalize_text_tool_arguments(name, {param_name: param_value})
                        tool_calls.append(
                            {
                                "id": f"call_equals_{tool_index}_{param_index}",
                                "type": "function",
                                "function": {"name": name, "arguments": OpenAIAdapter._json_arguments(args)},
                            }
                        )
                    continue
                args = {param_name: param_value for param_name, param_value in params}
                args = OpenAIAdapter._normalize_text_tool_arguments(name, args)
                if name:
                    tool_calls.append(
                        {
                            "id": f"call_equals_{tool_index}",
                            "type": "function",
                            "function": {"name": name, "arguments": OpenAIAdapter._json_arguments(args)},
                        }
                    )
            if tool_calls:
                return tool_calls, ""

        if "<|tool_calls_section_begin|>" in stripped and "<|tool_call_begin|>" in stripped:
            for index, match in enumerate(OpenAIAdapter._SECTION_TOOL_RE.finditer(stripped)):
                raw_name = match.group("name").strip()
                name = OpenAIAdapter._normalize_text_tool_name(raw_name, f"tool_{index}")
                try:
                    args = json.loads(match.group("args"))
                except json.JSONDecodeError:
                    args = {}
                args = OpenAIAdapter._normalize_text_tool_arguments(name, args)
                tool_calls.append(
                    {
                        "id": f"call_section_{index}",
                        "type": "function",
                        "function": {"name": name or f"tool_{index}", "arguments": OpenAIAdapter._json_arguments(args)},
                    }
                )
            if tool_calls:
                return tool_calls, ""

        return [], text

    @staticmethod
    def from_anthropic(resp: dict) -> dict:
        content = resp.get("content", [])
        text_parts = [c.get("text", "") for c in content if c.get("type") == "text"]
        text = "".join(text_parts)
        tool_use = [c for c in content if c.get("type") == "tool_use"]

        message = {"role": "assistant", "content": text}
        inferred_tool_calls = []
        if tool_use:
            message["tool_calls"] = [
                {
                    "id": t["id"],
                    "type": "function",
                    "function": {"name": t["name"], "arguments": OpenAIAdapter._json_arguments(t.get("input", {}))},
                }
                for t in tool_use
            ]
        else:
            inferred_tool_calls, remaining_text = OpenAIAdapter._extract_tool_calls_from_text(text)
            if inferred_tool_calls:
                message["content"] = remaining_text
                message["tool_calls"] = inferred_tool_calls

        stop_reason = resp.get("stop_reason", "end_turn")
        if inferred_tool_calls and stop_reason == "end_turn":
            stop_reason = "tool_use"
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
        buffered_text = ""
        buffering_template = False
        template_confirmed = False
        emitted_text = False

        async def _flush_buffer_as_text():
            nonlocal buffered_text, emitted_text
            if not buffered_text:
                return []
            chunk = f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'content': buffered_text}, 'finish_reason': None}]})}\n\n"
            emitted_text = True
            buffered_text = ""
            return [chunk]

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
                        candidate = buffered_text + text
                        if buffering_template or not emitted_text:
                            buffered_text = candidate
                            stripped = candidate.lstrip()
                            if (
                                stripped.startswith("<tool>")
                                or stripped.startswith("<|tool_calls_section_begin|>")
                                or stripped.startswith("<")
                            ):
                                buffering_template = True
                                inferred_calls, _ = OpenAIAdapter._extract_tool_calls_from_text(candidate)
                                if inferred_calls:
                                    template_confirmed = True
                                continue
                            for chunk in await _flush_buffer_as_text():
                                yield chunk
                        else:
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
                                "arguments": "",
                            },
                        }
                        yield f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'tool_calls': [tool_call]}, 'finish_reason': None}]})}\n\n"

                elif event_type == "message_delta":
                    stop_reason = data.get("delta", {}).get("stop_reason", "end_turn")
                    if buffered_text and not template_confirmed:
                        for chunk in await _flush_buffer_as_text():
                            yield chunk
                    if buffered_text and template_confirmed:
                        inferred_calls, _ = OpenAIAdapter._extract_tool_calls_from_text(buffered_text)
                        for index, tool_call in enumerate(inferred_calls):
                            tool_call.setdefault("index", index)
                            yield f"data: {json.dumps({'id': completion_id, 'object': 'chat.completion.chunk', 'created': int(_time.time()), 'model': model, 'choices': [{'index': 0, 'delta': {'tool_calls': [tool_call]}, 'finish_reason': None}]})}\n\n"
                        buffered_text = ""
                        stop_reason = "tool_use"
                    finish_map = {
                        "end_turn": "stop",
                        "max_tokens": "length",
                        "tool_use": "tool_calls",
                        "stop_sequence": "stop",
                    }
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
                        chunk["usage"] = {
                            "prompt_tokens": 0,
                            "completion_tokens": usage_delta.get("output_tokens", output_tokens),
                            "total_tokens": usage_delta.get("output_tokens", output_tokens),
                        }
                    yield f"data: {json.dumps(chunk)}\n\n"
                    yield "data: [DONE]\n\n"
                    return

        finally:
            if started and not finished:
                yield "data: [DONE]\n\n"

    @staticmethod
    async def stream_chat_to_response(
        stream: AsyncGenerator[str, None],
        model: str,
        response_id: str,
    ) -> AsyncGenerator[str, None]:
        """Convert OpenAI chat completion SSE events to Responses API SSE events.

        Transparently forwards ``reasoning_content`` chunks (from reasoning models
        like qwen3.6-plus) as ``response.reasoning.delta`` events so clients can
        observe the thinking process in real time.
        """
        import time as _time

        created = int(_time.time())
        item_id = f"msg_{response_id}"
        output_index = 0
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        usage: dict[str, int] = {}
        text_buffer = ""
        buffering_template = False
        emitted_text = False
        tool_call_parts: dict[int, dict[str, Any]] = {}

        def _response_function_call_item(tool_call: dict, index: int) -> dict:
            fn = tool_call.get("function") or {}
            call_id = tool_call.get("id") or f"fc_{index}"
            return {
                "type": "function_call",
                "id": call_id,
                "call_id": call_id,
                "name": fn.get("name", ""),
                "arguments": fn.get("arguments", ""),
            }

        async def _emit_text_delta(text: str) -> AsyncGenerator[str, None]:
            nonlocal emitted_text
            if not text:
                return
            emitted_text = True
            text_parts.append(text)
            payload_data = {
                "type": "response.output_text.delta",
                "item_id": item_id,
                "output_index": output_index,
                "content_index": 0,
                "delta": text,
            }
            yield f"event: response.output_text.delta\ndata: {json.dumps(payload_data, ensure_ascii=False)}\n\n"

        response = {
            "id": response_id,
            "object": "response",
            "created_at": created,
            "status": "in_progress",
            "model": model,
            "output": [],
        }
        item = {
            "id": item_id,
            "type": "message",
            "role": "assistant",
            "content": [],
        }

        yield f"event: response.created\ndata: {json.dumps({'type': 'response.created', 'response': response}, ensure_ascii=False)}\n\n"
        yield f"event: response.output_item.added\ndata: {json.dumps({'type': 'response.output_item.added', 'output_index': output_index, 'item': item}, ensure_ascii=False)}\n\n"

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

            if "error" in data:
                error = data["error"] if isinstance(data["error"], dict) else {"message": str(data["error"])}
                yield f"event: error\ndata: {json.dumps({'type': 'error', 'sequence_number': 0, 'error': error}, ensure_ascii=False)}\n\n"
                failed_response = {**response, "status": "failed", "output": []}
                yield f"event: response.failed\ndata: {json.dumps({'type': 'response.failed', 'response': failed_response}, ensure_ascii=False)}\n\n"
                return

            if data.get("usage"):
                chat_usage = data.get("usage") or {}
                usage = {
                    "input_tokens": chat_usage.get("prompt_tokens", 0),
                    "output_tokens": chat_usage.get("completion_tokens", 0),
                    "total_tokens": chat_usage.get(
                        "total_tokens",
                        chat_usage.get("prompt_tokens", 0) + chat_usage.get("completion_tokens", 0),
                    ),
                }

            for choice in data.get("choices") or []:
                delta = choice.get("delta") or {}

                reasoning = delta.get("reasoning_content")
                if reasoning:
                    reasoning_parts.append(reasoning)
                    yield f"event: response.reasoning.delta\ndata: {json.dumps({'type': 'response.reasoning.delta', 'item_id': item_id, 'output_index': output_index, 'delta': reasoning}, ensure_ascii=False)}\n\n"

                content = delta.get("content")
                if content:
                    candidate = text_buffer + content
                    if buffering_template or OpenAIAdapter._contains_text_tool_marker(candidate):
                        stripped = candidate.lstrip()
                        if (
                            stripped.startswith("<tool>")
                            or stripped.startswith("<antThinking>")
                            or stripped.startswith("<function_calls")
                            or OpenAIAdapter._contains_text_tool_marker(candidate)
                            or stripped.startswith("<|tool_calls_section_begin|>")
                            or stripped.startswith("<")
                        ):
                            text_buffer = candidate
                            buffering_template = True
                            inferred_calls, _ = OpenAIAdapter._extract_tool_calls_from_text(candidate)
                            if inferred_calls:
                                continue
                        else:
                            text_buffer = ""
                            async for event in _emit_text_delta(candidate):
                                yield event
                            continue
                    else:
                        async for event in _emit_text_delta(content):
                            yield event

                for tool_delta in delta.get("tool_calls") or []:
                    index = int(tool_delta.get("index", len(tool_call_parts)))
                    current = tool_call_parts.setdefault(
                        index,
                        {
                            "id": tool_delta.get("id") or f"fc_{index}",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    if tool_delta.get("id"):
                        current["id"] = tool_delta["id"]
                    fn_delta = tool_delta.get("function") or {}
                    current_fn = current.setdefault("function", {"name": "", "arguments": ""})
                    if fn_delta.get("name"):
                        current_fn["name"] = fn_delta["name"]
                    if "arguments" in fn_delta:
                        current_fn["arguments"] = current_fn.get("arguments", "") + (fn_delta.get("arguments") or "")

        final_text = "".join(text_parts)
        final_reasoning = "".join(reasoning_parts)
        inferred_tool_calls: list[dict] = []
        if text_buffer:
            inferred_tool_calls, remaining_text = OpenAIAdapter._extract_tool_calls_from_text(text_buffer)
            if not inferred_tool_calls:
                async for event in _emit_text_delta(remaining_text):
                    yield event
                final_text = "".join(text_parts)

        streamed_tool_calls = [
            OpenAIAdapter._normalize_tool_call(tool_call_parts[index], index) for index in sorted(tool_call_parts)
        ]
        response_tool_calls = streamed_tool_calls or inferred_tool_calls
        final_item = {
            **item,
            "content": [{"type": "output_text", "text": final_text}] if final_text else [],
        }
        if final_reasoning:
            final_item["reasoning"] = final_reasoning
        output_items = [final_item]
        yield f"event: response.output_item.done\ndata: {json.dumps({'type': 'response.output_item.done', 'output_index': output_index, 'item': final_item}, ensure_ascii=False)}\n\n"
        for index, tool_call in enumerate(response_tool_calls, start=1):
            function_item = _response_function_call_item(tool_call, index)
            output_items.append(function_item)
            yield f"event: response.output_item.added\ndata: {json.dumps({'type': 'response.output_item.added', 'output_index': index, 'item': function_item}, ensure_ascii=False)}\n\n"
            yield f"event: response.output_item.done\ndata: {json.dumps({'type': 'response.output_item.done', 'output_index': index, 'item': function_item}, ensure_ascii=False)}\n\n"
        completed_response = {
            **response,
            "status": "completed",
            "output": output_items,
        }
        if usage:
            completed_response["usage"] = usage

        yield f"event: response.completed\ndata: {json.dumps({'type': 'response.completed', 'response': completed_response}, ensure_ascii=False)}\n\n"

    @staticmethod
    def responses_to_chat(body: dict) -> dict:
        messages = []
        if "instructions" in body:
            messages.append({"role": "system", "content": body["instructions"]})
        raw_input = body.get("input")
        if isinstance(raw_input, str):
            messages.append({"role": "user", "content": raw_input})
        elif isinstance(raw_input, list):
            for item in raw_input:
                if isinstance(item, dict):
                    if item.get("role"):
                        content = item.get("content", "")
                        if item.get("type") == "message":
                            content = item.get("content", "")
                        messages.append(
                            {
                                "role": OpenAIAdapter._responses_role_to_chat_role(item.get("role", "user")),
                                "content": OpenAIAdapter._responses_content_to_chat_content(
                                    content,
                                    text_only=item.get("role") in {"assistant", "developer", "system"},
                                ),
                            }
                        )
                    elif item.get("type") == "message":
                        role = item.get("role", "user")
                        messages.append(
                            {
                                "role": OpenAIAdapter._responses_role_to_chat_role(role),
                                "content": OpenAIAdapter._responses_content_to_chat_content(
                                    item.get("content", ""),
                                    text_only=role in {"assistant", "developer", "system"},
                                ),
                            }
                        )
                    elif item.get("type") == "function_call_output":
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": item.get("call_id", ""),
                                "content": item.get("output", ""),
                            }
                        )
                    elif item.get("type") == "function_call":
                        messages.append(
                            {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": item.get("call_id", ""),
                                        "type": "function",
                                        "function": {
                                            "name": item.get("name", ""),
                                            "arguments": OpenAIAdapter._json_arguments(item.get("arguments", {})),
                                        },
                                    }
                                ],
                            }
                        )
                elif isinstance(item, str):
                    messages.append({"role": "user", "content": item})
        if "messages" in body:
            for msg in body["messages"]:
                role = msg.get("role", "user")
                messages.append(
                    {
                        **msg,
                        "role": OpenAIAdapter._responses_role_to_chat_role(role),
                        "content": OpenAIAdapter._responses_content_to_chat_content(
                            msg.get("content", ""),
                            text_only=role in {"assistant", "developer", "system"},
                        ),
                    }
                )
        result = {"messages": messages, "model": body.get("model", "")}
        for key in ("temperature", "top_p", "stream", "max_output_tokens", "parallel_tool_calls"):
            if key in body:
                result[key] = body[key]
        if "max_output_tokens" in result:
            result["max_tokens"] = result.pop("max_output_tokens")
        if "tools" in body:
            result["tools"] = OpenAIAdapter._responses_tools_to_chat(body["tools"])
        if "tool_choice" in body:
            result["tool_choice"] = OpenAIAdapter._responses_tool_choice_to_chat(body["tool_choice"])
        if result.get("stream") and "stream_options" not in body:
            result["stream_options"] = {"include_usage": True}
        elif "stream_options" in body:
            result["stream_options"] = body["stream_options"]
        return result

    @staticmethod
    def chat_to_response(chat_resp: dict, original: dict) -> dict:
        choice = chat_resp.get("choices", [{}])[0]
        msg = choice.get("message", {})
        output = []
        text_content = msg.get("content", "")
        tool_calls = msg.get("tool_calls") or []
        if text_content and not tool_calls:
            inferred_tool_calls, remaining_text = OpenAIAdapter._extract_tool_calls_from_text(text_content)
            if inferred_tool_calls:
                text_content = remaining_text
                tool_calls = inferred_tool_calls
        if text_content:
            output.append(
                {
                    "type": "message",
                    "id": f"msg_{chat_resp.get('id', '')}",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": text_content}],
                }
            )
        for index, tool_call in enumerate(tool_calls):
            normalized_tool_call = OpenAIAdapter._normalize_tool_call(tool_call, index)
            fn = normalized_tool_call.get("function") or {}
            output.append(
                {
                    "type": "function_call",
                    "id": normalized_tool_call.get("id", f"fc_{index}"),
                    "call_id": normalized_tool_call.get("id", f"fc_{index}"),
                    "name": fn.get("name", ""),
                    "arguments": fn.get("arguments", ""),
                }
            )
        return {
            "id": chat_resp.get("id", ""),
            "object": "response",
            "created_at": chat_resp.get("created", 0),
            "model": chat_resp.get("model", ""),
            "output": output,
            "status": "completed",
            "usage": {
                "input_tokens": chat_resp.get("usage", {}).get("prompt_tokens", 0),
                "output_tokens": chat_resp.get("usage", {}).get("completion_tokens", 0),
                "total_tokens": chat_resp.get("usage", {}).get(
                    "total_tokens",
                    chat_resp.get("usage", {}).get("prompt_tokens", 0)
                    + chat_resp.get("usage", {}).get("completion_tokens", 0),
                ),
            },
        }
