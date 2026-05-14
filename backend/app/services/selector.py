"""
Provider 选择器 - 纯选择逻辑

职责：根据模型、app_type、健康状态选择候选 Provider
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from app.models.provider import Provider
    from app.services.model_mapping_service import ModelMappingService


class ProviderSelector:
    """
    Provider 选择器 - 纯选择逻辑，无状态

    输入：model, app_type, exclude_set
    输出：按优先级排序的候选 Provider 列表
    """

    def __init__(self, providers: list["Provider"]):
        self._providers = providers

    def select(
        self,
        model: Optional[str] = None,
        app_type: Optional[str] = None,
        exclude: Optional[set[str]] = None,
        mapping_svc: Optional["ModelMappingService"] = None,
    ) -> list["Provider"]:
        """
        选择符合条件的候选 Provider

        匹配规则（优先级递减）：
        1. supported_models 大小写不敏感包含 model
        2. default_model 大小写不敏感等于 model
        3. model_mappings 表中存在该 (model, provider_id) 的显式映射
        """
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
                # 大小写不敏感匹配 supported_models / default_model
                matched = model_lower in supported_lower or model_lower == default_lower
                # 或者 model_mappings 表中有显式映射
                if not matched and mapping_svc is not None:
                    matched = mapping_svc.has_mapping(model, p.id)
                if not matched:
                    continue
            candidates.append(p)

        return candidates

    def get_by_id(self, provider_id: str) -> Optional["Provider"]:
        """根据 ID 获取 Provider"""
        for p in self._providers:
            if p.id == provider_id:
                return p
        return None


class WeightedProviderSelector(ProviderSelector):
    """
    加权 Provider 选择器

    支持基于权重的随机选择（负载均衡）
    """

    def __init__(self, providers: list["Provider"]):
        super().__init__(providers)
        self._weights = {p.id: getattr(p, "weight", 100) for p in providers}

    def select_weighted(self, candidates: list["Provider"]) -> Optional["Provider"]:
        """基于权重的随机选择"""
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
