"""Pin the response shapes that the Vue frontend reads.

Each test asserts the exact set of top-level keys the frontend's TypeScript
types declare. The test will fail the moment a backend rename / removal
diverges from a frontend file, before users ever see it.

Source of truth for the expected shapes:
- ``frontend/src/lib/dashboard-api.ts``
- ``frontend/src/lib/request-log-api.ts``
- ``frontend/src/lib/provider-api.ts``
- ``frontend/src/lib/user-api.ts``
- ``frontend/src/lib/settings-api.ts``
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _reset_singletons() -> None:
    from app.core import config as cfg
    cfg.get_settings.cache_clear()  # type: ignore[attr-defined]
    from app.services import (
        api_key_service, cost_service, key_pool_service, metrics_service,
        model_mapping_service, model_pool, provider_pool, quota_service,
        session_service, user_service,
    )
    api_key_service._api_key_service = None
    cost_service._cost_service = None
    key_pool_service._instance = None
    metrics_service._metrics_service = None
    model_mapping_service._instance = None
    model_pool._model_pool = None
    provider_pool._pool = None
    quota_service._quota_service = None
    session_service._session_service = None
    user_service._user_service = None


@pytest.fixture
def client(monkeypatch, tmp_path):
    db = tmp_path / "contract.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.setenv("REQUIRE_AUTH", "false")
    from app.core.config import get_settings
    get_settings.cache_clear()  # type: ignore[attr-defined]
    from app.main import create_app
    with TestClient(create_app()) as c:
        yield c
    _reset_singletons()


@pytest.fixture
def admin_token(client):
    client.post("/auth/register-admin", json={"username": "ci", "password": "p"})
    r = client.post("/auth/login", json={"username": "ci", "password": "p"})
    return r.json()["token"]


# ── Helpers ──────────────────────────────────────────────────────────────────


def _assert_keys(payload: dict, expected: set[str]) -> None:
    """Fail with a clear diff if ``payload`` doesn't include every expected key."""
    missing = expected - set(payload)
    assert not missing, f"missing keys {sorted(missing)} in {sorted(payload)}"


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ── /auth/setup-status ───────────────────────────────────────────────────────


def test_setup_status_shape(client):
    r = client.get("/auth/setup-status")
    assert r.status_code == 200
    _assert_keys(r.json(), {"needs_setup"})


# ── /auth/login response shape (LoginView consumes this directly) ────────────


def test_login_response_shape(client, admin_token):
    r = client.post("/auth/login", json={"username": "ci", "password": "p"})
    assert r.status_code == 200
    _assert_keys(r.json(), {"user_id", "username", "display_name", "role", "token"})


# ── /api/admin/dashboard ─────────────────────────────────────────────────────


def test_admin_dashboard_shape(client, admin_token):
    r = client.get("/api/admin/dashboard", headers=_h(admin_token))
    assert r.status_code == 200
    body = r.json()
    _assert_keys(body, {
        "total_users", "admin_users", "total_balance",
        "active_api_keys", "active_providers",
        "today", "total",
    })
    _assert_keys(body["today"], {"requests", "success", "errors", "input_tokens", "output_tokens", "cost_usd"})
    _assert_keys(body["total"], {"requests", "success", "errors", "input_tokens", "output_tokens", "cost_usd", "avg_latency_ms"})


# ── /api/user/dashboard ──────────────────────────────────────────────────────


def test_user_dashboard_shape(client, admin_token):
    r = client.get("/api/user/dashboard", headers=_h(admin_token))
    assert r.status_code == 200
    body = r.json()
    _assert_keys(body, {"balance", "active_api_keys", "today", "total"})


# ── /api/admin/providers ─────────────────────────────────────────────────────


def test_provider_list_item_shape(client, admin_token):
    client.post(
        "/api/admin/providers", headers=_h(admin_token),
        json={
            "name": "P", "provider_type": "openai_compatible",
            "api_key": "k", "base_url": "https://p.example/v1",
            "supported_models": ["m"],
        },
    )
    r = client.get("/api/admin/providers", headers=_h(admin_token))
    assert r.status_code == 200
    rows = r.json()
    assert rows
    item = rows[0]
    # The Vue ProviderRecord type expects all of these fields.
    for key in (
        "id", "name", "provider_type", "app_type", "api_key", "base_url",
        "default_model", "supported_models", "category", "weight",
        "limit_daily_usd", "limit_monthly_usd",
        "is_enabled", "in_failover_queue",
        "config", "created_at", "updated_at",
    ):
        assert key in item, f"provider record missing {key!r}"


