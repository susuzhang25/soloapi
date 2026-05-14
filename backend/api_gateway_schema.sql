-- ============================================
-- API Gateway Database Schema
-- Based on CC Switch design with enhancements
-- ============================================

-- Schema definition note.
PRAGMA foreign_keys = ON;

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE providers (
    id TEXT PRIMARY KEY,                                    -- Schema definition note.
    name TEXT NOT NULL,                                     -- Schema definition note.
    provider_type TEXT,                                     -- Schema definition note.
    app_type TEXT NOT NULL DEFAULT 'generic',              -- Schema definition note.

    -- Schema definition note.
    api_key TEXT,                                           -- Schema definition note.
    api_key_header TEXT DEFAULT 'Authorization',           -- Schema definition note.
    base_url TEXT,                                          -- Schema definition note.

    -- Schema definition note.
    default_model TEXT,                                     -- Schema definition note.
    supported_models TEXT DEFAULT '[]',                    -- Schema definition note.

    -- Schema definition note.
    category TEXT,                                          -- Schema definition note.
    website_url TEXT,                                       -- Schema definition note.
    icon TEXT,                                              -- Schema definition note.
    icon_color TEXT,                                        -- Schema definition note.

    -- Schema definition note.
    cost_multiplier TEXT DEFAULT '1.0',                    -- Schema definition note.
    limit_daily_usd TEXT,                                   -- Schema definition note.
    limit_monthly_usd TEXT,                                 -- Schema definition note.
    limit_requests_per_minute INTEGER,                      -- Schema definition note.
    limit_tokens_per_minute INTEGER,                      -- Schema definition note.

    -- Schema definition note.
    is_enabled BOOLEAN NOT NULL DEFAULT 1,                 -- Schema definition note.
    is_current BOOLEAN NOT NULL DEFAULT 0,                 -- Schema definition note.
    in_failover_queue BOOLEAN NOT NULL DEFAULT 0,          -- Schema definition note.
    priority INTEGER DEFAULT 0,                            -- Schema definition note.

    -- Schema definition note.
    config TEXT DEFAULT '{}',                              -- Schema definition note.
    headers TEXT DEFAULT '{}',                             -- Schema definition note.
    params TEXT DEFAULT '{}',                              -- Schema definition note.

    -- Schema definition note.
    notes TEXT,                                             -- Schema definition note.
    sort_index INTEGER,                                     -- Schema definition note.
    created_at INTEGER DEFAULT (strftime('%s', 'now')),   -- Schema definition note.
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))    -- Schema definition note.
);

-- Schema definition note.
CREATE INDEX idx_providers_type ON providers(provider_type);
CREATE INDEX idx_providers_app_type ON providers(app_type);
CREATE INDEX idx_providers_enabled ON providers(is_enabled);
CREATE INDEX idx_providers_priority ON providers(priority, sort_index);
CREATE INDEX idx_providers_category ON providers(category);

-- ============================================
-- Schema definition note.
-- Schema definition note.
-- ============================================
CREATE TABLE provider_endpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    app_type TEXT NOT NULL,
    name TEXT,                                              -- Schema definition note.
    url TEXT NOT NULL,                                      -- Schema definition note.
    region TEXT,                                            -- Schema definition note.
    model TEXT,                                             -- Schema definition note.
    is_official BOOLEAN DEFAULT 1,                         -- Schema definition note.
    is_enabled BOOLEAN DEFAULT 1,                          -- Schema definition note.
    weight INTEGER DEFAULT 100,                            -- Schema definition note.
    added_at INTEGER DEFAULT (strftime('%s', 'now')),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_endpoints_provider ON provider_endpoints(provider_id);
