"""Unit tests for the shared provider-routing helpers."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

# Ensure ``backend/`` is on sys.path when tests are run from any cwd.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api._provider_routing import (  # noqa: E402
    PROTOCOL_ANTHROPIC,
    PROTOCOL_GEMINI,
    PROTOCOL_OPENAI,
    UpstreamError,
    build_headers,
    cooldown_for_status,
    resolve_upstream,
    select_candidates,
)
from app.services.model_pool import ModelPoolEntry, ProviderEndpoint  # noqa: E402


def make_endpoint(
    *,
    pid: str = "p1",
    name: str = "Demo",
    model: str = "claude-3",
    api_key: str | None = "sk-test",
    api_key_header: str = "Authorization",
    anthropic_url: str | None = None,
    openai_url: str | None = None,
    gemini_url: str | None = None,
    weight: int = 100,
    extra_headers: dict[str, str] | None = None,
) -> ProviderEndpoint:
    return ProviderEndpoint(
        provider_id=pid,
        provider_name=name,
        provider_model=model,
        anthropic_url=anthropic_url,
        openai_url=openai_url,
        gemini_url=gemini_url,
        weight=weight,
        api_key=api_key,
        api_key_header=api_key_header,
        extra_headers=extra_headers or {},
    )


# ── resolve_upstream ─────────────────────────────────────────────────────────


def test_resolve_anthropic_native():
    ep = make_endpoint(anthropic_url="https://api.anthropic.com/v1")
    target = resolve_upstream(ep, PROTOCOL_ANTHROPIC)
    assert target is not None
    assert target.endpoint_protocol == PROTOCOL_ANTHROPIC
    assert target.url == "https://api.anthropic.com/v1/messages"


def test_resolve_anthropic_bridges_to_openai():
    ep = make_endpoint(openai_url="https://api.openai.com")
    target = resolve_upstream(ep, PROTOCOL_ANTHROPIC)
    assert target is not None
    assert target.endpoint_protocol == PROTOCOL_OPENAI
    assert target.url.endswith("/v1/chat/completions")


def test_resolve_openai_native():
    ep = make_endpoint(openai_url="https://api.openai.com/v1")
    target = resolve_upstream(ep, PROTOCOL_OPENAI)
    assert target is not None
    assert target.endpoint_protocol == PROTOCOL_OPENAI
    assert target.url == "https://api.openai.com/v1/chat/completions"


def test_resolve_openai_bridges_to_anthropic():
    ep = make_endpoint(anthropic_url="https://api.anthropic.com")
    target = resolve_upstream(ep, PROTOCOL_OPENAI)
    assert target is not None
    assert target.endpoint_protocol == PROTOCOL_ANTHROPIC


def test_resolve_native_only_skips_bridge():
    """allow_bridge=False should not bridge protocols."""
    ep = make_endpoint(openai_url="https://api.openai.com")
    assert resolve_upstream(ep, PROTOCOL_ANTHROPIC, allow_bridge=False) is None
    assert resolve_upstream(ep, PROTOCOL_OPENAI, allow_bridge=False) is not None


def test_resolve_prefers_native_when_both_exist():
    """If a provider speaks both protocols natively, never bridge."""
    ep = make_endpoint(
        openai_url="https://api.example.com/v1",
        anthropic_url="https://api.example.com/anthropic",
    )
    # OpenAI client → OpenAI endpoint, no translation.
    target = resolve_upstream(ep, PROTOCOL_OPENAI)
    assert target.endpoint_protocol == PROTOCOL_OPENAI
    # Anthropic client → Anthropic endpoint, no translation.
    target = resolve_upstream(ep, PROTOCOL_ANTHROPIC)
    assert target.endpoint_protocol == PROTOCOL_ANTHROPIC


def test_resolve_gemini_requires_native():
    ep = make_endpoint(openai_url="https://api.openai.com")
    assert resolve_upstream(ep, PROTOCOL_GEMINI) is None
    ep2 = make_endpoint(gemini_url="https://generativelanguage.googleapis.com/v1beta/models/x:generateContent")
    target = resolve_upstream(ep2, PROTOCOL_GEMINI)
    assert target is not None
    assert target.endpoint_protocol == PROTOCOL_GEMINI


def test_resolve_unknown_protocol_returns_none():
    ep = make_endpoint(openai_url="https://api.openai.com")
    assert resolve_upstream(ep, "unknown") is None


def test_resolve_no_url_returns_none():
    ep = make_endpoint()
    assert resolve_upstream(ep, PROTOCOL_OPENAI) is None
    assert resolve_upstream(ep, PROTOCOL_ANTHROPIC) is None
    assert resolve_upstream(ep, PROTOCOL_GEMINI) is None


# ── build_headers ────────────────────────────────────────────────────────────


def test_headers_anthropic_uses_x_api_key_even_when_provider_says_authorization():
    ep = make_endpoint(api_key="sk-anthropic", api_key_header="Authorization")
    headers = build_headers(ep, PROTOCOL_ANTHROPIC)
    assert headers["x-api-key"] == "sk-anthropic"
    assert "Authorization" not in headers
    assert headers["anthropic-version"] == "2023-06-01"


def test_headers_openai_default_authorization_bearer():
    ep = make_endpoint(api_key="sk-openai")
    headers = build_headers(ep, PROTOCOL_OPENAI)
    assert headers["Authorization"] == "Bearer sk-openai"
    assert "x-api-key" not in headers


def test_headers_openai_custom_header_skips_bearer_prefix():
    ep = make_endpoint(api_key="sk-vendor", api_key_header="X-API-Key")
    headers = build_headers(ep, PROTOCOL_OPENAI)
    assert headers["X-API-Key"] == "sk-vendor"
    assert "Authorization" not in headers


def test_headers_extra_headers_can_override_defaults():
    ep = make_endpoint(api_key="sk-x", extra_headers={"User-Agent": "soloapi/test", "Authorization": "Bearer override"})
    headers = build_headers(ep, PROTOCOL_OPENAI)
    assert headers["User-Agent"] == "soloapi/test"
    assert headers["Authorization"] == "Bearer override"


def test_headers_no_api_key():
    ep = make_endpoint(api_key=None)
    headers = build_headers(ep, PROTOCOL_OPENAI)
    assert "Authorization" not in headers
    assert "x-api-key" not in headers


# ── iterate_endpoints / select_candidates ────────────────────────────────────


def test_iterate_skips_excluded():
    pool = ModelPoolEntry("kimi")
    pool.add_endpoint(make_endpoint(pid="a", weight=100, openai_url="https://a/v1"))
    pool.add_endpoint(make_endpoint(pid="b", weight=100, openai_url="https://b/v1"))
    pool.add_endpoint(make_endpoint(pid="c", weight=100, openai_url="https://c/v1"))

    cands = asyncio.run(select_candidates(pool, PROTOCOL_OPENAI, excluded=["a", "b"], max_attempts=4))
    assert len(cands) == 1
    assert cands[0][0].provider_id == "c"


def test_iterate_returns_empty_when_no_matching_protocol():
    pool = ModelPoolEntry("kimi")
    pool.add_endpoint(make_endpoint(pid="a", openai_url="https://a/v1"))
    cands = asyncio.run(select_candidates(pool, PROTOCOL_GEMINI, excluded=[], max_attempts=4))
    assert cands == []


def test_select_candidates_prefers_native_over_bridge():
    """Two providers serve the same model: one natively OpenAI, one only
    Anthropic. With an OpenAI client request, the native provider must
    come first."""
    pool = ModelPoolEntry("multi")
    bridged = make_endpoint(pid="anthropic-only", anthropic_url="https://an/v1")
    native = make_endpoint(pid="openai-native", openai_url="https://oa/v1")
    pool.add_endpoint(bridged)
    pool.add_endpoint(native)

    cands = asyncio.run(select_candidates(pool, PROTOCOL_OPENAI, excluded=[], max_attempts=4))
    # The first candidate must be the native one — no bridge needed.
    assert cands[0][0].provider_id == "openai-native"
    assert cands[0][1].endpoint_protocol == PROTOCOL_OPENAI
    # The bridge fallback comes second.
    if len(cands) > 1:
        assert cands[1][0].provider_id == "anthropic-only"
        assert cands[1][1].endpoint_protocol == PROTOCOL_ANTHROPIC


def test_select_candidates_no_bridge_when_native_available():
    """When the only provider is native, we don't synthesize a bridge."""
    pool = ModelPoolEntry("multi")
    pool.add_endpoint(make_endpoint(pid="a", openai_url="https://a/v1"))
    cands = asyncio.run(select_candidates(pool, PROTOCOL_OPENAI, excluded=[], max_attempts=4))
    assert len(cands) == 1
    assert cands[0][1].endpoint_protocol == PROTOCOL_OPENAI


