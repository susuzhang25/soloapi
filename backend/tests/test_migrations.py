"""Tests for the idempotent migration helpers."""
from __future__ import annotations

import asyncio
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _seed_legacy_db(path: Path) -> None:
    """Recreate the historical schema we migrate from."""
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    # Old providers table: ``priority`` instead of ``weight``.
    cur.execute(
        "CREATE TABLE providers ("
        "  id TEXT PRIMARY KEY, name TEXT, provider_type TEXT,"
        "  app_type TEXT DEFAULT 'generic', api_key TEXT, api_key_header TEXT,"
        "  base_url TEXT, supported_models JSON, priority INTEGER DEFAULT 100,"
        "  is_enabled BOOLEAN DEFAULT 1, created_at INTEGER DEFAULT 0,"
        "  updated_at INTEGER DEFAULT 0"
        ")"
    )
    cur.execute(
        "INSERT INTO providers (id, name, priority) VALUES "
        "('p1', 'Old', 80), ('p2', 'OldAlso', 200)"
    )
    # Old api_keys table without ``key_value``.
    cur.execute(
        "CREATE TABLE api_keys ("
        "  id TEXT PRIMARY KEY, key_hash TEXT, name TEXT,"
        "  is_active BOOLEAN, created_at INTEGER"
        ")"
    )
    # Old model_pricing keyed on ``id`` with provider_id column.
    cur.execute(
        "CREATE TABLE model_pricing ("
        "  id VARCHAR PRIMARY KEY,"
        "  provider_id VARCHAR,"
        "  model_id VARCHAR,"
        "  display_name VARCHAR,"
        "  input_cost_per_million VARCHAR,"
        "  output_cost_per_million VARCHAR,"
        "  cache_read_cost_per_million VARCHAR,"
        "  cache_creation_cost_per_million VARCHAR,"
        "  context_length INTEGER, max_output_tokens INTEGER,"
        "  supports_streaming BOOLEAN, supports_vision BOOLEAN,"
        "  supports_function_calling BOOLEAN, supports_json_mode BOOLEAN,"
        "  is_active BOOLEAN, updated_at INTEGER"
        ")"
    )
    cur.execute(
        "INSERT INTO model_pricing (id, provider_id, model_id, display_name, "
        "input_cost_per_million, output_cost_per_million, "
        "cache_read_cost_per_million, cache_creation_cost_per_million, "
        "supports_streaming, supports_vision, supports_function_calling, "
        "supports_json_mode, is_active, updated_at) VALUES "
        "('row-1', 'p1', 'GPT-4o', 'GPT-4o', '5', '15', '0', '0', "
        "  1, 0, 0, 0, 1, 1700000000),"
        "('row-2', 'p1', 'gpt-4o', 'gpt-4o', '5', '15', '0', '0', "
        "  1, 0, 0, 0, 1, 1700000001)"
    )
    # Old slim usage_daily_rollups.
    cur.execute(
        "CREATE TABLE usage_daily_rollups ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "  date TEXT, provider_id TEXT, model TEXT,"
        "  total_requests INTEGER, total_tokens INTEGER, total_cost REAL,"
        "  created_at INTEGER"
        ")"
    )
    cur.execute(
        "INSERT INTO usage_daily_rollups (date, provider_id, model, "
        "total_requests, total_tokens, total_cost) VALUES "
        "('2025-01-01', 'p1', 'gpt-4o', 5, 1000, 0.5)"
    )
    # Old provider_model_health without updated_at.
    cur.execute(
        "CREATE TABLE provider_model_health ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "  provider_id TEXT, model_id TEXT,"
        "  is_healthy BOOLEAN, error_message TEXT,"
        "  latency_ms INTEGER, last_check_at INTEGER, checked_by TEXT"
        ")"
    )
    conn.commit()
    conn.close()


def _column_names(path: Path, table: str) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    finally:
        conn.close()


def _row_count(path: Path, table: str) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def _pk_columns(path: Path, table: str) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall() if r[5]]
    finally:
        conn.close()


@pytest.fixture
def legacy_db(tmp_path):
    db = tmp_path / "legacy.db"
    _seed_legacy_db(db)
    return db


def _reset_singletons() -> None:
    from app.core import config as cfg
    cfg.get_settings.cache_clear()  # type: ignore[attr-defined]
    from app.db import engine as eng
    eng._engine = None
    eng._session_factory = None


def test_migrations_upgrade_legacy_database(legacy_db):
    """Run the migrations against a legacy DB and verify every drift fix."""
    from app.db.engine import create_all_tables, dispose_engine, init_engine

    async def go():
        init_engine(f"sqlite+aiosqlite:///{legacy_db.as_posix()}")
        await create_all_tables()
        await dispose_engine()

    asyncio.run(go())

    # api_keys gained ``key_value``.
    assert "key_value" in _column_names(legacy_db, "api_keys")

    # providers gained ``weight``; rows backfilled from priority.
    cols = _column_names(legacy_db, "providers")
    assert "weight" in cols
    conn = sqlite3.connect(legacy_db)
    try:
        rows = dict(conn.execute("SELECT id, weight FROM providers").fetchall())
    finally:
        conn.close()
    assert rows == {"p1": 80, "p2": 200}

    # provider_model_health gained ``updated_at``.
    assert "updated_at" in _column_names(legacy_db, "provider_model_health")

    # model_pricing was rebuilt: PK is model_id, no ``id`` / ``provider_id`` columns,
    # and case-insensitive duplicates were collapsed.
    mp_cols = _column_names(legacy_db, "model_pricing")
    assert _pk_columns(legacy_db, "model_pricing") == ["model_id"]
    assert "id" not in mp_cols
    assert "provider_id" not in mp_cols
    assert _row_count(legacy_db, "model_pricing") == 1  # both rows collapsed

    # usage_daily_rollups was dropped and recreated with the modern schema.
    rollup_cols = _column_names(legacy_db, "usage_daily_rollups")
    for required in ("hour", "input_tokens", "success_count", "app_type"):
        assert required in rollup_cols
    assert _row_count(legacy_db, "usage_daily_rollups") == 0

    _reset_singletons()


def test_migrations_are_idempotent(legacy_db):
    """Running migrations twice must not raise or change anything."""
    from app.db.engine import create_all_tables, dispose_engine, init_engine

    async def go():
        init_engine(f"sqlite+aiosqlite:///{legacy_db.as_posix()}")
        await create_all_tables()
        await dispose_engine()

    asyncio.run(go())
    after_first = _column_names(legacy_db, "model_pricing")
    asyncio.run(go())
    after_second = _column_names(legacy_db, "model_pricing")
    assert after_first == after_second
    _reset_singletons()
