"""Idempotent schema migrations applied at startup.

This module patches drift between the on-disk SQLite schema and the current
ORM. Each migration is a no-op when already applied, so it's safe to run
every time the gateway starts.

We prefer this over Alembic because:
- the project ships SQLite + a single binary; a heavy migration framework
  is overkill;
- ``SQLModel.metadata.create_all`` already creates new tables / indexes for
  fresh deployments — these helpers only handle column-level patches that
  ``create_all`` cannot perform on existing tables.

Add new migration callbacks at the bottom of :func:`apply_migrations` and
make them safe to call repeatedly. Keep them small and well-commented.
"""
from __future__ import annotations

from sqlalchemy import text

from app.core.logger import get_logger
from app.db.engine import get_engine

logger = get_logger(__name__)


async def apply_migrations() -> None:
    """Run every migration in order. Each one is idempotent."""
    engine = get_engine()
    async with engine.begin() as conn:
        await _add_column_if_missing(conn, "api_keys", "key_value", "TEXT")
        await _add_column_if_missing(conn, "providers", "weight", "INTEGER")
        await _backfill_weight_from_priority(conn)
        await _fix_priority_not_null(conn)
        await _add_column_if_missing(conn, "provider_model_health", "updated_at", "INTEGER")
        await _maybe_rebuild_model_pricing(conn)
        await _rebuild_usage_daily_rollups_if_legacy(conn)


async def _column_exists(conn, table: str, column: str) -> bool:
    rows = (await conn.execute(text(f"PRAGMA table_info({table})"))).fetchall()
    return any(r[1] == column for r in rows)


async def _add_column_if_missing(conn, table: str, column: str, decl: str) -> None:
    """Add ``column`` with declaration ``decl`` if absent.

    SQLite's ``ALTER TABLE ADD COLUMN`` cannot specify NOT NULL without a
    default, so callers should use a permissive declaration and rely on the
    ORM defaults for new rows.
    """
    if await _column_exists(conn, table, column):
        return
    # Skip if the table itself doesn't exist yet — ``create_all`` will build it.
    rows = (await conn.execute(text(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=:t"
    ), {"t": table})).fetchall()
    if not rows:
        return
    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {decl}"))
    logger.info("schema_migration", table=table, action="add_column", column=column)


async def _backfill_weight_from_priority(conn) -> None:
    """Old DBs used ``priority``; the ORM uses ``weight`` instead.

    If both columns exist and weight is null, copy priority into weight.
    """
    has_priority = await _column_exists(conn, "providers", "priority")
    has_weight = await _column_exists(conn, "providers", "weight")
    if not (has_priority and has_weight):
        return
    result = await conn.execute(text(
        "UPDATE providers SET weight = COALESCE(weight, priority, 100) "
        "WHERE weight IS NULL"
    ))
    if result.rowcount:
        logger.info("schema_migration", action="backfill_weight_from_priority", rows=result.rowcount)


async def _fix_priority_not_null(conn) -> None:
    """The legacy ``providers.priority`` column has a NOT NULL constraint but
    the ORM no longer writes it. We give it a DEFAULT 100 so new INSERTs
    that omit it don't fail.

    SQLite doesn't support ALTER COLUMN, so we use a direct sqlite3 connection
    (bypassing SQLAlchemy's transaction management) to rebuild the table.
    """
    if not await _column_exists(conn, "providers", "priority"):
        return

    rows = (await conn.execute(text("PRAGMA table_info(providers)"))).fetchall()
    priority_row = next((r for r in rows if r[1] == "priority"), None)
    if priority_row is None:
        return
    notnull = priority_row[3]
    has_default = priority_row[4] is not None
    if not notnull or has_default:
        return  # Already nullable or has a default — nothing to do.

    logger.info("schema_migration", action="fix_priority_not_null", table="providers")

    # Use raw sqlite3 (synchronous) to avoid SQLAlchemy transaction/FK issues.
    import sqlite3 as _sqlite3
    from app.core.config import get_settings

    db_path = str(get_settings().db_abs_path)

    def _do_fix():
        c = _sqlite3.connect(db_path)
        try:
            c.execute("PRAGMA foreign_keys=OFF")
            c.execute("BEGIN")
            # Get column info
            col_rows = c.execute("PRAGMA table_info(providers)").fetchall()
            col_defs = []
            for r in col_rows:
                name, typ, nn, dflt, pk = r[1], r[2], r[3], r[4], r[5]
                if name == "priority":
                    col_defs.append(f"  {name} {typ} DEFAULT 100")
                elif pk:
                    col_defs.append(f"  {name} {typ} PRIMARY KEY")
                elif nn and dflt is None:
                    col_defs.append(f"  {name} {typ} NOT NULL")
                elif nn and dflt is not None:
                    col_defs.append(f"  {name} {typ} NOT NULL DEFAULT {dflt}")
                elif dflt is not None:
                    col_defs.append(f"  {name} {typ} DEFAULT {dflt}")
                else:
                    col_defs.append(f"  {name} {typ}")
            col_names = ", ".join(r[1] for r in col_rows)
            col_defs_sql = ",\n".join(col_defs)
            c.execute(f"CREATE TABLE _providers_new (\n{col_defs_sql}\n)")
            c.execute(f"INSERT INTO _providers_new ({col_names}) SELECT {col_names} FROM providers")
            c.execute("DROP TABLE providers")
            c.execute("ALTER TABLE _providers_new RENAME TO providers")
            c.execute("COMMIT")
            c.execute("PRAGMA foreign_keys=ON")
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    import asyncio
    await asyncio.to_thread(_do_fix)
    logger.info("schema_migration", action="fix_priority_not_null_done", table="providers")


