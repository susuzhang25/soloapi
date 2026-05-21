from typing import Optional
from decimal import Decimal
from gateway.models import ModelPricing


class CostService:
    _cache: dict[str, dict] = {}
    _loaded = False

    @classmethod
    def reload(cls):
        cls._cache.clear()
        for p in ModelPricing.objects.filter(is_active=True):
            cls._cache[p.model_id.lower()] = {
                "input": p.input_cost_per_million,
                "output": p.output_cost_per_million,
                "cache_read": p.cache_read_cost_per_million,
                "cache_creation": p.cache_creation_cost_per_million,
            }
        cls._loaded = True

    @classmethod
    def calculate(
        cls,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_creation_tokens: int = 0,
        multiplier: Decimal = Decimal("1.0"),
    ) -> dict:
        if not cls._loaded:
            cls.reload()
        pricing = cls._cache.get(model.lower(), {})
        input_cost = Decimal(str(pricing.get("input", 0))) * input_tokens / 1_000_000
        output_cost = Decimal(str(pricing.get("output", 0))) * output_tokens / 1_000_000
        cache_read_cost = Decimal(str(pricing.get("cache_read", 0))) * cache_read_tokens / 1_000_000
        cache_creation_cost = Decimal(str(pricing.get("cache_creation", 0))) * cache_creation_tokens / 1_000_000
        total = (input_cost + output_cost + cache_read_cost + cache_creation_cost) * multiplier
        return {
            "input_cost_usd": input_cost,
            "output_cost_usd": output_cost,
            "cache_read_cost_usd": cache_read_cost,
            "cache_creation_cost_usd": cache_creation_cost,
            "total_cost_usd": total,
        }
