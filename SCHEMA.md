# API Gateway Database Schema

基于 CC Switch 设计，适配 API 网关需求的数据库架构。

## 数据库概述

- **文件**: `api_gateway.db`
- **类型**: SQLite
- **表数量**: 12
- **索引数量**: 34
- **外键约束**: 启用

## 表结构

### 1. providers (供应商管理) - 核心表

存储 AI 服务供应商的配置信息。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | TEXT PRIMARY KEY | 唯一标识 (UUID) |
| `name` | TEXT NOT NULL | 显示名称 |
| `provider_type` | TEXT | 类型: openai, anthropic, gemini, azure |
| `app_type` | TEXT | 应用类型: claude, codex, gemini, generic |
| `api_key` | TEXT | API Key (建议加密) |
| `api_key_header` | TEXT | API Key 请求头名称 |
| `base_url` | TEXT | 基础 URL |
| `default_model` | TEXT | 默认模型 |
| `supported_models` | TEXT | 支持的模型列表 (JSON) |
| `category` | TEXT | 分类: official, third_party, cn_official |
| `website_url` | TEXT | 官网 URL |
| `cost_multiplier` | TEXT | 成本乘数 (默认 1.0) |
| `limit_daily_usd` | TEXT | 每日 USD 限额 |
| `limit_monthly_usd` | TEXT | 每月 USD 限额 |
| `is_enabled` | BOOLEAN | 是否启用 |
| `is_current` | BOOLEAN | 当前激活 |
| `in_failover_queue` | BOOLEAN | 故障转移队列 |
| `priority` | INTEGER | 优先级 |
| `config` | TEXT | 通用配置 (JSON) |
| `headers` | TEXT | 自定义请求头 (JSON) |
| `params` | TEXT | 自定义参数 (JSON) |
| `created_at` | INTEGER | 创建时间戳 |
| `updated_at` | INTEGER | 更新时间戳 |

**索引**:
- `idx_providers_type`
- `idx_providers_app_type`
- `idx_providers_enabled`
- `idx_providers_priority`
- `idx_providers_category`

---

### 2. provider_endpoints (供应商端点)

每个供应商可以有多个端点（多区域/多模型）。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PRIMARY KEY | 自增 ID |
| `provider_id` | TEXT NOT NULL | 关联 providers.id |
| `app_type` | TEXT NOT NULL | 应用类型 |
| `name` | TEXT | 端点名称 |
| `url` | TEXT NOT NULL | 端点 URL |
| `region` | TEXT | 区域 |
| `model` | TEXT | 支持模型 |
| `is_official` | BOOLEAN | 是否官方端点 |
| `is_enabled` | BOOLEAN | 是否启用 |
| `weight` | INTEGER | 负载均衡权重 |
| `added_at` | INTEGER | 添加时间 |

**外键**: `provider_id` → `providers.id`

**索引**:
- `idx_endpoints_provider`
- `idx_endpoints_app_type`

---

### 3. model_pricing (模型定价)

存储各模型的定价信息。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | TEXT PRIMARY KEY | provider_id:model_name |
| `provider_id` | TEXT NOT NULL | 关联供应商 |
| `model_id` | TEXT NOT NULL | 模型 ID |
| `display_name` | TEXT NOT NULL | 显示名称 |
| `input_cost_per_million` | TEXT | 输入成本 (每百万 tokens) |
| `output_cost_per_million` | TEXT | 输出成本 |
| `cache_read_cost_per_million` | TEXT | 缓存读取成本 |
| `cache_creation_cost_per_million` | TEXT | 缓存创建成本 |
| `context_length` | INTEGER | 上下文长度 |
| `max_output_tokens` | INTEGER | 最大输出 tokens |
| `supports_streaming` | BOOLEAN | 是否支持流式 |
| `supports_vision` | BOOLEAN | 是否支持视觉 |
| `supports_function_calling` | BOOLEAN | 是否支持函数调用 |
| `supports_json_mode` | BOOLEAN | 是否支持 JSON 模式 |
| `is_active` | BOOLEAN | 是否激活 |

**索引**:
- `idx_pricing_provider`
- `idx_pricing_model`

---

### 4. request_logs (请求日志)

