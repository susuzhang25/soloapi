"""Smoke test: the full FastAPI lifespan starts and stops cleanly."""
from __future__ import annotations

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


def test_app_starts_and_serves_health(monkeypatch, tmp_path):
    db = tmp_path / "lifespan.db"
    monkeypatch.setenv("DB_PATH", str(db))
    monkeypatch.setenv("REQUIRE_AUTH", "false")

    from app.core.config import get_settings
    get_settings.cache_clear()  # type: ignore[attr-defined]

    from app.main import create_app

    app = create_app()
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        # /v1/models works once the model pool is initialised (empty here).
        r = client.get("/v1/models")
        assert r.status_code == 200
        assert r.json()["object"] == "list"

    _reset_singletons()
