import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import timezone
from gateway.services.gateway_config import GatewayConfigService

from gateway import proxy


def _provider(name: str, weight: int, sort_index: int = 0):
    return SimpleNamespace(id=name, name=name, weight=weight, sort_index=sort_index)


def _patch_selection_mode(mode: str):
    """Mock provider_selection_mode while keeping other config keys intact."""
    orig = GatewayConfigService.get

    def _get(key, default=None):
        if key == "provider_selection_mode":
            return mode
        return orig(key, default)

    return patch.object(GatewayConfigService, "get", side_effect=_get)


def test_performance_priority_orders_by_weight_then_sort_index_then_name():
    providers = [
        _provider("Beta", weight=80, sort_index=20),
        _provider("Alpha", weight=100, sort_index=10),
        _provider("Gamma", weight=100, sort_index=30),
    ]

    with _patch_selection_mode("performance_priority"):
        ordered = proxy._order_providers_for_request(providers)

    assert [provider.name for provider in ordered] == ["Alpha", "Gamma", "Beta"]


def test_load_balance_orders_by_weighted_random_selection():
    providers = [
        _provider("Alpha", weight=100, sort_index=10),
        _provider("Beta", weight=80, sort_index=20),
        _provider("Gamma", weight=20, sort_index=30),
    ]

    with (
        _patch_selection_mode("load_balance"),
        patch("gateway.proxy.random.uniform", side_effect=[110, 10, 0]),
    ):
        ordered = proxy._order_providers_for_request(providers)

    assert [provider.name for provider in ordered] == ["Beta", "Alpha", "Gamma"]


def test_load_balance_appends_zero_weight_providers_as_failover():
    providers = [
        _provider("Alpha", weight=100, sort_index=20),
        _provider("Zero", weight=0, sort_index=5),
        _provider("Beta", weight=50, sort_index=10),
    ]

    with (
        _patch_selection_mode("load_balance"),
        patch("gateway.proxy.random.uniform", side_effect=[0, 0]),
    ):
        ordered = proxy._order_providers_for_request(providers)

    assert [provider.name for provider in ordered] == ["Alpha", "Beta", "Zero"]


@pytest.mark.django_db
def test_select_providers_skips_recent_model_failure():
    from gateway.models import Provider, ProviderModelHealth

    bad = Provider.objects.create(
        name="Bad",
        provider_type="openai_compatible",
        base_url="https://bad.example.invalid",
        supported_models=["kimi-k2.5"],
        weight=100,
    )
    good = Provider.objects.create(
        name="Good",
        provider_type="openai_compatible",
        base_url="https://good.example.invalid",
        supported_models=["kimi-k2.5"],
        weight=50,
    )
    ProviderModelHealth.objects.create(
        provider=bad,
        model_id="kimi-k2.5",
        is_healthy=False,
        last_check_at=timezone.now(),
        error_message="deployment not found",
    )

    with patch("gateway.proxy._is_provider_over_quota", return_value=False):
        providers = proxy._select_providers("kimi-k2.5")

    assert [provider.id for provider in providers] == [good.id]


@pytest.mark.django_db
def test_select_providers_allows_stale_model_failure_after_recovery_window():
    from gateway.models import Provider, ProviderModelHealth

    stale = Provider.objects.create(
        name="Stale",
        provider_type="openai_compatible",
        base_url="https://stale.example.invalid",
        supported_models=["kimi-k2.5"],
        weight=100,
    )
    ProviderModelHealth.objects.create(
        provider=stale,
        model_id="kimi-k2.5",
        is_healthy=False,
        last_check_at=timezone.now() - timedelta(seconds=120),
        error_message="old failure",
    )

    with patch("gateway.proxy._is_provider_over_quota", return_value=False):
        providers = proxy._select_providers("kimi-k2.5")

    assert [provider.id for provider in providers] == [stale.id]


