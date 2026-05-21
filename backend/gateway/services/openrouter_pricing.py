"""OpenRouter pricing sync service.

Fetches model pricing from OpenRouter API for market-price lookups.

OpenRouter API: https://openrouter.ai/api/v1/models
"""
from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Any

import httpx

logger = logging.getLogger(__name__)

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/models"


class OpenRouterPricingClient:
    """HTTP client for OpenRouter pricing API."""

    def __init__(self, api_key: str | None = None, timeout: int = 30, trust_env: bool = False):
        self.api_key = api_key
        self.timeout = timeout
        self.trust_env = trust_env
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        self._client = httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(self.timeout),
            follow_redirects=True,
            trust_env=self.trust_env,
        )
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def fetch_models(self) -> list[dict[str, Any]]:
        """Fetch all models with pricing from OpenRouter."""
        if not self._client:
            raise RuntimeError("Client not initialized. Use async context manager.")

        response = await self._client.get(OPENROUTER_API_URL)
        response.raise_for_status()
        data = response.json()

        # OpenRouter returns { "data": [ { "id": "...", "pricing": {...} }, ... ] }
        return data.get("data", [])


class OpenRouterPricingSync:
    """Helpers for OpenRouter market-price lookups."""

    def __init__(self, client: OpenRouterPricingClient | None = None):
        self.client = client

    @staticmethod
    def _normalize_model_name(model_id: str) -> str:
        suffix = model_id.split("/", 1)[-1].strip().lower()
        suffix = re.sub(r"[:\s]+", "-", suffix)
        return suffix

    @staticmethod
    def _match_score(local_model_id: str, transformed: dict[str, Any]) -> int:
        local = OpenRouterPricingSync._normalize_model_name(local_model_id)
        source_model_id = transformed["source_model_id"]
        normalized = transformed["normalized_name"]

        if source_model_id == local_model_id.lower().strip():
            return 120
        if normalized == local:
            return 100
        if source_model_id.endswith(f"/{local}"):
            return 95
        if normalized.startswith(local) or local.startswith(normalized):
            return 70
        if local in normalized or normalized in local:
            return 50

        local_tokens = {token for token in re.split(r"[-_/.:]+", local) if token}
        normalized_tokens = {token for token in re.split(r"[-_/.:]+", normalized) if token}
        if not local_tokens or not normalized_tokens:
            return 0
        overlap = len(local_tokens & normalized_tokens)
        if overlap == 0:
            return 0
        return min(40, overlap * 10)

    @staticmethod
    def _pricing_to_decimal(value: Any) -> Decimal:
        """Convert OpenRouter pricing string/number to Decimal."""
        if value is None or value == "":
            return Decimal("0")
        try:
            return Decimal(str(value))
        except (TypeError, ValueError):
            return Decimal("0")

    @staticmethod
    def _per_token_to_per_million(price_per_token: Decimal) -> Decimal:
        """Convert price per token to price per million tokens."""
        return price_per_token * Decimal("1000000")

    def transform_model(self, model_data: dict[str, Any]) -> dict[str, Any] | None:
        """Transform OpenRouter model data to ModelPricing fields.

        OpenRouter pricing format:
        {
            "id": "anthropic/claude-3.5-sonnet",
            "name": "Anthropic: Claude 3.5 Sonnet",
            "pricing": {
                "prompt": 0.000003,        # $ per input token
                "completion": 0.000015,    # $ per output token
                "image": 0.0048,           # $ per image (if applicable)
                "request": 0               # $ per request (if applicable)
            },
            "context_length": 200000,
            "top_provider": {...}
        }
        """
        model_id = model_data.get("id")
        if not model_id:
            return None

        pricing = model_data.get("pricing", {})

        # OpenRouter gives per-token prices, we store per-million
        prompt_price = self._pricing_to_decimal(pricing.get("prompt"))
        completion_price = self._pricing_to_decimal(pricing.get("completion"))

        return {
            "source_model_id": model_id.lower().strip(),
            "normalized_name": self._normalize_model_name(model_id),
            "display_name": model_data.get("name", model_id),
            "input_cost_per_million": self._per_token_to_per_million(prompt_price),
            "output_cost_per_million": self._per_token_to_per_million(completion_price),
            # OpenRouter doesn't have separate cache pricing in the basic API
            # Some models might have it in top_provider or other fields
            "cache_read_cost_per_million": Decimal("0"),
            "cache_creation_cost_per_million": Decimal("0"),
            "context_length": model_data.get("context_length"),
            "max_output_tokens": model_data.get("top_provider", {}).get("max_completion_tokens")
                              or model_data.get("max_output_tokens"),
            "supports_streaming": True,  # Most OpenRouter models support streaming
            "supports_vision": "vision" in str(model_data.get("architecture", {}).get("modality", "")).lower()
                              or any(x in model_id.lower() for x in ["vision", "claude-3", "gpt-4o"]),
            "supports_function_calling": "tools" in model_data.get("architecture", {}).get("features", []),
            "supports_json_mode": True,  # Most modern models support JSON mode
            "is_active": True,
        }

    async def preview_all(self, provider_filter: str | None = None) -> dict[str, Any]:
        """Fetch all OpenRouter market prices for preview."""
        details: list[dict[str, Any]] = []
        client = self.client or OpenRouterPricingClient()
        async with client:
            models = await client.fetch_models()
            fetched = len(models)

            for model_data in models:
                model_id = model_data.get("id", "")
                if provider_filter and not model_id.lower().startswith(provider_filter.lower()):
                    continue
                transformed = self.transform_model(model_data)
                if transformed:
                    details.append(transformed)

        return {"fetched": fetched, "details": details}

    async def find_matches(
        self,
        local_model_id: str,
        provider_filter: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Find the closest OpenRouter market-price matches for a local model name."""
        client = self.client or OpenRouterPricingClient()
        async with client:
            models = await client.fetch_models()
        matches: list[dict[str, Any]] = []
        for model_data in models:
            model_id = model_data.get("id", "")
            if provider_filter and not model_id.lower().startswith(provider_filter.lower()):
                continue
            transformed = self.transform_model(model_data)
            if not transformed:
                continue
            score = self._match_score(local_model_id, transformed)
            if score <= 0:
                continue
            matches.append({**transformed, "score": score})

        matches.sort(
            key=lambda item: (
                -item["score"],
                len(item["normalized_name"]),
                item["source_model_id"],
            )
        )
        return matches[:limit]
