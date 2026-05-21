"""Shared fixtures and test utilities for SoloAPI backend tests."""
import hashlib
from decimal import Decimal

import pytest
import pytest_asyncio
from django.db import connections
import psycopg


# ── Cache clearing ─────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def clear_proxy_caches():
    """Clear all module-level in-process caches between tests to prevent leakage."""
    from gateway.services.key_pool import _key_cache, KeyPool
    from gateway.services.provider_state import ProviderStateManager

    _key_cache.clear()
    KeyPool._round_robin_idx.clear()
    KeyPool._cache_version.clear()
    ProviderStateManager._providers_cache = []
    ProviderStateManager._cache_at = 0.0
    ProviderStateManager._cache_version = "0"

    yield

    _key_cache.clear()
    KeyPool._round_robin_idx.clear()
    KeyPool._cache_version.clear()
    ProviderStateManager._providers_cache = []
    ProviderStateManager._cache_at = 0.0
    ProviderStateManager._cache_version = "0"
    connections.close_all()


@pytest.fixture(scope="session", autouse=True)
def terminate_test_db_backends_after_session(django_db_setup, django_db_blocker):
    yield

    with django_db_blocker.unblock():
        db_settings = connections["default"].settings_dict.copy()

    db_name = db_settings.get("NAME") or ""
    if not db_name.startswith("test_"):
        return

    maintenance_db = "postgres"
    options = db_settings.get("OPTIONS") or {}
    connect_kwargs = {
        "dbname": maintenance_db,
        "user": db_settings.get("USER") or None,
        "password": db_settings.get("PASSWORD") or None,
        "host": db_settings.get("HOST") or None,
        "port": db_settings.get("PORT") or None,
        "autocommit": True,
    }
    if options.get("sslmode"):
        connect_kwargs["sslmode"] = options["sslmode"]

    connect_kwargs = {key: value for key, value in connect_kwargs.items() if value not in (None, "")}

    with psycopg.connect(**connect_kwargs) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
                """,
                (db_name,),
            )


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
