# PostgreSQL 重启后数据库不存在的根因与解决方案

## 背景

在 Windows + WSL2 + Docker Desktop 环境中，通过 1Panel 部署的 PostgreSQL 出现过以下问题：

- WSL 或 Docker Desktop 重启后，应用连接数据库报错。
- 目标数据库 `soloapitest` 不存在。
- PostgreSQL 容器仍能启动，但数据目录像是被重新初始化。
- 容器内 `PGDATA` 实际路径为 `/var/lib/postgresql/18/docker`。
- 宿主机对应 bind mount 目录为 `/opt/1panel/apps/postgresql/postgresql/data/18/docker/`。
- 该目录内容在重启后被清空或回退，PostgreSQL 重新执行 `initdb`。

这说明问题不在 Django 或迁移脚本，而在 PostgreSQL 数据目录没有被可靠持久化。

## 根本原因

1Panel 默认生成的 PostgreSQL `docker-compose.yml` 使用了 bind mount：

```yaml
volumes:
  - ./data:/var/lib/postgresql
```

而 PostgreSQL 18 镜像中的真实数据目录是：

```text
/var/lib/postgresql/18/docker
```

在 Docker Desktop on Windows + WSL2 的组合中，WSL 内路径作为 bind mount 使用时，重启后偶发出现数据目录没有正确持久化的问题。结果是 PostgreSQL 认为 `$PGDATA` 是空目录，于是重新初始化数据库集群。

`POSTGRES_DB=soloapitest` 可以缓解“库不存在”的问题，因为每次重新初始化时会自动创建该库；但它不能解决数据丢失。真正的解决方案是把 PostgreSQL 数据目录从 bind mount 改成 Docker named volume。

## 解决思路

目标是：

- 不再使用 `/opt/1panel/apps/postgresql/postgresql/data` 作为 PostgreSQL 数据目录。
- 使用 Docker named volume 持久化 PostgreSQL 数据。
- 保留并迁移原有数据。
- 明确指定 `POSTGRES_DB=soloapitest`，保证首次初始化时自动创建应用数据库。
- 将应用连接地址改为稳定的 `127.0.0.1`，避免 WSL IP 变化导致连接失败。

## 修改后的 1Panel PostgreSQL Compose 关键配置

路径：

```text
/opt/1panel/apps/postgresql/postgresql/docker-compose.yml
```

关键配置：

```yaml
services:
  postgresql:
    environment:
      - POSTGRES_USER=${PANEL_DB_ROOT_USER}
      - POSTGRES_PASSWORD=${PANEL_DB_ROOT_PASSWORD}
      - POSTGRES_DB=${POSTGRES_DB}
    volumes:
      - 1panel-postgresql-data:/var/lib/postgresql

volumes:
  1panel-postgresql-data:
    name: 1panel-postgresql-data
    external: true
```

1Panel `.env` 增加：

```env
POSTGRES_DB=soloapitest
```

## 实际执行步骤

以下命令在 Windows PowerShell 中执行，通过 `wsl` 操作 1Panel 所在目录。

### 1. 备份 1Panel PostgreSQL 配置

```powershell
wsl -u root sh -lc 'cd /opt/1panel/apps/postgresql/postgresql && ts=$(date +%Y%m%d%H%M%S) && cp -a docker-compose.yml docker-compose.yml.bak.$ts && cp -a .env .env.bak.$ts'
```

本次处理时生成的备份为：

```text
/opt/1panel/apps/postgresql/postgresql/docker-compose.yml.bak.20260527223131
/opt/1panel/apps/postgresql/postgresql/.env.bak.20260527223131
```

### 2. 修改 `.env`

加入：

```env
POSTGRES_DB=soloapitest
```

### 3. 修改 `docker-compose.yml`

把原来的 bind mount：

```yaml
volumes:
  - ./data:/var/lib/postgresql
```

替换为：

```yaml
volumes:
  - 1panel-postgresql-data:/var/lib/postgresql
```

并在文件末尾增加：

```yaml
volumes:
  1panel-postgresql-data:
    name: 1panel-postgresql-data
    external: true
```

### 4. 停止并移除旧 PostgreSQL 容器

```powershell
wsl -u root sh -lc "cd /opt/1panel/apps/postgresql/postgresql && docker compose down"
```

### 5. 创建命名卷

```powershell
docker volume create 1panel-postgresql-data
```

### 6. 迁移旧数据到命名卷

```powershell
wsl -u root sh -lc "docker run --rm -v /opt/1panel/apps/postgresql/postgresql/data:/from:ro -v 1panel-postgresql-data:/to postgres:18.4-alpine sh -lc 'cp -a /from/. /to/; chown -R postgres:postgres /to/18 2>/dev/null || true; rm -f /to/18/docker/postmaster.pid'"
```

说明：

- `cp -a /from/. /to/` 保留原目录结构。
- `chown -R postgres:postgres /to/18` 修正 PostgreSQL 数据目录权限。
- `rm -f postmaster.pid` 清理旧容器非正常停止留下的锁文件。

