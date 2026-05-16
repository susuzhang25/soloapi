# SoloAPI

SoloAPI is a self-hosted API gateway for managing multiple LLM providers, virtual API keys, model mappings, usage logs, pricing, and failover. The Docker image contains both the backend API and the built frontend admin UI, so the quickest deployment path is Docker Compose.

SoloAPI 是一个自托管的 LLM API 网关，用于统一管理多供应商、虚拟 API Key、模型映射、请求日志、模型定价和故障切换。Docker 镜像已经同时包含后端接口和前端管理界面，最快的部署方式是 Docker Compose。

## Quick Start With Docker Compose

### 1. Clone the repository

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
```

### 2. Log in to GitHub Container Registry if needed

The default image is published by GitHub Actions:

```text
ghcr.io/jiugeli/soloapi:master
```

If the package is public, you can skip login. If Docker cannot pull the image, create a GitHub token with `read:packages` permission, then run:

```bash
echo "YOUR_GITHUB_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin
```

### 3. Start SoloAPI

```bash
docker compose pull
docker compose up -d
```

Open:

```text
Admin UI:     http://localhost:8000/admin/login
API docs:     http://localhost:8000/docs
Health check: http://localhost:8000/health
```

If deploying on a server, replace `localhost` with your server IP or domain name.

## Docker Compose 快速启动

### 1. 拉取代码

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
```

### 2. 按需登录 GitHub Container Registry

GitHub Actions 会自动构建并推送镜像：

```text
ghcr.io/jiugeli/soloapi:master
```

如果镜像是公开包，可以跳过登录。如果拉取镜像时报权限错误，请创建一个带 `read:packages` 权限的 GitHub token，然后执行：

```bash
echo "YOUR_GITHUB_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin
```

### 3. 启动 SoloAPI

```bash
docker compose pull
docker compose up -d
```

启动后访问：

```text
管理后台:   http://localhost:8000/admin/login
接口文档:   http://localhost:8000/docs
健康检查:   http://localhost:8000/health
```

如果部署在服务器上，请把 `localhost` 换成服务器 IP 或域名。

## Common Commands / 常用命令

Check container status / 查看容器状态：

```bash
docker compose ps
```

View logs / 查看日志：

```bash
docker compose logs -f --tail=100
```

Stop SoloAPI / 停止 SoloAPI：

```bash
docker compose down
```

Upgrade to the latest GitHub Actions image / 升级到 GitHub Actions 构建的最新镜像：

```bash
docker compose pull
docker compose up -d
```

Restart after changing environment variables / 修改环境变量后重启：

```bash
docker compose up -d
```

## Configuration / 配置

`docker-compose.yml` uses the GHCR image by default and exposes container port `8000`.

`docker-compose.yml` 默认使用 GHCR 镜像，并暴露容器内的 `8000` 端口。

| Variable | Default | Description |
| --- | --- | --- |
| `SOLOAPI_IMAGE` | `ghcr.io/jiugeli/soloapi:master` | Docker image to run |
| `SOLOAPI_PULL_POLICY` | `always` | Image pull policy |
| `SOLOAPI_PORT` | `8000` | Host port mapped to container port `8000` |
| `LOG_LEVEL` | `INFO` | Log level |
| `REQUIRE_AUTH` | `false` | Whether gateway API key auth is required |
| `RATE_LIMIT_ENABLED` | `true` | Whether rate limiting is enabled |

Note: Docker Compose now uses `SOLOAPI_*` variables. The compose file still accepts the old `JIUGEAPI_*` variables as a compatibility fallback.

说明：Docker Compose 现在使用 `SOLOAPI_*` 环境变量；compose 文件仍兼容旧的 `JIUGEAPI_*` 变量，方便已有部署平滑迁移。

Example: run on port `18000`.

示例：改用 `18000` 端口启动。

```bash
SOLOAPI_PORT=18000 docker compose up -d
```

Then open / 然后访问：

```text
http://localhost:18000/admin/login
```

On Windows PowerShell:

Windows PowerShell 写法：

```powershell
$env:SOLOAPI_PORT = "18000"
docker compose up -d
```

## Data Persistence / 数据持久化

The SQLite database is stored in the Docker named volume `soloapi_data`:

SQLite 数据库保存在 Docker named volume `soloapi_data` 中：

```text
Container path / 容器路径: /app/data/api_gateway.db
Volume name / 卷名称:      soloapi_data
```

The admin UI includes database upload, download, backup, and restore tools.

管理后台已提供数据库上传、下载、备份和还原功能。

```text
System Settings -> Database Backup
系统设置 -> 数据备份
```

You can also create a backup from the command line:

也可以用命令行备份：

```bash
docker compose exec soloapi-gateway sqlite3 /app/data/api_gateway.db ".backup /app/data/backup.db"
```

## Local Image Build / 本地构建镜像

Daily deployment should use the GitHub Actions image from GHCR. If you really need to build locally:

日常部署建议直接使用 GHCR 上由 GitHub Actions 构建的镜像。如果确实需要在本机自行构建：

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

This builds and runs:

这会构建并运行：

```text
soloapi-gateway:local
```

## Development / 开发

**One command (recommended) / 一键启动（推荐）:**

```bash
# Install all dependencies first (only needed once)
npm run install:all

# Start backend + frontend in parallel
npm run dev
```

- Backend hot-reload: http://localhost:8000
- Frontend HMR: http://localhost:5173
- Admin UI: http://localhost:5173/admin/login
- API docs: http://localhost:5173/docs

**Windows users / Windows 用户:** double-click `dev.bat` or run it from cmd.

**Make users / Make 用户:**

```bash
make install   # first time only
make dev       # start both services
```

**Manual / 手动分别启动:**

Backend:

```bash
cd backend
uv sync --locked
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Frontend:

```bash
cd frontend
npm install
npm run dev
```

## Local production preview / 本地生产预览

Build the frontend and serve everything from the backend on port 8000:

```bash
npm run preview
# or: make preview
```

Open http://localhost:8000/admin/login

## CI And Images / CI 与镜像

Pushes to `master` run GitHub Actions:

推送到 `master` 会触发 GitHub Actions：

- Backend schema/test check
- Frontend build
- Repository hygiene check
- Multi-architecture Docker build and push to GHCR

The default deployment image is:

默认部署镜像：

```text
ghcr.io/jiugeli/soloapi:master
```

## License

This project is based on the original CC Switch database design ideas and extends them for a self-hosted API gateway workflow.

本项目基于 CC Switch 的数据库设计思路，并扩展为适合自托管 API 网关的完整工作流。
