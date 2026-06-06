# SoloAPI

<p align="center">
  <b>Open-Source AI Gateway & Product Backend Platform</b>
  <br>
  <i>Unified API · Multi-Provider Routing · Billing · Product Management · Admin Console</i>
  <br>
  <br>
  <a href="#quick-start">Quick Start</a> ·
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#api-reference">API Reference</a> ·
  <a href="#deployment">Deployment</a>
  <br>
  <a href="README.zh.md">🌐 中文版</a>
</p>

<p align="center">
  <a href="https://github.com/JiugeLi/soloapi/blob/master/LICENSE">
    <img src="https://img.shields.io/badge/license-AGPLv3%20%2B%20Commercial-blue" alt="License">
  </a>
  <a href="https://github.com/JiugeLi/soloapi/actions/workflows/ci.yml">
    <img src="https://github.com/JiugeLi/soloapi/actions/workflows/ci.yml/badge.svg" alt="CI Status">
  </a>
  <a href="https://github.com/JiugeLi/soloapi/pkgs/container/soloapi">
    <img src="https://img.shields.io/badge/GHCR-image-brightgreen" alt="GHCR">
  </a>
</p>

---

## Overview

**SoloAPI** is a production-ready AI gateway and product backend that lets you build, deploy, and manage AI-powered products — from a simple API proxy to a full-featured SaaS platform with billing, user management, database provisioning, and agent integration.

Deploy once and get:

- **AI Gateway** — Unified API compatible with OpenAI, Anthropic, and Gemini SDKs
- **Admin Console** — Dashboard, providers, pricing, routing, logs, users, products
- **User Portal** — API keys, model browsing, credits, usage history
- **Billing System** — Credit packages, payment providers (Stripe, WeChat Pay, Alipay, Paddle)
- **Product Management** — Multi-tenant product catalog with capability-based configuration
- **Database Provisioning** — On-demand PostgreSQL databases per product
- **Agent Management** — Detect and configure local AI coding agents (Claude Code, Codex, OpenCode)

---

## Features

### AI Gateway

| Feature | Details |
|---|---|
| **Protocol Support** | OpenAI `/v1/chat/completions`, Anthropic `/v1/messages`, Gemini `/v1beta/models/{model}:generateContent`, OpenAI `/v1/responses` |
| **Provider Routing** | Load balancing (weighted random), speed priority (lowest latency), failover |
| **Failover** | Provider-level → key-level failover with configurable max attempts and circuit breaker |
| **Circuit Breaker** | Consecutive failure tracking, configurable threshold and recovery timeout, half-open trials |
| **Key Pool** | Round-robin key rotation across provider API keys, per-key cooldown on errors |
| **Health Probing** | Continuous provider health checks, per-provider-per-model latency tracking |
| **Model Mapping** | Map platform model IDs to provider-specific model names |
| **Virtual Models** | Single model ID routing to multiple candidates via `random` or `auto` (quality/cost/latency aware) |
| **Rate Limiting** | Token-bucket with Redis — IP tier (1000/60s), API key tier (100/60s), user tier (200/60s) |
| **Client Detection** | Auto-detect Claude Code, Claude Desktop, Cline, Cursor, Windsurf, OpenCode, Cherry Studio, Open WebUI, WorkBuddy |
| **SSE Bridging** | Protocol-level SSE rewriting for cross-compatibility (Anthropic ↔ OpenAI format transforms) |

### Billing & Payment

| Feature | Details |
|---|---|
| **Credit Packages** | `credit`, `request_quota`, and `mixed` package types with model scoping and validity periods |
| **Cost Calculation** | Per-model token pricing (input/output/cache) with configurable markup, currency rate, and credit conversion |
| **Pre-flight Check** | Credit reservation before streaming with 20% output buffer |
| **Post-Stream Billing** | Accurate token usage billing extracted from SSE event streams |
| **Dead-Letter Queue** | Failed billing writes queued for retry — never lose revenue |
| **Payment Providers** | Stripe, WeChat Pay (MBD Pay), Alipay (MBD Pay), Paddle |
| **Order Lifecycle** | `pending → paid → granted` with idempotency key protection |
| **Free Quotas** | Per-user request-quota based free tier with model scope restrictions |
| **Daily Limits** | Per-API-key daily spending caps |

### Product Management

