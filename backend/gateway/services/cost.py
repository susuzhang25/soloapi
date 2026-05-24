from decimal import Decimal, ROUND_HALF_UP, ROUND_UP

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
                "fixed_request": p.fixed_request_cost_usd,
                "usd_cny_rate": p.usd_cny_rate,
                "cost_buffer": p.cost_buffer,
                "markup": p.markup,
                "credits_per_cny": p.credits_per_cny,
                "min_charge_credits": p.min_charge_credits,
                "request_quota_supported": p.request_quota_supported,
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
        if not cls._loaded:
            cls.reload()
        pricing = cls._cache.get(model.lower(), {})
        usd_cny_rate = Decimal(str(pricing.get("usd_cny_rate", Decimal("7.2"))))
        cost_buffer = Decimal(str(pricing.get("cost_buffer", Decimal("1.2"))))
        markup = Decimal(str(pricing.get("markup", Decimal("2.0"))))
        credits_per_cny = Decimal(str(pricing.get("credits_per_cny", Decimal("100"))))
        min_charge = Decimal(str(pricing.get("min_charge_credits", Decimal("0.01"))))

        credits = cost_usd * usd_cny_rate * cost_buffer * markup * credits_per_cny
        if cost_usd > 0 and credits < min_charge:
            credits = min_charge
        return credits.quantize(Decimal("0.000001"), rounding=ROUND_UP)

    @classmethod
    def calculate_revenue_usd_from_credits(cls, model: str, credits: Decimal) -> Decimal:
        if not cls._loaded:
            cls.reload()
        if credits <= 0:
            return Decimal("0")
        pricing = cls._cache.get(model.lower(), {})
        usd_cny_rate = Decimal(str(pricing.get("usd_cny_rate", Decimal("7.2"))))
        credits_per_cny = Decimal(str(pricing.get("credits_per_cny", Decimal("100"))))
        denominator = usd_cny_rate * credits_per_cny
        if denominator <= 0:
            return Decimal("0")
        return (credits / denominator).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
