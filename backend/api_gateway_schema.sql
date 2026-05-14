-- ============================================
-- API Gateway Database Schema
-- Based on CC Switch design with enhancements
-- ============================================

-- 启用外键约束
PRAGMA foreign_keys = ON;

-- ============================================
-- 1. 供应商管理 (Providers)
-- ============================================
CREATE TABLE providers (
    id TEXT PRIMARY KEY,                                    -- 唯一标识 (UUID)
    name TEXT NOT NULL,                                     -- 显示名称
    provider_type TEXT,                                     -- 供应商类型: openai, anthropic, gemini, azure, etc.
    app_type TEXT NOT NULL DEFAULT 'generic',              -- 应用类型: claude, codex, gemini, generic

    -- 认证配置 (加密存储)
    api_key TEXT,                                           -- API Key (建议加密)
    api_key_header TEXT DEFAULT 'Authorization',           -- API Key 请求头名称
    base_url TEXT,                                          -- 基础 URL

    -- 模型配置
    default_model TEXT,                                     -- 默认模型
    supported_models TEXT DEFAULT '[]',                    -- 支持的模型列表 (JSON)

    -- 业务配置
    category TEXT,                                          -- 分类: official, third_party, cn_official, custom
    website_url TEXT,                                       -- 官网 URL
    icon TEXT,                                              -- 图标 URL 或 base64
    icon_color TEXT,                                        -- 图标颜色

    -- 成本和限制
    cost_multiplier TEXT DEFAULT '1.0',                    -- 成本乘数
    limit_daily_usd TEXT,                                   -- 每日 USD 限额
    limit_monthly_usd TEXT,                                 -- 每月 USD 限额
    limit_requests_per_minute INTEGER,                      -- 每分钟请求限制
    limit_tokens_per_minute INTEGER,                      -- 每分钟 Token 限制

    -- 状态管理
    is_enabled BOOLEAN NOT NULL DEFAULT 1,                 -- 是否启用
    is_current BOOLEAN NOT NULL DEFAULT 0,                 -- 当前激活
    in_failover_queue BOOLEAN NOT NULL DEFAULT 0,          -- 是否加入故障转移队列
    priority INTEGER DEFAULT 0,                            -- 优先级 (数字越小优先级越高)

    -- 扩展配置 (JSON)
    config TEXT DEFAULT '{}',                              -- 通用配置
    headers TEXT DEFAULT '{}',                             -- 自定义请求头
    params TEXT DEFAULT '{}',                              -- 自定义参数

    -- 元数据
    notes TEXT,                                             -- 备注
    sort_index INTEGER,                                     -- 排序索引
    created_at INTEGER DEFAULT (strftime('%s', 'now')),   -- 创建时间 (Unix 时间戳)
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))    -- 更新时间
);

-- 供应商索引
CREATE INDEX idx_providers_type ON providers(provider_type);
CREATE INDEX idx_providers_app_type ON providers(app_type);
CREATE INDEX idx_providers_enabled ON providers(is_enabled);
CREATE INDEX idx_providers_priority ON providers(priority, sort_index);
CREATE INDEX idx_providers_category ON providers(category);

-- ============================================
-- 2. 供应商端点 (Provider Endpoints)
-- 每个供应商可以有多个端点 (多区域/多模型)
-- ============================================
CREATE TABLE provider_endpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    app_type TEXT NOT NULL,
    name TEXT,                                              -- 端点名称
    url TEXT NOT NULL,                                      -- 端点 URL
    region TEXT,                                            -- 区域 (如 us-east-1)
    model TEXT,                                             -- 该端点支持的模型
    is_official BOOLEAN DEFAULT 1,                         -- 是否官方端点
    is_enabled BOOLEAN DEFAULT 1,                          -- 是否启用
    weight INTEGER DEFAULT 100,                            -- 负载均衡权重
    added_at INTEGER DEFAULT (strftime('%s', 'now')),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_endpoints_provider ON provider_endpoints(provider_id);
CREATE INDEX idx_endpoints_app_type ON provider_endpoints(app_type);

