# SoloAPI Docker Quick Start

SoloAPI publishes Docker images to GitHub Container Registry through GitHub Actions:

```text
ghcr.io/jiugeli/soloapi:master
```

`docker-compose.yml` uses this image by default. The image contains both the backend service and the built frontend admin UI, so only port `8000` needs to be exposed.

## Start

```bash
git clone https://github.com/JiugeLi/soloapi.git
cd soloapi
docker compose pull
docker compose up -d
```

Open:

```text
Admin UI:     http://localhost:8000/admin/login
API docs:     http://localhost:8000/docs
Health check: http://localhost:8000/health
```

## Registry Login

If Docker cannot pull the GHCR image, log in with a GitHub token that has `read:packages` permission:

```bash
echo "YOUR_GITHUB_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin
```

## Useful Commands

```bash
docker compose ps
docker compose logs -f --tail=100
docker compose pull
docker compose up -d
docker compose down
```

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `SOLOAPI_IMAGE` | `ghcr.io/jiugeli/soloapi:master` | Docker image to run |
| `SOLOAPI_PULL_POLICY` | `always` | Image pull policy |
| `SOLOAPI_PORT` | `8000` | Host port mapped to container port `8000` |
| `LOG_LEVEL` | `INFO` | Log level |
| `REQUIRE_AUTH` | `false` | Whether gateway API key auth is required |
| `RATE_LIMIT_ENABLED` | `true` | Whether rate limiting is enabled |

The compose file still accepts the old `JIUGEAPI_*` variables as a compatibility fallback.

## Data

The SQLite database is stored in the Docker named volume:

```text
soloapi_data
```

Container path:

```text
/app/data/api_gateway.db
```

Backup example:

```bash
docker compose exec soloapi-gateway sqlite3 /app/data/api_gateway.db ".backup /app/data/backup.db"
```

## Local Build

Normal deployment should use the GHCR image. To build locally:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

This builds:

```text
soloapi-gateway:local
```
