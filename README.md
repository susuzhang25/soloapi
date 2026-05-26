# SoloAPI

English | [中文](#中文)

SoloAPI is an open-source AI gateway and product backend. It provides a unified API for OpenAI, Anthropic, and Gemini-style endpoints with a built-in admin console, user portal, provider routing, model mapping, billing, request logs, and backup utilities.

## Quick Start

### Docker Compose (Recommended)

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
cp .env.example .env
```

Edit `.env` — change all passwords before first launch:

```
DJANGO_SECRET_KEY=         # random string
POSTGRES_PASSWORD=         # database password
REDIS_PASSWORD=            # Redis password
DJANGO_SUPERUSER_PASSWORD= # admin login password
```

```bash
docker compose --env-file .env up -d
```

The app will be available at:

| Service | Address |
|---------|---------|
| App | http://localhost:20040 |
| PostgreSQL | localhost:25432 |
| Redis | localhost:26379 |
| Health check | http://localhost:20040/health |

First launch auto-creates an admin account. Credentials are set in `.env`:

| Setting | Default |
|---------|---------|
| Username | `admin` |
| Password | value of `DJANGO_SUPERUSER_PASSWORD` |

### Updating

```bash
docker compose --env-file .env pull backend
docker compose --env-file .env up -d
```

This only recreates the backend container. PostgreSQL and Redis data is stored in Docker named volumes and persists across upgrades.

### Rollback

```bash
SOLOAPI_VERSION=20260525 docker compose --env-file .env up -d
```

### Source Development

Requirements: Python 3.12+, PostgreSQL, Redis, Node.js 20+

```bash
cp .env.example .env
cd backend
pip install -e ".[dev]"
python manage.py migrate --run-syncdb
./dev.sh
```

## Configuration

Edit `.env` before deploying. Key settings:

| Setting | Description | Default |
|---------|-------------|---------|
| `DJANGO_SECRET_KEY` | Secret key for Django | `changeme` |
| `DJANGO_SUPERUSER_PASSWORD` | Admin password | `changeme` |
| `POSTGRES_PASSWORD` | PostgreSQL password | `changeme` |
| `REDIS_PASSWORD` | Redis password | `changeme` |
| `WEB_CONCURRENCY` | Uvicorn worker count | `4` |
| `REQUIRE_AUTH` | Require API key for proxy | `false` |
| `PROVIDER_SELECTION_MODE` | Routing strategy | `load_balance` |
| `FAILOVER_ENABLED` | Enable failover | `true` |
| `REQUEST_TIMEOUT` | Upstream timeout (s) | `120` |
| `STREAM_TIMEOUT` | Stream timeout (s) | `300` |
| `DATA_UPLOAD_MAX_MEMORY_SIZE` | Max request body bytes for inline image uploads (`none` to disable) | `67108864` |

## Architecture

```
Client → SoloAPI Gateway → Upstream Providers (OpenAI, Anthropic, Google, etc.)
                ↓
         ┌─────────────┐
         │  PostgreSQL  │  Users, providers, keys, pricing, logs
         │    Redis     │  Sessions, cache, task queue
         └─────────────┘
```

### Proxy Endpoints

All endpoints are compatible with their respective SDKs:

- OpenAI: `POST /v1/chat/completions`, `GET /v1/models`
- Anthropic: `POST /v1/messages`
- Gemini: `POST /v1beta/models/{model}:generateContent`

### Project Structure

```
soloapi/
├── docker-compose.yml          # Docker deployment
├── Dockerfile                  # Production image
├── frontend/                   # Vue 3 + Tailwind SPA
│   ├── src/
│   │   ├── views/              # Admin & user pages
│   │   ├── components/         # UI components
│   │   ├── lib/                # API client, helpers
│   │   └── i18n.ts             # Internationalization
│   ├── nginx.conf              # Production nginx config
│   └── vite.config.ts
└── backend/
    ├── gateway/
    │   ├── api/                # Django Ninja endpoints
    │   │   ├── admin.py        # Admin API
    │   │   ├── auth.py         # Login/register
    │   │   ├── user.py         # User portal API
    │   │   └── deps.py         # Auth helpers, decorators
    │   ├── services/           # Runtime services
    │   ├── proxy.py            # LLM proxy handler
    │   └── models.py           # Data models
    ├── soloapi/                # Django settings
    └── tests/                  # Test suite
```

## Testing

```bash
cd backend
python -m pytest tests/test_*.py -q
```

## License

AGPL-3.0 + Commercial

---

## 中文

SoloAPI 是一个开源的 AI 网关和产品后端，提供 OpenAI、Anthropic、Gemini 风格的统一 API 接口，内置管理后台、用户门户、供应商路由、模型映射、计费、请求日志和备份能力。

## 快速部署

### Docker Compose（推荐）

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
cp .env.example .env
```

修改 `.env`，首次部署必须改掉所有密码：

```
DJANGO_SECRET_KEY=         # 改成随机字符串
POSTGRES_PASSWORD=         # 数据库密码
REDIS_PASSWORD=            # Redis 密码
DJANGO_SUPERUSER_PASSWORD= # 管理员登录密码
```

```bash
docker compose --env-file .env up -d
```

启动后访问：

| 服务 | 地址 |
|------|------|
| 应用 | http://localhost:20040 |
| PostgreSQL | localhost:25432 |
| Redis | localhost:26379 |
| 健康检查 | http://localhost:20040/health |

首次启动自动创建管理员账号，账号密码在 `.env` 中配置：

| 配置项 | 默认值 |
|--------|--------|
| 用户名 | `admin` |
| 密码 | `DJANGO_SUPERUSER_PASSWORD` 的值 |

### 升级

```bash
docker compose --env-file .env pull backend
docker compose --env-file .env up -d
```

只会重建 backend 容器。PostgreSQL 和 Redis 数据存储在 Docker named volumes 中，升级不会丢失。

### 回滚

```bash
SOLOAPI_VERSION=20260525 docker compose --env-file .env up -d
```

### 查看状态

```bash
# 服务状态
docker compose ps

# 应用日志
docker compose logs -f backend

# 数据库连接
psql -h 127.0.0.1 -p 25432 -U soloapi -d soloapi

# Redis 连接
redis-cli -p 26379 -a <密码> ping
```

### 本地开发

依赖：Python 3.12+、PostgreSQL、Redis、Node.js 20+

```bash
cp .env.example .env
cd backend
pip install -e ".[dev]"
python manage.py migrate --run-syncdb
./dev.sh
```

## 配置说明

部署前请修改 `.env`，重要配置项：

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `DJANGO_SECRET_KEY` | Django 密钥 | `changeme` |
| `DJANGO_SUPERUSER_PASSWORD` | 管理员密码 | `changeme` |
| `POSTGRES_PASSWORD` | 数据库密码 | `changeme` |
| `REDIS_PASSWORD` | Redis 密码 | `changeme` |
| `WEB_CONCURRENCY` | 工作进程数 | `4` |
| `REQUIRE_AUTH` | 代理是否需要认证 | `false` |
| `PROVIDER_SELECTION_MODE` | 路由策略 | `load_balance` |
| `FAILOVER_ENABLED` | 故障转移 | `true` |
| `REQUEST_TIMEOUT` | 上游超时（秒） | `120` |
| `STREAM_TIMEOUT` | 流式超时（秒） | `300` |

## 测试

```bash
cd backend
python -m pytest tests/test_*.py -q
```

## 许可证

AGPL-3.0 + 商业授权