详细记录每个 API 请求。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PRIMARY KEY | 自增 ID |
| `request_id` | TEXT UNIQUE | 请求唯一 ID |
| `provider_id` | TEXT | 供应商 ID |
| `endpoint_id` | INTEGER | 端点 ID |
| `api_key_id` | TEXT | API Key ID |
| `app_type` | TEXT | 应用类型 |
| `model` | TEXT | 请求模型 |
| `input_tokens` | INTEGER | 输入 tokens |
| `output_tokens` | INTEGER | 输出 tokens |
| `total_tokens` | INTEGER GENERATED | 总 tokens (计算列) |
| `cache_read_tokens` | INTEGER | 缓存读取 tokens |
| `cache_creation_tokens` | INTEGER | 缓存创建 tokens |
| `input_cost_usd` | TEXT | 输入成本 |
| `output_cost_usd` | TEXT | 输出成本 |
| `total_cost_usd` | TEXT | 总成本 |
| `latency_ms` | INTEGER | 总延迟 (ms) |
| `first_token_ms` | INTEGER | 首 token 延迟 |
| `status_code` | INTEGER | HTTP 状态码 |
| `error_message` | TEXT | 错误信息 |
| `is_streaming` | BOOLEAN | 是否流式 |
| `client_ip` | TEXT | 客户端 IP |
| `session_id` | TEXT | 会话 ID |
| `created_at` | INTEGER | 创建时间 |
| `completed_at` | INTEGER | 完成时间 |

**索引**:
- `idx_logs_provider`
- `idx_logs_model`
- `idx_logs_created`
- `idx_logs_session`
- `idx_logs_status`
- `idx_logs_request_id`

---

### 5. usage_daily_rollups (使用统计)

按天/小时汇总的统计数据。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PRIMARY KEY | 自增 ID |
| `date` | TEXT NOT NULL | 日期 YYYY-MM-DD |
| `hour` | INTEGER | 小时 0-23 (NULL=全天) |
| `provider_id` | TEXT | 供应商 ID |
| `model` | TEXT | 模型 |
| `request_count` | INTEGER | 请求数 |
| `success_count` | INTEGER | 成功数 |
| `failure_count` | INTEGER | 失败数 |
| `input_tokens` | INTEGER | 输入 tokens |
| `output_tokens` | INTEGER | 输出 tokens |
| `total_cost_usd` | TEXT | 总成本 |
| `avg_latency_ms` | INTEGER | 平均延迟 |

**唯一约束**: (date, hour, provider_id, model)

**索引**:
- `idx_usage_date`
- `idx_usage_provider`
- `idx_usage_model`

---

### 6. provider_health (供应商健康状态)

监控供应商健康状态。

| 字段 | 类型 | 说明 |
|------|------|------|
| `provider_id` | TEXT PRIMARY KEY | 供应商 ID |
| `app_type` | TEXT | 应用类型 |
| `is_healthy` | BOOLEAN | 是否健康 |
| `status` | TEXT | healthy, degraded, unhealthy |
| `consecutive_failures` | INTEGER | 连续失败次数 |
| `failure_rate` | REAL | 失败率 |
| `avg_response_time_ms` | INTEGER | 平均响应时间 |
| `last_success_at` | INTEGER | 最后成功时间 |
| `last_failure_at` | INTEGER | 最后失败时间 |

**索引**: `idx_health_status`

---

### 7. proxy_config (代理配置)

按应用类型的代理配置。

| 字段 | 类型 | 说明 |
|------|------|------|
| `app_type` | TEXT PRIMARY KEY | 应用类型 |
| `enabled` | BOOLEAN | 是否启用 |
| `listen_address` | TEXT | 监听地址 |
| `listen_port` | INTEGER | 监听端口 |
| `enable_logging` | BOOLEAN | 启用日志 |
| `enable_caching` | BOOLEAN | 启用缓存 |
| `enable_failover` | BOOLEAN | 启用故障转移 |
| `request_timeout` | INTEGER | 请求超时 |
| `max_retries` | INTEGER | 最大重试次数 |
| `circuit_failure_threshold` | INTEGER | 熔断失败阈值 |
| `default_cost_multiplier` | TEXT | 默认成本乘数 |

---

### 8. api_keys (API Key 管理)