-- ============================================
-- 3. 模型定价 (Model Pricing)
-- ============================================
CREATE TABLE model_pricing (
    id TEXT PRIMARY KEY,                                    -- 格式: provider_id:model_name
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,                                 -- 模型 ID
    display_name TEXT NOT NULL,                             -- 显示名称

    -- 成本 (每百万 tokens)
    input_cost_per_million TEXT NOT NULL,                   -- 输入成本
    output_cost_per_million TEXT NOT NULL,                  -- 输出成本
    cache_read_cost_per_million TEXT DEFAULT '0',          -- 缓存读取成本
    cache_creation_cost_per_million TEXT DEFAULT '0',      -- 缓存创建成本

    -- 模型能力
    context_length INTEGER,                                 -- 上下文长度
    max_output_tokens INTEGER,                              -- 最大输出 tokens
    supports_streaming BOOLEAN DEFAULT 1,                  -- 是否支持流式
    supports_vision BOOLEAN DEFAULT 0,                     -- 是否支持视觉
    supports_function_calling BOOLEAN DEFAULT 0,          -- 是否支持函数调用
    supports_json_mode BOOLEAN DEFAULT 0,                  -- 是否支持 JSON 模式

    is_active BOOLEAN DEFAULT 1,
    updated_at INTEGER DEFAULT (strftime('%s', 'now')),

    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_pricing_provider ON model_pricing(provider_id);
CREATE INDEX idx_pricing_model ON model_pricing(model_id);

-- ============================================
-- 4. 请求日志 (Request Logs)
-- 详细记录每个 API 请求
-- ============================================
CREATE TABLE request_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT UNIQUE,                                 -- 请求唯一 ID

    -- 关联信息
    provider_id TEXT,
    endpoint_id INTEGER,
    api_key_id TEXT,                                        -- 使用的 API Key ID (如果有多 key)

    -- 请求信息
    app_type TEXT,                                          -- claude, codex, etc.
    model TEXT,                                             -- 请求模型
    request_model TEXT,                                     -- 原始请求模型

    -- Token 统计
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER GENERATED ALWAYS AS (input_tokens + output_tokens) STORED,
    cache_read_tokens INTEGER DEFAULT 0,
    cache_creation_tokens INTEGER DEFAULT 0,

    -- 成本计算
    input_cost_usd TEXT DEFAULT '0',
    output_cost_usd TEXT DEFAULT '0',
    cache_read_cost_usd TEXT DEFAULT '0',
    cache_creation_cost_usd TEXT DEFAULT '0',
    total_cost_usd TEXT DEFAULT '0',
    cost_multiplier TEXT DEFAULT '1.0',

    -- 性能指标
    latency_ms INTEGER,                                     -- 总延迟 (毫秒)
    first_token_ms INTEGER,                                 -- 首 token 延迟 (毫秒)
    duration_ms INTEGER,                                    -- 持续时间 (毫秒)

    -- 请求/响应元数据
    status_code INTEGER,                                    -- HTTP 状态码
    error_message TEXT,                                     -- 错误信息
    error_code TEXT,                                        -- 错误代码
    is_streaming BOOLEAN DEFAULT 0,                        -- 是否流式请求

    -- 客户端信息
    client_ip TEXT,                                         -- 客户端 IP
    user_agent TEXT,                                        -- User Agent
    session_id TEXT,                                        -- 会话 ID

    -- 时间戳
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
-- 5. 使用统计 (Usage Statistics)
-- 按天/小时汇总的统计数据
-- ============================================
CREATE TABLE usage_daily_rollups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,                                     -- 日期 YYYY-MM-DD
    hour INTEGER,                                           -- 小时 (0-23, NULL 表示全天)

    -- 维度
    provider_id TEXT,
    api_key_id TEXT,
    model TEXT,
    app_type TEXT,

    -- 计数
    request_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,

    -- Token 统计
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,

    -- 成本
    total_cost_usd TEXT NOT NULL DEFAULT '0',

    -- 性能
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
-- 6. 供应商健康状态 (Provider Health)
-- ============================================
CREATE TABLE provider_health (
    provider_id TEXT PRIMARY KEY,
    app_type TEXT NOT NULL,

    -- 健康状态
    is_healthy BOOLEAN NOT NULL DEFAULT 1,
    status TEXT DEFAULT 'healthy',                        -- healthy, degraded, unhealthy

    -- 失败统计
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    total_failures INTEGER DEFAULT 0,
    total_success INTEGER DEFAULT 0,
    failure_rate REAL DEFAULT 0.0,                        -- 失败率 (0-1)

    -- 响应时间统计 (最近1小时)
    avg_response_time_ms INTEGER,
    last_response_time_ms INTEGER,

    -- 时间戳
    last_success_at INTEGER,                              -- 最后一次成功时间
    last_failure_at INTEGER,                              -- 最后一次失败时间
    last_check_at INTEGER,                                -- 最后检查时间
    updated_at INTEGER DEFAULT (strftime('%s', 'now')),

    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_health_status ON provider_health(status);

-- ============================================
-- 7. 模型级健康状态 (Provider Model Health)
-- ============================================
CREATE TABLE IF NOT EXISTS provider_model_health (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    model_id TEXT NOT NULL,

    -- 健康状态
    is_healthy BOOLEAN NOT NULL DEFAULT 1,
    error_message TEXT,

    -- 性能
    latency_ms INTEGER,

    -- 时间戳
    last_check_at INTEGER,
    checked_by TEXT DEFAULT 'auto',   -- 'auto' | 'manual'

    UNIQUE(provider_id, model_id),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_model_health_provider ON provider_model_health(provider_id);
CREATE INDEX IF NOT EXISTS idx_model_health_unhealthy ON provider_model_health(is_healthy) WHERE is_healthy = 0;

-- ============================================
-- 8. 代理配置 (Proxy Config)
-- ============================================
CREATE TABLE proxy_config (
    app_type TEXT PRIMARY KEY,

    -- 基础配置
    enabled BOOLEAN NOT NULL DEFAULT 1,
    listen_address TEXT NOT NULL DEFAULT '127.0.0.1',
    listen_port INTEGER NOT NULL DEFAULT 8080,

    -- 功能开关
    enable_logging BOOLEAN DEFAULT 1,
    enable_caching BOOLEAN DEFAULT 0,
    enable_rate_limiting BOOLEAN DEFAULT 1,
    enable_failover BOOLEAN DEFAULT 1,

    -- 超时配置
    connect_timeout INTEGER DEFAULT 10,                   -- 连接超时 (秒)
    request_timeout INTEGER DEFAULT 60,                   -- 请求超时 (秒)
    streaming_first_byte_timeout INTEGER DEFAULT 60,      -- 流式首字节超时
    streaming_idle_timeout INTEGER DEFAULT 120,            -- 流式空闲超时

    -- 重试配置
    max_retries INTEGER DEFAULT 3,
    retry_backoff_ms INTEGER DEFAULT 1000,                -- 重试间隔

    -- 熔断配置
    circuit_failure_threshold INTEGER DEFAULT 4,          -- 熔断失败阈值
    circuit_success_threshold INTEGER DEFAULT 2,          -- 熔断恢复阈值
    circuit_timeout_seconds INTEGER DEFAULT 60,           -- 熔断超时
    circuit_error_rate_threshold REAL DEFAULT 0.6,        -- 熔断错误率阈值
    circuit_min_requests INTEGER DEFAULT 10,              -- 熔断最小请求数

    -- 成本配置
    default_cost_multiplier TEXT DEFAULT '1',
    pricing_model_source TEXT DEFAULT 'response',         -- response 或 request

    -- 元数据
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
);

-- ============================================
-- 8. API Key 管理 (Api Keys)
-- 支持多个 API Key 的管理
-- ============================================
CREATE TABLE api_keys (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,

    -- Key 信息
    name TEXT,                                              -- Key 名称/备注
    key_hash TEXT NOT NULL,                                 -- Key 哈希 (用于验证)
    key_prefix TEXT,                                        -- Key 前缀 (用于显示)

    -- 限制
    is_active BOOLEAN DEFAULT 1,
    expires_at INTEGER,                                     -- 过期时间
    rate_limit_per_minute INTEGER,                          -- 每分钟限制
    daily_limit_usd TEXT,                                   -- 每日 USD 限额

    -- 使用统计
    total_requests INTEGER DEFAULT 0,
    total_cost_usd TEXT DEFAULT '0',

    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    last_used_at INTEGER,

    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX idx_api_keys_provider ON api_keys(provider_id);

-- ============================================
-- 9. 提示词模板 (Prompts)
-- ============================================
CREATE TABLE prompts (
    id TEXT PRIMARY KEY,
    app_type TEXT NOT NULL DEFAULT 'generic',
    name TEXT NOT NULL,
    content TEXT NOT NULL,                                  -- 提示词内容
    description TEXT,
    variables TEXT DEFAULT '[]',                           -- 变量列表 (JSON)
    is_enabled BOOLEAN DEFAULT 1,
    is_default BOOLEAN DEFAULT 0,                        -- 是否默认提示词
    sort_order INTEGER DEFAULT 0,
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
);

CREATE INDEX idx_prompts_app_type ON prompts(app_type);

-- ============================================
-- 10. 系统设置 (Settings)
-- ============================================
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT,
    is_encrypted BOOLEAN DEFAULT 0,                        -- 值是否加密
    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
);

-- ============================================
-- 11. 缓存表 (Cache) - 可选
-- ============================================
CREATE TABLE cache (
    key TEXT PRIMARY KEY,
    value BLOB NOT NULL,
    content_type TEXT,
    expires_at INTEGER,                                     -- 过期时间 (Unix 时间戳)
    created_at INTEGER DEFAULT (strftime('%s', 'now'))
);

CREATE INDEX idx_cache_expires ON cache(expires_at);

-- ============================================
-- 12. 实时配置备份 (Config Backup)
-- ============================================
CREATE TABLE config_backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    config_type TEXT NOT NULL,                              -- providers, settings, etc.
    config_data TEXT NOT NULL,                              -- JSON 格式的配置
    backed_up_at INTEGER DEFAULT (strftime('%s', 'now')),
    reason TEXT                                             -- 备份原因
);

CREATE INDEX idx_backups_type ON config_backups(config_type);
CREATE INDEX idx_backups_time ON config_backups(backed_up_at);

-- ============================================
-- 13. 号池（Provider Keys）
-- 每个供应商可配置多个后端 API Key，由 KeyPoolService 轮转调度
-- ============================================
CREATE TABLE IF NOT EXISTS provider_keys (
    id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    name TEXT,                              -- 备注名（如"企业账号-1"）
    api_key TEXT NOT NULL,                  -- 明文 API Key（供应商密钥）
    is_active BOOLEAN DEFAULT 1,
    -- 冷却状态
    in_cooldown BOOLEAN DEFAULT 0,
    cooldown_until INTEGER,                 -- Unix 时间戳，NULL = 不在冷却
    -- 统计
    total_requests INTEGER DEFAULT 0,
    total_errors INTEGER DEFAULT 0,
    last_used_at INTEGER,
    last_error_at INTEGER,
    last_error TEXT,
    -- 配置
    weight INTEGER DEFAULT 100,
    notes TEXT,
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_provider_keys_provider ON provider_keys(provider_id);
CREATE INDEX IF NOT EXISTS idx_provider_keys_active ON provider_keys(provider_id, is_active);

-- ============================================
-- 14. 模型映射（Model Mappings）
-- 统一平台模型名 → 供应商实际模型名
-- ============================================
CREATE TABLE IF NOT EXISTS model_mappings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform_model TEXT NOT NULL,           -- 客户端使用的统一模型名（如 "gpt-4o"）
    provider_id TEXT NOT NULL,              -- 目标供应商
    provider_model TEXT NOT NULL,           -- 供应商实际模型名（如 "qwen-plus"）
    is_active BOOLEAN DEFAULT 1,
    notes TEXT,
    created_at INTEGER DEFAULT (strftime('%s', 'now')),
    UNIQUE(platform_model, provider_id),
    FOREIGN KEY (provider_id) REFERENCES providers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_model_mappings_platform ON model_mappings(platform_model);
CREATE INDEX IF NOT EXISTS idx_model_mappings_provider ON model_mappings(provider_id);

-- ============================================
-- 初始化数据
-- ============================================

-- 插入默认代理配置
INSERT INTO proxy_config (app_type) VALUES ('claude');
INSERT INTO proxy_config (app_type) VALUES ('codex');
INSERT INTO proxy_config (app_type) VALUES ('gemini');
INSERT INTO proxy_config (app_type) VALUES ('generic');

-- 插入系统设置默认值
INSERT INTO settings (key, value, description) VALUES
    ('version', '1.0.0', '系统版本'),
    ('db_schema_version', '1', '数据库架构版本'),
    ('enable_detailed_logging', 'true', '启用详细日志记录'),
    ('log_retention_days', '30', '日志保留天数'),
    ('enable_usage_rollup', 'true', '启用使用统计汇总');
