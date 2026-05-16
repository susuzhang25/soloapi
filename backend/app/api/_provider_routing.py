"""Shared helpers for provider-facing routes.

This module centralises the parts of ``routes_anthropic`` / ``routes_openai`` /
``routes_gemini`` that used to be duplicated:

- choosing an upstream URL for a (endpoint, client protocol) pair
- building outgoing HTTP headers with protocol-aware auth
- iterating providers + keys with circuit-breaker awareness
- executing sync / streaming HTTP calls with consistent error handling
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, AsyncGenerator, AsyncIterator, Optional

import httpx
from fastapi import HTTPException, status

from app.api.url_helpers import anthropic_messages_url, openai_chat_completions_url
from app.core.failover import get_failover_manager
from app.core.http_client import get_stream_client, get_sync_client
from app.core.logger import get_logger
from app.services.key_pool_service import get_key_pool_service
from app.services.model_pool import ModelPoolEntry, ProviderEndpoint
from app.services.quota_service import get_quota_service

logger = get_logger(__name__)


# Protocol identifiers used across the gateway routes.
PROTOCOL_ANTHROPIC = "anthropic"
PROTOCOL_OPENAI = "openai"
PROTOCOL_GEMINI = "gemini"


# ── Cooldown policy ──────────────────────────────────────────────────────────
#
# Different upstream errors deserve different cooldowns:
# - 401/403 are auth failures — the key is wrong, cool it down for a long time.
# - 404 is "resource not found" — usually a bad model name in the provider
#   config, NOT a bad key. Use a short cooldown so the key isn't locked out
#   for 10 minutes just because the model mapping is wrong.
# - 429 means "slow down"; a short cooldown is enough.
# - 5xx / network errors are likely transient.
#
# The cooldown is applied at the key level, so a flapping provider key won't
# be retried for that many seconds; ``key_pool_service.pick_key`` then skips
# it automatically.
KEY_COOLDOWN_AUTH_FAILURE = 600       # 10 min  (401, 403)
KEY_COOLDOWN_NOT_FOUND = 60           # 1 min   (404 — bad model name, not bad key)
KEY_COOLDOWN_RATE_LIMIT = 30          # 30 s    (429)
KEY_COOLDOWN_TRANSIENT = 60           # 1 min   (5xx, network)


def cooldown_for_status(status_code: int) -> int:
    if status_code in (401, 403):
        return KEY_COOLDOWN_AUTH_FAILURE
    if status_code == 404:
        return KEY_COOLDOWN_NOT_FOUND
    if status_code == 429:
        return KEY_COOLDOWN_RATE_LIMIT
    return KEY_COOLDOWN_TRANSIENT


@dataclass(frozen=True)
class UpstreamTarget:
    """A resolved upstream call target."""
    url: str
    endpoint_protocol: str


class UpstreamError(Exception):
    """Raised when an upstream call fails.

    ``status_code`` mirrors the HTTP status when available; transport-level
    failures use ``502``. ``key_used`` lets callers cool the right key down.
    """

    def __init__(
        self,
        status_code: int,
        message: str,
        *,
        key_used: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.key_used = key_used


# ── Endpoint URL / header resolution ─────────────────────────────────────────


def _native_target(endpoint: ProviderEndpoint, client_protocol: str) -> Optional[UpstreamTarget]:
    """Return an upstream target only when the endpoint *natively* supports
    ``client_protocol`` (no Anthropic↔OpenAI translation needed)."""
    if client_protocol == PROTOCOL_ANTHROPIC and endpoint.anthropic_url:
        return UpstreamTarget(anthropic_messages_url(endpoint.anthropic_url), PROTOCOL_ANTHROPIC)
    if client_protocol == PROTOCOL_OPENAI and endpoint.openai_url:
        return UpstreamTarget(openai_chat_completions_url(endpoint.openai_url), PROTOCOL_OPENAI)
    if client_protocol == PROTOCOL_GEMINI and endpoint.gemini_url:
        return UpstreamTarget(endpoint.gemini_url, PROTOCOL_GEMINI)
    return None


def _bridged_target(endpoint: ProviderEndpoint, client_protocol: str) -> Optional[UpstreamTarget]:
    """Return an upstream target that requires protocol translation.

    We only bridge between Anthropic and OpenAI. Gemini cannot be bridged.
    """
    if client_protocol == PROTOCOL_ANTHROPIC and endpoint.openai_url:
        return UpstreamTarget(openai_chat_completions_url(endpoint.openai_url), PROTOCOL_OPENAI)
    if client_protocol == PROTOCOL_OPENAI and endpoint.anthropic_url:
        return UpstreamTarget(anthropic_messages_url(endpoint.anthropic_url), PROTOCOL_ANTHROPIC)
    return None


def resolve_upstream(
    endpoint: ProviderEndpoint,
    client_protocol: str,
    *,
    allow_bridge: bool = True,
) -> Optional[UpstreamTarget]:
    """Pick the URL/protocol to use for ``client_protocol`` on this endpoint.

    By default we prefer a native match and fall back to a translated bridge
    if the endpoint only exposes the other protocol. Pass ``allow_bridge=False``
    to skip the bridge fallback (used for the "first-pass, native-only" stage
    of routing).
    """
    native = _native_target(endpoint, client_protocol)
    if native is not None:
        return native
    if allow_bridge:
        return _bridged_target(endpoint, client_protocol)
    return None


def build_headers(
    endpoint: ProviderEndpoint,
    endpoint_protocol: str,
    *,
    api_key: Optional[str] = None,
) -> dict[str, str]:
    """Build outgoing HTTP headers for an upstream request.

    ``api_key`` overrides the endpoint's default key — used when we pulled a
    rotating key from :mod:`app.services.key_pool_service`.

    Auth header rules:
    - ``anthropic`` upstream → ``x-api-key`` (regardless of provider config)
                                + ``anthropic-version: 2023-06-01``.
    - ``openai`` / ``gemini`` upstream → honour ``api_key_header``
                                (default ``Authorization: Bearer ...``).
    """
    headers: dict[str, str] = {"Content-Type": "application/json"}
    effective_key = api_key or endpoint.api_key

    if endpoint_protocol == PROTOCOL_ANTHROPIC:
        if effective_key:
            headers["x-api-key"] = effective_key
        headers["anthropic-version"] = "2023-06-01"
    else:
        if effective_key:
            if endpoint.api_key_header.lower() == "authorization":
                headers["Authorization"] = f"Bearer {effective_key}"
            else:
                headers[endpoint.api_key_header] = effective_key

    if endpoint.extra_headers:
        # Provider-supplied extras win so admins can tweak User-Agent etc.
        headers.update(endpoint.extra_headers)
    return headers


# ── Endpoint candidate selection ─────────────────────────────────────────────


async def select_candidates(
    pool: ModelPoolEntry,
    client_protocol: str,
    *,
    excluded: list[str],
    max_attempts: int,
) -> list[tuple[ProviderEndpoint, UpstreamTarget]]:
    """Pick up to ``max_attempts`` ordered (endpoint, target) candidates.

    Selection rules:
    1. Skip providers in ``excluded`` (already failed this request).
    2. Skip providers whose circuit breaker is open.
    3. Skip providers that have burnt their daily / monthly USD budget.
    4. Prefer providers that *natively* speak ``client_protocol`` (avoids
       Anthropic↔OpenAI translation when possible).
    5. Within each tier, weight-aware random ordering — heavier providers are
       more likely to be picked first.
    6. If we still don't have enough candidates, allow bridged targets.
    """
    failover = get_failover_manager()
    try:
        quota = get_quota_service()
    except RuntimeError:
        quota = None

    excluded_set = set(excluded)
    quota_blocked: set[str] = set()

    async def _eligible(endpoint: ProviderEndpoint) -> bool:
        if endpoint.provider_id in quota_blocked:
            return False
        if not failover.is_available(endpoint.provider_id):
            return False
        if quota is not None and (endpoint.limit_daily_usd or endpoint.limit_monthly_usd):
            ok = await quota.is_allowed(
                endpoint.provider_id,
                daily_limit=endpoint.limit_daily_usd,
                monthly_limit=endpoint.limit_monthly_usd,
            )
            if not ok:
                quota_blocked.add(endpoint.provider_id)
                return False
        return True

    async def _pick(allow_bridge: bool) -> Optional[tuple[ProviderEndpoint, UpstreamTarget]]:
        seen_in_pass: set[str] = set()
        while True:
            ep = pool.select_by_weight_ordered(list(excluded_set | seen_in_pass))
            if ep is None:
                return None
            if not await _eligible(ep):
                seen_in_pass.add(ep.provider_id)
                continue
            target = resolve_upstream(ep, client_protocol, allow_bridge=allow_bridge)
            if target is None:
                seen_in_pass.add(ep.provider_id)
                continue
            return ep, target

    candidates: list[tuple[ProviderEndpoint, UpstreamTarget]] = []
    selected_ids: set[str] = set()

    # First pass: native protocol only — avoid translation.
    while len(candidates) < max_attempts:
        choice = await _pick(allow_bridge=False)
        if choice is None:
            break
        ep, target = choice
        if ep.provider_id in selected_ids:
            break
        selected_ids.add(ep.provider_id)
        excluded_set.add(ep.provider_id)
        candidates.append(choice)

    # Second pass: allow bridging if we still need more candidates.
    if len(candidates) < max_attempts:
        excluded_set = set(excluded) | selected_ids | quota_blocked
        while len(candidates) < max_attempts:
            choice = await _pick(allow_bridge=True)
            if choice is None:
                break
            ep, target = choice
            if ep.provider_id in selected_ids:
                break
            selected_ids.add(ep.provider_id)
            excluded_set.add(ep.provider_id)
            candidates.append(choice)

    return candidates


# ── Key rotation (per-provider) ──────────────────────────────────────────────


async def acquire_key(
    endpoint: ProviderEndpoint,
    *,
    excluded: list[str],
) -> Optional[str]:
    """Pick a usable API key for this endpoint.

    Order:
    1. Round-robin through ``provider_keys`` not in ``excluded``.
    2. Fall back to the legacy single ``provider.api_key`` if no pool is
       configured (and it isn't already excluded).
    """
    excluded_set = set(excluded)
    try:
        svc = get_key_pool_service()
    except RuntimeError:
        svc = None

    if svc is not None:
        # ``pick_key`` itself rotates a cursor and skips cooled-down keys.
        # We loop here to filter out keys this request already tried.
        for _ in range(8):
            candidate = await svc.pick_key(endpoint.provider_id)
            if candidate is None:
                break
            if candidate in excluded_set:
                continue
            return candidate

    if endpoint.api_key and endpoint.api_key not in excluded_set:
        return endpoint.api_key
    return None


async def report_key_outcome(
    endpoint: ProviderEndpoint,
    api_key: Optional[str],
    *,
    success: bool,
    error: Optional[str] = None,
    cooldown_seconds: int = KEY_COOLDOWN_TRANSIENT,
) -> None:
    """Tell the key pool how a key behaved so it can rotate / cool down.

    Falls back to a no-op if ``api_key`` is ``None`` (e.g. provider has no
    key) or if the key pool service is not initialised.
    """
    if not api_key:
        return
    try:
        svc = get_key_pool_service()
    except RuntimeError:
        return

    if success:
        await svc.mark_success(endpoint.provider_id, api_key)
    else:
        await svc.mark_error(
            endpoint.provider_id,
            api_key,
            error or "upstream error",
            cooldown_seconds=cooldown_seconds,
        )


# ── HTTP execution ───────────────────────────────────────────────────────────


async def post_json(
    url: str,
    headers: dict[str, str],
    payload: dict,
) -> dict:
    """POST ``payload`` and return the JSON body, raising ``UpstreamError``."""
    client = get_sync_client()
    try:
        resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise UpstreamError(status.HTTP_502_BAD_GATEWAY, f"Upstream transport error: {exc}") from exc

    if resp.status_code >= 400:
        body_text = (resp.text or "")[:200]
        logger.warning("upstream_error", url=url, status=resp.status_code, body=body_text)
        raise UpstreamError(resp.status_code, f"Provider error {resp.status_code}: {body_text}")

    try:
        return resp.json()
    except ValueError as exc:
        raise UpstreamError(status.HTTP_502_BAD_GATEWAY, f"Invalid JSON from upstream: {exc}") from exc


async def stream_lines(
    url: str,
    headers: dict[str, str],
    payload: dict,
) -> AsyncGenerator[str, None]:
    """Stream raw upstream lines, raising ``UpstreamError`` on protocol errors.

    Errors raised before the first byte propagate as ``UpstreamError`` so the
    caller can fail over to another provider. Errors during the stream still
    raise but the caller should already be committed to forwarding the
    response and surface them as in-band SSE errors.
    """
    client = get_stream_client()
    try:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = await resp.aread()
                body_text = body.decode("utf-8", errors="replace")[:200]
                raise UpstreamError(
                    resp.status_code,
                    f"Provider error {resp.status_code}: {body_text}",
                )
            async for line in resp.aiter_lines():
                yield line
    except httpx.HTTPError as exc:
        raise UpstreamError(status.HTTP_502_BAD_GATEWAY, f"Upstream transport error: {exc}") from exc


def http_exception_for(error: UpstreamError) -> HTTPException:
    """Translate ``UpstreamError`` into an HTTPException."""
    # Surface the upstream rate-limit code so well-behaved clients back off.
    if error.status_code == 429:
        return HTTPException(status_code=429, detail=error.message)
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=error.message)
