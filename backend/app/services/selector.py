"""Selector module."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from app.models.provider import Provider
    from app.services.model_mapping_service import ModelMappingService


class ProviderSelector:
    """ProviderSelector implementation."""

    def __init__(self, providers: list["Provider"]):
        self._providers = providers

    def select(
        self,
        model: Optional[str] = None,
        app_type: Optional[str] = None,
        exclude: Optional[set[str]] = None,
        mapping_svc: Optional["ModelMappingService"] = None,
    ) -> list["Provider"]:
        """select helper."""
        candidates = []
        exclude = exclude or set()
        model_lower = model.lower() if model else None

        for p in self._providers:
            if p.id in exclude:
                continue
            if app_type and p.app_type and p.app_type != app_type:
                continue
            if model and p.supported_models:
                supported_lower = [m.lower() for m in p.supported_models]
                default_lower = (p.default_model or "").lower()
                # Internal implementation note.
                matched = model_lower in supported_lower or model_lower == default_lower
                # Internal implementation note.
                if not matched and mapping_svc is not None:
                    matched = mapping_svc.has_mapping(model, p.id)
                if not matched:
                    continue
            candidates.append(p)

        return candidates

    def get_by_id(self, provider_id: str) -> Optional["Provider"]:
        """get by id helper."""
        for p in self._providers:
            if p.id == provider_id:
                return p
        return None


class WeightedProviderSelector(ProviderSelector):
    """WeightedProviderSelector implementation."""

    def __init__(self, providers: list["Provider"]):
        super().__init__(providers)
        self._weights = {p.id: getattr(p, "weight", 100) for p in providers}

    def select_weighted(self, candidates: list["Provider"]) -> Optional["Provider"]:
        """select weighted helper."""
        if not candidates:
            return None

        import random

        weights = [self._weights.get(p.id, 100) for p in candidates]
        total = sum(weights)
        if total == 0:
            return random.choice(candidates)

        r = random.uniform(0, total)
        current = 0
        for i, p in enumerate(candidates):
            current += weights[i]
            if r <= current:
                return p
        return candidates[-1]
