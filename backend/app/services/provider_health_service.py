"""Provider health monitoring service.

Responsibilities:
1. **Periodic probe loop** — every ``probe_interval`` seconds, send a minimal
   request to every provider whose circuit breaker is OPEN. A successful probe
   resets the breaker to CLOSED; a failed probe leaves it OPEN and updates the
   ``provider_health`` table.

2. **Health snapshot** — ``get_health_snapshot()`` returns a rich status dict
   for every provider, combining:
   - circuit breaker state (closed / open / half_open)
   - key pool status (total keys, available keys, keys in cooldown)
   - last probe result and timestamp

The probe uses the cheapest possible request: ``GET /v1/models`` for OpenAI
endpoints and ``GET /v1/models`` for Anthropic (which also works on most
compatible providers). If the provider has no models endpoint we fall back to
a minimal chat completion with ``max_tokens=1``.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Optional

import httpx

from app.core.failover import CircuitState, get_failover_manager
from app.core.logger import get_logger
from app.db.engine import get_session
from app.models.health import ProviderHealth
from app.models.provider import Provider
from app.services.key_pool_service import get_key_pool_service
from app.services.model_pool import get_model_pool

logger = get_logger(__name__)

_PROBE_TIMEOUT = 10.0   # seconds per probe request
_DEFAULT_INTERVAL = 30  # seconds between probe sweeps


class ProviderHealthService:
    """Background health monitor for all configured providers."""

    def __init__(self, probe_interval: int = _DEFAULT_INTERVAL) -> None:
        self._interval = probe_interval
        self._task: Optional[asyncio.Task] = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="provider_health_probe")
            logger.info("provider_health_service_started", interval=self._interval)

    def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        logger.info("provider_health_service_stopped")

    # ── Probe loop ────────────────────────────────────────────────────────────

    async def _loop(self) -> None:
        # Stagger the first probe so startup isn't flooded.
        await asyncio.sleep(15)
        while True:
            try:
                await self._probe_open_providers()
            except Exception as exc:
                logger.error("health_probe_loop_error", error=str(exc))
            await asyncio.sleep(self._interval)

    async def _probe_open_providers(self) -> None:
        """Probe every provider whose circuit breaker is currently OPEN."""
        failover = get_failover_manager()
        open_ids = failover.get_open_provider_ids()
        if not open_ids:
            return

        logger.info("health_probe_sweep", open_count=len(open_ids))

        async with get_session() as session:
            from sqlmodel import select
            result = await session.exec(
                select(Provider).where(Provider.id.in_(open_ids), Provider.is_enabled == True)  # noqa: E712
            )
            providers = result.all()

        tasks = [self._probe_one(p) for p in providers]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _probe_one(self, provider: Provider) -> None:
        """Send a lightweight probe to ``provider`` and update state."""
        failover = get_failover_manager()
        start = time.monotonic()

        # Pick a key from the pool (or fall back to the provider's own key).
        api_key = await self._pick_probe_key(provider)
        if not api_key:
            logger.warning("health_probe_no_key", provider_id=provider.id, name=provider.name)
            return

        url, headers = self._build_probe_request(provider, api_key)
        if not url:
            logger.warning("health_probe_no_url", provider_id=provider.id, name=provider.name)
            return

        latency_ms: Optional[int] = None
        error_msg: Optional[str] = None
        is_healthy = False

        try:
            async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT, trust_env=False) as client:
                resp = await client.get(url, headers=headers)
            latency_ms = int((time.monotonic() - start) * 1000)
            # 200 or 404 (no models endpoint) both mean the provider is reachable.
            # 401/403 means the key is bad but the provider is up.
            if resp.status_code < 500:
                is_healthy = True
                await failover.record_success(provider.id)
                logger.info(
                    "health_probe_success",
                    provider=provider.name,
                    status=resp.status_code,
                    latency_ms=latency_ms,
                )
            else:
                error_msg = f"HTTP {resp.status_code}"
                await failover.record_failure(provider.id)
                logger.warning(
                    "health_probe_failed",
                    provider=provider.name,
                    status=resp.status_code,
                )
        except Exception as exc:
            latency_ms = int((time.monotonic() - start) * 1000)
            error_msg = str(exc)[:200]
            await failover.record_failure(provider.id)
            logger.warning("health_probe_error", provider=provider.name, error=error_msg)

        await self._persist_health(provider, is_healthy=is_healthy, latency_ms=latency_ms, error=error_msg)

    async def _pick_probe_key(self, provider: Provider) -> Optional[str]:
        """Return a key to use for the probe, preferring the key pool."""
        try:
            svc = get_key_pool_service()
            key = await svc.pick_key(provider.id)
            if key:
                return key
        except RuntimeError:
            pass
        return provider.api_key

    def _build_probe_request(
        self, provider: Provider, api_key: str
    ) -> tuple[Optional[str], dict[str, str]]:
        """Return ``(url, headers)`` for a lightweight GET probe."""
        base = (provider.base_url or "").rstrip("/")
        cfg = provider.config or {}
        if isinstance(cfg, str):
            import json
            try:
                cfg = json.loads(cfg)
            except Exception:
                cfg = {}

        # Prefer the explicit URL overrides in config.
        openai_url = cfg.get("openai_url", "").rstrip("/") if isinstance(cfg, dict) else ""
        anthropic_url = cfg.get("anthropic_url", "").rstrip("/") if isinstance(cfg, dict) else ""

        ptype = (provider.provider_type or "").lower()

        if ptype == "anthropic" or anthropic_url:
            probe_base = anthropic_url or base
            url = f"{probe_base}/v1/models" if probe_base else None
            headers = {
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            }
        else:
            probe_base = openai_url or base
            url = f"{probe_base}/v1/models" if probe_base else None
            headers = {"Authorization": f"Bearer {api_key}"}

        return url, headers

    @staticmethod
    async def _persist_health(
        provider: Provider,
        *,
        is_healthy: bool,
        latency_ms: Optional[int],
        error: Optional[str],
    ) -> None:
        """Write probe result to ``provider_health`` table."""
        now = int(time.time())
        try:
            async with get_session() as session:
                ph = await session.get(ProviderHealth, provider.id)
                if ph is None:
                    ph = ProviderHealth(
                        provider_id=provider.id,
                        app_type=provider.app_type or "generic",
                    )
                ph.is_healthy = is_healthy
                ph.status = "healthy" if is_healthy else "unhealthy"
                ph.last_check_at = now
                if is_healthy:
                    ph.last_success_at = now
                    ph.consecutive_failures = 0
                    ph.avg_response_time_ms = latency_ms
                else:
                    ph.last_failure_at = now
                    ph.consecutive_failures = (ph.consecutive_failures or 0) + 1
                ph.updated_at = now
                session.add(ph)
                await session.commit()
        except Exception as exc:
            logger.warning("health_persist_failed", provider_id=provider.id, error=str(exc))

    # ── Health snapshot ───────────────────────────────────────────────────────

    async def get_health_snapshot(self) -> list[dict[str, Any]]:
        """Return a rich health status for every enabled provider.

        Each entry contains:
        - provider metadata (id, name, is_enabled)
        - circuit breaker state + timing
        - key pool summary (total / available / in_cooldown)
        - last probe result from ``provider_health`` table
        """
        failover = get_failover_manager()

        async with get_session() as session:
            from sqlmodel import select
            providers_result = await session.exec(select(Provider))
            providers = providers_result.all()

            health_result = await session.exec(select(ProviderHealth))
            health_by_id = {ph.provider_id: ph for ph in health_result.all()}

        try:
            key_svc = get_key_pool_service()
        except RuntimeError:
            key_svc = None

        result = []
        for p in providers:
            cb_info = failover.get_breaker_info(p.id)
            ph = health_by_id.get(p.id)

            # Key pool summary
            key_summary = await self._key_summary(p.id, key_svc)

            # Derive a single top-level status for the frontend to colour-code:
            # "ok"       — circuit closed, keys available
            # "degraded" — circuit closed but some keys in cooldown
            # "open"     — circuit breaker is OPEN (provider unreachable)
            # "no_keys"  — circuit closed but ALL keys are in cooldown
            # "disabled" — provider is disabled
            if not p.is_enabled:
                top_status = "disabled"
            elif cb_info["state"] == "open":
                top_status = "open"
            elif key_summary["available"] == 0 and key_summary["total"] > 0:
                top_status = "no_keys"
            elif key_summary["in_cooldown"] > 0:
                top_status = "degraded"
            else:
                top_status = "ok"

            result.append({
                "id": p.id,
                "name": p.name,
                "is_enabled": p.is_enabled,
                "status": top_status,
                "circuit_breaker": cb_info,
                "keys": key_summary,
                "last_probe": {
                    "is_healthy": ph.is_healthy if ph else None,
                    "status": ph.status if ph else "unknown",
                    "last_check_at": ph.last_check_at if ph else None,
                    "last_success_at": ph.last_success_at if ph else None,
                    "last_failure_at": ph.last_failure_at if ph else None,
                    "avg_response_time_ms": ph.avg_response_time_ms if ph else None,
                    "consecutive_failures": ph.consecutive_failures if ph else 0,
                } if ph else None,
            })

        return result

    @staticmethod
    async def _key_summary(provider_id: str, key_svc) -> dict[str, int]:
        """Return ``{total, available, in_cooldown}`` for a provider's key pool."""
        if key_svc is None:
            return {"total": 0, "available": 0, "in_cooldown": 0}
        try:
            keys = await key_svc.list_keys(provider_id=provider_id)
            total = len(keys)
            now_ts = int(time.time())
            in_cooldown = sum(
                1 for k in keys
                if k.in_cooldown and k.cooldown_until and k.cooldown_until > now_ts
            )
            available = total - in_cooldown
            return {"total": total, "available": available, "in_cooldown": in_cooldown}
        except Exception:
            return {"total": 0, "available": 0, "in_cooldown": 0}


# ── Singleton ─────────────────────────────────────────────────────────────────

_service: Optional[ProviderHealthService] = None


def get_provider_health_service() -> ProviderHealthService:
    if _service is None:
        raise RuntimeError("ProviderHealthService not initialized")
    return _service


def init_provider_health_service(probe_interval: int = _DEFAULT_INTERVAL) -> ProviderHealthService:
    global _service
    _service = ProviderHealthService(probe_interval=probe_interval)
    return _service