def test_select_candidates_max_attempts_caps_results():
    pool = ModelPoolEntry("multi")
    for i in range(10):
        pool.add_endpoint(make_endpoint(pid=f"p{i}", openai_url=f"https://p{i}/v1"))
    cands = asyncio.run(select_candidates(pool, PROTOCOL_OPENAI, excluded=[], max_attempts=3))
    assert len(cands) == 3


def test_cooldown_for_status_levels():
    """Auth failures cool down longer than rate limits."""
    assert cooldown_for_status(401) > cooldown_for_status(429)
    assert cooldown_for_status(403) > cooldown_for_status(500)
    assert cooldown_for_status(429) < cooldown_for_status(500)


# ── ModelPoolEntry weighted random ───────────────────────────────────────────


def test_model_pool_entry_single_endpoint():
    pool = ModelPoolEntry("solo")
    pool.add_endpoint(make_endpoint(pid="a", weight=100))
    chosen = pool.select_by_random()
    assert chosen is not None
    assert chosen.provider_id == "a"


def test_model_pool_entry_zero_weight_treated_as_one():
    """Weights of 0 must not cause integer-range collapse."""
    pool = ModelPoolEntry("solo")
    pool.add_endpoint(make_endpoint(pid="a", weight=0))
    pool.add_endpoint(make_endpoint(pid="b", weight=0))
    # We just need to confirm no exception and a result is picked.
    assert pool.select_by_random() is not None


# ── UpstreamError ────────────────────────────────────────────────────────────


def test_upstream_error_carries_status_and_message():
    err = UpstreamError(429, "slow down")
    assert err.status_code == 429
    assert err.message == "slow down"
    assert "slow down" in str(err)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
