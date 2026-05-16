"""Shared httpx clients for upstream provider calls.

We keep two long-lived ``httpx.AsyncClient`` instances per process — one for
sync JSON POSTs, one for streaming POSTs — to reuse TCP / TLS connections
across requests. Without this, every call paid 100-300ms of handshake
latency, which adds up fast on a busy gateway.

The clients are created lazily on first use so import order does not matter.
They are closed at lifespan shutdown via :func:`close_clients`.
"""
from __future__ import annotations

from typing import Optional

import httpx

from app.core.config import get_settings
from app.core.timeouts import stream_timeout, sync_timeout

_sync_client: Optional[httpx.AsyncClient] = None
_stream_client: Optional[httpx.AsyncClient] = None


def _build_limits() -> httpx.Limits:
    s = get_settings()
    return httpx.Limits(
        max_connections=s.upstream_pool_max_connections,
        max_keepalive_connections=s.upstream_pool_max_keepalive,
        keepalive_expiry=float(s.upstream_keepalive_expiry),
    )


def get_sync_client() -> httpx.AsyncClient:
    """Return the shared client used for non-streaming JSON POSTs."""
    global _sync_client
    if _sync_client is None or _sync_client.is_closed:
        _sync_client = httpx.AsyncClient(
            timeout=sync_timeout(),
            limits=_build_limits(),
            trust_env=False,
            http2=True,
        )
    return _sync_client


def get_stream_client() -> httpx.AsyncClient:
    """Return the shared client used for streaming POSTs."""
    global _stream_client
    if _stream_client is None or _stream_client.is_closed:
        _stream_client = httpx.AsyncClient(
            timeout=stream_timeout(),
            limits=_build_limits(),
            trust_env=False,
            http2=True,
        )
    return _stream_client


async def close_clients() -> None:
    """Close both clients during application shutdown."""
    global _sync_client, _stream_client
    if _sync_client is not None and not _sync_client.is_closed:
        await _sync_client.aclose()
    if _stream_client is not None and not _stream_client.is_closed:
        await _stream_client.aclose()
    _sync_client = None
    _stream_client = None
