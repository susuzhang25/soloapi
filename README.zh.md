# SoloAPI

<p align="center">
  <b>开源 AI 网关与产品后端平台</b>
  <br>
  <i>统一 API · 多供应商路由 · 计费系统 · 产品管理 · 管理控制台</i>
  <br>
  <br>
  <a href="#快速开始">快速开始</a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#项目架构">项目架构</a> ·
  <a href="#api-参考">API 参考</a> ·
  <a href="#部署指南">部署指南</a>
  <br>
  <a href="README.md">🌐 English</a>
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

## 概述

**SoloAPI** 是一个生产级 AI 网关和产品后端平台。它可以让你快速构建、部署和管理 AI 驱动型产品——从简单的 API 代理，到完整的 SaaS 平台（含计费、用户管理、数据库托管和 Agent 集成）。

一键部署，开箱即得：

- **AI 网关** — 兼容 OpenAI、Anthropic、Gemini SDK 的统一代理入口
- **管理后台** — 仪表盘、供应商、定价、路由、日志、用户、产品全功能管理
- **用户门户** — API 密钥、模型浏览、信用充值、用量查询
- **计费系统** — 套餐管理、多种支付渠道（Stripe/微信/支付宝/LemonSqueezy）
- **产品管理** — 多租户产品目录，基于能力的灵活配置
- **数据库托管** — 按需为每个产品创建 PostgreSQL 数据库
- **Agent 管理** — 检测并配置 Claude Code、Codex、OpenCode 等 AI 编程工具

---

## 核心功能

### AI 网关

| 功能 | 说明 |
|------|------|
| **多协议支持** | OpenAI `/v1/chat/completions`、Anthropic `/v1/messages`、Gemini `/v1beta/models/{model}:generateContent`、OpenAI Responses API |
| **供应商路由** | 负载均衡（加权随机）、速度优先（最低延迟）、故障转移 |
| **故障转移** | 供应商级 → 密钥级二级故障转移，可配置重试次数和熔断器 |
| **熔断器** | 连续失败追踪，可配置阈值和恢复超时，半开探测 |
| **密钥池** | 多 API 密钥轮询，错误时自动冷却 |
| **健康探测** | 持续供应商健康检查，按供应商-模型追踪延迟 |
| **模型映射** | 统一模型 ID 映射到各供应商实际模型名 |
| **虚拟模型** | 一个模型 ID 路由到多个候选模型，支持随机和智能两种模式 |
| **速率限制** | 令牌桶算法（Redis 实现）：IP 级、密钥级、用户级三级限流 |
| **客户端检测** | 自动识别 Claude Code、Claude Desktop、Cline、Cursor、Windsurf、OpenCode、Cherry Studio、Open WebUI、WorkBuddy |
| **SSE 桥接** | 协议级 SSE 重写，实现 Anthropic ↔ OpenAI 格式互转 |

### 计费与支付

| 功能 | 说明 |
|------|------|
| **信用套餐** | 支持 `credit`（信用点）、`request_quota`（请求配额）、`mixed`（混合）三种套餐类型 |
| **成本计算** | 按模型计 tokens（输入/输出/缓存），可配置加价率、汇率和信用转换 |
| **前置检查** | 流式请求前预扣信用（含 20% 输出缓冲），防透支 |
| **流后计费** | 从 SSE 流中精确提取 token 用量进行结算 |
| **死信队列** | 计费写入失败时入队重试，不丢失任何收入 |
| **支付渠道** | Stripe、微信支付（MBD Pay）、支付宝（MBD Pay）、LemonSqueezy |
| **订单生命周期** | `pending → paid → granted`，幂等键防重复 |
| **免费配额** | 按用户、按模型范围的免费额度 |
| **日限额** | 按 API 密钥的每日消费上限 |

### 产品管理

| 功能 | 说明 |
|------|------|
| **产品目录** | 支持 `router`（路由）、`agent`（智能体）、`api`、`app`（应用）、`workflow`（工作流）五种产品类型 |
| **工作区产品** | 将产品安装到工作区，按实例独立配置能力开关 |
| **能力系统** | 细粒度能力开关：AI 网关、计费、支付、数据库、API 管理、用户管理、Agent 任务、用量监控 |
| **模型策略** | 按产品设置模型访问模式（继承/独立）、启用/禁用模型、步骤级默认模型、用户选择控制 |
| **支付策略** | 按产品设置支付渠道开关，支持平台继承 |
| **套餐策略** | 按产品管理套餐，支持平台套餐继承 |
| **部署绑定** | 按环境（开发/测试/生产）和组件类型追踪部署目标 |
| **产品用户** | 按产品注册用户，独立管理用户状态 |

### 数据库托管

