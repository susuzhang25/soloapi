from __future__ import annotations

import threading

import httpx
from django.conf import settings

_clients: dict[tuple[str, int, bool], httpx.AsyncClient] = {}
_clients_lock = threading.Lock()

CLIENT_PROFILES = {
    "json_default": lambda request_timeout, connect_timeout: httpx.Timeout(
        min(request_timeout, 30), connect=min(connect_timeout, 5)
    ),
    "json_slow": lambda request_timeout, connect_timeout: httpx.Timeout(
        request_timeout, connect=connect_timeout
    ),
    "stream_default": lambda request_timeout, connect_timeout: httpx.Timeout(
        request_timeout, connect=connect_timeout
    ),
}


def _limits() -> httpx.Limits:
    return httpx.Limits(
        max_connections=getattr(settings, "HTTPX_MAX_CONNECTIONS", 200),
        max_keepalive_connections=getattr(settings, "HTTPX_MAX_KEEPALIVE_CONNECTIONS", 100),
        keepalive_expiry=getattr(settings, "HTTPX_KEEPALIVE_EXPIRY", 30),
    )


def get_async_client(*, protocol: str, timeout: int, streaming: bool = False) -> httpx.AsyncClient:
    profile = "stream_default" if streaming else ("json_slow" if timeout > 60 else "json_default")
    key = (profile, int(timeout > 60), streaming)
    with _clients_lock:
        client = _clients.get(key)
        if client is None or client.is_closed:
            connect_timeout = min(timeout, settings.GATEWAY_SETTINGS.get("upstream_connect_timeout", 10))
            timeout_config = CLIENT_PROFILES[profile](timeout, connect_timeout)
            client = httpx.AsyncClient(
                timeout=timeout_config,
                http2=False,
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