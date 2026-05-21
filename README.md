# SoloAPI

English | 中文

SoloAPI is a Django-based unified AI gateway with a web admin console, user portal, provider routing, model mapping, billing, request logs, and backup utilities.

SoloAPI 是一个基于 Django 的统一 AI 网关，内置管理后台、用户门户、供应商路由、模型映射、计费、请求日志和备份能力。

## Overview

### English

SoloAPI exposes OpenAI-compatible, Anthropic-compatible, and Gemini-style endpoints behind a single gateway. It is designed for teams that need to manage multiple upstream providers, API keys, pricing rules, and failover behavior from one place.

Key capabilities:

- Multi-provider routing with model-to-provider mapping
- OpenAI, Anthropic, and Gemini-style proxy endpoints
- Admin dashboard for providers, users, API keys, pricing, logs, and backups
- User portal for personal API keys, usage logs, and account info
- Redis-backed runtime state, cache, and background billing tasks
- Docker Compose deployment with PostgreSQL and Redis included
- Built-in health endpoint and request tracing middleware
- OpenRouter pricing preview and sync APIs

### 中文

SoloAPI 通过一个统一网关同时提供 OpenAI 兼容、Anthropic 兼容和 Gemini 风格的接口，适合需要集中管理多个上游供应商、密钥、定价规则和故障切换策略的场景。

核心能力：

- 多供应商路由与模型映射
- OpenAI、Anthropic、Gemini 风格代理接口
- 提供商、用户、密钥、定价、日志、备份等管理后台
- 用户自助门户，可查看密钥、日志和账户信息
- 基于 Redis 的运行时状态、缓存和后台计费任务
- 自带 PostgreSQL 与 Redis 的 Docker Compose 部署方式
- 内置健康检查接口与请求追踪中间件
- 支持 OpenRouter 定价预览与同步接口

## Quick Start

### Docker Compose

This is the fastest way to run the project on a new machine.

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
cp soloapi-dj/.env.example soloapi-dj/.env
docker compose up -d
```

Default access points:

- App: http://localhost:2026
- Health: http://localhost:2026/health
- Admin dashboard: http://localhost:2026/admin/dashboard/
- Django admin: http://localhost:2026/admin/django/

Important:

- Change the values in `soloapi-dj/.env` before production use.
- The shipped defaults are only for bootstrap and local testing.

### Source Development

Requirements:

- Python 3.12+
- PostgreSQL
- Redis
- Node.js 20+ for CSS build if you want to rebuild frontend assets

Example setup:

```bash
cd soloapi-dj
cp .env.example .env
python3 -m pip install -e '.[dev]'
python3 manage.py migrate --run-syncdb
./dev.sh
```

The default local port is `2026`.

## Main API Endpoints

### English

Proxy endpoints:

- `GET /v1/models`
- `POST /v1/chat/completions`
- `POST /v1/responses`
- `POST /v1/response`
- `POST /v1/messages`
- `GET /v1beta/models`
- `POST /v1beta/models/{model}:generateContent`

Operational endpoints:

- `GET /health`
- `GET /api/admin/health/`
- `GET /api/admin/stats/`
- `POST /api/admin/reload/`
- `POST /api/admin/circuit-breakers/reset/`

Pricing endpoints:

- `GET /api/pricing/`
- `GET /api/pricing/summary/`
- `POST /api/pricing/calculate/`
- `GET /api/pricing/{model_id}/`
- `GET /api/pricing/openrouter/preview/`
- `POST /api/pricing/openrouter/sync/`

### 中文

代理接口：

- `GET /v1/models`
- `POST /v1/chat/completions`
- `POST /v1/responses`
- `POST /v1/response`
- `POST /v1/messages`
- `GET /v1beta/models`
- `POST /v1beta/models/{model}:generateContent`

运维接口：

- `GET /health`
- `GET /api/admin/health/`
- `GET /api/admin/stats/`
- `POST /api/admin/reload/`
- `POST /api/admin/circuit-breakers/reset/`

定价接口：

- `GET /api/pricing/`
- `GET /api/pricing/summary/`
- `POST /api/pricing/calculate/`
- `GET /api/pricing/{model_id}/`
- `GET /api/pricing/openrouter/preview/`
- `POST /api/pricing/openrouter/sync/`

## Configuration

### English

Primary configuration file:

- `soloapi-dj/.env`

Common settings:

- `DJANGO_SECRET_KEY`
- `ALLOWED_HOSTS`
- `DATABASE_URL`
- `REDIS_URL`
- `POSTGRES_PASSWORD`
- `REDIS_PASSWORD`
- `PORT`
- `WEB_CONCURRENCY`
- `REQUIRE_AUTH`
- `PROVIDER_SELECTION_MODE`
- `FAILOVER_ENABLED`
- `FAILOVER_MAX_ATTEMPTS`
- `REQUEST_TIMEOUT`
- `STREAM_TIMEOUT`

### 中文

主要配置文件：

- `soloapi-dj/.env`

常用配置项：

- `DJANGO_SECRET_KEY`
- `ALLOWED_HOSTS`
- `DATABASE_URL`
- `REDIS_URL`
- `POSTGRES_PASSWORD`
- `REDIS_PASSWORD`
- `PORT`
- `WEB_CONCURRENCY`
- `REQUIRE_AUTH`
- `PROVIDER_SELECTION_MODE`
- `FAILOVER_ENABLED`
- `FAILOVER_MAX_ATTEMPTS`
- `REQUEST_TIMEOUT`
- `STREAM_TIMEOUT`

## Project Structure

```text
soloapi/
├── docker-compose.yml        # Docker deployment entry
├── Dockerfile               # Production image build
├── package.json             # Tailwind CSS build scripts
├── docs/                    # Design and architecture notes
└── soloapi-dj/
    ├── manage.py
    ├── dev.sh               # Local Linux/macOS startup helper
    ├── dev.bat              # Local Windows startup helper
    ├── gateway/             # Core gateway app
    │   ├── api/             # Proxy handlers
    │   ├── services/        # Runtime services and state managers
    │   ├── views/           # Admin and user portal views
    │   ├── management/      # Custom management commands
    │   └── models.py        # Data model definitions
    ├── soloapi/             # Django project settings and URLs
    ├── templates/           # HTML templates
    ├── static/              # CSS, JS, fonts
    └── tests/               # Test suite
```

## Testing

### English

Run the core test suite from `soloapi-dj`:

```bash
python3 -m pytest tests/test_*.py -q
```

### 中文

在 `soloapi-dj` 目录下执行核心测试：

```bash
python3 -m pytest tests/test_*.py -q
```

## Notes

### English

- The root path redirects to `/admin/dashboard/`.
- Static assets are collected during Docker image build.
- Docker Compose uses PostgreSQL, Redis, and the SoloAPI web container.
- The default runtime port is `2026`.

### 中文

- 根路径会重定向到 `/admin/dashboard/`。
- Docker 镜像构建时会自动收集静态资源。
- Docker Compose 会同时启动 PostgreSQL、Redis 和 SoloAPI Web 服务。
- 当前默认运行端口为 `2026`。