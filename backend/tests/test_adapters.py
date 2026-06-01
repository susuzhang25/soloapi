"""Unit tests for AnthropicAdapter – zero DB access, pure logic."""

import json

import pytest
from gateway.adapters.anthropic_adapter import AnthropicAdapter
from gateway.adapters.openai_adapter import OpenAIAdapter


class TestOpenAIToAnthropic:
    def test_converts_image_url_blocks(self):
        body = {
            "model": "gpt-4o",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "describe"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc123"}},
                    ],
                }
            ],
        }

        out = OpenAIAdapter.to_anthropic(body)

        content = out["messages"][0]["content"]
        assert content[0] == {"type": "text", "text": "describe"}
        assert content[1]["type"] == "image"
        assert content[1]["source"] == {
            "type": "base64",
            "media_type": "image/png",
            "data": "abc123",
        }

    def test_converts_remote_image_url_blocks(self):
        body = {
            "model": "gpt-4o",
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "image_url", "image_url": {"url": "https://example.com/cat.png"}}],
                }
            ],
        }

        out = OpenAIAdapter.to_anthropic(body)

        assert out["messages"][0]["content"][0] == {
            "type": "image",
            "source": {"type": "url", "url": "https://example.com/cat.png"},
        }

    def test_converts_tools_and_tool_choice(self):
        body = {
            "model": "kimi-k2.5",
            "messages": [{"role": "user", "content": "run ls"}],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "exec_command",
                        "description": "Run shell command",
                        "parameters": {
                            "type": "object",
                            "properties": {"command": {"type": "string"}},
                            "required": ["command"],
                        },
                    },
                }
            ],
            "tool_choice": "required",
        }

        out = OpenAIAdapter.to_anthropic(body)

        assert out["tools"][0]["name"] == "exec_command"
        assert out["tools"][0]["input_schema"]["required"] == ["command"]
        assert out["tool_choice"] == {"type": "any"}

    def test_converts_tool_result_messages(self):
        body = {
            "messages": [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "Glob", "arguments": '{"pattern":"*.py"}'},
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": "call_1", "content": "a.py"},
            ],
        }

        out = OpenAIAdapter.to_anthropic(body)

        assert out["messages"][0]["content"][0]["type"] == "tool_use"
        assert out["messages"][0]["content"][0]["input"] == {"pattern": "*.py"}
        assert out["messages"][1]["content"][0]["type"] == "tool_result"
        assert out["messages"][1]["content"][0]["tool_use_id"] == "call_1"


class TestNormalizeRequest:
    def test_system_message_promoted(self):
        body = {
            "model": "claude-3",
            "messages": [
                {"role": "system", "content": "Be helpful."},
                {"role": "user", "content": "Hi"},
            ],
        }
        out = AnthropicAdapter.normalize_request(body)
        assert out["system"] == "Be helpful."
        assert all(m["role"] != "system" for m in out["messages"])

    def test_no_system_message_unchanged(self):
        body = {
            "model": "claude-3",
            "messages": [{"role": "user", "content": "Hi"}],
        }
        out = AnthropicAdapter.normalize_request(body)
        assert "system" not in out
        assert len(out["messages"]) == 1


class TestToOpenAI:
    def test_converts_system_to_message(self):
        body = {
            "model": "claude-3-sonnet",
            "system": "You are helpful.",
            "messages": [{"role": "user", "content": "Hello"}],
            "max_tokens": 256,
        }
        out = AnthropicAdapter.to_openai(body)
        assert out["model"] == "claude-3-sonnet"
        assert out["messages"][0] == {"role": "system", "content": "You are helpful."}
        assert out["messages"][1] == {"role": "user", "content": "Hello"}

    def test_no_system_field(self):
        body = {
            "model": "claude-3-sonnet",
            "messages": [{"role": "user", "content": "Hello"}],
        }
        out = AnthropicAdapter.to_openai(body)
        assert out["messages"][0]["role"] == "user"
        assert not any(m["role"] == "system" for m in out["messages"])

    def test_converts_image_blocks(self):
        body = {
            "model": "claude-3-sonnet",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "describe"},
                        {
                            "type": "image",
                            "source": {"type": "url", "url": "https://example.com/cat.png"},
                        },
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/jpeg", "data": "abc123"},
                        },
                    ],
                }
            ],
        }

        out = AnthropicAdapter.to_openai(body)

        content = out["messages"][0]["content"]
        assert content[0] == {"type": "text", "text": "describe"}
        assert content[1] == {"type": "image_url", "image_url": {"url": "https://example.com/cat.png"}}
        assert content[2] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc123"}}


