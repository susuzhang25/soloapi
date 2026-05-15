# Docker 快速启动

本项目的 GitHub Actions 会把镜像推送到 GitHub Container Registry:

```text
ghcr.io/jiugeli/jiugeapi:master
```

`docker-compose.yml` 默认直接使用这个镜像，不会在服务器上重新构建。

当前镜像采用方案 A: 前端和后端打包在同一个镜像里，只需要暴露 `8000` 端口。

## 1. 登录 GHCR

如果镜像是私有包，先登录 GitHub Container Registry。创建一个 GitHub token，至少勾选 `read:packages`；如果仓库是私有仓库，通常还需要 `repo` 权限。

```bash
echo "YOUR_GITHUB_TOKEN" | docker login ghcr.io -u JiugeLi --password-stdin
```

如果镜像已经设为 public，可以跳过登录。

## 2. 启动服务

```bash
git clone https://github.com/JiugeLi/jiugeapi.git
cd jiugeapi
docker compose pull
docker compose up -d
```

启动后访问:

```text
管理端: http://localhost:8000/admin/login
接口文档: http://localhost:8000/docs
健康检查: http://localhost:8000/health
```

如果部署在服务器上，把 `localhost` 换成服务器 IP 或域名。

## 3. 常用命令

查看状态:

```bash
docker compose ps
```

查看日志:

```bash
docker compose logs -f --tail=100
```

停止服务:

```bash
docker compose down
```

升级到 GitHub Actions 最新镜像:

```bash
docker compose pull
docker compose up -d
```

## 4. 配置项

可以通过环境变量覆盖默认配置:

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `JIUGEAPI_IMAGE` | `ghcr.io/jiugeli/jiugeapi:master` | 要启动的镜像 |
| `JIUGEAPI_PULL_POLICY` | `always` | compose 拉取策略 |
| `JIUGEAPI_PORT` | `8000` | 宿主机端口 |
| `LOG_LEVEL` | `INFO` | 日志级别 |
| `REQUIRE_AUTH` | `false` | 是否要求网关鉴权 |
| `RATE_LIMIT_ENABLED` | `true` | 是否启用限流 |

示例:

```bash
JIUGEAPI_PORT=18000 docker compose up -d
```

访问地址也同步改成:

```text
http://localhost:18000/admin/login
```

## 5. 数据持久化

SQLite 数据库保存在 Docker named volume `jiugeapi_data` 中，对应容器内路径:

```text
/app/data/api_gateway.db
```

管理端已经提供数据库上传、下载、备份和一键还原功能，入口:

```text
系统设置 -> 数据备份
```

也可以用命令备份数据库:

```bash
docker compose exec jiugeapi-gateway sqlite3 /app/data/api_gateway.db ".backup /app/data/backup.db"
```

## 6. 本地构建镜像

日常部署推荐使用 GHCR 镜像。如果需要在当前机器本地构建:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

这会使用本地 `Dockerfile` 构建 `jiugeapi-gateway:local`。
