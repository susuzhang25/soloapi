"""Model Pool Service.

Single source of truth for runtime ``platform_model -> provider`` selection.

The pool is a process-local in-memory index built from three database tables:

- ``providers``      — base config (URL, default API key, weight, ...)
- ``provider_keys``  — optional pool of provider keys for round-robin
- ``model_mappings`` — per-provider rename of platform model to provider model

When admin operations mutate any of those tables the pool is rebuilt via
``reload_model_pool()``. Reads are lock-free; writes are serialised by an
``asyncio.Lock`` so concurrent reloads stay consistent.
"""
from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import select

from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.model_mapping import ModelMapping
from app.models.provider import Provider

logger = get_logger(__name__)


def _coerce_headers(value: Any) -> Dict[str, str]:
    """Normalise an ``extra_headers`` value into a clean ``dict[str, str]``."""
    if not value:
        return {}
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items()}
    return {}


def _coerce_config(value: Any) -> Dict[str, Any]:
    """Normalise a provider ``config`` blob into a dict."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


@dataclass
class ProviderEndpoint:
    """Resolved upstream endpoint info for a single (provider, model) pair."""
    provider_id: str
    provider_name: str
    provider_model: str
    anthropic_url: Optional[str] = None
    openai_url: Optional[str] = None
    gemini_url: Optional[str] = None
    weight: int = 100
    api_key: Optional[str] = None
    api_key_header: str = "Authorization"
    extra_headers: Dict[str, str] = field(default_factory=dict)
    # Per-provider spend limits (USD strings, like ``"50.00"``); ``None`` means
    # no limit. Sourced from the ``providers`` table.
    limit_daily_usd: Optional[str] = None
    limit_monthly_usd: Optional[str] = None


@dataclass
class ModelPoolEntry:
    """Provider candidates for a single platform model."""
    model_name: str
    endpoints: List[ProviderEndpoint] = field(default_factory=list)
    weight_ranges: List[Tuple[int, int]] = field(default_factory=list)
    total_weight: int = 0

    def add_endpoint(self, endpoint: ProviderEndpoint) -> None:
        """Add an endpoint and extend the weighted-random ranges accordingly."""
        weight = max(1, endpoint.weight)
        start = self.total_weight
        end = start + weight
        self.weight_ranges.append((start, end))
        self.total_weight = end
        self.endpoints.append(endpoint)

    def select_by_random(self) -> Optional[ProviderEndpoint]:
        """Pick an endpoint using weighted random sampling."""
        if not self.endpoints:
            return None
        if len(self.endpoints) == 1:
            return self.endpoints[0]
        r = random.randint(0, self.total_weight - 1)
        for i, (start, end) in enumerate(self.weight_ranges):
            if start <= r < end:
                return self.endpoints[i]
        return self.endpoints[-1]

    def get_all_endpoints(self) -> List[ProviderEndpoint]:
        """Return a defensive copy of all endpoints (for admin/debug code)."""
        return list(self.endpoints)

    def select_by_weight_ordered(
        self, exclude: Optional[List[str]] = None
    ) -> Optional[ProviderEndpoint]:
        """Weighted-random selection that skips ``exclude`` provider IDs."""
        exclude_set = set(exclude or [])
        available = [ep for ep in self.endpoints if ep.provider_id not in exclude_set]
        if not available:
            return None
        if len(available) == 1:
            return available[0]
        total = sum(max(1, ep.weight) for ep in available)
        r = random.randint(0, total - 1)
        cumulative = 0
        for ep in available:
            cumulative += max(1, ep.weight)
            if r < cumulative:
                return ep
        return available[-1]

    def get_stats(self) -> Dict[str, Any]:
        """Stats payload for the admin debug endpoint."""
        return {
            "model": self.model_name,
            "endpoints_count": len(self.endpoints),
            "total_weight": self.total_weight,
            "endpoints": [
                {
                    "provider_id": ep.provider_id,
                    "provider_name": ep.provider_name,
                    "provider_model": ep.provider_model,
                    "weight": ep.weight,
                    "weight_range": (
                        f"[{self.weight_ranges[i][0]}, {self.weight_ranges[i][1]})"
                    ),
                }
                for i, ep in enumerate(self.endpoints)
            ],
        }


def _classify_url(provider: Provider) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return ``(anthropic_url, openai_url, gemini_url)`` for a provider.

    The base URL is bucketed by ``provider_type`` first, then by URL hints, with
    ``config`` keys (``openai_url``, ``anthropic_url``, ``gemini_url``)
    overriding any auto-detected value.
    """
    base_url = (provider.base_url or "").rstrip("/")
    anthropic_url: Optional[str] = None
    openai_url: Optional[str] = None
    gemini_url: Optional[str] = None

    if base_url:
        ptype = (provider.provider_type or "").lower()
        lower = base_url.lower()
        if ptype == "anthropic" or "anthropic" in lower:
            anthropic_url = base_url
        elif ptype in {"openai", "openai_compatible", "azure"}:
            openai_url = base_url
        elif ptype == "gemini" or "gemini" in lower:
            gemini_url = base_url
        elif "v1/chat" in lower or "openai" in lower:
            openai_url = base_url
        else:
            openai_url = base_url

    cfg = _coerce_config(provider.config)
    if isinstance(cfg.get("openai_url"), str) and cfg["openai_url"].strip():
        openai_url = cfg["openai_url"].rstrip("/")
    if isinstance(cfg.get("anthropic_url"), str) and cfg["anthropic_url"].strip():
        anthropic_url = cfg["anthropic_url"].rstrip("/")
    if isinstance(cfg.get("gemini_url"), str) and cfg["gemini_url"].strip():
        gemini_url = cfg["gemini_url"].rstrip("/")

    return anthropic_url, openai_url, gemini_url