| Feature | Details |
|---|---|
| **Product Catalog** | Define products with types: `router`, `agent`, `api`, `app`, `workflow` |
| **Workspace Products** | Install products into workspaces with per-instance capability configuration |
| **Capability System** | Fine-grained capability toggles: AI gateway, billing, payment, database, API management, user management, agent tasks, usage metering |
| **Model Policy** | Per-product model access (inherit or explicit mode), enable/disable models, step-specific defaults, user selection controls |
| **Payment Policy** | Per-product payment provider toggles with platform inheritance |
| **Billing Policy** | Per-product package management with platform inheritance |
| **Deployment Bindings** | Track deployment targets per environment (dev/staging/production) and component type |
| **Product Users** | Per-product user registration with status tracking |

### Database Provisioning

| Feature | Details |
|---|---|
| **Supported Types** | PostgreSQL (isolated container or shared), Cloudflare D1, MySQL, SQLite, Supabase |
| **Lifecycle** | On-demand creation, schema introspection, backup (manual/scheduled/pre-migration) |
| **Backup Storage** | Local, R2, SSH remote, or external provider |

### Agent Management

| Feature | Details |
|---|---|
| **Runtime Detection** | Detect Claude Code, Codex, OpenCode on PATH or SSH hosts |
| **Auto-Configuration** | One-click configure agents to use SoloAPI as their provider |
| **Model Profiles** | Per-runtime model configuration with base URL, API key, and model selection |

### Admin Console

| Feature | Details |
|---|---|
| **Dashboard** | Aggregated platform stats, usage trends, revenue analytics |
| **Provider Management** | CRUD, key pool, health status, connectivity testing |
| **Request Logs** | Filterable, paginated request history with cost/profit breakdown |
| **Business Analytics** | Time-series revenue/cost/profit, top models, user spending |
| **Product Management UI** | Full product lifecycle from creation to deployment |
| **User Management** | CRUD, role assignment, account status |
| **Settings** | Gateway config, global backup, deployment integrations |

### User Portal

| Feature | Details |
|---|---|
| **Dashboard** | Personal usage stats, balance, active keys |
| **API Keys** | Create/revoke personal API keys |
| **Model Browser** | Available models with per-model pricing |
| **Credits & Recharge** | Balance view, package purchase, order history |

---

## Quick Start

### Docker Compose (Recommended)

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
cp .env.example .env
```

Edit `.env` — change all passwords before first launch:

```
DJANGO_SECRET_KEY=         # random string (e.g., openssl rand -hex 32)
POSTGRES_PASSWORD=         # database password
REDIS_PASSWORD=            # Redis password
DJANGO_SUPERUSER_PASSWORD= # admin login password
```

```bash
docker compose --env-file .env up -d
```

For local development with locally rebuilt application images:

```bash
docker compose --env-file .env -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

First launch auto-migrates the database and creates the admin account.

| Service | Address |
|---------|---------|
| App | http://localhost:20040 |
| PostgreSQL (host) | localhost:25432 |
| Redis (host) | localhost:26379 |
| Health check | http://localhost:20040/health |

**Default login:**

| Setting | Default |
|---------|---------|
| Username | `admin` |
| Password | value of `DJANGO_SUPERUSER_PASSWORD` in `.env` |

### Update

```bash
docker compose --env-file .env pull
docker compose --env-file .env up -d
```

### Rollback to a specific version

```bash
SOLOAPI_VERSION=20260525 docker compose --env-file .env up -d
```

### Run Database Migrations

```bash
docker compose --env-file .env --profile ops run --rm migrate
```

---

## Configuration

All settings are managed via `.env`. Key configuration groups:

### Gateway Runtime

| Setting | Description | Default |
|---------|-------------|---------|
| `PROVIDER_SELECTION_MODE` | Routing strategy: `load_balance` / `speed_priority` | `load_balance` |
| `FAILOVER_ENABLED` | Enable provider failover | `true` |
| `FAILOVER_MAX_ATTEMPTS` | Max failover attempts | `3` |
| `CIRCUIT_BREAKER_FAILURE_THRESHOLD` | Consecutive failures before circuit opens | `5` |
| `CIRCUIT_BREAKER_RECOVERY_TIMEOUT` | Time before half-open trial (seconds) | `60` |
| `MAX_PROVIDER_ATTEMPTS` | Max retries per provider | `4` |
| `MAX_KEY_ATTEMPTS_PER_PROVIDER` | Max retries per provider key | `3` |
| `REQUEST_TIMEOUT` | Upstream request timeout (seconds) | `120` |
| `STREAM_TIMEOUT` | Streaming response timeout (seconds) | `300` |
| `REQUIRE_AUTH` | Require API key for proxy access | `true` |
| `LOG_LEVEL` | Logging verbosity | `INFO` |

### Provider Key Pool