| 功能 | 说明 |
|------|------|
| **支持的数据库** | PostgreSQL（独立容器或共享）、Cloudflare D1、MySQL、SQLite、Supabase |
| **生命周期管理** | 按需创建、Schema 内省、备份（手动/定时/迁移前） |
| **备份存储** | 本地、R2、SSH 远程或外部存储 |

### Agent 管理

| 功能 | 说明 |
|------|------|
| **运行时检测** | 在本地 PATH 或 SSH 主机上检测 Claude Code、Codex、OpenCode |
| **一键配置** | 自动将 Agent 配置为使用 SoloAPI 作为供应商 |
| **模型配置** | 按运行时设置 Base URL、API Key 和默认模型 |

### 管理后台

| 功能 | 说明 |
|------|------|
| **仪表盘** | 平台聚合统计、用量趋势、收入分析 |
| **供应商管理** | 增删改查、密钥池管理、健康状态监控、连通性测试 |
| **请求日志** | 可筛选、分页，含成本/利润明细 |
| **业务分析** | 时间序列收入/成本/利润、热门模型、用户消费排行 |
| **产品管理 UI** | 从创建到部署的完整产品生命周期 |
| **用户管理** | 增删改查、角色分配、账户状态管理 |
| **系统设置** | 网关配置、全局备份、部署集成管理 |

### 用户门户

| 功能 | 说明 |
|------|------|
| **个人仪表盘** | 个人用量统计、余额、活跃密钥 |
| **API 密钥** | 创建/吊销个人 API 密钥 |
| **模型浏览** | 可用模型列表及定价 |
| **信用与充值** | 余额查看、套餐购买、订单记录 |

---

## 快速开始

### Docker Compose（推荐）

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
cp .env.example .env
```

编辑 `.env`，**首次部署必须修改所有密码**：

```
DJANGO_SECRET_KEY=         # 随机字符串（如：openssl rand -hex 32）
POSTGRES_PASSWORD=         # 数据库密码
REDIS_PASSWORD=            # Redis 密码
DJANGO_SUPERUSER_PASSWORD= # 管理员登录密码
```

```bash
docker compose --env-file .env up -d
```

首次启动会自动执行数据库迁移并创建管理员账号。

| 服务 | 地址 |
|------|------|
| 应用 | http://localhost:20040 |
| PostgreSQL（宿主机访问） | localhost:25432 |
| Redis（宿主机访问） | localhost:26379 |
| 健康检查 | http://localhost:20040/health |

**默认登录：**

| 配置项 | 说明 |
|--------|------|
| 用户名 | `admin` |
| 密码 | `.env` 中 `DJANGO_SUPERUSER_PASSWORD` 的值 |

### 升级

```bash
docker compose --env-file .env pull backend
docker compose --env-file .env up -d
```

### 回滚到指定版本

```bash
SOLOAPI_VERSION=20260525 docker compose --env-file .env up -d
```

### 执行数据库迁移

```bash
docker compose --env-file .env --profile ops run --rm migrate
```

---

## 配置说明

所有配置通过 `.env` 文件管理。主要配置分组：

### 网关运行时

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `PROVIDER_SELECTION_MODE` | 路由策略：`load_balance` / `speed_priority` | `load_balance` |
| `FAILOVER_ENABLED` | 启用故障转移 | `true` |
| `FAILOVER_MAX_ATTEMPTS` | 最大故障转移尝试次数 | `3` |
| `CIRCUIT_BREAKER_FAILURE_THRESHOLD` | 熔断器触发阈值（连续失败次数） | `5` |
| `CIRCUIT_BREAKER_RECOVERY_TIMEOUT` | 熔断恢复超时（秒） | `60` |
| `MAX_PROVIDER_ATTEMPTS` | 每个供应商最大重试次数 | `4` |
| `MAX_KEY_ATTEMPTS_PER_PROVIDER` | 每个供应商密钥最大重试次数 | `3` |
| `REQUEST_TIMEOUT` | 上游请求超时（秒） | `120` |
| `STREAM_TIMEOUT` | 流式响应超时（秒） | `300` |
| `REQUIRE_AUTH` | 代理是否需要认证 | `false` |
| `LOG_LEVEL` | 日志级别 | `INFO` |

### 供应商连接池

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `HTTPX_MAX_CONNECTIONS` | 最大上游连接数 | `200` |
| `HTTPX_MAX_KEEPALIVE_CONNECTIONS` | 最大保持连接数 | `100` |
| `HTTPX_KEEPALIVE_EXPIRY` | 保持连接超时（秒） | `30` |

完整配置项见 [`.env.example`](.env.example)。

---

## 项目架构

```
                     ┌──────────────┐