支持多 Key 管理。

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | TEXT PRIMARY KEY | Key ID |
| `provider_id` | TEXT | 关联供应商 |
| `name` | TEXT | Key 名称 |
| `key_hash` | TEXT | Key 哈希 |
| `key_prefix` | TEXT | Key 前缀 |
| `is_active` | BOOLEAN | 是否激活 |
| `expires_at` | INTEGER | 过期时间 |
| `rate_limit_per_minute` | INTEGER | 每分钟限制 |
| `total_requests` | INTEGER | 总请求数 |

**索引**: `idx_api_keys_provider`

---

### 9. prompts (提示词模板)

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | TEXT PRIMARY KEY | 模板 ID |
| `app_type` | TEXT | 应用类型 |
| `name` | TEXT | 名称 |
| `content` | TEXT | 内容 |
| `variables` | TEXT | 变量列表 (JSON) |
| `is_enabled` | BOOLEAN | 是否启用 |
| `is_default` | BOOLEAN | 是否默认 |

**索引**: `idx_prompts_app_type`

---

### 10. settings (系统设置)

键值对存储。

| 字段 | 类型 | 说明 |
|------|------|------|
| `key` | TEXT PRIMARY KEY | 键 |
| `value` | TEXT | 值 |
| `description` | TEXT | 描述 |
| `is_encrypted` | BOOLEAN | 是否加密 |

---

### 11. cache (缓存)

| 字段 | 类型 | 说明 |
|------|------|------|
| `key` | TEXT PRIMARY KEY | 缓存键 |
| `value` | BLOB | 缓存值 |
| `expires_at` | INTEGER | 过期时间 |

**索引**: `idx_cache_expires`

---

### 12. config_backups (配置备份)

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PRIMARY KEY | ID |
| `config_type` | TEXT | 配置类型 |
| `config_data` | TEXT | 配置数据 (JSON) |
| `backed_up_at` | INTEGER | 备份时间 |

**索引**:
- `idx_backups_type`
- `idx_backups_time`

---

## 关系图

```
┌─────────────────┐
│    providers    │◄──────────┐
├─────────────────┤           │
│ id (PK)         │           │
│ name            │           │
│ api_key         │           │
│ base_url        │           │
└─────────────────┘           │
       │                      │
       │                      │
       ▼                      │
┌─────────────────┐          │
│provider_endpoints│          │
├─────────────────┤          │
│ provider_id(FK) │───────────┘
│ url             │
└─────────────────┘
       │
       │
       ▼
┌─────────────────┐     ┌─────────────────┐
│  request_logs   │     │ provider_health │
├─────────────────┤     ├─────────────────┤
│ provider_id(FK) │     │ provider_id(FK) │
│ endpoint_id(FK) │     │ is_healthy      │
│ model           │     │ status          │
│ tokens/cost     │     └─────────────────┘
└─────────────────┘
       │
       ▼
┌─────────────────┐
│usage_daily_rollups│
├─────────────────┤
│ date/hour       │
│ provider_id     │
│ cost/tokens     │
└─────────────────┘
```

---

## 使用示例

### 添加供应商

```sql
INSERT INTO providers (id, name, provider_type, base_url, api_key, priority)
VALUES ('openai-1', 'OpenAI', 'openai', 'https://api.openai.com/v1', 'sk-xxx', 1);
```

### 查询活跃供应商

```sql
SELECT * FROM providers 
WHERE is_enabled = 1 AND is_current = 1 
ORDER BY priority;
```

### 记录请求

```sql
INSERT INTO request_logs (
    request_id, provider_id, model, input_tokens, output_tokens,
    total_cost_usd, latency_ms, status_code
) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
```

### 按天统计

```sql
SELECT 
    date,
    provider_id,
    SUM(request_count) as total_requests,
    SUM(total_cost_usd) as total_cost
FROM usage_daily_rollups
GROUP BY date, provider_id;
```

---

## 设计特点

1. **SSOT** (Single Source of Truth): 所有配置集中存储
2. **JSON 扩展字段**: config, headers, params 支持灵活配置
3. **成本计算**: 支持 token 级别成本追踪
4. **健康监控**: provider_health 表实时监控状态
5. **熔断机制**: proxy_config 支持断路器配置
6. **多 Key 管理**: api_keys 表支持多密钥轮换
7. **自动汇总**: usage_daily_rollups 用于快速统计查询