| Setting | Description | Default |
|---------|-------------|---------|
| `HTTPX_MAX_CONNECTIONS` | Max upstream connections | `200` |
| `HTTPX_MAX_KEEPALIVE_CONNECTIONS` | Max keepalive connections | `100` |
| `HTTPX_KEEPALIVE_EXPIRY` | Keepalive timeout (seconds) | `30` |

See [`.env.example`](.env.example) for the complete list.

---

## Architecture

```
                     ┌──────────────┐
Client SDK ─────────▶│  SoloAPI     │◀──────── Admin Console / User Portal
(OpenAI / Anthropic  │  Gateway     │         (Vue 3 SPA)
 / Gemini SDK)       │  (ASGI)      │
                     └──────┬───────┘
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
        ┌──────────┐ ┌──────────┐ ┌──────────┐
        │PostgreSQL│ │  Redis   │ │Upstream  │
        │  (Data)  │ │ (Cache,  │ │Providers │
        │          │ │  Queue)  │ │(OpenAI,  │
        │          │ │          │ │Anthropic,│
        │          │ │          │ │Gemini...)│
        └──────────┘ └──────────┘ └──────────┘
```

### Project Structure

```
soloapi/
├── docker-compose.yml       # Production deployment (backend + postgres + redis + worker)
├── Dockerfile               # Multi-stage: Python deps → runtime (non-root)
├── scripts/
│   ├── install-staging.sh   # Bare-metal staging deployment (systemd / container)
│   └── staging-smoke-test.sh
├── backend/
│   ├── apps/
│   │   ├── gateway/         # Core: models, proxy engine, API endpoints, services
│   │   │   ├── proxy/       #   Proxy engine: auth, routing, dispatch, billing, SSE, upstream
│   │   │   ├── api/         #   REST API: admin, user, auth, logs, backup, deployments
│   │   │   ├── adapters/    #   Protocol adapters: OpenAI ↔ Anthropic bridging
│   │   │   └── services/    #   Business logic: cost, credit, routing, rate limiting, health...
│   │   ├── billing/         # Credit packages, orders, cost calculators, reconciliation
│   │   ├── products/        # Product catalog, workspace products, capabilities
│   │   ├── wallet/          # Credit accounts, ledger (double-entry)
│   │   ├── payment/         # Payment providers: Stripe, WeChat, Alipay, Paddle
│   │   ├── agents/          # Agent runtime detection, model profiles
│   │   ├── databases/       # Database provisioning & backup management
│   │   ├── users/           # User model & authentication
│   │   └── workspaces/      # Workspaces, memberships, permissions
│   ├── soloapi/             # Django project settings, ASGI config
│   └── tests/               # Test suite (pytest, ~30 test files)
└── frontend/
    ├── src/
    │   ├── views/           # 26 Vue views (admin + user portals)
    │   ├── components/      # shadcn-vue UI kit + custom components
    │   └── lib/             # API clients, auth utils, display helpers
    └── nginx.conf           # Production nginx config
```

---

## API Reference

### Proxy Endpoints (SDK-Compatible)

| Endpoint | Compatible SDK |
|---|---|
| `POST /v1/chat/completions` | OpenAI, any OpenAI-compatible client |
| `POST /v1/responses` | OpenAI Responses API (converted to chat internally) |
| `GET /v1/models` | OpenAI |
| `POST /v1/messages` | Anthropic SDK |
| `POST /v1beta/models/{model}:generateContent` | Gemini SDK |

### Admin API

| Category | Endpoints |
|---|---|
| **Dashboard** | `GET /api/admin/dashboard` |
| **Providers** | CRUD at `/api/admin/providers`, test at `/{id}/test` |
| **Provider Keys** | CRUD at `/api/admin/provider-keys` |
| **Virtual Models** | CRUD at `/api/admin/virtual-models`, candidates at `/{id}/candidates` |
| **Model Pricing** | List/sync/batch-status at `/api/admin/model-pricing` |
| **Gateway Settings** | GET/PUT at `/api/admin/gateway-settings` |
| **Health** | `GET /api/admin/health`, `POST /api/admin/circuit-breakers/reset` |
| **Cache** | `POST /api/admin/reload` |
| **Business** | Summary, timeseries, usage records, revenue records at `/api/admin/business/*` |
| **Request Logs** | Paginated, filterable at `/api/admin/request-logs` |
| **Backups** | CRUD at `/api/admin/backups` |
| **Users** | CRUD at `/api/admin/users` |
| **Products** | Full workspace product management at `/workspaces/{ws_id}/products/*` |
| **Databases** | CRUD at `/api/admin/database-services`, `/workspaces/{ws_id}/databases/*` |
| **Deployments** | Integration CRUD at `/api/admin/deployment-integrations` |
| **Agents** | Detect, install, profile at `/api/admin/agents/*` |