async def _maybe_rebuild_model_pricing(conn) -> None:
    """Old schemas keyed ``model_pricing`` by an opaque ``id`` plus
    ``provider_id`` / ``model_id``. The current ORM uses ``model_id`` as the
    sole primary key so prices are global, not per-provider.

    If the legacy shape is detected, copy rows over (deduping on
    ``LOWER(model_id)``) and rebuild the table.
    """
    rows = (await conn.execute(text("PRAGMA table_info(model_pricing)"))).fetchall()
    if not rows:
        return
    columns = {r[1] for r in rows}
    pk_cols = [r[1] for r in rows if r[5]]  # column at index 5 is ``pk``
    needs_rebuild = pk_cols != ["model_id"] or "id" in columns
    if not needs_rebuild:
        return

    has_provider_id = "provider_id" in columns
    select_provider_id = "provider_id," if has_provider_id else "NULL AS provider_id,"

    await conn.execute(text(
        "CREATE TABLE IF NOT EXISTS _mp_new ("
        "  model_id VARCHAR PRIMARY KEY,"
        "  display_name VARCHAR NOT NULL,"
        "  input_cost_per_million VARCHAR DEFAULT '0',"
        "  output_cost_per_million VARCHAR DEFAULT '0',"
        "  cache_read_cost_per_million VARCHAR DEFAULT '0',"
        "  cache_creation_cost_per_million VARCHAR DEFAULT '0',"
        "  context_length INTEGER,"
        "  max_output_tokens INTEGER,"
        "  supports_streaming BOOLEAN DEFAULT 1,"
        "  supports_vision BOOLEAN DEFAULT 0,"
        "  supports_function_calling BOOLEAN DEFAULT 0,"
        "  supports_json_mode BOOLEAN DEFAULT 0,"
        "  is_active BOOLEAN DEFAULT 1,"
        "  updated_at INTEGER NOT NULL"
        ")"
    ))
    await conn.execute(text(
        "INSERT OR IGNORE INTO _mp_new ("
        "  model_id, display_name,"
        "  input_cost_per_million, output_cost_per_million,"
        "  cache_read_cost_per_million, cache_creation_cost_per_million,"
        "  context_length, max_output_tokens,"
        "  supports_streaming, supports_vision,"
        "  supports_function_calling, supports_json_mode,"
        "  is_active, updated_at"
        ") "
        "SELECT LOWER(model_id), display_name,"
        "       input_cost_per_million, output_cost_per_million,"
        "       cache_read_cost_per_million, cache_creation_cost_per_million,"
        "       context_length, max_output_tokens,"
        "       supports_streaming, supports_vision,"
        "       supports_function_calling, supports_json_mode,"
        "       is_active, COALESCE(updated_at, strftime('%s', 'now')) "
        "FROM model_pricing"
    ))
    await conn.execute(text("DROP TABLE model_pricing"))
    await conn.execute(text("ALTER TABLE _mp_new RENAME TO model_pricing"))
    logger.info(
        "schema_migration",
        action="rebuild_table",
        table="model_pricing",
        note="primary key collapsed to model_id",
    )


async def _rebuild_usage_daily_rollups_if_legacy(conn) -> None:
    rows = (await conn.execute(text("PRAGMA table_info(usage_daily_rollups)"))).fetchall()
    if not rows:
        return
    columns = {r[1] for r in rows}
    is_legacy = (
        "total_cost" in columns
        and "hour" not in columns
        and "input_tokens" not in columns
    )
    if not is_legacy:
        return
    await conn.execute(text("DROP TABLE usage_daily_rollups"))
    logger.info(
        "schema_migration",
        action="drop_legacy_table",
        table="usage_daily_rollups",
        note="will be recreated by SQLModel.metadata.create_all",
    )