class TestResponsesToChat:
    def test_converts_input_image_blocks(self):
        body = {
            "model": "gpt-4o",
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "describe"},
                        {"type": "input_image", "image_url": "data:image/png;base64,abc123", "detail": "high"},
                    ],
                }
            ],
        }

        out = OpenAIAdapter.responses_to_chat(body)

        assert out["messages"][0]["content"] == [
            {"type": "text", "text": "describe"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc123", "detail": "high"}},
        ]

    def test_converts_cherry_studio_responses_history(self):
        body = {
            "model": "kimi-k2.5",
            "input": [
                {"role": "developer", "content": "你是一个专业助手"},
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": "中国有哪些俗语"}],
                },
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "远亲不如近邻"}],
                    "id": "[undefined]",
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "这个图片讲了啥"},
                        {
                            "type": "input_image",
                            "image_url": {"url": "data:image/jpeg;base64,abc123", "detail": "low"},
                        },
                    ],
                },
            ],
        }

        out = OpenAIAdapter.responses_to_chat(body)

        assert out["messages"][0] == {"role": "system", "content": "你是一个专业助手"}
        assert out["messages"][1] == {"role": "user", "content": "中国有哪些俗语"}
        assert out["messages"][2] == {"role": "assistant", "content": "远亲不如近邻"}
        assert out["messages"][3]["content"] == [
            {"type": "text", "text": "这个图片讲了啥"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc123", "detail": "low"}},
        ]

    def test_converts_responses_function_tools_to_chat_tools(self):
        body = {
            "model": "gpt-5.5",
            "input": "create a probe file",
            "tools": [
                {
                    "type": "function",
                    "name": "exec_command",
                    "description": "Run a shell command",
                    "parameters": {
                        "type": "object",
                        "properties": {"cmd": {"type": "string"}},
                        "required": ["cmd"],
                    },
                    "strict": False,
                }
            ],
            "tool_choice": {"type": "function", "name": "exec_command"},
        }

        out = OpenAIAdapter.responses_to_chat(body)

        assert out["tools"] == [
            {
                "type": "function",
                "function": {
                    "name": "exec_command",
                    "description": "Run a shell command",
                    "parameters": {
                        "type": "object",
                        "properties": {"cmd": {"type": "string"}},
                        "required": ["cmd"],
                    },
                    "strict": False,
                },
            }
        ]
        assert out["tool_choice"] == {"type": "function", "function": {"name": "exec_command"}}

    def test_responses_stream_requests_usage_from_chat_upstream(self):
        body = {
            "model": "gpt-5.5",
            "input": "hi",
            "stream": True,
        }

        out = OpenAIAdapter.responses_to_chat(body)

        assert out["stream_options"] == {"include_usage": True}


class TestFromOpenAI:
    def test_converts_response_structure(self):
        openai_resp = {
            "id": "chatcmpl-abc",
            "object": "chat.completion",
            "model": "gpt-4o",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "I can help."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
        }
        out = AnthropicAdapter.from_openai(openai_resp)
        assert out["type"] == "message"
        assert out["role"] == "assistant"
        assert out["content"][0]["type"] == "text"
        assert out["content"][0]["text"] == "I can help."
        assert out["stop_reason"] == "end_turn"
        assert out["usage"]["input_tokens"] == 10
        assert out["usage"]["output_tokens"] == 4

    def test_length_maps_to_max_tokens(self):
        openai_resp = {
            "id": "chatcmpl-abc",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "x"}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
        }
        out = AnthropicAdapter.from_openai(openai_resp)
        assert out["stop_reason"] == "max_tokens"