@pytest.mark.django_db
def test_forced_provider_failure_opens_circuit_immediately():
    from gateway.models import Provider, ProviderHealth
    from gateway.services.health import HealthService

    provider = Provider.objects.create(
        name="Rate Limited",
        provider_type="openai_compatible",
        base_url="https://rate-limit.example.invalid",
        supported_models=["test-model"],
    )

    HealthService.record_failure(str(provider.id), "Rate limited (429)", force_circuit_break=True)

    health = ProviderHealth.objects.get(provider=provider)
    assert health.is_healthy is False
    assert health.status == "unhealthy"
    assert health.consecutive_failures == 5


def test_protocol_url_uses_legacy_config_urls():
    provider = SimpleNamespace(
        openai_url="",
        anthropic_url="",
        base_url="https://example.invalid",
        provider_type="openai_compatible",
        config={
            "openai_url": "https://openai.example.invalid",
            "anthropic_url": "https://anthropic.example.invalid",
        },
    )

    protocol, url = proxy._select_protocol_and_url(provider, "anthropic")

    assert protocol == "anthropic"
    assert url == "https://anthropic.example.invalid/v1/messages"


def test_anthropic_provider_type_prefers_messages_endpoint_for_base_url():
    provider = SimpleNamespace(
        openai_url="",
        anthropic_url="",
        base_url="https://provider.example.invalid",
        provider_type="anthropic",
        config=None,
    )

    protocol, url = proxy._select_protocol_and_url(provider, "anthropic")

    assert protocol == "anthropic"
    assert url == "https://provider.example.invalid/v1/messages"


def test_anthropic_headers_forward_client_identity_hints():
    provider = SimpleNamespace(api_key="provider-key", api_key_header="Authorization")
    key = SimpleNamespace(api_key="pool-key")
    request = SimpleNamespace(
        headers={
            "Authorization": "Bearer platform-key",
            "Host": "api.example.invalid",
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "fine-grained-tool-streaming-2025-05-14",
            "User-Agent": "claude-code/1.0 test",
            "X-Stainless-Lang": "js",
        }
    )

    headers = proxy._build_headers(provider, key, "anthropic", request)

    assert headers["x-api-key"] == "pool-key"
    assert headers["anthropic-version"] == "2023-06-01"
    assert headers["anthropic-beta"] == "fine-grained-tool-streaming-2025-05-14"
    assert headers["User-Agent"] == "claude-code/1.0 test"
    assert headers["X-Stainless-Lang"] == "js"
    assert "Authorization" not in headers
    assert "Host" not in headers


def test_anthropic_headers_keep_default_version_without_client_header():
    provider = SimpleNamespace(api_key="provider-key", api_key_header="Authorization")
    request = SimpleNamespace(headers={})

    headers = proxy._build_headers(provider, provider, "anthropic", request)

    assert headers["x-api-key"] == "provider-key"
    assert headers["anthropic-version"] == "2023-06-01"


def test_normalize_sse_line_adds_space_after_field_separator():
    assert proxy._normalize_sse_line("event:message_start") == "event: message_start"
    assert proxy._normalize_sse_line('data:{"type":"ping"}') == 'data: {"type":"ping"}'
    assert proxy._normalize_sse_line("event: message_start") == "event: message_start"


def test_encode_sse_event_keeps_event_and_data_in_same_block():
    event = proxy._encode_sse_event(["event: message_start", 'data: {"type":"message_start"}'])

    assert event == b'event: message_start\ndata: {"type":"message_start"}\n\n'


def test_sse_event_has_data_detects_payload_field():
    assert proxy._sse_event_has_data(["event: message_start"]) is False
    assert proxy._sse_event_has_data(["event: message_start", 'data: {"type":"message_start"}']) is True


def test_detect_client_app_identifies_workbuddy():
    request = SimpleNamespace(headers={"User-Agent": "WorkBuddy/4.24.1 CLI/2.97.2"})

    assert proxy._detect_client_app(request, "codex") == "workbuddy"