客户端 SDK ──────────▶│  SoloAPI     │◀──────── 管理后台 / 用户门户
(OpenAI / Anthropic   │  网关        │         (Vue 3 SPA)
 / Gemini SDK)       │  (ASGI)      │
                     └──────┬───────┘
                            │
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
        ┌──────────┐ ┌──────────┐ ┌──────────┐
        │PostgreSQL│ │  Redis   │ │上游供应商 │
        │  (数据)  │ │ (缓存、  │ │(OpenAI,  │
        │          │ │  任务队列)│ │Anthropic,│
        │          │ │          │ │Gemini...)│
        └──────────┘ └──────────┘ └──────────┘
```

### 目录结构

```
soloapi/
├── docker-compose.yml       # Docker 部署（backend + postgres + redis + worker）
├── Dockerfile               # 多阶段构建：Python 依赖 → 运行时（非 root 用户）
├── scripts/
│   ├── install-staging.sh   # 裸机部署脚本（systemd / container 模式）
│   └── staging-smoke-test.sh
├── backend/
│   ├── apps/
│   │   ├── gateway/         # 核心：模型、代理引擎、API 端点、服务
│   │   │   ├── proxy/       #   代理引擎：认证、路由、分发、计费、SSE、上游
│   │   │   ├── api/         #   REST API：管理员、用户、认证、日志、备份、部署
│   │   │   ├── adapters/    #   协议适配器：OpenAI ↔ Anthropic 互转
│   │   │   └── services/    #   业务逻辑：成本、信用、路由、限流、健康检测...
│   │   ├── billing/         # 信用套餐、订单、成本计算、账单核对
│   │   ├── products/        # 产品目录、工作区产品、能力系统
│   │   ├── wallet/          # 信用账户、资金账簿（复式记账）
│   │   ├── payment/         # 支付渠道：Stripe、微信、支付宝、LemonSqueezy
│   │   ├── agents/          # Agent 运行时检测、模型配置
│   │   ├── databases/       # 数据库托管和备份管理
│   │   ├── users/           # 用户模型和认证
│   │   └── workspaces/      # 工作区、成员管理、权限控制
│   ├── soloapi/             # Django 项目配置、ASGI 入口
│   └── tests/               # 测试套件（pytest，约 30 个测试文件）
└── frontend/
    ├── src/
    │   ├── views/           # 26 个 Vue 页面（管理后台 + 用户门户）
    │   ├── components/      # shadcn-vue UI 组件 + 自定义组件
    │   └── lib/             # API 客户端、认证工具、显示辅助
    └── nginx.conf           # 生产环境 Nginx 配置
