"""Unit tests for AnthropicAdapter – zero DB access, pure logic."""
import json

import pytest

from gateway.adapters.anthropic_adapter import AnthropicAdapter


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
