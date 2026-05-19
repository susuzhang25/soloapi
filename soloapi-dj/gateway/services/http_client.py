from __future__ import annotations

import threading

import httpx
from django.conf import settings

_clients: dict[tuple[str, int, bool], httpx.AsyncClient] = {}
_clients_lock = threading.Lock()


def _limits() -> httpx.Limits:
    return httpx.Limits(
        max_connections=getattr(settings, "HTTPX_MAX_CONNECTIONS", 200),
        max_keepalive_connections=getattr(settings, "HTTPX_MAX_KEEPALIVE_CONNECTIONS", 100),
        keepalive_expiry=getattr(settings, "HTTPX_KEEPALIVE_EXPIRY", 30),
    )


def get_async_client(*, protocol: str, timeout: int, streaming: bool = False) -> httpx.AsyncClient:
    key = (protocol, timeout, streaming)
    with _clients_lock:
        client = _clients.get(key)
        if client is None or client.is_closed:
            connect_timeout = min(timeout, settings.GATEWAY_SETTINGS.get("upstream_connect_timeout", 10))
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=connect_timeout),
                http2=True,
                limits=_limits(),
            )
            _clients[key] = client
        return client


async def close_async_clients() -> None:
    with _clients_lock:
        clients = list(_clients.values())
        _clients.clear()

    for client in clients:
        await client.aclose()