# API Gateway Database Project

基于 CC Switch 数据库设计，为 API 网关优化的 SQLite 数据库方案。

## 文件结构

```
├── api_gateway.db                 # SQLite 数据库文件
├── api_gateway_schema.sql         # 数据库架构 SQL
├── api_gateway_schema.json        # 架构 JSON 文档
├── database_manager.py            # Python 数据库操作类
├── SCHEMA.md                      # 详细架构文档
├── init_database.py               # 数据库初始化脚本
└── README.md                      # 项目说明
```

## 快速开始

### 1. 创建数据库

```bash
python -c "
import sqlite3
conn = sqlite3.connect('api_gateway.db')
with open('api_gateway_schema.sql', 'r') as f:
    conn.executescript(f.read())
conn.commit()
conn.close()
print('Database created!')
"
```

### 2. 使用 Python 操作类

```python
from database_manager import DatabaseManager

# 初始化
with DatabaseManager() as db:
    # 获取供应商
    providers = db.get_providers()
    
    # 记录请求
    db.log_request({
        'provider_id': 'openai-official',
        'model': 'gpt-4o',
        'input_tokens': 100,
        'output_tokens': 200,
        'status_code': 200
    })
    
    # 获取统计
    stats = db.get_request_stats()
    print(f"Total cost: ${stats['total_cost_usd']}")
```

## 数据库表

| 表名 | 用途 | 记录数 |
|------|------|--------|
| `providers` | 供应商配置 | 3 |
| `provider_endpoints` | 端点 URL | 3 |
| `model_pricing` | 模型定价 | 4 |
| `request_logs` | 请求日志 | 1 |
| `usage_daily_rollups` | 使用统计 | 0 |
| `provider_health` | 健康状态 | 0 |
| `proxy_config` | 代理配置 | 4 |
| `api_keys` | API Key 管理 | 0 |
| `prompts` | 提示词模板 | 0 |
| `settings` | 系统设置 | 5 |
| `cache` | 缓存 | 0 |
| `config_backups` | 配置备份 | 0 |

## 核心特性

### 1. 供应商管理
- 多供应商支持 (OpenAI, Anthropic, Azure, 阿里云等)
- API Key 加密存储
- 优先级和故障转移队列
- 成本限制和配额管理

### 2. 请求日志
- 详细 token 统计
- 成本自动计算
- 延迟监控
- 错误追踪

### 3. 健康监控
- 实时健康状态
- 失败率统计
- 熔断器配置
- 自动故障转移

### 4. 使用统计
- 按天/小时汇总
- 多维度统计
- 成本分析
- 性能监控

## 与 CC Switch 对比

| 特性 | CC Switch | This API Gateway |
|------|-----------|------------------|
| 表数量 | 17 | 12 (精简) |
| 供应商管理 | 是 | 是 (增强) |
| 请求日志 | 是 | 是 (增强) |
| 健康监控 | 是 | 是 |
| 成本计算 | 是 | 是 (支持缓存成本) |
| 多 API Key | 否 | 是 |
| 缓存表 | 否 | 是 |
| 配置备份 | 是 | 是 |

## 扩展建议

### 1. 添加加密
```python
from cryptography.fernet import Fernet

# 加密 API Key
cipher = Fernet(key)
encrypted = cipher.encrypt(api_key.encode())
```

### 2. 添加 Redis 缓存
```python
import redis

cache = redis.Redis()
cache.setex('model_pricing', 3600, json.dumps(pricing))
```

### 3. 添加 Web 管理界面
```python
from flask import Flask
app = Flask(__name__)

@app.route('/providers')
def list_providers():
    return jsonify(db.get_providers())
```

### 3. 备份数据库

```python
from backend.app.db.init_database import backup_database

# 创建数据库备份
backup_path = backup_database()
print(f"备份文件路径: {backup_path}")
```

## 性能优化

### 索引
- providers: type, app_type, enabled, priority
- request_logs: provider, model, created_at, status
- usage_daily_rollups: date, provider

### 分区建议
对于高流量场景，request_logs 可以按日期分区：
```sql
-- 按月分表
CREATE TABLE request_logs_2025_01 (...);
CREATE TABLE request_logs_2025_02 (...);
```

## 备份策略

```python
# 自动备份
import shutil
from datetime import datetime

backup_name = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
shutil.copy2('api_gateway.db', f'backups/{backup_name}')
```

## License

基于 CC Switch 开源项目设计