```

---

## API 参考

### 代理端点（SDK 兼容）

| 端点 | 兼容 SDK |
|------|----------|
| `POST /v1/chat/completions` | OpenAI 及所有兼容客户端 |
| `POST /v1/responses` | OpenAI Responses API（内部转为 Chat） |
| `GET /v1/models` | OpenAI |
| `POST /v1/messages` | Anthropic SDK |
| `POST /v1beta/models/{model}:generateContent` | Gemini SDK |

### 管理 API

| 分类 | 端点 |
|------|------|
| **仪表盘** | `GET /api/admin/dashboard` |
| **供应商** | `/api/admin/providers` 完整 CRUD，`/{id}/test` 连通性测试 |
| **供应商密钥** | `/api/admin/provider-keys` 完整 CRUD |
| **虚拟模型** | `/api/admin/virtual-models` 完整 CRUD，`/{id}/candidates` 候选管理 |
| **模型定价** | `/api/admin/model-pricing` 列表/同步/批量状态 |
| **网关设置** | `GET/PUT /api/admin/gateway-settings` |
| **健康检查** | `GET /api/admin/health`，`POST /api/admin/circuit-breakers/reset` |
| **缓存** | `POST /api/admin/reload` |
| **业务数据** | `/api/admin/business/*` 摘要/时间序列/用量/收入 |
| **请求日志** | `/api/admin/request-logs` 可分页筛选 |
| **备份** | `/api/admin/backups` 完整 CRUD |
| **用户** | `/api/admin/users` 完整 CRUD |
| **产品** | `/workspaces/{ws_id}/products/*` 完整工作区产品管理 |
| **数据库** | `/api/admin/database-services`，`/workspaces/{ws_id}/databases/*` |
| **部署** | `/api/admin/deployment-integrations` 完整 CRUD |
| **Agent** | `/api/admin/agents/*` 检测、安装、配置 |

### 用户 API

| 端点 | 用途 |
|------|------|
| `GET /api/user/me` | 个人信息 |
| `POST /api/user/me/password` | 修改密码 |
| `GET /api/user/dashboard` | 个人统计 |
| `GET /api/user/api-keys` | 密钥列表 |
| `POST /api/user/api-keys` | 创建密钥 |
| `DELETE /api/user/api-keys/{id}` | 吊销密钥 |
| `GET /api/user/models` | 可用模型及定价 |
| `GET /api/user/request-logs` | 个人请求记录 |
| `GET /api/user/request-quotas` | 免费配额状态 |

### 认证 API

| 端点 | 用途 |
|------|------|
| `POST /auth/login` | 管理员登录 |
| `POST /auth/user/login` | 用户登录 |
| `GET /auth/setup-status` | 检查是否完成初始化 |
| `POST /auth/register` | 用户注册 |

---

## 代理端点使用示例

### OpenAI SDK 调用（Chat Completion）

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:20040/v1",
    api_key="sk-solo-xxx"   # 通过用户门户创建
)

response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "你好！"}],
    stream=True
)
for chunk in response:
    print(chunk.choices[0].delta.content or "", end="")
```

### Anthropic SDK 调用

```python
import anthropic

client = anthropic.Anthropic(
    base_url="http://localhost:20040/v1",
    api_key="sk-solo-xxx"
)

message = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    messages=[{"role": "user", "content": "你好！"}]
)
print(message.content[0].text)
```

> **提示：** 模型 ID 经过模型映射解析，你可以使用任意供应商的模型 ID，不受 SDK 协议的限制。

---

## 部署指南

### Docker Compose（生产环境推荐）

```bash
docker compose --env-file .env up -d
```

包含服务：`backend`（ASGI Web）、`worker`（任务队列 + 自动备份）、`postgres`、`redis`。

#### 一次性运维操作（profile: ops）

```bash
# 执行数据库迁移
docker compose --env-file .env --profile ops run --rm migrate

# 创建/更新管理员
docker compose --env-file .env --profile ops run --rm init-admin
```

### 裸机部署

[`scripts/install-staging.sh`](scripts/install-staging.sh) 脚本提供完整部署能力：

```bash
# 依赖：git、npm、uv（Python 包管理器）
# 自动完成：安装 Python 依赖 → 执行迁移 → 构建前端 → 启动 systemd 服务
curl -fsSL https://github.com/JiugeLi/soloapi/raw/dev/scripts/install-staging.sh | bash
```

支持两种运行模式：
- **systemd**（默认）— 安装 4 个 systemd 服务：Web、Worker、健康探测、备份调度
- **container** — 通过 PID 文件管理后台进程

### 环境变量

| 分组 | 关键变量 |
|------|----------|
| **密钥** | `DJANGO_SECRET_KEY`、`POSTGRES_PASSWORD`、`REDIS_PASSWORD`、`DJANGO_SUPERUSER_PASSWORD` |
| **数据库** | `DATABASE_URL`、`DB_SSLMODE`、`DB_CONN_MAX_AGE` |
| **Redis** | `REDIS_URL` |
| **网关** | `REQUIRE_AUTH`、`PROVIDER_SELECTION_MODE`、`FAILOVER_ENABLED`、`REQUEST_TIMEOUT`、`STREAM_TIMEOUT` |
| **扩容** | `WEB_CONCURRENCY`（uvicorn 工作进程数，默认 4）、`HTTPX_MAX_CONNECTIONS`（默认 200） |
| **任务** | `TASK_QUEUE_NAMES`、`BACKUP_FREQUENCY` |

完整配置项见 [`.env.example`](.env.example)。

### 镜像标签

| 标签 | 来源 |
|------|------|
| `ghcr.io/jiugeli/soloapi:latest` | 最新发布版（main/master 分支） |
| `ghcr.io/jiugeli/soloapi:<commit-sha>` | 指定提交 |
| `ghcr.io/jiugeli/soloapi:<tag>` | 标签版本 |
| `docker.io/jiugeli/soloapi:*` | Docker Hub 镜像 |

---

## 本地开发

依赖：Python 3.12+、PostgreSQL、Redis、Node.js 20+

```bash
cp .env.example .env
cd backend
pip install -e ".[dev]"
python manage.py migrate --run-syncdb
./dev.sh
```

### 运行测试

```bash
cd backend
python -m pytest tests/ -v
```

### CI（持续集成）

GitHub Actions 在每次推送时执行：

1. **test** — `makemigrations --check` + pytest（PostgreSQL + Redis 服务容器）
2. **hygiene** — `ruff check` + `ruff format --check` 代码规范检查
3. **ghcr-image** — 构建并推送 Docker 镜像到 GHCR 和 Docker Hub

---

## 许可证

**AGPL-3.0 + 商业授权**

SoloAPI 可免费自托管使用（AGPL-3.0 协议）。如需商业授权或托管服务，请联系维护者。

---

*基于 Django Ninja、Vue 3、Tailwind CSS、PostgreSQL 和 Redis 构建。*