class TestStreamFromOpenAI:
    async def _collect(self, lines, model="test-model", message_id="msg_test"):
        """Collect all SSE text chunks from stream_from_openai."""

        async def gen():
            for ln in lines:
                yield ln

        events = []
        async for evt in AnthropicAdapter.stream_from_openai(gen(), model=model, message_id=message_id):
            events.append(evt)
        return events

    @pytest.mark.asyncio
    async def test_produces_message_start(self):
        lines = [
            'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}],"usage":null}',
            'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"content":"Hello"},"finish_reason":null}]}',
            'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
            "data: [DONE]",
        ]
        events = await self._collect(lines)
        joined = "".join(events)
        # Must include the Anthropic event types
        assert "message_start" in joined
        assert "content_block_start" in joined
        assert "content_block_delta" in joined
        assert "content_block_stop" in joined
        assert "message_delta" in joined
        assert "message_stop" in joined

    @pytest.mark.asyncio
    async def test_content_text_forwarded(self):
        lines = [
            'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"Hi"},"finish_reason":null}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
        ]
        events = await self._collect(lines)
        joined = "".join(events)
        assert "Hi" in joined

    @pytest.mark.asyncio
    async def test_stop_reason_end_turn(self):
        lines = [
            'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":null}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
            "data: [DONE]",
        ]
        events = await self._collect(lines)
        joined = "".join(events)
        assert "end_turn" in joined

    @pytest.mark.asyncio
    async def test_stop_reason_max_tokens(self):
        lines = [
            'data: {"choices":[{"index":0,"delta":{"content":"x"},"finish_reason":null}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"length"}]}',
        ]
        events = await self._collect(lines)
        joined = "".join(events)
        assert "max_tokens" in joined

    @pytest.mark.asyncio
    async def test_tool_calls_start_tool_use_block(self):
        lines = [
            'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"Glob","arguments":"{\\"pattern\\":"}}]},"finish_reason":null}]}',
            'data: {"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"*.py\\"}"}}]},"finish_reason":null}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}]}',
        ]
        events = await self._collect(lines)
        joined = "".join(events)
        assert '"type": "tool_use"' in joined
        assert '"name": "Glob"' in joined
        assert '"type": "input_json_delta"' in joined
        assert '"stop_reason": "tool_use"' in joined

    @pytest.mark.asyncio
    async def test_empty_stream_no_crash(self):
        events = await self._collect([])
        # Empty input: no events should be emitted (never started)
        assert events == []

    @pytest.mark.asyncio
    async def test_malformed_json_skipped(self):
        lines = [
            "data: not-json",
            'data: {"choices":[{"index":0,"delta":{"content":"hi"},"finish_reason":null}]}',
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
        ]
        events = await self._collect(lines)
        joined = "".join(events)
        # Should still produce valid events from the good lines
        assert "message_start" in joined
        assert "hi" in joined


