"""Shared fixtures and test utilities for SoloAPI backend tests."""
import os
from decimal import Decimal

import psycopg
import pytest
import pytest_asyncio
from django.db import connections

# ── Cache clearing ─────────────────────────────────────────────────────────────

def pytest_addoption(parser):
    parser.addoption(
        "--run-performance",
        action="store_true",
        default=False,
        help="Run tests marked as performance, including environment-sensitive latency thresholds.",
    )
    parser.addoption(
        "--terminate-test-db-backends",
        action="store_true",
        default=False,
        help="After the session, terminate stray connections to the default PostgreSQL test database.",
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "performance: environment-sensitive throughput or latency checks; skipped unless --run-performance is set",
    )


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-performance"):
        return
    skip_performance = pytest.mark.skip(reason="need --run-performance option to run")
    for item in items:
        if "performance" in item.keywords:
            item.add_marker(skip_performance)


def _clear_mapping_attr(obj, name):
    value = getattr(obj, name, None)
    if hasattr(value, "clear"):
        value.clear()


def _set_attr_if_present(obj, name, value):
    if hasattr(obj, name):
        setattr(obj, name, value)


def reset_proxy_caches_for_tests():
    """Best-effort reset for in-process proxy caches between tests."""
    from gateway.services import key_pool
    from gateway.services.key_pool import KeyPool
    from gateway.services.provider_state import ProviderStateManager

    if hasattr(key_pool, "_key_cache"):
        key_pool._key_cache.clear()
    _clear_mapping_attr(KeyPool, "_round_robin_idx")
    _clear_mapping_attr(KeyPool, "_cache_version")
    _set_attr_if_present(ProviderStateManager, "_providers_cache", [])
    _set_attr_if_present(ProviderStateManager, "_cache_at", 0.0)
    _set_attr_if_present(ProviderStateManager, "_cache_version", "0")


@pytest.fixture(autouse=True)
def clear_proxy_caches():
    """Clear all module-level in-process caches between tests to prevent leakage."""
    reset_proxy_caches_for_tests()

    yield

    reset_proxy_caches_for_tests()
    connections.close_all()


@pytest.fixture(scope="session", autouse=True)
def terminate_test_db_backends_after_session(django_db_setup, django_db_blocker, pytestconfig):
    """Terminate stray sessions for the default PostgreSQL test database.

    Async Django clients can leave connections open long enough for
    pytest-django's database teardown to fail on Windows/CI. The termination is
    opt-in because it can kill another concurrent pytest process that happens to
    use the same test database name. When enabled, it is restricted to DB names
    starting with ``test_`` and the configured default connection. Extend it if
    future tests add more database aliases.
    """
    yield

    if not (pytestconfig.getoption("--terminate-test-db-backends") or os.getenv("CI")):
        return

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

    with psycopg.connect(**connect_kwargs) as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid() AND state = 'idle'
                """,
            (db_name,),
        )


# ── Common fixtures ────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def api_key_user(transactional_db):
    """Create a test user + API key. Returns (raw_token, api_key_obj)."""
    from gateway.models import ApiKey
    from gateway.services.api_keys import api_key_digest

    from apps.users.models import User

    user = await User.objects.acreate(
        username="testuser",
        email="test@example.com",
        balance=Decimal("100.00"),
    )
    raw = "sk-test-000000000000000000000000000000000000"
    key_hash = api_key_digest(raw)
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
