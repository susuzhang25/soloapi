#!/usr/bin/env bash
set -euo pipefail

# One-command staging installer/updater.
# Django serves the built frontend through WhiteNoise:
# frontend/dist -> backend/frontend_dist -> collectstatic.

DEPLOY_DIR="${DEPLOY_DIR:-/opt/soloapi-staging}"
REPO_URL="${REPO_URL:-https://github.com/JiugeLi/soloapi.git}"
BRANCH="${BRANCH:-dev}"
APP_PORT="${APP_PORT:-20040}"
APP_USER="${APP_USER:-$(id -un)}"
APP_GROUP="${APP_GROUP:-$(id -gn)}"
UV_BIN="${UV_BIN:-$(command -v uv || true)}"
STAGING_RUNTIME="${STAGING_RUNTIME:-auto}"
BACKUP_DIR="$DEPLOY_DIR/backups"
RUN_DIR="$DEPLOY_DIR/run"
LOG_DIR="$DEPLOY_DIR/logs"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
REQUIRE_AUTH="${REQUIRE_AUTH:-true}"

if [ -z "$UV_BIN" ]; then
  if [ -x "$HOME/.local/bin/uv" ]; then
    UV_BIN="$HOME/.local/bin/uv"
  else
    echo "ERROR: uv not found. Install uv first: curl -LsSf https://astral.sh/uv/install.sh | sh"
    exit 1
  fi
fi

need_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: required command not found: $1"
    exit 1
  fi
}

need_cmd git
need_cmd npm
need_cmd curl

