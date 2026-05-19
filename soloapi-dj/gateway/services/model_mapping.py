from typing import Optional
from gateway.models import Provider, ModelMapping


class ModelMappingService:
    _cache: dict[tuple[str, str], str] = {}
    _loaded = False

    @classmethod
    def reload(cls):
        cls._cache.clear()
        for m in ModelMapping.objects.select_related("provider").filter(is_active=True):
            cls._cache[(m.platform_model, str(m.provider_id))] = m.provider_model
        cls._loaded = True

    @classmethod
    def resolve(cls, platform_model: str, provider_id: str) -> str:
        if not cls._loaded:
            cls.reload()
        return cls._cache.get((platform_model, provider_id), platform_model)