class TestOpenAIStreamFromAnthropic:
    async def _collect(self, lines, model="test-model", completion_id="chatcmpl_test"):
        async def gen():
            for ln in lines:
                yield ln

        events = []
        async for evt in OpenAIAdapter.stream_from_anthropic(gen(), model=model, completion_id=completion_id):
            events.append(evt)
        return events

    @pytest.mark.asyncio
    async def test_tool_use_streams_as_openai_tool_calls(self):
        lines = [
            'data: {"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant","content":[]}}',
            'data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"toolu_1","name":"exec_command","input":{}}}',
            'data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{\\"command\\":"}}',
            'data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"\\"echo hello\\"}"}}',
            'data: {"type":"content_block_stop","index":0}',
            'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":10}}',
            'data: {"type":"message_stop"}',
        ]

        events = await self._collect(lines)
        joined = "".join(events)

        assert '"tool_calls"' in joined
        assert '"name": "exec_command"' in joined
        assert '"arguments": ""' in joined
        assert '"arguments": "{\\"command\\":"' in joined
        assert '"finish_reason": "tool_calls"' in joined

    @pytest.mark.asyncio
    async def test_tool_use_start_does_not_duplicate_empty_input_arguments(self):
        lines = [
            'data: {"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant","content":[]}}',
            'data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"toolu_1","name":"get_time","input":{}}}',
            'data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{}"}}',
            'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":10}}',
        ]

        events = await self._collect(lines)
        argument_chunks = []
        for event in events:
            if not event.startswith("data: ") or event == "data: [DONE]\n\n":
                continue
            payload = json.loads(event[6:])
            delta = payload.get("choices", [{}])[0].get("delta", {})
            for tool_call in delta.get("tool_calls") or []:
                function = tool_call.get("function") or {}
                if "arguments" in function:
                    argument_chunks.append(function["arguments"])

        assert argument_chunks == ["", "{}"]


