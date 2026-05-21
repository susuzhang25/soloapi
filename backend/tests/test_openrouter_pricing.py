from decimal import Decimal

from gateway.services.openrouter_pricing import OpenRouterPricingClient, OpenRouterPricingSync


class _FakeClient:
    def __init__(self, models):
        self._models = models

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def fetch_models(self):
        return list(self._models)


def test_openrouter_client_disables_env_proxies_by_default():
    client = OpenRouterPricingClient()
    assert client.trust_env is False


def test_transform_model_converts_per_token_to_per_million():
    sync = OpenRouterPricingSync()
    transformed = sync.transform_model(
        {
            "id": "anthropic/claude-3.5-sonnet",
            "name": "Claude 3.5 Sonnet",
            "pricing": {
                "prompt": "0.000003",
                "completion": "0.000015",
            },
            "context_length": 200000,
            "top_provider": {"max_completion_tokens": 8192},
            "architecture": {"modality": "text", "features": ["tools"]},
        }
    )

    assert transformed is not None
    assert transformed["source_model_id"] == "anthropic/claude-3.5-sonnet"
    assert transformed["normalized_name"] == "claude-3.5-sonnet"
    assert transformed["input_cost_per_million"] == Decimal("3.000000")
    assert transformed["output_cost_per_million"] == Decimal("15.000000")
    assert transformed["cache_read_cost_per_million"] == Decimal("0")
    assert transformed["supports_function_calling"] is True


async def test_find_matches_prefers_exact_suffix_match():
    sync = OpenRouterPricingSync(
        _FakeClient(
            [
                {"id": "moonshotai/kimi-k2.5", "name": "Kimi K2.5", "pricing": {"prompt": "0.0000006", "completion": "0.000003"}},
                {"id": "moonshotai/kimi-k2", "name": "Kimi K2", "pricing": {"prompt": "0.0000004", "completion": "0.000002"}},
                {"id": "other/k2.5-preview", "name": "K2.5 Preview", "pricing": {"prompt": "0.0000009", "completion": "0.000004"}},
            ]
        )
    )

    matches = await sync.find_matches("kimi-k2.5")

    assert matches[0]["source_model_id"] == "moonshotai/kimi-k2.5"
    assert matches[0]["score"] >= matches[1]["score"]


async def test_preview_all_filters_by_provider_prefix():
    sync = OpenRouterPricingSync(
        _FakeClient(
            [
                {"id": "anthropic/claude-3.5-sonnet", "name": "Claude 3.5 Sonnet", "pricing": {"prompt": "0.000003", "completion": "0.000015"}},
                {"id": "openai/gpt-4o", "name": "GPT-4o", "pricing": {"prompt": "0.0000025", "completion": "0.00001"}},
            ]
        )
    )

    preview = await sync.preview_all(provider_filter="anthropic")

    assert preview["fetched"] == 2
    assert len(preview["details"]) == 1
    assert preview["details"][0]["source_model_id"] == "anthropic/claude-3.5-sonnet"
