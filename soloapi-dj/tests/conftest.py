"""Shared fixtures and test utilities for soloapi-dj tests."""
import hashlib
from decimal import Decimal

import pytest
import pytest_asyncio


# ── Cache clearing ─────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def clear_proxy_caches():
    """Clear all module-level in-process caches between tests to prevent leakage."""
    import gateway.api.proxy as proxy
    from gateway.services.key_pool import _key_cache, KeyPool

    proxy._auth_cache.clear()
    proxy._provider_cache.clear()
    proxy._quota_cache.clear()
    _key_cache.clear()
    KeyPool._round_robin_idx.clear()

    yield

    proxy._auth_cache.clear()
    proxy._provider_cache.clear()
    proxy._quota_cache.clear()
    _key_cache.clear()
    KeyPool._round_robin_idx.clear()


# ── Common fixtures ────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def api_key_user(transactional_db):
    """Create a test user + API key. Returns (raw_token, api_key_obj)."""
    from gateway.models import ApiKey, User

    user = await User.objects.acreate(
        username="testuser",
        email="test@example.com",
        balance=Decimal("100.00"),
    )
    raw = "sk-test-000000000000000000000000000000000000"
    key_hash = hashlib.sha256(raw.encode()).hexdigest()
    api_key = await ApiKey.objects.acreate(
        key_hash=key_hash,
        key_prefix="sk-test-0000",
        name="Test Key",
        is_active=True,
        user=user,
    )
    return raw, api_key


# ── Response helpers ────────────────────────────────────────────────────────────

def openai_chat_response(model="test-model", content="hello from upstream"):
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
    }


def anthropic_response(model="claude-test", text="hello from upstream"):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 5, "output_tokens": 7},
    }
