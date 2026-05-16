"""End-to-end tests for the admin and auth APIs.

These tests boot the full FastAPI app against a temp SQLite file, exercise
``/auth/*``, ``/api/admin/*`` and ``/api/user/*`` and assert the response
shapes the frontend depends on.
"""
from __future__ import annotations

import asyncio
import sys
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
    """Boot the full app on a temp DB."""
    db = tmp_path / "admin.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.setenv("REQUIRE_AUTH", "false")

    from app.core.config import get_settings
    get_settings.cache_clear()  # type: ignore[attr-defined]

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c

    _reset_singletons()


def _login_admin(client: TestClient, *, username: str = "admin", password: str = "secret") -> str:
    """Register the first admin and log in. Returns the session token."""
    r = client.get("/auth/setup-status")
    assert r.status_code == 200
    if r.json()["needs_setup"]:
        client.post("/auth/register-admin", json={"username": username, "password": password})
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


# ── Auth ─────────────────────────────────────────────────────────────────────


def test_setup_then_login(client):
    r = client.get("/auth/setup-status")
    assert r.status_code == 200
    assert r.json()["needs_setup"] is True

    r = client.post("/auth/register-admin", json={"username": "boss", "password": "p@ss"})
    assert r.status_code == 200
    assert r.json()["role"] == "admin"

    r = client.get("/auth/setup-status")
    assert r.json()["needs_setup"] is False

    # Wrong password
    r = client.post("/auth/login", json={"username": "boss", "password": "nope"})
    assert r.status_code == 401

    # Right password
    r = client.post("/auth/login", json={"username": "boss", "password": "p@ss"})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "admin"
    assert body["token"]


def test_register_admin_blocked_after_first(client):
    client.post("/auth/register-admin", json={"username": "first", "password": "p"})
    r = client.post("/auth/register-admin", json={"username": "second", "password": "p"})
    assert r.status_code == 403


def test_admin_routes_require_token(client):
    # Without token
    r = client.get("/api/admin/providers")
    assert r.status_code == 401


def test_admin_routes_reject_non_admin_session(client):
    # Make an admin (so setup is done) plus a normal user.
    _login_admin(client, username="admin1", password="p1")
    token_admin = _login_admin(client, username="admin1", password="p1")
    r = client.post(
        "/api/admin/users",
        headers={"Authorization": f"Bearer {token_admin}"},
        json={"username": "joe", "display_name": "Joe", "role": "user", "password": "u-pass"},
    )
    assert r.status_code == 201, r.text

    # Login as joe — admin already set their password during creation.
    r = client.post("/auth/login", json={"username": "joe", "password": "u-pass"})
    assert r.status_code == 200
    joe_token = r.json()["token"]

    # joe cannot hit admin routes
    r = client.get("/api/admin/providers", headers={"Authorization": f"Bearer {joe_token}"})
    assert r.status_code == 403

    # joe can hit user routes
    r = client.get("/api/user/dashboard", headers={"Authorization": f"Bearer {joe_token}"})
    assert r.status_code == 200


# ── Provider CRUD ────────────────────────────────────────────────────────────