def test_rewrite_openai_sse_for_workbuddy_drops_reasoning_only_chunks():
    assert (
        proxy._rewrite_openai_sse_for_workbuddy(
            [
                'data: {"choices":[{"index":0,"delta":{"reasoning_content":"hidden"},"finish_reason":null}]}',
            ]
        )
        is None
    )


def test_rewrite_openai_sse_for_workbuddy_removes_null_content_and_reasoning():
    rewritten = proxy._rewrite_openai_sse_for_workbuddy(
        [
            'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":null,"reasoning_content":""},"finish_reason":null}]}',
        ]
    )

    payload = json.loads(rewritten[0][5:].strip())
    delta = payload["choices"][0]["delta"]
    assert delta == {"role": "assistant"}


def test_rewrite_anthropic_sse_for_claude_code_drops_thinking_and_reindexes():
    state = {}

    assert (
        proxy._rewrite_anthropic_sse_for_claude_code(
            [
                "event: message_start",
                'data: {"type":"message_start","message":{"content":[]}}',
            ],
            state,
        )
        is not None
    )
    assert (
        proxy._rewrite_anthropic_sse_for_claude_code(
            [
                "event: content_block_start",
                'data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}}',
            ],
            state,
        )
        is None
    )
    assert (
        proxy._rewrite_anthropic_sse_for_claude_code(
            [
                "event: content_block_delta",
                'data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"hidden"}}',
            ],
            state,
        )
        is None
    )

    text_start = proxy._rewrite_anthropic_sse_for_claude_code(
        [
            "event: content_block_start",
            'data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}',
        ],
        state,
    )
    tool_start = proxy._rewrite_anthropic_sse_for_claude_code(
        [
            "event: content_block_start",
            'data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"toolu_1","name":"Glob","input":{}}}',
        ],
        state,
    )

    text_payload = json.loads(text_start[1][5:].strip())
    tool_payload = json.loads(tool_start[1][5:].strip())
    assert text_payload["index"] == 0
    assert tool_payload["index"] == 1


def test_prepare_upstream_body_disables_thinking_for_all_anthropic_providers():
    provider = SimpleNamespace(
        name="百度千帆",
        base_url="",
        openai_url="",
        anthropic_url="https://qianfan.baidubce.com/anthropic/coding",
    )
    body = {"messages": []}

    send_body = proxy._prepare_upstream_body(
        body,
        provider,
        "https://qianfan.baidubce.com/anthropic/coding/v1/messages",
        "anthropic",
        "kimi-k2.5",
    )

    assert send_body["model"] == "kimi-k2.5"
    assert send_body["thinking"] == {"type": "disabled"}


def test_prepare_upstream_body_respects_caller_thinking_choice():
    provider = SimpleNamespace(
        name="联通",
        base_url="",
        openai_url="",
        anthropic_url="https://example.invalid/anthropic",
    )
    body = {"messages": [], "thinking": {"type": "enabled", "budget_tokens": 1024}}

    send_body = proxy._prepare_upstream_body(
        body,
        provider,
        "https://example.invalid/anthropic/v1/messages",
        "anthropic",
        "deepseek-v4-flash",
    )

    assert send_body["thinking"] == {"type": "enabled", "budget_tokens": 1024}


def test_prepare_upstream_body_adds_kimi_reasoning_content_for_tool_history():
    provider = SimpleNamespace(
        name="Moonshot",
        base_url="",
        openai_url="https://api.moonshot.cn/v1/chat/completions",
        anthropic_url="",
    )
    body = {
        "messages": [
            {"role": "user", "content": "make slides"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "ardot-ppt", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "done"},
        ],
        "thinking": {"type": "enabled"},
    }

    send_body = proxy._prepare_upstream_body(
        body,
        provider,
        "https://api.moonshot.cn/v1/chat/completions",
        "openai",
        "Kimi/kimi-k2.5",
    )

    assert send_body["messages"][1]["reasoning_content"] == ""
    assert "reasoning_content" not in body["messages"][1]


