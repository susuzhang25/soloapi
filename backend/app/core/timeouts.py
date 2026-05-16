"""HTTP timeout policy for upstream provider calls.

The gateway proxies AI completions where requests can run for many minutes
(long context, slow thinking, large outputs). A naive single ``timeout=N``
either kills legitimate long jobs or lets stuck connections leak. We split
the timeout into four dimensions instead:

- ``connect`` — TCP / TLS handshake budget. Short (10s).
- ``read``    — gap between two reads. Resets on every chunk during
                streaming, so this becomes "max idle between events".
- ``write``   — POST body upload budget.
- ``pool``    — wait for an available connection from the pool.

For non-streaming calls we keep ``read`` modest (the upstream returns the
whole body at once). For streaming we let ``read`` be long because
"thinking" upstreams may not emit a chunk for a while, but we still want
to detect a truly stuck connection.
"""
from __future__ import annotations

import httpx

from app.core.config import get_settings


def sync_timeout() -> httpx.Timeout:
    """Timeout for non-streaming JSON POST."""
    s = get_settings()
    return httpx.Timeout(
        connect=float(s.upstream_connect_timeout),
        read=float(s.request_timeout),
        write=float(s.upstream_connect_timeout),
        pool=float(s.upstream_connect_timeout),
    )


def stream_timeout() -> httpx.Timeout:
    """Timeout for streaming POST.

    ``read`` is the per-chunk idle timeout. Total stream length is
    intentionally unbounded — long agentic / coding sessions may legitimately
    stream for an hour, but they should still emit something within
    ``stream_idle_timeout`` seconds.
    """
    s = get_settings()
    return httpx.Timeout(
        connect=float(s.upstream_connect_timeout),
        read=float(s.stream_idle_timeout),
        write=float(s.upstream_connect_timeout),
        pool=float(s.upstream_connect_timeout),
    )