class TestOpenAIStreamChatToResponse:
    async def _collect(self, lines, model="test-model", response_id="resp_test"):
        async def gen():
            for ln in lines:
                yield ln

        events = []
        async for evt in OpenAIAdapter.stream_chat_to_response(gen(), model=model, response_id=response_id):
            events.append(evt)
        return events

    @pytest.mark.asyncio
    async def test_chat_completion_chunks_stream_as_response_events(self):
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"content":"hello"},"finish_reason":null}]}',
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":3,"completion_tokens":1,"total_tokens":4}}',
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        joined = "".join(events)

        assert "chat.completion.chunk" not in joined
        assert "response.created" in joined
        assert "response.output_item.added" in joined
        assert "response.output_text.delta" in joined
        assert "response.completed" in joined
        assert '"delta": "hello"' in joined
        assert '"input_tokens": 3' in joined
        assert '"output_tokens": 1' in joined
        assert '"total_tokens": 4' in joined

    @pytest.mark.asyncio
    async def test_chat_tool_calls_stream_as_response_function_calls(self):
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"functions.Shell","arguments":"{\\"arguments\\":"}}]},"finish_reason":null}]}',
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"uname -a\\"}"}}]},"finish_reason":null}]}',
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":3,"completion_tokens":1,"total_tokens":4}}',
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        joined = "".join(events)

        assert "response.output_item.added" in joined
        assert '"type": "function_call"' in joined
        assert '"call_id": "call_1"' in joined
        assert '"name": "exec_command"' in joined
        function_items = []
        for event in events:
            for line in event.splitlines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                item = payload.get("item")
                if isinstance(item, dict) and item.get("type") == "function_call":
                    function_items.append(item)
        assert json.loads(function_items[0]["arguments"]) == {"cmd": "uname -a"}

    @pytest.mark.asyncio
    async def test_text_tool_call_template_streams_as_response_function_call(self):
        tool_template = (
            "<|tool_calls_section_begin|>"
            "<|tool_call_begin|> functions.shell:0 "
            '<|tool_call_argument_begin|>{"command":"uname -a","description":"Get OS info"}'
            "<|tool_call_end|>"
            "<|tool_calls_section_end|>"
        )
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            f"data: {json.dumps({'id': 'chatcmpl_1', 'object': 'chat.completion.chunk', 'model': 'kimi-k2.5', 'choices': [{'index': 0, 'delta': {'content': tool_template}, 'finish_reason': None}]})}",
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        joined = "".join(events)

        assert "<|tool_calls_section_begin|>" not in joined
        assert '"type": "function_call"' in joined
        assert '"name": "exec_command"' in joined
        function_items = []
        for event in events:
            for line in event.splitlines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                item = payload.get("item")
                if isinstance(item, dict) and item.get("type") == "function_call":
                    function_items.append(item)
        assert json.loads(function_items[0]["arguments"]) == {"cmd": "uname -a"}

    @pytest.mark.asyncio
    async def test_call_section_tool_name_streams_as_exec_command(self):
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"call_section_0","arguments":"{\\"command\\":\\"id\\"}"}}]},"finish_reason":null}]}',
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        function_items = []
        for event in events:
            for line in event.splitlines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                item = payload.get("item")
                if isinstance(item, dict) and item.get("type") == "function_call":
                    function_items.append(item)

        assert function_items[0]["name"] == "exec_command"
        assert json.loads(function_items[0]["arguments"]) == {"cmd": "id"}

    @pytest.mark.asyncio
    async def test_equals_function_template_splits_shell_commands(self):
        tool_template = (
            "I will check it.\n"
            "<function=bash>"
            "<parameter=command>uname -a</parameter>"
            "<parameter=command>free -h</parameter>"
            "</function>"
        )
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            f"data: {json.dumps({'id': 'chatcmpl_1', 'object': 'chat.completion.chunk', 'model': 'kimi-k2.5', 'choices': [{'index': 0, 'delta': {'content': tool_template}, 'finish_reason': None}]})}",
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        joined = "".join(events)
        function_items = []
        for event in events:
            for line in event.splitlines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                item = payload.get("item")
                if isinstance(item, dict) and item.get("type") == "function_call":
                    function_items.append(item)
        unique_items = list({item["call_id"]: item for item in function_items}.values())

        assert "<function=bash>" not in joined
        assert [item["name"] for item in unique_items] == ["exec_command", "exec_command"]
        assert [json.loads(item["arguments"]) for item in unique_items] == [
            {"cmd": "uname -a"},
            {"cmd": "free -h"},
        ]

    @pytest.mark.asyncio
    async def test_invoke_tool_template_streams_as_response_function_call(self):
        tool_template = (
            "<antThinking>need a command</antThinking>"
            "<function_calls>"
            '<invoke name="functions.Shell">'
            '<parameter name="command">uname -a</parameter>'
            "</invoke>"
            "</function_calls>"
        )
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            f"data: {json.dumps({'id': 'chatcmpl_1', 'object': 'chat.completion.chunk', 'model': 'kimi-k2.5', 'choices': [{'index': 0, 'delta': {'content': tool_template}, 'finish_reason': None}]})}",
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"kimi-k2.5","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        joined = "".join(events)

        assert "<function_calls>" not in joined
        assert "<antThinking>" not in joined
        assert '"type": "function_call"' in joined
        assert '"name": "exec_command"' in joined
        function_items = []
        for event in events:
            for line in event.splitlines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                item = payload.get("item")
                if isinstance(item, dict) and item.get("type") == "function_call":
                    function_items.append(item)
        assert json.loads(function_items[0]["arguments"]) == {"cmd": "uname -a"}

    @pytest.mark.asyncio
    async def test_json_command_text_streams_as_response_function_calls(self):
        tool_text = (
            "I will run it now."
            '{"cmd": "printf tool_worked > /tmp/codex-tool.txt"}'
            '{"cmd": "cat /tmp/codex-tool.txt"}'
            "tool_worked"
        )
        lines = [
            'data: {"id":"chatcmpl_1","object":"chat.completion.chunk","model":"gpt-5.5","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}',
            f"data: {json.dumps({'id': 'chatcmpl_1', 'object': 'chat.completion.chunk', 'model': 'gpt-5.5', 'choices': [{'index': 0, 'delta': {'content': tool_text}, 'finish_reason': None}]})}",
            "data: [DONE]",
        ]

        events = await self._collect(lines)
        joined = "".join(events)
        function_items = []
        for event in events:
            for line in event.splitlines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                item = payload.get("item")
                if isinstance(item, dict) and item.get("type") == "function_call":
                    function_items.append(item)

        assert '"type": "function_call"' in joined
        assert '"name": "exec_command"' in joined
        unique_items = list({item["call_id"]: item for item in function_items}.values())
        assert [json.loads(item["arguments"]) for item in unique_items] == [
            {"cmd": "printf tool_worked > /tmp/codex-tool.txt"},
            {"cmd": "cat /tmp/codex-tool.txt"},
        ]
