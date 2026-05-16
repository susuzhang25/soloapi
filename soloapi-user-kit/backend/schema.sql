-- ============================================================
-- soloapi-user-kit  —  User / Account / Billing schema
-- Compatible with SQLite (default) and PostgreSQL.
-- ============================================================
PRAGMA foreign_keys = ON;

-- ── Users ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id           TEXT PRIMARY KEY,
    username     TEXT NOT NULL UNIQUE,
    email        TEXT,
    display_name TEXT NOT NULL,
    password_hash TEXT,                     -- SHA-256 hex; NULL = no password set
    role         TEXT NOT NULL DEFAULT 'user',   -- admin | user
    status       TEXT NOT NULL DEFAULT 'active', -- active | disabled | suspended
    balance      TEXT NOT NULL DEFAULT '0',      -- Decimal string; avoids float drift
    notes        TEXT,
    created_at   INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
    updated_at   INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
    last_login_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_role     ON users(role);
CREATE INDEX IF NOT EXISTS idx_users_status   ON users(status);

-- ── Balance transactions ──────────────────────────────────────
-- Every balance change writes a row here so you can always reconstruct
-- the ledger. balance_before + amount = balance_after.
CREATE TABLE IF NOT EXISTS transactions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type           TEXT NOT NULL,  -- recharge | admin_grant | system_reward | usage_deduction
    amount         TEXT NOT NULL,  -- positive = credit, negative = debit
    balance_before TEXT NOT NULL,
    balance_after  TEXT NOT NULL,
    description    TEXT,
    operator_id    TEXT,           -- admin user_id who triggered this, if any
    reference_type TEXT,           -- e.g. "balance_adjust" | "api_request"
    reference_id   TEXT,           -- e.g. request_id
    created_at     INTEGER NOT NULL DEFAULT (strftime('%s', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_txn_user    ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_txn_created ON transactions(created_at);

-- ── Virtual API keys (issued to users) ───────────────────────
-- These are the keys clients send to the gateway. They are NOT
-- provider keys — those live in a separate table in SoloAPI.
CREATE TABLE IF NOT EXISTS api_keys (
    id                   TEXT PRIMARY KEY,
    user_id              TEXT REFERENCES users(id) ON DELETE CASCADE,
    name                 TEXT,
    key_hash             TEXT NOT NULL,   -- SHA-256 of the raw key
    key_value            TEXT,            -- plaintext stored for display; NULL after first reveal
    key_prefix           TEXT,            -- first 20 chars + "..." for display
    is_active            BOOLEAN NOT NULL DEFAULT 1,
    expires_at           INTEGER,
    rate_limit_per_minute INTEGER,
    daily_limit_usd      TEXT,
    total_requests       INTEGER NOT NULL DEFAULT 0,
    total_cost_usd       TEXT NOT NULL DEFAULT '0',
    tags                 TEXT NOT NULL DEFAULT '[]',  -- JSON array
    created_at           INTEGER DEFAULT (strftime('%s', 'now')),
    last_used_at         INTEGER
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user   ON api_keys(user_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_hash   ON api_keys(key_hash);
CREATE INDEX IF NOT EXISTS idx_api_keys_active ON api_keys(is_active);

-- ── Request logs ──────────────────────────────────────────────
-- One row per API call. Written asynchronously via MetricsService queue.
-- The total_tokens column is a generated column (SQLite 3.31+).
CREATE TABLE IF NOT EXISTS request_logs (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id            TEXT UNIQUE,
    user_id               TEXT REFERENCES users(id),
    api_key_id            TEXT REFERENCES api_keys(id),
    -- What was called
    app_type              TEXT,   -- e.g. "claude" | "openai" | "gemini"
    model                 TEXT,
    request_model         TEXT,   -- actual model sent to upstream
    -- Token counts
    input_tokens          INTEGER NOT NULL DEFAULT 0,
    output_tokens         INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens     INTEGER DEFAULT 0,
    cache_creation_tokens INTEGER DEFAULT 0,
    -- Cost (Decimal strings)
    input_cost_usd        TEXT DEFAULT '0',
    output_cost_usd       TEXT DEFAULT '0',
    cache_read_cost_usd   TEXT DEFAULT '0',
    cache_creation_cost_usd TEXT DEFAULT '0',
    total_cost_usd        TEXT DEFAULT '0',
    cost_multiplier       TEXT DEFAULT '1.0',
    -- Performance
    latency_ms            INTEGER,
    first_token_ms        INTEGER,
    -- Outcome
    status_code           INTEGER NOT NULL DEFAULT 200,
    error_message         TEXT,
    error_type            TEXT,
    is_streaming          BOOLEAN NOT NULL DEFAULT 0,
    -- Client info
    client_ip             TEXT,
    session_id            TEXT,
    -- Timestamps
    created_at            INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
    completed_at          INTEGER
);

CREATE INDEX IF NOT EXISTS idx_logs_user       ON request_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_logs_api_key    ON request_logs(api_key_id);
CREATE INDEX IF NOT EXISTS idx_logs_model      ON request_logs(model);
CREATE INDEX IF NOT EXISTS idx_logs_created    ON request_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_logs_status     ON request_logs(status_code);
CREATE INDEX IF NOT EXISTS idx_logs_request_id ON request_logs(request_id);

-- ── Hourly usage rollups ──────────────────────────────────────
-- Aggregated from request_logs every hour by RollupService.
-- Keeps dashboard queries fast without scanning the full log table.
CREATE TABLE IF NOT EXISTS usage_daily_rollups (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    date                  TEXT NOT NULL,    -- YYYY-MM-DD
    hour                  INTEGER,          -- 0-23; NULL = daily total
    model                 TEXT,
    app_type              TEXT,
    -- Counts
    request_count         INTEGER NOT NULL DEFAULT 0,
    success_count         INTEGER NOT NULL DEFAULT 0,
    failure_count         INTEGER NOT NULL DEFAULT 0,
    -- Tokens
    input_tokens          INTEGER NOT NULL DEFAULT 0,
    output_tokens         INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens     INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
    -- Cost
    total_cost_usd        TEXT NOT NULL DEFAULT '0',
    -- Latency
    avg_latency_ms        INTEGER DEFAULT 0,
    min_latency_ms        INTEGER,
    max_latency_ms        INTEGER,
    created_at            INTEGER DEFAULT (strftime('%s', 'now')),
    UNIQUE(date, hour, model, app_type) ON CONFLICT REPLACE
);

CREATE INDEX IF NOT EXISTS idx_rollup_date  ON usage_daily_rollups(date);
CREATE INDEX IF NOT EXISTS idx_rollup_model ON usage_daily_rollups(model);