CREATE INDEX idx_endpoints_app_type ON provider_endpoints(app_type);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE model_pricing (
    id TEXT PRIMARY KEY,                                    -- Schema definition note.
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,                                 -- Schema definition note.
    display_name TEXT NOT NULL,                             -- Schema definition note.

    -- Schema definition note.
    input_cost_per_million TEXT NOT NULL,                   -- Schema definition note.
    output_cost_per_million TEXT NOT NULL,                  -- Schema definition note.
    cache_read_cost_per_million TEXT DEFAULT '0',          -- Schema definition note.
    cache_creation_cost_per_million TEXT DEFAULT '0',      -- Schema definition note.

    -- Schema definition note.
    context_length INTEGER,                                 -- Schema definition note.
    max_output_tokens INTEGER,                              -- Schema definition note.
    supports_streaming BOOLEAN DEFAULT 1,                  -- Schema definition note.
    supports_vision BOOLEAN DEFAULT 0,                     -- Schema definition note.
    supports_function_calling BOOLEAN DEFAULT 0,          -- Schema definition note.
    supports_json_mode BOOLEAN DEFAULT 0,                  -- Schema definition note.

    is_active BOOLEAN DEFAULT 1,
    updated_at INTEGER DEFAULT (strftime('%s', 'now')),

    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_pricing_provider ON model_pricing(provider_id);
CREATE INDEX idx_pricing_model ON model_pricing(model_id);

-- ============================================
-- Schema definition note.
-- Schema definition note.
-- ============================================
CREATE TABLE request_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT UNIQUE,                                 -- Schema definition note.

    -- Schema definition note.
    provider_id TEXT,
    endpoint_id INTEGER,
    api_key_id TEXT,                                        -- Schema definition note.

    -- Schema definition note.
    app_type TEXT,                                          -- claude, codex, etc.
    model TEXT,                                             -- Schema definition note.
    request_model TEXT,                                     -- Schema definition note.

    -- Schema definition note.
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER GENERATED ALWAYS AS (input_tokens + output_tokens) STORED,
    cache_read_tokens INTEGER DEFAULT 0,
    cache_creation_tokens INTEGER DEFAULT 0,

    -- Schema definition note.
    input_cost_usd TEXT DEFAULT '0',
    output_cost_usd TEXT DEFAULT '0',
    cache_read_cost_usd TEXT DEFAULT '0',
    cache_creation_cost_usd TEXT DEFAULT '0',
    total_cost_usd TEXT DEFAULT '0',
    cost_multiplier TEXT DEFAULT '1.0',

    -- Schema definition note.
    latency_ms INTEGER,                                     -- Schema definition note.
    first_token_ms INTEGER,                                 -- Schema definition note.
    duration_ms INTEGER,                                    -- Schema definition note.

    -- Schema definition note.
    status_code INTEGER,                                    -- Schema definition note.
    error_message TEXT,                                     -- Schema definition note.
    error_code TEXT,                                        -- Schema definition note.
    is_streaming BOOLEAN DEFAULT 0,                        -- Schema definition note.

    -- Schema definition note.
    client_ip TEXT,                                         -- Schema definition note.
    user_agent TEXT,                                        -- User Agent
    session_id TEXT,                                        -- Schema definition note.

    -- Schema definition note.
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    completed_at INTEGER,

    FOREIGN KEY (provider_id) REFERENCES providers(id),
    FOREIGN KEY (endpoint_id) REFERENCES provider_endpoints(id)
);

CREATE INDEX idx_logs_provider ON request_logs(provider_id);
CREATE INDEX idx_logs_model ON request_logs(model);
CREATE INDEX idx_logs_created ON request_logs(created_at);
CREATE INDEX idx_logs_session ON request_logs(session_id);
CREATE INDEX idx_logs_status ON request_logs(status_code);
CREATE INDEX idx_logs_request_id ON request_logs(request_id);

-- ============================================
-- Schema definition note.
-- Schema definition note.
-- ============================================
CREATE TABLE usage_daily_rollups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,                                     -- Schema definition note.
    hour INTEGER,                                           -- Schema definition note.

    -- Schema definition note.
    provider_id TEXT,
    api_key_id TEXT,
    model TEXT,
    app_type TEXT,

    -- Schema definition note.
    request_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,

    -- Schema definition note.
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,

    -- Schema definition note.
    total_cost_usd TEXT NOT NULL DEFAULT '0',

    -- Schema definition note.
    avg_latency_ms INTEGER DEFAULT 0,
    min_latency_ms INTEGER,
    max_latency_ms INTEGER,

    created_at INTEGER DEFAULT (strftime('%s', 'now')),

    UNIQUE(date, hour, provider_id, model) ON CONFLICT REPLACE
);