### 7. 重建并启动 PostgreSQL

```powershell
wsl -u root sh -lc "cd /opt/1panel/apps/postgresql/postgresql && docker compose up -d"
```

### 8. 如果迁移的是已有数据目录，手动确认或创建 `soloapitest`

如果日志中出现：

```text
PostgreSQL Database directory appears to contain a database; Skipping initialization
```

说明 PostgreSQL 没有重新初始化，`POSTGRES_DB` 不会补建新库。此时需要手动确认：

```powershell
docker exec <POSTGRES_CONTAINER> psql -h 127.0.0.1 -U <DB_USER> -d postgres -Atc "select datname from pg_database order by 1"
```

如果没有 `soloapitest`，创建：

```powershell
docker exec <POSTGRES_CONTAINER> createdb -h 127.0.0.1 -U <DB_USER> -O <DB_USER> soloapitest
```

## 应用侧配置

项目 `.env` 中建议使用稳定的本机地址，不使用 WSL 动态 IP：

```env
DATABASE_URL=postgresql://<DB_USER>:<DB_PASSWORD>@127.0.0.1:5432/soloapitest
DB_NAME=soloapitest
DB_USER=<DB_USER>
DB_PASSWORD=<DB_PASSWORD>
DB_HOST=127.0.0.1
DB_PORT=5432
POSTGRES_DB=soloapitest
REDIS_URL=redis://:<REDIS_PASSWORD>@127.0.0.1:26379/0
```

这样 WSL 重启导致内部 IP 变化时，应用仍通过 Docker Desktop 暴露到 Windows 的端口连接服务。

## Django 初始化

新建或修复 `soloapitest` 后，需要跑迁移：

```powershell
cd D:\JiugeCode\Projects2026\jiugeapi\soloapi\backend
.\.venv\Scripts\python.exe manage.py migrate --run-syncdb
```

确认配置无误：

```powershell
.\.venv\Scripts\python.exe manage.py check
```

如需补管理员账号：

```powershell
.\.venv\Scripts\python.exe manage.py shell -c "import os; from django.contrib.auth import get_user_model; U=get_user_model(); username=os.getenv('DJANGO_SUPERUSER_USERNAME','admin'); email=os.getenv('DJANGO_SUPERUSER_EMAIL','admin@example.com'); password=os.getenv('DJANGO_SUPERUSER_PASSWORD'); user=U.objects.filter(username=username).first(); user and (setattr(user,'is_superuser',True), setattr(user,'is_staff',True), setattr(user,'role','admin'), user.save(update_fields=['is_superuser','is_staff','role'])) or U.objects.create_superuser(username=username, email=email, password=password, role='admin')"
```

## 验证结果

### 1. 确认容器健康

```powershell
docker ps --filter "name=1Panel-postgresql"
```

期望状态：

```text
Up ... (healthy)
```

### 2. 确认挂载类型是 Docker volume

```powershell
docker inspect <POSTGRES_CONTAINER> --format "{{range .Mounts}}{{.Type}}:{{.Name}}->{{.Destination}}{{end}}"
```

期望输出：

```text
volume:1panel-postgresql-data->/var/lib/postgresql
```

### 3. 确认数据库存在

```powershell
docker exec <POSTGRES_CONTAINER> psql -h 127.0.0.1 -U <DB_USER> -d postgres -Atc "select datname from pg_database order by 1"
```

期望包含：

```text
soloapitest
```

### 4. 重启容器验证持久化

```powershell
docker restart <POSTGRES_CONTAINER>
docker exec <POSTGRES_CONTAINER> psql -h 127.0.0.1 -U <DB_USER> -d postgres -Atc "select datname from pg_database order by 1"
```

重启后仍应包含：

```text
soloapitest
```

## 回滚方案

如果需要回滚到 1Panel 原配置：

1. 停止 PostgreSQL 容器。
2. 将备份文件恢复为 `docker-compose.yml` 和 `.env`。
3. 执行 `docker compose up -d`。

示例：

```powershell
wsl -u root sh -lc "cd /opt/1panel/apps/postgresql/postgresql && docker compose down && cp -a docker-compose.yml.bak.20260527223131 docker-compose.yml && cp -a .env.bak.20260527223131 .env && docker compose up -d"
```

注意：回滚会重新使用 bind mount，因此可能再次遇到 WSL/Docker Desktop 重启后数据目录不可靠的问题。

## 结论

本问题的根因是 PostgreSQL 数据目录使用 WSL 路径 bind mount，在 Docker Desktop + WSL2 重启场景下没有可靠持久化。`POSTGRES_DB=soloapitest` 只能解决重新初始化后库不存在的问题，不能解决数据丢失。

最终解决方案是：

- PostgreSQL 数据改用 Docker named volume。
- 首次初始化时指定 `POSTGRES_DB=soloapitest`。
- 应用连接使用 `127.0.0.1`，避免依赖 WSL 动态 IP。
- 重建后执行 Django 迁移并验证数据库在容器重启后仍然存在。