def _make_endpoint(provider: Provider, provider_model: str) -> ProviderEndpoint:
    """Build a ``ProviderEndpoint`` from a provider record + resolved model."""
    anthropic_url, openai_url, gemini_url = _classify_url(provider)
    return ProviderEndpoint(
        provider_id=provider.id,
        provider_name=provider.name,
        provider_model=provider_model,
        anthropic_url=anthropic_url,
        openai_url=openai_url,
        gemini_url=gemini_url,
        weight=provider.weight or 100,
        api_key=provider.api_key,
        api_key_header=provider.api_key_header or "Authorization",
        extra_headers=_coerce_headers(provider.headers),
        limit_daily_usd=provider.limit_daily_usd,
        limit_monthly_usd=provider.limit_monthly_usd,
    )


class ModelPool:
    """Process-wide in-memory model → provider index."""

    def __init__(self) -> None:
        self._pools: Dict[str, ModelPoolEntry] = {}
        self._lock = asyncio.Lock()
        self._initialized = False

    async def load_from_db(self) -> None:
        """Rebuild the entire pool from ``providers`` + ``model_mappings``."""
        async with get_session() as session:
            providers = (
                await session.exec(select(Provider).where(Provider.is_enabled == True))  # noqa: E712
            ).all()

            mappings = (
                await session.exec(select(ModelMapping).where(ModelMapping.is_active == True))  # noqa: E712
            ).all()

        # provider_id -> {platform_model -> provider_model}
        mapping_by_provider: Dict[str, Dict[str, str]] = {}
        for m in mappings:
            mapping_by_provider.setdefault(m.provider_id, {})[m.platform_model] = m.provider_model

        new_pools: Dict[str, ModelPoolEntry] = {}

        for provider in providers:
            provider_mappings = mapping_by_provider.get(provider.id, {})
            seen_keys: set[str] = set()

            for model_name in provider.supported_models or []:
                if not isinstance(model_name, str) or not model_name.strip():
                    continue
                platform_key = model_name.lower().strip()
                if platform_key in seen_keys:
                    continue
                seen_keys.add(platform_key)
                provider_model = provider_mappings.get(platform_key, model_name)
                endpoint = _make_endpoint(provider, provider_model)
                new_pools.setdefault(platform_key, ModelPoolEntry(platform_key)).add_endpoint(endpoint)

            # Mappings can also introduce platform models that aren't in
            # ``supported_models``, e.g. an alias to a different vendor name.
            for platform_model, provider_model in provider_mappings.items():
                platform_key = platform_model.lower().strip()
                if platform_key in seen_keys:
                    continue
                seen_keys.add(platform_key)
                endpoint = _make_endpoint(provider, provider_model)
                new_pools.setdefault(platform_key, ModelPoolEntry(platform_key)).add_endpoint(endpoint)

        async with self._lock:
            self._pools = new_pools
            self._initialized = True

        logger.info(
            "model_pool_loaded",
            providers=len(providers),
            mappings=len(mappings),
            models=len(new_pools),
        )

    def get_pool(self, model_name: str) -> Optional[ModelPoolEntry]:
        """Look up a model pool entry by case-insensitive model name."""
        if not isinstance(model_name, str):
            return None
        return self._pools.get(model_name.lower().strip())

    def select_provider(self, model_name: str) -> Optional[ProviderEndpoint]:
        """Convenience wrapper: ``get_pool(name).select_by_random()``."""
        pool = self.get_pool(model_name)
        if pool is None:
            return None
        return pool.select_by_random()

    def get_all_models(self) -> List[str]:
        return list(self._pools.keys())

    def get_stats(self) -> Dict[str, Any]:
        return {
            "total_models": len(self._pools),
            "models": {name: pool.get_stats() for name, pool in self._pools.items()},
        }

    def is_initialized(self) -> bool:
        return self._initialized


_model_pool: Optional[ModelPool] = None


def get_model_pool() -> ModelPool:
    """Return the global ``ModelPool`` (must be initialised first)."""
    if _model_pool is None:
        raise RuntimeError("ModelPool not initialized. Call init_model_pool() first.")
    return _model_pool


async def init_model_pool() -> ModelPool:
    """Initialise the global model pool from the database."""
    global _model_pool
    _model_pool = ModelPool()
    await _model_pool.load_from_db()
    return _model_pool


async def reload_model_pool(model_name: Optional[str] = None) -> None:
    """Rebuild the model pool.

    The ``model_name`` parameter is accepted for backwards compatibility but
    triggers a full reload, since the cost of rebuilding is dominated by the
    two SQL queries we already need to issue.
    """
    pool = get_model_pool()
    await pool.load_from_db()