CREATE INDEX idx_usage_date ON usage_daily_rollups(date);
CREATE INDEX idx_usage_provider ON usage_daily_rollups(provider_id);
CREATE INDEX idx_usage_model ON usage_daily_rollups(model);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE provider_health (
    provider_id TEXT PRIMARY KEY,
    app_type TEXT NOT NULL,

    -- Schema definition note.
    is_healthy BOOLEAN NOT NULL DEFAULT 1,
    status TEXT DEFAULT 'healthy',                        -- healthy, degraded, unhealthy

    -- Schema definition note.
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    total_failures INTEGER DEFAULT 0,
    total_success INTEGER DEFAULT 0,
    failure_rate REAL DEFAULT 0.0,                        -- Schema definition note.

    -- Schema definition note.
    avg_response_time_ms INTEGER,
    last_response_time_ms INTEGER,

    -- Schema definition note.
    last_success_at INTEGER,                              -- Schema definition note.
    last_failure_at INTEGER,                              -- Schema definition note.
    last_check_at INTEGER,                                -- Schema definition note.
    updated_at INTEGER DEFAULT (strftime('%s', 'now')),

    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_health_status ON provider_health(status);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE IF NOT EXISTS provider_model_health (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,

    -- Schema definition note.
    is_healthy BOOLEAN NOT NULL DEFAULT 1,
    error_message TEXT,

    -- Schema definition note.
    latency_ms INTEGER,

    -- Schema definition note.
    last_check_at INTEGER,
    checked_by TEXT DEFAULT 'auto',   -- 'auto' | 'manual'

    UNIQUE(provider_id, model_id),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_model_health_provider ON provider_model_health(provider_id);
CREATE INDEX IF NOT EXISTS idx_model_health_unhealthy ON provider_model_health(is_healthy) WHERE is_healthy = 0;

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE proxy_config (
    app_type TEXT PRIMARY KEY,

    -- Schema definition note.
    enabled BOOLEAN NOT NULL DEFAULT 1,
    listen_address TEXT NOT NULL DEFAULT '127.0.0.1',
    listen_port INTEGER NOT NULL DEFAULT 8080,

    -- Schema definition note.
    enable_logging BOOLEAN DEFAULT 1,
    enable_caching BOOLEAN DEFAULT 0,
    enable_rate_limiting BOOLEAN DEFAULT 1,
    enable_failover BOOLEAN DEFAULT 1,

    -- Schema definition note.
    connect_timeout INTEGER DEFAULT 10,                   -- Schema definition note.
    request_timeout INTEGER DEFAULT 60,                   -- Schema definition note.
    streaming_first_byte_timeout INTEGER DEFAULT 60,      -- Schema definition note.
    streaming_idle_timeout INTEGER DEFAULT 120,            -- Schema definition note.

    -- Schema definition note.
    max_retries INTEGER DEFAULT 3,
    retry_backoff_ms INTEGER DEFAULT 1000,                -- Schema definition note.

    -- Schema definition note.
    circuit_failure_threshold INTEGER DEFAULT 4,          -- Schema definition note.
    circuit_success_threshold INTEGER DEFAULT 2,          -- Schema definition note.
    circuit_timeout_seconds INTEGER DEFAULT 60,           -- Schema definition note.
    circuit_error_rate_threshold REAL DEFAULT 0.6,        -- Schema definition note.
    circuit_min_requests INTEGER DEFAULT 10,              -- Schema definition note.

    -- Schema definition note.
    default_cost_multiplier TEXT DEFAULT '1',
    pricing_model_source TEXT DEFAULT 'response',         -- Schema definition note.

    -- Schema definition note.
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
);

-- ============================================
-- Schema definition note.
-- Schema definition note.
-- ============================================
CREATE TABLE api_keys (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,

    -- Schema definition note.
    name TEXT,                                              -- Schema definition note.
    key_hash TEXT NOT NULL,                                 -- Schema definition note.
    key_prefix TEXT,                                        -- Schema definition note.

    -- Schema definition note.
    is_active BOOLEAN DEFAULT 1,
    expires_at INTEGER,                                     -- Schema definition note.
    rate_limit_per_minute INTEGER,                          -- Schema definition note.
    daily_limit_usd TEXT,                                   -- Schema definition note.

    -- Schema definition note.
    total_requests INTEGER DEFAULT 0,
    total_cost_usd TEXT DEFAULT '0',

    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    last_used_at INTEGER,

    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_api_keys_provider ON api_keys(provider_id);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE prompts (
    id TEXT PRIMARY KEY,
    app_type TEXT NOT NULL DEFAULT 'generic',
    name TEXT NOT NULL,
    content TEXT NOT NULL,                                  -- Schema definition note.
    description TEXT,
    variables TEXT DEFAULT '[]',                           -- Schema definition note.
    is_enabled BOOLEAN DEFAULT 1,
    is_default BOOLEAN DEFAULT 0,                        -- Schema definition note.
    sort_order INTEGER DEFAULT 0,
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
);

CREATE INDEX idx_prompts_app_type ON prompts(app_type);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT,
    is_encrypted BOOLEAN DEFAULT 0,                        -- Schema definition note.
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE cache (
    key TEXT PRIMARY KEY,
    value BLOB NOT NULL,
    content_type TEXT,
    expires_at INTEGER,                                     -- Schema definition note.
    created_at INTEGER DEFAULT (strftime('%s', 'now'))
);

CREATE INDEX idx_cache_expires ON cache(expires_at);

-- ============================================
-- Schema definition note.
-- ============================================
CREATE TABLE config_backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    config_type TEXT NOT NULL,                              -- providers, settings, etc.
    config_data TEXT NOT NULL,                              -- Schema definition note.
    backed_up_at INTEGER DEFAULT (strftime('%s', 'now')),
    reason TEXT                                             -- Schema definition note.
);

CREATE INDEX idx_backups_type ON config_backups(config_type);
CREATE INDEX idx_backups_time ON config_backups(backed_up_at);

-- ============================================
-- Schema definition note.
-- Schema definition note.
-- ============================================
CREATE TABLE IF NOT EXISTS provider_keys (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    name TEXT,                              -- Schema definition note.
    api_key TEXT NOT NULL,                  -- Schema definition note.
    is_active BOOLEAN DEFAULT 1,
    -- Schema definition note.
    in_cooldown BOOLEAN DEFAULT 0,
    cooldown_until INTEGER,                 -- Schema definition note.
    -- Schema definition note.
    total_requests INTEGER DEFAULT 0,
    total_errors INTEGER DEFAULT 0,
    last_used_at INTEGER,
    last_error_at INTEGER,
    last_error TEXT,
    -- Schema definition note.
    weight INTEGER DEFAULT 100,
    notes TEXT,
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_provider_keys_provider ON provider_keys(provider_id);
CREATE INDEX IF NOT EXISTS idx_provider_keys_active ON provider_keys(provider_id, is_active);

-- ============================================
-- Schema definition note.
-- Schema definition note.
-- ============================================
CREATE TABLE IF NOT EXISTS model_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_model TEXT NOT NULL,           -- Schema definition note.
    provider_id TEXT NOT NULL,              -- Schema definition note.
    provider_model TEXT NOT NULL,           -- Schema definition note.
    is_active BOOLEAN DEFAULT 1,
    notes TEXT,
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    UNIQUE(platform_model, provider_id),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_model_mappings_platform ON model_mappings(platform_model);
CREATE INDEX IF NOT EXISTS idx_model_mappings_provider ON model_mappings(provider_id);

-- ============================================
-- Schema definition note.
-- ============================================

-- Schema definition note.
INSERT INTO proxy_config (app_type) VALUES ('claude');
INSERT INTO proxy_config (app_type) VALUES ('codex');
INSERT INTO proxy_config (app_type) VALUES ('gemini');
INSERT INTO proxy_config (app_type) VALUES ('generic');

-- Schema definition note.
INSERT INTO settings (key, value, description) VALUES
    ('version', '1.0.0', 'System version'),
    ('db_schema_version', '1', 'Database schema version'),
    ('enable_detailed_logging', 'true', 'Enable detailed request logging'),
    ('log_retention_days', '30', 'Log retention days'),
    ('enable_usage_rollup', 'true', 'Enable usage rollups');