# ── /api/admin/provider-keys ─────────────────────────────────────────────────


def test_provider_key_shape(client, admin_token):
    pid = client.post(
        "/api/admin/providers", headers=_h(admin_token),
        json={"name": "P", "provider_type": "openai_compatible",
              "api_key": "k", "base_url": "https://p.example/v1",
              "supported_models": ["m"]},
    ).json()["id"]
    r = client.post(
        "/api/admin/provider-keys", headers=_h(admin_token),
        json={"provider_id": pid, "name": "primary", "api_key": "sk-x"},
    )
    assert r.status_code == 201
    body = r.json()
    _assert_keys(body, {
        "id", "provider_id", "name", "key_preview",
        "is_active", "in_cooldown", "cooldown_until",
        "total_requests", "total_errors",
        "last_used_at", "last_error_at", "last_error",
        "weight", "notes", "created_at",
    })


# ── /api/admin/request-logs ──────────────────────────────────────────────────


def test_request_logs_pagination_shape(client, admin_token):
    r = client.get("/api/admin/request-logs", headers=_h(admin_token))
    assert r.status_code == 200
    body = r.json()
    _assert_keys(body, {"total", "page", "page_size", "items"})


# ── /api/admin/model-pricing ─────────────────────────────────────────────────


def test_model_pricing_list_shape(client, admin_token):
    # Insert a row directly so the response contains real data.
    from sqlalchemy import text as sql
    from app.db.engine import get_session

    async def seed():
        async with get_session() as session:
            await session.execute(sql(
                "INSERT INTO model_pricing (model_id, display_name, "
                "input_cost_per_million, output_cost_per_million, "
                "cache_read_cost_per_million, cache_creation_cost_per_million, "
                "supports_streaming, supports_vision, supports_function_calling, "
                "supports_json_mode, is_active, updated_at) "
                "VALUES ('p-test', 'P-Test', '1.0', '2.0', '0', '0', "
                "  1, 0, 0, 0, 1, :ts)"
            ), {"ts": int(time.time())})
            await session.commit()
    asyncio.run(seed())

    r = client.get("/api/admin/model-pricing", headers=_h(admin_token))
    assert r.status_code == 200
    rows = r.json()
    assert rows
    item = rows[0]
    for key in (
        "model_id", "display_name",
        "input_cost_per_million", "output_cost_per_million",
        "cache_read_cost_per_million", "cache_creation_cost_per_million",
        "supports_streaming", "supports_vision",
        "supports_function_calling", "supports_json_mode",
        "is_active", "updated_at",
        "providers",  # extra field for the pricing UI
    ):
        assert key in item, f"pricing row missing {key!r}"


# ── /api/admin/users ─────────────────────────────────────────────────────────


def test_user_record_shape(client, admin_token):
    r = client.get("/api/admin/users", headers=_h(admin_token))
    assert r.status_code == 200
    rows = r.json()
    assert rows
    user = rows[0]
    _assert_keys(user, {
        "id", "username", "email", "display_name",
        "role", "status", "balance",
        "notes", "created_at", "updated_at", "last_login_at",
    })


# ── /api/admin/api-keys ──────────────────────────────────────────────────────


def test_api_key_record_shape(client, admin_token):
    created = client.post(
        "/api/admin/api-keys", headers=_h(admin_token),
        json={"name": "k", "tags": "[]"},
    ).json()
    _assert_keys(created, {
        "id", "name", "key_prefix", "key_value", "user_id", "tags",
        "is_active", "expires_at", "rate_limit_per_minute", "daily_limit_usd",
        "total_requests", "total_cost_usd",
        "created_at", "last_used_at", "raw_key",  # raw_key only on creation
    })


# ── /api/admin/backup/* ──────────────────────────────────────────────────────


def test_backup_status_and_create_shape(client, admin_token):
    r = client.get("/api/admin/backup/status", headers=_h(admin_token))
    assert r.status_code == 200
    _assert_keys(r.json(), {"running", "frequency", "last_backup_at", "next_backup_at"})

    r = client.post("/api/admin/backup/now", headers=_h(admin_token))
    assert r.status_code == 200
    _assert_keys(r.json(), {"filename", "size_bytes", "created_at", "reason"})


# ── /api/admin/health ────────────────────────────────────────────────────────


def test_provider_health_shape(client, admin_token):
    r = client.get("/api/admin/health", headers=_h(admin_token))
    assert r.status_code == 200
    body = r.json()
    assert "providers" in body