### User API

| Endpoint | Purpose |
|---|---|
| `GET /api/user/me` | Profile |
| `POST /api/user/me/password` | Change password |
| `GET /api/user/dashboard` | Personal stats |
| `GET /api/user/api-keys` | List keys |
| `POST /api/user/api-keys` | Create key |
| `DELETE /api/user/api-keys/{id}` | Revoke key |
| `GET /api/user/models` | Available models with pricing |
| `GET /api/user/request-logs` | Personal usage history |
| `GET /api/user/request-quotas` | Free-tier quota status |

### Auth API

| Endpoint | Purpose |
|---|---|
| `POST /auth/login` | Admin login |
| `POST /auth/user/login` | User login |
| `GET /auth/setup-status` | Check if setup is complete |
| `POST /auth/register` | User registration |

---

## Proxy Endpoint Usage

### Basic Chat Completion (OpenAI SDK)

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:20040/v1",
    api_key="sk-solo-xxx"   # created via user portal
)

response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Hello!"}],
    stream=True
)
for chunk in response:
    print(chunk.choices[0].delta.content or "", end="")
```

### Anthropic SDK

```python
import anthropic

client = anthropic.Anthropic(
    base_url="http://localhost:20040/v1",
    api_key="sk-solo-xxx"
)

message = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Hello!"}]
)
print(message.content[0].text)
```

> **Note:** Model IDs are resolved through model mapping — you can use any provider's model ID regardless of which protocol SDK you use.

---

## Deployment

### Docker Compose (Production)

```bash
docker compose --env-file .env up -d
```

Production Compose pulls images and starts `caddy`, `web`, `api`, `worker`, `postgres`, and `redis`.

For development, use the override file to rebuild only the application containers locally:

```bash
docker compose --env-file .env -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

#### One-off operations (profile: ops)

```bash
# Run migrations
docker compose --env-file .env --profile ops run --rm migrate

# Create/update admin
docker compose --env-file .env --profile ops run --rm init-admin
```

### Environment Variables

| Group | Key Variables |
|---|---|
| **Secrets** | `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `DJANGO_SUPERUSER_PASSWORD` |
| **Database** | `DATABASE_URL`, `DB_SSLMODE`, `DB_CONN_MAX_AGE` |
| **Redis** | `REDIS_URL` |
| **Gateway** | `REQUIRE_AUTH`, `PROVIDER_SELECTION_MODE`, `FAILOVER_ENABLED`, `REQUEST_TIMEOUT`, `STREAM_TIMEOUT` |
| **Scaling** | `WEB_CONCURRENCY` (uvicorn workers, default 4), `HTTPX_MAX_CONNECTIONS` (default 200) |
| **Tasks** | `TASK_QUEUE_NAMES`, `BACKUP_FREQUENCY` |

Full list: [`.env.example`](.env.example)

### Image Tags

| Tag | Source |
|---|---|
| `ghcr.io/jiugeli/soloapi-api:latest` | Latest API image (main/master branch) |
| `ghcr.io/jiugeli/soloapi-web:latest` | Latest web image (main/master branch) |
| `ghcr.io/jiugeli/soloapi-api:dev` | Staging API image from `dev` |
| `ghcr.io/jiugeli/soloapi-web:dev` | Staging web image from `dev` |
| `ghcr.io/jiugeli/soloapi-api:<tag>` | Tagged API release |
| `ghcr.io/jiugeli/soloapi-web:<tag>` | Tagged web release |

---

## Development

Requirements: Python 3.12+, PostgreSQL, Redis, Node.js 20+

```bash
cp .env.example .env
cd backend
pip install -e ".[dev]"
python manage.py migrate --run-syncdb
./dev.sh
```

### Testing

```bash
cd backend
python -m pytest tests/ -v
```

### CI

GitHub Actions runs on every push:

1. **test** — `makemigrations --check` + pytest (PostgreSQL + Redis service containers)
2. **hygiene** — `ruff check` + `ruff format --check`
3. **ghcr-image** — Build & push API and web images
4. **deploy-staging** — On `dev`, pull images and deploy the Compose stack to staging

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full contribution workflow and
pull request checklist.

---

## License

**AGPL-3.0 + Commercial**

SoloAPI is free for self-hosted use under the AGPL-3.0 license. Commercial licenses and managed hosting are available — contact the maintainers for details.

---

*Built with Django Ninja, Vue 3, Tailwind CSS, PostgreSQL, and Redis.*