as_root() {
  if command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  elif [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    echo "ERROR: sudo not found and current user is not root."
    exit 1
  fi
}

systemd_available() {
  [ "$STAGING_RUNTIME" != "container" ] \
    && command -v systemctl >/dev/null 2>&1 \
    && [ -d /run/systemd/system ]
}

# --- China-friendly mirrors ---
NPM_REGISTRY="${NPM_REGISTRY:-https://registry.npmmirror.com}"
UV_INDEX="${UV_INDEX:-https://mirrors.aliyun.com/pypi/simple/}"

echo "=== SoloAPI staging deploy ==="
echo "Deploy dir : $DEPLOY_DIR"
echo "Repo       : $REPO_URL"
echo "Branch     : $BRANCH"
echo "Port       : $APP_PORT"
echo "User/Group : $APP_USER:$APP_GROUP"
echo "Runtime    : $STAGING_RUNTIME"
echo "npm mirror : $NPM_REGISTRY"
echo "PyPI mirror: $UV_INDEX"
echo

if [ ! -d "$DEPLOY_DIR/.git" ]; then
  echo "1. Clone repository"
  as_root mkdir -p "$DEPLOY_DIR"
  as_root chown "$APP_USER:$APP_GROUP" "$DEPLOY_DIR"
  git clone --branch "$BRANCH" "$REPO_URL" "$DEPLOY_DIR"
else
  echo "1. Repository already exists"
fi

cd "$DEPLOY_DIR"

echo "2. Pre-deploy checks"
if ! git diff --quiet 2>/dev/null; then
  echo "ERROR: uncommitted changes detected in $DEPLOY_DIR. Commit/stash them before deploying."
  exit 1
fi

mkdir -p "$BACKUP_DIR"
mkdir -p "$RUN_DIR" "$LOG_DIR"

if [ -d "$DEPLOY_DIR/backend" ]; then
  echo "3. Backup database before migration"
  cd "$DEPLOY_DIR/backend"
  "$UV_BIN" run python manage.py dumpdata --exclude contenttypes --exclude auth.permission --indent 2 \
    > "$BACKUP_DIR/pre_migrate_$TIMESTAMP.json" 2>/dev/null \
    || echo "WARNING: dumpdata failed, continuing without backup"
fi

cd "$DEPLOY_DIR"
PREV_COMMIT="$(git rev-parse HEAD 2>/dev/null || true)"
echo "PREV_COMMIT=$PREV_COMMIT" > "$BACKUP_DIR/prev_commit_$TIMESTAMP.txt"

echo "4. Pull latest code"
git remote set-url origin "$REPO_URL"
git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 fetch origin "$BRANCH"
git reset --hard "origin/$BRANCH"

echo "5. Install backend dependencies"
cd "$DEPLOY_DIR/backend"
UV_INDEX_URL="$UV_INDEX" "$UV_BIN" sync --frozen --all-extras

echo "6. Prepare root .env"
if [ ! -f "$DEPLOY_DIR/.env" ]; then
  if [ -f "$DEPLOY_DIR/backend/.env" ]; then
    mv "$DEPLOY_DIR/backend/.env" "$DEPLOY_DIR/.env"
    echo "Moved existing $DEPLOY_DIR/backend/.env to $DEPLOY_DIR/.env"
  else
    cp "$DEPLOY_DIR/.env.example" "$DEPLOY_DIR/.env"
    echo "Created $DEPLOY_DIR/.env from .env.example"
    echo "Edit it after this run if database/redis/secret settings are not ready yet."
  fi
fi

upsert_env_file() {
  local key="$1"
  local value="${!key:-}"
  local tmp_file

  if [ -z "$value" ]; then
    return 0
  fi

  tmp_file="$(mktemp)"
  if grep -q "^${key}=" "$DEPLOY_DIR/.env"; then
    awk -v key="$key" -v value="$value" '
      BEGIN { prefix = key "=" }
      index($0, prefix) == 1 { $0 = prefix value }
      { print }
    ' "$DEPLOY_DIR/.env" > "$tmp_file"
    mv "$tmp_file" "$DEPLOY_DIR/.env"
  else
    rm -f "$tmp_file"
    printf '%s=%s\n' "$key" "$value" >> "$DEPLOY_DIR/.env"
  fi
}

upsert_env_file DJANGO_SECRET_KEY
upsert_env_file DEBUG
upsert_env_file PUBLIC_BASE_URL
upsert_env_file DATABASE_URL
upsert_env_file REDIS_URL
upsert_env_file REQUIRE_AUTH

echo "7. Run migrations"
"$UV_BIN" run python manage.py migrate

echo "8. Build frontend"
cd "$DEPLOY_DIR/frontend"
npm ci --registry="$NPM_REGISTRY"
npm run build

echo "9. Copy frontend dist into Django"
rm -rf "$DEPLOY_DIR/backend/frontend_dist"
cp -r "$DEPLOY_DIR/frontend/dist" "$DEPLOY_DIR/backend/frontend_dist"

echo "10. Collect static files"
cd "$DEPLOY_DIR/backend"
"$UV_BIN" run python manage.py collectstatic --noinput

start_proc() {
  local name="$1"
  shift
  local pid_file="$RUN_DIR/$name.pid"
  local log_file="$LOG_DIR/$name.log"

  if [ -f "$pid_file" ]; then
    local old_pid
    old_pid="$(cat "$pid_file" 2>/dev/null || true)"
    if [ -n "$old_pid" ] && kill -0 "$old_pid" >/dev/null 2>&1; then
      kill "$old_pid" >/dev/null 2>&1 || true
      sleep 2
      kill -9 "$old_pid" >/dev/null 2>&1 || true
    fi
    rm -f "$pid_file"
  fi

  nohup "$@" > "$log_file" 2>&1 &
  echo "$!" > "$pid_file"
  echo "Started $name (pid $(cat "$pid_file"), log $log_file)"
}

stop_container_services() {
  for name in soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup; do
    local pid_file="$RUN_DIR/$name.pid"
    if [ -f "$pid_file" ]; then
      local pid
      pid="$(cat "$pid_file" 2>/dev/null || true)"
      if [ -n "$pid" ] && kill -0 "$pid" >/dev/null 2>&1; then
        kill "$pid" >/dev/null 2>&1 || true
      fi
      rm -f "$pid_file"
    fi
  done
  sleep 2
}

start_container_services() {
  cd "$DEPLOY_DIR/backend"
  stop_container_services
  start_proc soloapi-staging "$UV_BIN" run uvicorn soloapi.asgi:application --host 0.0.0.0 --port "$APP_PORT" --workers 2
  start_proc soloapi-staging-worker "$UV_BIN" run python manage.py run_redis_tasks --continuous
  start_proc soloapi-staging-probe "$UV_BIN" run python manage.py probe_providers --interval 60
  start_proc soloapi-staging-backup "$UV_BIN" run python manage.py run_auto_backups --continuous --interval 300
}

container_service_status() {
  for name in soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup; do
    local pid_file="$RUN_DIR/$name.pid"
    if [ -f "$pid_file" ]; then
      local pid
      pid="$(cat "$pid_file" 2>/dev/null || true)"
      if [ -n "$pid" ] && kill -0 "$pid" >/dev/null 2>&1; then
        echo "$name running (pid $pid)"
      else
        echo "$name stopped"
      fi
    else
      echo "$name not started"
    fi
  done
}

if systemd_available; then
  echo "11. Install systemd services"
  as_root tee /etc/systemd/system/soloapi-staging.service > /dev/null <<SVC
[Unit]
Description=SoloAPI Staging Backend
After=network.target

[Service]
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$DEPLOY_DIR/backend
EnvironmentFile=$DEPLOY_DIR/.env
ExecStart=$UV_BIN run uvicorn soloapi.asgi:application --host 0.0.0.0 --port $APP_PORT --workers 2
KillMode=control-group
TimeoutStopSec=10
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SVC

  as_root tee /etc/systemd/system/soloapi-staging-worker.service > /dev/null <<SVC
[Unit]
Description=SoloAPI Staging Task Worker
After=network.target

[Service]
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$DEPLOY_DIR/backend
EnvironmentFile=$DEPLOY_DIR/.env
ExecStart=$UV_BIN run python manage.py run_redis_tasks --continuous
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SVC

  as_root tee /etc/systemd/system/soloapi-staging-probe.service > /dev/null <<SVC
[Unit]
Description=SoloAPI Staging Provider Health Probe
After=network.target soloapi-staging.service

[Service]
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$DEPLOY_DIR/backend
EnvironmentFile=$DEPLOY_DIR/.env
ExecStart=$UV_BIN run python manage.py probe_providers --interval 60
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SVC

  as_root tee /etc/systemd/system/soloapi-staging-backup.service > /dev/null <<SVC
[Unit]
Description=SoloAPI Staging Auto Backup Scheduler
After=network.target soloapi-staging.service

[Service]
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$DEPLOY_DIR/backend
EnvironmentFile=$DEPLOY_DIR/.env
ExecStart=$UV_BIN run python manage.py run_auto_backups --continuous --interval 300
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SVC

  echo "12. Restart systemd services"
  as_root systemctl daemon-reload
  as_root systemctl enable soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup
  as_root systemctl stop soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup || true
  as_root systemctl kill soloapi-staging --kill-who=all --signal=SIGKILL || true
  as_root systemctl reset-failed soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup || true

  if command -v fuser >/dev/null 2>&1; then
    fuser -k "$APP_PORT/tcp" || true
  fi

  as_root systemctl start soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup
else
  echo "11. Runtime is container/no-systemd; using pid files under $RUN_DIR"
  echo "12. Restart container processes"
  start_container_services
fi

echo "13. Health check"
HEALTH_OK=false
for i in $(seq 1 30); do
  if curl -sf "http://localhost:$APP_PORT/health" >/dev/null 2>&1; then
    echo "Health check PASSED (attempt $i)"
    HEALTH_OK=true
    break
  fi
  sleep 2
done

if [ "$HEALTH_OK" = false ]; then
  echo "ERROR: health check failed"
  if systemd_available; then
    as_root systemctl status soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup --no-pager || true
    journalctl -u soloapi-staging -n 100 --no-pager || true
  else
    container_service_status || true
    tail -n 100 "$LOG_DIR/soloapi-staging.log" || true
  fi
  if [ -n "$PREV_COMMIT" ]; then
    echo "Rolling back to previous commit: $PREV_COMMIT"
    cd "$DEPLOY_DIR"
    git reset --hard "$PREV_COMMIT"
    cd "$DEPLOY_DIR/backend"
    "$UV_BIN" run python manage.py migrate
    if systemd_available; then
      as_root systemctl restart soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup
    else
      start_container_services
    fi
  fi
  exit 1
fi

echo "14. Service status"
if systemd_available; then
  as_root systemctl status soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup --no-pager
else
  container_service_status
fi

STAGING_SMOKE_ENABLED="${STAGING_SMOKE_ENABLED:-true}"
if [ "$STAGING_SMOKE_ENABLED" = "true" ] || [ "$STAGING_SMOKE_ENABLED" = "1" ] || [ "$STAGING_SMOKE_ENABLED" = "yes" ]; then
  echo "15. Staging model smoke test"
  if ! bash "$DEPLOY_DIR/scripts/staging-smoke-test.sh"; then
    echo "ERROR: staging smoke test failed"
    if systemd_available; then
      as_root systemctl status soloapi-staging soloapi-staging-worker soloapi-staging-probe soloapi-staging-backup --no-pager || true
      journalctl -u soloapi-staging -n 100 --no-pager || true
    else
      container_service_status || true
      tail -n 100 "$LOG_DIR/soloapi-staging.log" || true
      tail -n 100 "$LOG_DIR/soloapi-staging-probe.log" || true
    fi
    exit 1
  fi
else
  echo "15. Staging model smoke test skipped (STAGING_SMOKE_ENABLED=$STAGING_SMOKE_ENABLED)"
fi

echo
echo "SoloAPI staging is running at http://localhost:$APP_PORT"
