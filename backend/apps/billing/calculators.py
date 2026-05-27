import logging
import time
from decimal import ROUND_HALF_UP, Decimal

from apps.products.models import ModelPricing
from gateway.services.redis_client import safe_delete, safe_get_json, safe_set_json

logger = logging.getLogger(__name__)


class CostService:
    REDIS_TTL_SECONDS = 300
    LOCAL_TTL_SECONDS = 60
    NULL_SENTINEL_TTL_SECONDS = 60
    _cache: dict[str, tuple[float, dict]] = {}

    @classmethod
    def _serialize_pricing(cls, p) -> dict:
        return {
            "input": str(p.input_cost_per_million),
            "output": str(p.output_cost_per_million),
            "cache_read": str(p.cache_read_cost_per_million),
            "cache_creation": str(p.cache_creation_cost_per_million),
            "fixed_request": str(p.fixed_request_cost_usd),
            "usd_cny_rate": str(p.usd_cny_rate),
            "cost_buffer": str(p.cost_buffer),
            "markup": str(p.markup),
            "credits_per_cny": str(p.credits_per_cny),
            "min_charge_credits": str(p.min_charge_credits),
            "request_quota_supported": "1" if p.request_quota_supported else "",
        }

    @classmethod
    def _redis_key(cls, model: str) -> str:
        return f"gateway:pricing:{model.lower()}"

    @classmethod
    def reload(cls):
        cls._cache.clear()
        expires_at = time.monotonic() + cls.LOCAL_TTL_SECONDS
        for p in ModelPricing.objects.filter(is_active=True):
            cls._cache[p.model_id.lower()] = (expires_at, cls._serialize_pricing(p))

    @classmethod
    def invalidate(cls, model: str):
        model_lower = model.lower()
        cls._cache.pop(model_lower, None)
        safe_delete(cls._redis_key(model_lower))

    @classmethod
    def _get_pricing(cls, model: str) -> dict:
        model_lower = model.lower()
        cached = cls._cache.get(model_lower)
        if cached is not None:
            expires_at, cached_data = cached
            if expires_at > time.monotonic():
                return cached_data
            cls._cache.pop(model_lower, None)

        redis_data = safe_get_json(cls._redis_key(model_lower))
        if redis_data is not None:
            if not redis_data:
                return {}
            cls._cache[model_lower] = (time.monotonic() + cls.LOCAL_TTL_SECONDS, redis_data)
            return redis_data

        try:
            p = ModelPricing.objects.only(
                "input_cost_per_million",
                "output_cost_per_million",
                "cache_read_cost_per_million",
                "cache_creation_cost_per_million",
                "fixed_request_cost_usd",
                "usd_cny_rate",
                "cost_buffer",
                "markup",
                "credits_per_cny",
                "min_charge_credits",
                "request_quota_supported",
            ).get(model_id__iexact=model_lower, is_active=True)
            data = cls._serialize_pricing(p)
        except ModelPricing.DoesNotExist:
            data = {}
            safe_set_json(cls._redis_key(model_lower), {}, ex=cls.NULL_SENTINEL_TTL_SECONDS)

        if data:
            safe_set_json(cls._redis_key(model_lower), data, ex=cls.REDIS_TTL_SECONDS)
        cls._cache[model_lower] = (time.monotonic() + cls.LOCAL_TTL_SECONDS, data)
        return data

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
        if multiplier <= 0:
            logger.warning("Invalid cost multiplier %.4f for model %s, defaulting to 1.0", float(multiplier), model)
            multiplier = Decimal("1.0")
        pricing = cls._get_pricing(model)
        input_cost = Decimal(str(pricing.get("input", 0))) * input_tokens / 1_000_000
        output_cost = Decimal(str(pricing.get("output", 0))) * output_tokens / 1_000_000
        cache_read_cost = Decimal(str(pricing.get("cache_read", 0))) * cache_read_tokens / 1_000_000
        cache_creation_cost = Decimal(str(pricing.get("cache_creation", 0))) * cache_creation_tokens / 1_000_000
        fixed_request_cost = Decimal(str(pricing.get("fixed_request", 0)))
        total = (input_cost + output_cost + cache_read_cost + cache_creation_cost + fixed_request_cost) * multiplier

        credits = cls.calculate_credits_from_usd(model, total)
        return {
            "input_cost_usd": input_cost,
            "output_cost_usd": output_cost,
            "cache_read_cost_usd": cache_read_cost,
            "cache_creation_cost_usd": cache_creation_cost,
            "total_cost_usd": total,
            "charged_credits": credits,
            "request_quota_supported": bool(pricing.get("request_quota_supported", True)),
        }

    @classmethod
    def calculate_credits_from_usd(cls, model: str, cost_usd: Decimal) -> Decimal:
        pricing = cls._get_pricing(model)
        usd_cny_rate = Decimal(str(pricing.get("usd_cny_rate", Decimal("7.2"))))
        cost_buffer = Decimal(str(pricing.get("cost_buffer", Decimal("1.2"))))
        markup = Decimal(str(pricing.get("markup", Decimal("2.0"))))
        credits_per_cny = Decimal(str(pricing.get("credits_per_cny", Decimal("100"))))
        min_charge = Decimal(str(pricing.get("min_charge_credits", Decimal("0.01"))))

        credits = cost_usd * usd_cny_rate * cost_buffer * markup * credits_per_cny
        if cost_usd > 0 and credits < min_charge:
            credits = min_charge
        return credits.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)

    @classmethod
    def calculate_revenue_usd_from_credits(cls, model: str, credits: Decimal) -> Decimal:
        if credits <= 0:
            return Decimal("0")
        pricing = cls._get_pricing(model)
        usd_cny_rate = Decimal(str(pricing.get("usd_cny_rate", Decimal("7.2"))))
        cost_buffer = Decimal(str(pricing.get("cost_buffer", Decimal("1.2"))))
        markup = Decimal(str(pricing.get("markup", Decimal("2.0"))))
        credits_per_cny = Decimal(str(pricing.get("credits_per_cny", Decimal("100"))))
        denominator = usd_cny_rate * cost_buffer * markup * credits_per_cny
        if denominator <= 0:
            return Decimal("0")
        return (credits / denominator).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
