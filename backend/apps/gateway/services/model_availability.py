from __future__ import annotations

from apps.products.models import ModelPricing


class ModelAvailabilityService:
    @classmethod
    def enabled_model_ids(cls) -> set[str]:
        return {
            model_id.lower()
            for model_id in ModelPricing.objects.filter(is_active=True).values_list("model_id", flat=True)
        }

    @classmethod
    def is_enabled(cls, model: str) -> bool:
        model_id = (model or "").strip()
        if not model_id:
            return False
        return ModelPricing.objects.filter(model_id__iexact=model_id, is_active=True).exists()

    @classmethod
    def first_disabled(cls, models: list[str]) -> str:
        seen: set[str] = set()
        for model in models:
            model_id = (model or "").strip()
            key = model_id.lower()
            if not model_id or key in seen:
                continue
            seen.add(key)
            if not cls.is_enabled(model_id):
                return model_id
        return ""