def test_prepare_upstream_body_does_not_add_reasoning_content_for_plain_openai():
    provider = SimpleNamespace(
        name="OpenAI",
        base_url="",
        openai_url="https://api.openai.com/v1/chat/completions",
        anthropic_url="",
    )
    body = {
        "messages": [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "tool", "arguments": "{}"},
                    }
                ],
            }
        ]
    }

    send_body = proxy._prepare_upstream_body(
        body,
        provider,
        "https://api.openai.com/v1/chat/completions",
        "openai",
        "gpt-4.1",
    )

    assert "reasoning_content" not in send_body["messages"][0]


def test_detect_client_app_prefers_known_user_agent():
    request = SimpleNamespace(headers={"User-Agent": "claude-code/2.1.140 (sdk-cli)"})

    assert proxy._detect_client_app(request, "claude") == "claude-code"


def test_detect_client_app_uses_beta_hint_for_claude_code():
    request = SimpleNamespace(headers={"anthropic-beta": "fine-grained-tool-streaming-2025-05-14"})

    assert proxy._detect_client_app(request, "claude") == "claude-code"


def test_detect_client_app_uses_claude_cli_user_agent():
    request = SimpleNamespace(headers={"User-Agent": "claude-cli/2.1.140 (external, cli)"})

    assert proxy._detect_client_app(request, "claude") == "claude-code"


def test_detect_client_app_uses_opencode_user_agent():
    request = SimpleNamespace(headers={"User-Agent": "opencode/1.15.10 ai-sdk/provider-utils/4.0.23"})

    assert proxy._detect_client_app(request, "codex") == "opencode"


def test_anthropic_normalize_request_preserves_tool_blocks():
    from gateway.adapters.anthropic_adapter import AnthropicAdapter

    tool_result = {
        "type": "tool_result",
        "tool_use_id": "toolu_123",
        "content": "command output",
    }
    tool_use = {
        "type": "tool_use",
        "id": "toolu_123",
        "name": "Bash",
        "input": {"command": "pwd"},
    }
    body = {
        "messages": [
            {"role": "assistant", "content": [tool_use]},
            {"role": "user", "content": [tool_result]},
        ],
    }

    normalized = AnthropicAdapter.normalize_request(body)

    assert normalized["messages"][0]["content"] == [tool_use]
    assert normalized["messages"][1]["content"] == [tool_result]


def test_anthropic_normalize_request_converts_input_text_blocks():
    from gateway.adapters.anthropic_adapter import AnthropicAdapter

    body = {
        "messages": [
            {"role": "user", "content": [{"type": "input_text", "text": "hello"}]},
        ],
    }

    normalized = AnthropicAdapter.normalize_request(body)

    assert normalized["messages"][0]["content"] == [{"type": "text", "text": "hello"}]


def test_extract_usage_from_sse_accepts_compact_data_field():
    lines = ['data:{"usage":{"input_tokens":3,"output_tokens":5}}']

    input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens = proxy._extract_usage_from_sse(
        lines, "openai"
    )

    assert input_tokens == 3
    assert output_tokens == 5
    assert cache_read_tokens == 0
    assert cache_creation_tokens == 0


def test_sync_model_artifacts_updates_existing_custom_mapping(db):
    from gateway.api.deps import _sync_model_artifacts
    from gateway.models import ModelMapping, Provider

    provider = Provider.objects.create(
        name="OpenRouter",
        provider_type="openai_compatible",
        base_url="https://openrouter.ai/api/v1",
        supported_models=["deepseek-v4-flash"],
    )
    ModelMapping.objects.create(
        provider=provider,
        platform_model="deepseek-v4-flash",
        provider_model="deepseek-v4-flash",
    )

    _sync_model_artifacts(
        provider,
        ["deepseek-v4-flash"],
        {"deepseek-v4-flash": "deepseek/deepseek-v4-flash"},
    )

    mapping = ModelMapping.objects.get(
        provider=provider,
        platform_model="deepseek-v4-flash",
    )
    assert mapping.provider_model == "deepseek/deepseek-v4-flash"
    assert mapping.is_active is True
