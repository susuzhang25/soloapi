# OpenRouter 价格同步功能

本功能支持自动从 OpenRouter API 获取模型价格信息，并同步到本地数据库。

## 功能特性

- **自动同步**: 通过后台任务或管理命令同步 OpenRouter 价格
- **增量更新**: 支持仅同步新模型或全量更新
- **价格计算**: 提供 API 计算请求成本
- **多 Provider 对比**: 支持按 Provider 分组查看价格

## 快速开始

### 1. 手动同步价格

```bash
# 同步所有模型
python manage.py sync_openrouter

# 仅同步新模型（不更新已有）
python manage.py sync_openrouter --only-new

# 仅同步特定 Provider（如 anthropic）
python manage.py sync_openrouter --provider anthropic

# 预览模式（不保存）
python manage.py sync_openrouter --dry-run

# 同步单个模型
python manage.py sync_openrouter --model "anthropic/claude-3.5-sonnet"
```

### 2. API 接口

#### 获取价格列表
```bash
GET /gateway/api/pricing/?search=claude&active_only=true
```

响应示例：
```json
{
  "count": 10,
  "data": [
    {
      "model_id": "anthropic/claude-3.5-sonnet",
      "display_name": "Claude 3.5 Sonnet",
      "pricing": {
        "input_per_million": "3.000000",
        "output_per_million": "15.000000",
        "cache_read_per_million": "0.000000",
        "cache_creation_per_million": "0.000000"
      },
      "capabilities": {
        "context_length": 200000,
        "supports_vision": true
      }
    }
  ]
}
```

#### 计算请求成本
```bash
GET /gateway/api/pricing/calculate/?model=anthropic/claude-3.5-sonnet&input_tokens=1000&output_tokens=500
```

响应示例：
```json
{
  "model": "anthropic/claude-3.5-sonnet",
  "input_tokens": 1000,
  "output_tokens": 500,
  "costs": {
    "input_usd": "0.003000",
    "output_usd": "0.007500",
    "total_usd": "0.010500"
  }
}
```

#### 获取 Provider 价格汇总
```bash
GET /gateway/api/pricing/summary/
```

#### 预览 OpenRouter 数据（Admin）
```bash
GET /gateway/api/pricing/openrouter/preview/?provider=anthropic
```

#### 触发同步（Admin）
```bash
POST /gateway/api/pricing/openrouter/sync/
Content-Type: application/x-www-form-urlencoded

dry_run=false&only_new=false&provider=anthropic
```

### 3. 后台定时同步

在 Django Admin 的 Settings 页面，或使用管理命令：

```python
from gateway.tasks import sync_openrouter_pricing

# 手动触发
sync_openrouter_pricing.enqueue()
```

添加到定时任务（如使用 django-tasks-scheduler）：
```python
# 每小时同步一次
SCHEDULE = {
    'sync_openrouter_pricing': {
        'task': 'gateway.tasks.sync_openrouter_pricing',
        'schedule': '0 * * * *',  # 每小时
    }
}
```

## 数据模型

OpenRouter 返回的价格格式：
```json
{
  "id": "anthropic/claude-3.5-sonnet",
  "pricing": {
    "prompt": 0.000003,      // $ per input token
    "completion": 0.000015,  // $ per output token
    "image": 0.0048,         // $ per image (if applicable)
    "request": 0             // $ per request (if applicable)
  }
}
```

本地存储格式（每百万 tokens）：
```python
input_cost_per_million = 3.0      # $3 per million input tokens
output_cost_per_million = 15.0    # $15 per million output tokens
```

## 配置项

在 `.env` 中添加（可选）：
```bash
# OpenRouter API Key（可选，价格接口是公开的）
OPENROUTER_API_KEY=your_key_here
```

## 注意事项

1. **缓存**: 同步后会自动刷新 CostService 缓存
2. **并发**: 同步任务使用异步 HTTP 客户端，性能良好
3. **容错**: 单个模型同步失败不会中断整个流程
4. **重复**: 使用 `model_id` 作为主键，重复同步会更新而非创建

## 常见问题

**Q: OpenRouter 和官方 Provider 价格有差异？**
A: OpenRouter 可能会加收少量费用，请以 OpenRouter 实际扣费为准。

**Q: 缓存价格支持吗？**
A: OpenRouter API 目前不返回缓存价格，需要通过其他方式维护。

**Q: 如何只同步特定模型？**
A: 使用 `--model` 参数或过滤 Provider 前缀。