def test_provider_full_lifecycle(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    # Empty list initially.
    r = client.get("/api/admin/providers", headers=headers)
    assert r.status_code == 200
    assert r.json() == []

    # Create.
    r = client.post(
        "/api/admin/providers",
        headers=headers,
        json={
            "name": "Provider X",
            "provider_type": "openai_compatible",
            "api_key": "sk-x",
            "base_url": "https://x.example/v1",
            "supported_models": ["foo-1", "Foo-2"],
        },
    )
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert sorted(r.json()["created_mappings"]) == ["foo-1", "foo-2"]
    assert sorted(r.json()["created_pricings"]) == ["foo-1", "foo-2"]

    # List + filter by model fragment.
    r = client.get("/api/admin/providers?model=foo", headers=headers)
    assert r.status_code == 200
    assert any(p["id"] == pid for p in r.json())

    # Get one.
    r = client.get(f"/api/admin/providers/{pid}", headers=headers)
    assert r.status_code == 200
    assert r.json()["name"] == "Provider X"

    # Update.
    r = client.put(
        f"/api/admin/providers/{pid}",
        headers=headers,
        json={"name": "Provider X v2", "supported_models": ["foo-1", "Foo-2", "bar-3"]},
    )
    assert r.status_code == 200
    assert "bar-3" in r.json()["created_mappings"]

    # Toggle disable.
    r = client.post(f"/api/admin/providers/{pid}/enable?enabled=false", headers=headers)
    assert r.status_code == 200

    # Delete.
    r = client.delete(f"/api/admin/providers/{pid}", headers=headers)
    assert r.status_code == 200
    assert r.json()["deleted"] is True

    # Now empty again.
    assert client.get("/api/admin/providers", headers=headers).json() == []


# ── Provider keys ────────────────────────────────────────────────────────────


def test_provider_keys_crud(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    pid = client.post(
        "/api/admin/providers", headers=headers,
        json={
            "name": "P", "provider_type": "openai_compatible",
            "api_key": "sk-default", "base_url": "https://p.example/v1",
            "supported_models": ["m"],
        },
    ).json()["id"]

    # Add a pool key.
    r = client.post(
        "/api/admin/provider-keys", headers=headers,
        json={"provider_id": pid, "name": "primary", "api_key": "sk-pool-1"},
    )
    assert r.status_code == 201, r.text
    kid = r.json()["id"]

    # Reveal returns plaintext.
    r = client.get(f"/api/admin/provider-keys/{kid}/reveal", headers=headers)
    assert r.status_code == 200
    assert r.json()["api_key"] == "sk-pool-1"

    # List filtered by provider.
    r = client.get(f"/api/admin/provider-keys?provider_id={pid}", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 1

    # Disable + enable.
    assert client.post(f"/api/admin/provider-keys/{kid}/disable", headers=headers).status_code == 200
    assert client.post(f"/api/admin/provider-keys/{kid}/enable", headers=headers).status_code == 200

    # Delete.
    assert client.delete(f"/api/admin/provider-keys/{kid}", headers=headers).status_code == 204


def test_provider_key_404_on_missing_provider(client):
    token = _login_admin(client)
    r = client.post(
        "/api/admin/provider-keys",
        headers={"Authorization": f"Bearer {token}"},
        json={"provider_id": "ghost", "name": "x", "api_key": "k"},
    )
    assert r.status_code == 404


# ── Model mappings ───────────────────────────────────────────────────────────


def test_model_mappings_crud(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    pid = client.post(
        "/api/admin/providers", headers=headers,
        json={
            "name": "P", "provider_type": "openai_compatible",
            "api_key": "k", "base_url": "https://p.example/v1",
            "supported_models": ["m1"],
        },
    ).json()["id"]

    # Create mapping for a *new* platform model.
    r = client.post(
        "/api/admin/model-mappings", headers=headers,
        json={"platform_model": "alias-x", "provider_id": pid, "provider_model": "m1"},
    )
    assert r.status_code == 201, r.text
    mid = r.json()["id"]

    # Duplicate creates a 409.
    r = client.post(
        "/api/admin/model-mappings", headers=headers,
        json={"platform_model": "alias-x", "provider_id": pid, "provider_model": "m1"},
    )
    assert r.status_code == 409

    # List filtered.
    r = client.get(f"/api/admin/model-mappings?provider_id={pid}", headers=headers)
    assert r.status_code == 200
    assert any(row["id"] == mid for row in r.json())

    # Update.
    r = client.put(
        f"/api/admin/model-mappings/{mid}?provider_model=m1-v2",
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["provider_model"] == "m1-v2"

    # Delete.
    assert client.delete(f"/api/admin/model-mappings/{mid}", headers=headers).status_code == 204


# ── Model pricing ────────────────────────────────────────────────────────────


def test_model_pricing_sync_and_update(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/api/admin/providers", headers=headers,
        json={
            "name": "P", "provider_type": "openai_compatible",
            "api_key": "k", "base_url": "https://p.example/v1",
            "supported_models": ["GPT-A", "gpt-b"],
        },
    )

    # Sync (rows already created by the provider POST, so this should be a no-op
    # for those models — but the endpoint must still succeed).
    r = client.post("/api/admin/model-pricing/sync", headers=headers)
    assert r.status_code == 200

    # List.
    r = client.get("/api/admin/model-pricing", headers=headers)
    assert r.status_code == 200
    rows = r.json()
    ids = {row["model_id"] for row in rows}
    assert {"gpt-a", "gpt-b"} <= ids

    # Update one.
    r = client.put(
        "/api/admin/model-pricing/gpt-a", headers=headers,
        json={"input_cost_per_million": "5.5", "output_cost_per_million": "11"},
    )
    assert r.status_code == 200
    assert r.json()["input_cost_per_million"] == "5.5"

    # Summary.
    r = client.get("/api/admin/model-pricing/summary", headers=headers)
    assert r.status_code == 200
    assert r.json()["total"] >= 2
    assert r.json()["provider_count"] >= 1


# ── Virtual API keys ─────────────────────────────────────────────────────────


def test_virtual_api_keys_lifecycle(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    # Create.
    r = client.post(
        "/api/admin/api-keys", headers=headers,
        json={"name": "ci-key", "tags": "[\"ci\"]"},
    )
    assert r.status_code == 201, r.text
    kid = r.json()["id"]
    raw = r.json()["raw_key"]
    assert raw.startswith("sk-solo-")

    # List.
    r = client.get("/api/admin/api-keys", headers=headers)
    assert r.status_code == 200
    assert any(k["id"] == kid for k in r.json())

    # Get.
    r = client.get(f"/api/admin/api-keys/{kid}", headers=headers)
    assert r.status_code == 200
    assert r.json()["name"] == "ci-key"

    # Revoke + enable.
    assert client.post(f"/api/admin/api-keys/{kid}/revoke", headers=headers).status_code == 200
    assert client.post(f"/api/admin/api-keys/{kid}/enable", headers=headers).status_code == 200

    # Delete.
    assert client.delete(f"/api/admin/api-keys/{kid}", headers=headers).status_code == 204


# ── Users ────────────────────────────────────────────────────────────────────


def test_user_crud_and_balance_adjust(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    # List always at least includes the admin we just created.
    r = client.get("/api/admin/users", headers=headers)
    assert r.status_code == 200
    assert any(u["role"] == "admin" for u in r.json())

    # Create a user.
    r = client.post(
        "/api/admin/users", headers=headers,
        json={"username": "joe", "display_name": "Joe", "role": "user", "password": "joe-pass"},
    )
    assert r.status_code == 201, r.text
    uid = r.json()["id"]

    # Duplicate username.
    r = client.post(
        "/api/admin/users", headers=headers,
        json={"username": "joe", "display_name": "Other", "password": "anotherpwd"},
    )
    assert r.status_code == 409

    # Get.
    r = client.get(f"/api/admin/users/{uid}", headers=headers)
    assert r.status_code == 200
    assert r.json()["balance"] == "0"

    # Adjust balance.
    r = client.post(
        f"/api/admin/users/{uid}/balance", headers=headers,
        json={"amount": "10.50", "description": "topup"},
    )
    assert r.status_code == 200
    assert r.json()["balance"] == "10.50"

    # Deduct.
    r = client.post(
        f"/api/admin/users/{uid}/balance", headers=headers,
        json={"amount": "-2.50"},
    )
    assert r.status_code == 200
    assert r.json()["balance"] == "8.00"

    # Transactions.
    r = client.get(f"/api/admin/users/{uid}/transactions", headers=headers)
    assert r.status_code == 200
    assert len(r.json()) == 2

    # Delete.
    assert client.delete(f"/api/admin/users/{uid}", headers=headers).status_code == 204


# ── Password management ─────────────────────────────────────────────────────


def test_change_my_password_flow(client):
    """A user can change their own password by supplying the old one."""
    token = _login_admin(client, username="alice", password="orig-pass")
    headers = {"Authorization": f"Bearer {token}"}

    # Wrong old password is rejected.
    r = client.post(
        "/api/user/me/password", headers=headers,
        json={"old_password": "wrong", "new_password": "new-pass"},
    )
    assert r.status_code == 400

    # Right old password succeeds.
    r = client.post(
        "/api/user/me/password", headers=headers,
        json={"old_password": "orig-pass", "new_password": "new-pass"},
    )
    assert r.status_code == 200

    # Old password no longer works.
    r = client.post("/auth/login", json={"username": "alice", "password": "orig-pass"})
    assert r.status_code == 401

    # New one does.
    r = client.post("/auth/login", json={"username": "alice", "password": "new-pass"})
    assert r.status_code == 200


def test_admin_reset_password_flow(client):
    """Admin can force a new password without knowing the old one."""
    admin_token = _login_admin(client, username="admin", password="admin-pass")
    admin_h = {"Authorization": f"Bearer {admin_token}"}

    r = client.post(
        "/api/admin/users", headers=admin_h,
        json={"username": "bob", "display_name": "Bob", "password": "first-pwd"},
    )
    assert r.status_code == 201
    bob_id = r.json()["id"]

    # Bob can log in with the password the admin set.
    r = client.post("/auth/login", json={"username": "bob", "password": "first-pwd"})
    assert r.status_code == 200

    # Admin resets the password.
    r = client.post(
        f"/api/admin/users/{bob_id}/reset-password", headers=admin_h,
        json={"new_password": "fresh-one"},
    )
    assert r.status_code == 200

    # Old password fails, new one works.
    assert client.post("/auth/login", json={"username": "bob", "password": "first-pwd"}).status_code == 401
    assert client.post("/auth/login", json={"username": "bob", "password": "fresh-one"}).status_code == 200


def test_admin_reset_password_requires_admin(client):
    """A regular user cannot reset somebody else's password."""
    admin_token = _login_admin(client, username="rootuser", password="root-pwd")
    admin_h = {"Authorization": f"Bearer {admin_token}"}

    client.post(
        "/api/admin/users", headers=admin_h,
        json={"username": "victim", "display_name": "V", "password": "victim-pwd"},
    )
    client.post(
        "/api/admin/users", headers=admin_h,
        json={"username": "attacker", "display_name": "A", "password": "atk-pwd"},
    )
    atk_token = client.post(
        "/auth/login", json={"username": "attacker", "password": "atk-pwd"},
    ).json()["token"]

    r = client.post(
        f"/api/admin/users/some-id/reset-password",
        headers={"Authorization": f"Bearer {atk_token}"},
        json={"new_password": "owned"},
    )
    assert r.status_code == 403


def test_admin_reset_password_404_for_unknown_user(client):
    token = _login_admin(client)
    r = client.post(
        "/api/admin/users/not-real/reset-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"new_password": "whatever"},
    )
    assert r.status_code == 404


def test_get_me_returns_current_profile(client):
    """``GET /api/user/me`` returns the session owner's profile."""
    token = _login_admin(client, username="me-test", password="me-pass")
    r = client.get("/api/user/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == "me-test"
    assert body["role"] == "admin"
    # Password hash must never leak through this endpoint.
    assert "password_hash" not in body


# ── Dashboard / dashboard endpoints ─────────────────────────────────────────


def test_dashboard_endpoints(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    r = client.get("/api/admin/dashboard", headers=headers)
    assert r.status_code == 200
    body = r.json()
    for key in ("total_users", "active_api_keys", "active_providers", "today", "total"):
        assert key in body

    r = client.get("/api/admin/stats?hours=24", headers=headers)
    assert r.status_code == 200
    assert "total_requests" in r.json()

    r = client.get("/api/admin/health", headers=headers)
    assert r.status_code == 200
    assert "providers" in r.json()


def test_circuit_breakers_reset(client):
    token = _login_admin(client)
    r = client.post("/api/admin/circuit-breakers/reset", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert "reset" in r.json()


def test_reload_providers(client):
    token = _login_admin(client)
    r = client.post("/api/admin/reload", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert "count" in r.json()


# ── Backup ───────────────────────────────────────────────────────────────────


def test_backup_lifecycle(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    r = client.get("/api/admin/backup/status", headers=headers)
    assert r.status_code == 200
    assert "running" in r.json()

    r = client.post("/api/admin/backup/now", headers=headers)
    assert r.status_code == 200
    fname = r.json()["filename"]
    assert fname.endswith(".db")

    r = client.get("/api/admin/backup/list", headers=headers)
    assert r.status_code == 200
    assert any(b["filename"] == fname for b in r.json())

    r = client.delete(f"/api/admin/backup/{fname}", headers=headers)
    assert r.status_code == 204


def test_backup_database_download(client):
    token = _login_admin(client)
    r = client.get("/api/admin/backup/database/download",
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/octet-stream"


# ── User-facing routes ───────────────────────────────────────────────────────


def test_user_dashboard_and_keys(client):
    token = _login_admin(client)
    headers = {"Authorization": f"Bearer {token}"}

    # Admin can hit /api/user/* too — they're a user themselves.
    r = client.get("/api/user/dashboard", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert "balance" in body
    assert "today" in body

    # Create my own API key.
    r = client.post("/api/user/api-keys?name=my-key", headers=headers)
    assert r.status_code == 201
    kid = r.json()["id"]

    r = client.get("/api/user/api-keys", headers=headers)
    assert r.status_code == 200
    assert any(k["id"] == kid for k in r.json())

    # Delete it.
    assert client.delete(f"/api/user/api-keys/{kid}", headers=headers).status_code == 204
