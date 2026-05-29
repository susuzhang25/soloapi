from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from gateway.models import Provider, ProviderModelHealth, VirtualModel, VirtualModelCandidate
from gateway.services.gateway_config import GatewayConfigService
from gateway.services.health import HealthService
from gateway.services.quota_state import QuotaStateService

from apps.products.models import ModelPricing


@dataclass
class ModelRouteDecision:
    requested_model: str
    route_model: str
    billing_model: str
    provider_id: str = ""
    virtual_model_id: str = ""
    routing_mode: str = ""
    routing_metadata: dict = field(default_factory=dict)

    @property
    def is_virtual(self) -> bool:
        return bool(self.virtual_model_id)


@dataclass
class _CandidateScore:
    candidate: VirtualModelCandidate
    available_providers: list[Provider]
    quality_score: float
    speed_score: float
    reliability_score: float
    cost_score: float
    final_score: float = 0.0


class ModelRouteError(Exception):
    def __init__(self, error_type: str, message: str, status_code: int = 503):
        super().__init__(message)
        self.error_type = error_type
        self.message = message
        self.status_code = status_code


class ModelRouterService:
    DEFAULT_AUTO_WEIGHTS = {
        "quality_weight": 0.40,
        "speed_weight": 0.30,
        "reliability_weight": 0.20,
        "cost_weight": 0.10,
        "exploration_rate": 0.0,
        "top_k": 3,
    }

    @classmethod
    def resolve(cls, model: str, *, body: dict | None = None, protocol: str = "") -> ModelRouteDecision:
        return cls.resolve_attempts(model, body=body, protocol=protocol)[0]

    @classmethod
    def resolve_attempts(cls, model: str, *, body: dict | None = None, protocol: str = "") -> list[ModelRouteDecision]:
        requested_model = (model or "").strip()
        normalized_model = requested_model.lower()
        if not normalized_model:
            return [
                ModelRouteDecision(
                    requested_model=requested_model,
                    route_model=requested_model,
                    billing_model=requested_model,
                )
            ]

        virtual_model = (
            VirtualModel.objects.filter(model_id__iexact=normalized_model, is_active=True)
            .prefetch_related("candidates__provider")
            .first()
        )
        if virtual_model is None:
            return [
                ModelRouteDecision(
                    requested_model=requested_model,
                    route_model=requested_model,
                    billing_model=requested_model,
                )
            ]

        candidates = [
            candidate
            for candidate in virtual_model.candidates.all()
            if candidate.is_active and candidate.target_model and candidate.target_model != virtual_model.model_id
        ]
        if not candidates:
            raise ModelRouteError(
                "virtual_model_unavailable",
                f"No active candidates configured for virtual model: {virtual_model.model_id}",
            )

        scored = cls._score_candidates(virtual_model, candidates, body or {}, protocol=protocol)
        if not scored:
            raise ModelRouteError(
                "virtual_model_unavailable",
                f"No available candidate for virtual model: {virtual_model.model_id}",
            )

        if virtual_model.mode == "random":
            ordered = cls._weighted_order(scored)
        elif virtual_model.mode == "auto":
            ordered = cls._auto_order(virtual_model, scored)
        else:
            raise ModelRouteError(
                "invalid_virtual_model",
                f"Unsupported routing mode for virtual model: {virtual_model.mode}",
                status_code=500,
            )

        return [cls._route_decision(virtual_model, selected, len(scored)) for selected in ordered]

    @classmethod
    def _route_decision(
        cls,
        virtual_model: VirtualModel,
        selected: _CandidateScore,
        candidate_count: int,
    ) -> ModelRouteDecision:
        candidate = selected.candidate
        billing_model = (
            candidate.target_model if virtual_model.pricing_policy == "selected_model" else virtual_model.model_id
        )
        provider_id = str(candidate.provider_id) if candidate.provider_id else ""
        metadata = {
            "target_model": candidate.target_model,
            "candidate_id": str(candidate.id),
            "provider_id": provider_id,
            "quality_score": round(selected.quality_score, 4),
            "speed_score": round(selected.speed_score, 4),
            "reliability_score": round(selected.reliability_score, 4),
            "cost_score": round(selected.cost_score, 4),
            "final_score": round(selected.final_score, 4),
            "candidate_count": candidate_count,
        }
        return ModelRouteDecision(
            requested_model=virtual_model.model_id,
            route_model=candidate.target_model,
            billing_model=billing_model,
            provider_id=provider_id,
            virtual_model_id=str(virtual_model.id),
            routing_mode=virtual_model.mode,
            routing_metadata=metadata,
        )

    @classmethod
    def _score_candidates(
        cls,
        virtual_model: VirtualModel,
        candidates: list[VirtualModelCandidate],
        body: dict,
        *,
        protocol: str = "",
    ) -> list[_CandidateScore]:
        target_models = {candidate.target_model.lower() for candidate in candidates}
        pricing_map = {
            pricing.model_id.lower(): pricing
            for pricing in ModelPricing.objects.filter(model_id__in=target_models, is_active=True)
        }
        required = cls._request_requirements(body)
        metrics: list[_CandidateScore] = []
        raw_costs: list[Decimal] = []
        raw_latencies: list[int] = []

        for candidate in candidates:
            pricing = pricing_map.get(candidate.target_model.lower())
            if pricing is None:
                continue
            if not cls._candidate_supports_request(candidate, pricing, required):
                continue
            providers = cls._available_providers(candidate)
            if not providers:
                continue

            latency = cls._best_latency(candidate.target_model, providers)
            if latency:
                raw_latencies.append(latency)
            cost = cls._cost_proxy(pricing)
            if cost > 0:
                raw_costs.append(cost)

            metrics.append(
                _CandidateScore(
                    candidate=candidate,
                    available_providers=providers,
                    quality_score=cls._quality_score(candidate),
                    speed_score=float(latency or 0),
                    reliability_score=cls._best_reliability(providers),
                    cost_score=float(cost),
                )
            )

        min_latency = min(raw_latencies) if raw_latencies else None
        min_cost = min(raw_costs) if raw_costs else None
        weights = cls._auto_weights(virtual_model)

        for metric in metrics:
            latency = metric.speed_score
            cost = Decimal(str(metric.cost_score))
            metric.speed_score = cls._normalized_speed(latency, min_latency)
            metric.cost_score = cls._normalized_cost(cost, min_cost)
            metric.final_score = (
                metric.quality_score * weights["quality_weight"]
                + metric.speed_score * weights["speed_weight"]
                + metric.reliability_score * weights["reliability_weight"]
                + metric.cost_score * weights["cost_weight"]
            )

        return metrics

    @classmethod
    def _weighted_pick(cls, scored: list[_CandidateScore]) -> _CandidateScore:
        weighted = [item for item in scored if int(item.candidate.weight or 0) > 0]
        if not weighted:
            return sorted(scored, key=lambda item: item.candidate.sort_order)[0]

        total_weight = sum(max(0, int(item.candidate.weight or 0)) for item in weighted)
        pick = random.uniform(0, total_weight)
        cumulative = 0.0
        for item in weighted:
            cumulative += max(0, int(item.candidate.weight or 0))
            if pick <= cumulative:
                return item
        return weighted[-1]

    @classmethod
    def _weighted_order(cls, scored: list[_CandidateScore]) -> list[_CandidateScore]:
        remaining = list(scored)
        ordered: list[_CandidateScore] = []
        while remaining:
            selected = cls._weighted_pick(remaining)
            ordered.append(selected)
            remaining.remove(selected)
        return ordered

    @classmethod
    def _auto_pick(cls, virtual_model: VirtualModel, scored: list[_CandidateScore]) -> _CandidateScore:
        return cls._auto_order(virtual_model, scored)[0]

    @classmethod
    def _auto_order(cls, virtual_model: VirtualModel, scored: list[_CandidateScore]) -> list[_CandidateScore]:
        weights = cls._auto_weights(virtual_model)
        ordered = sorted(
            scored,
            key=lambda item: (
                -item.final_score,
                -int(item.candidate.weight or 0),
                item.candidate.sort_order,
                item.candidate.target_model,
            ),
        )
        exploration_rate = max(0.0, min(1.0, float(weights["exploration_rate"])))
        if exploration_rate > 0 and random.random() < exploration_rate:
            top_k = max(1, int(weights["top_k"]))
            selected = cls._weighted_pick(ordered[:top_k])
            return [selected] + [item for item in ordered if item is not selected]
        return ordered

    @classmethod
    def _auto_weights(cls, virtual_model: VirtualModel) -> dict[str, float]:
        config = virtual_model.config or {}
        weights = dict(cls.DEFAULT_AUTO_WEIGHTS)
        for key in weights:
            if key in config:
                try:
                    weights[key] = float(config[key])
                except (TypeError, ValueError):
                    pass

        score_total = (
            weights["quality_weight"] + weights["speed_weight"] + weights["reliability_weight"] + weights["cost_weight"]
        )
        if score_total <= 0:
            return dict(cls.DEFAULT_AUTO_WEIGHTS)
        for key in ("quality_weight", "speed_weight", "reliability_weight", "cost_weight"):
            weights[key] = weights[key] / score_total
        return weights

    @classmethod
    def _request_requirements(cls, body: dict) -> dict:
        return {
            "needs_vision": cls._contains_vision(body),
            "needs_tools": bool(body.get("tools") or body.get("functions")),
            "needs_json": cls._needs_json_mode(body),
            "estimated_tokens": cls._estimate_tokens(body),
        }

    @classmethod
    def _candidate_supports_request(
        cls,
        candidate: VirtualModelCandidate,
        pricing: ModelPricing | None,
        required: dict,
    ) -> bool:
        context_length = candidate.min_context_length
        if context_length is None and pricing is not None:
            context_length = pricing.context_length
        if context_length and required["estimated_tokens"] > context_length:
            return False

        if required["needs_vision"] and not cls._capability(candidate, pricing, "supports_vision"):
            return False
        if required["needs_tools"] and not cls._tool_capability(candidate):
            return False
        return not (required["needs_json"] and not cls._capability(candidate, pricing, "supports_json_mode"))

    @classmethod
    def _tool_capability(cls, candidate: VirtualModelCandidate) -> bool:
        value = candidate.supports_function_calling
        if value is not None:
            return bool(value)
        return True

    @classmethod
    def _capability(
        cls,
        candidate: VirtualModelCandidate,
        pricing: ModelPricing | None,
        field_name: str,
    ) -> bool:
        value = getattr(candidate, field_name)
        if value is not None:
            return bool(value)
        if pricing is None:
            return False
        return bool(getattr(pricing, field_name))

    @classmethod
    def _contains_vision(cls, value) -> bool:
        if isinstance(value, dict):
            block_type = str(value.get("type", "")).lower()
            if block_type in {"image_url", "input_image", "image"}:
                return True
            if "image_url" in value:
                return True
            return any(cls._contains_vision(v) for v in value.values())
        if isinstance(value, list):
            return any(cls._contains_vision(item) for item in value)
        return False

    @classmethod
    def _needs_json_mode(cls, body: dict) -> bool:
        response_format = body.get("response_format")
        if isinstance(response_format, dict):
            fmt = str(response_format.get("type", "")).lower()
            return fmt in {"json_object", "json_schema"}
        return False

    @classmethod
    def _estimate_tokens(cls, body: dict) -> int:
        try:
            text = json.dumps(body, ensure_ascii=False, default=str)
        except TypeError:
            text = str(body)
        cjk_count = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
        non_cjk_count = max(len(text) - cjk_count, 0)
        return max(1, cjk_count + (non_cjk_count + 3) // 4)

    @classmethod
    def _available_providers(cls, candidate: VirtualModelCandidate) -> list[Provider]:
        recovery_timeout = int(GatewayConfigService.get("cb_recovery_timeout", 60))
        target_model = candidate.target_model

        if candidate.provider_id:
            providers = [candidate.provider] if candidate.provider else []
        else:
            providers = list(
                Provider.objects.filter(is_enabled=True)
                .select_related("health")
                .order_by("-weight", "sort_index", "name")
            )
            explicit = [provider for provider in providers if target_model in (provider.supported_models or [])]
            providers = explicit or [provider for provider in providers if not (provider.supported_models or [])]

        available = []
        for provider in providers:
            if provider is None or not provider.is_enabled:
                continue
            supported_models = provider.supported_models or []
            if candidate.provider_id and supported_models and target_model not in supported_models:
                continue
            if not HealthService.should_try_provider(provider, recovery_timeout):
                continue
            if QuotaStateService.is_over_quota(provider):
                continue
            if cls._has_recent_model_failure(provider, target_model, recovery_timeout):
                continue
            available.append(provider)
        return available

    @classmethod
    def _has_recent_model_failure(cls, provider: Provider, model: str, recovery_timeout: int) -> bool:
        cutoff = timezone.now() - timedelta(seconds=recovery_timeout)
        return ProviderModelHealth.objects.filter(
            provider_id=provider.id,
            model_id=model,
            is_healthy=False,
            last_check_at__gte=cutoff,
        ).exists()

    @classmethod
    def _best_latency(cls, model: str, providers: list[Provider]) -> int | None:
        provider_ids = [provider.id for provider in providers]
        latency = (
            ProviderModelHealth.objects.filter(
                provider_id__in=provider_ids,
                model_id=model,
                is_healthy=True,
                latency_ms__isnull=False,
            )
            .order_by("latency_ms")
            .values_list("latency_ms", flat=True)
            .first()
        )
        return int(latency) if latency else None

    @classmethod
    def _best_reliability(cls, providers: list[Provider]) -> float:
        if not providers:
            return 0.0
        return max(cls._provider_reliability(provider) for provider in providers)

    @classmethod
    def _provider_reliability(cls, provider: Provider) -> float:
        health = getattr(provider, "health", None)
        if health is None:
            return 1.0
        if not health.is_healthy:
            return 0.0
        failures = min(max(int(health.consecutive_failures or 0), 0), 5)
        failure_rate = max(0.0, min(float(health.failure_rate or 0.0), 1.0))
        return max(0.0, 1.0 - failures * 0.12 - failure_rate * 0.5)

    @classmethod
    def _quality_score(cls, candidate: VirtualModelCandidate) -> float:
        score = float(candidate.quality_score or Decimal("0"))
        return max(0.0, min(score / 100.0, 1.0))

    @classmethod
    def _cost_proxy(cls, pricing: ModelPricing | None) -> Decimal:
        if pricing is None:
            return Decimal("0")
        return (
            pricing.input_cost_per_million
            + pricing.output_cost_per_million
            + pricing.cache_read_cost_per_million
            + pricing.cache_creation_cost_per_million
            + pricing.fixed_request_cost_usd * Decimal("1000000")
        )

    @classmethod
    def _normalized_speed(cls, latency: float, min_latency: int | None) -> float:
        if not latency or not min_latency:
            return 0.5
        return max(0.0, min(float(min_latency) / float(latency), 1.0))

    @classmethod
    def _normalized_cost(cls, cost: Decimal, min_cost: Decimal | None) -> float:
        if cost <= 0:
            return 1.0
        if not min_cost or min_cost <= 0:
            return 0.5
        return max(0.0, min(float(min_cost / cost), 1.0))
