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
BACKUP_DIR="$DEPLOY_DIR/backups"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"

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
need_cmd sudo

# --- China-friendly mirrors ---
NPM_REGISTRY="${NPM_REGISTRY:-https://registry.npmmirror.com}"
UV_INDEX="${UV_INDEX:-https://mirrors.aliyun.com/pypi/simple/}"

echo "=== SoloAPI staging deploy ==="
echo "Deploy dir : $DEPLOY_DIR"
echo "Repo       : $REPO_URL"
echo "Branch     : $BRANCH"
echo "Port       : $APP_PORT"
echo "User/Group : $APP_USER:$APP_GROUP"
echo "npm mirror : $NPM_REGISTRY"
echo "PyPI mirror: $UV_INDEX"
echo

if [ ! -d "$DEPLOY_DIR/.git" ]; then
  echo "1. Clone repository"
  sudo mkdir -p "$DEPLOY_DIR"
  sudo chown "$APP_USER:$APP_GROUP" "$DEPLOY_DIR"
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
git fetch origin "$BRANCH"
git reset --hard "origin/$BRANCH"

echo "5. Install backend dependencies"
cd "$DEPLOY_DIR/backend"
UV_INDEX_URL="$UV_INDEX" "$UV_BIN" sync --locked --all-extras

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

echo "11. Install systemd services"
sudo tee /etc/systemd/system/soloapi-staging.service > /dev/null <<SVC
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

sudo tee /etc/systemd/system/soloapi-staging-worker.service > /dev/null <<SVC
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

sudo tee /etc/systemd/system/soloapi-staging-probe.service > /dev/null <<SVC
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

echo "12. Restart services"
sudo systemctl daemon-reload
sudo systemctl enable soloapi-staging soloapi-staging-worker soloapi-staging-probe
sudo systemctl stop soloapi-staging soloapi-staging-worker soloapi-staging-probe || true
sudo systemctl kill soloapi-staging --kill-who=all --signal=SIGKILL || true
sudo systemctl reset-failed soloapi-staging soloapi-staging-worker soloapi-staging-probe || true

if command -v fuser >/dev/null 2>&1; then
  fuser -k "$APP_PORT/tcp" || true
fi

sudo systemctl start soloapi-staging soloapi-staging-worker soloapi-staging-probe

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
  sudo systemctl status soloapi-staging soloapi-staging-worker soloapi-staging-probe --no-pager || true
  journalctl -u soloapi-staging -n 100 --no-pager || true
  if [ -n "$PREV_COMMIT" ]; then
    echo "Rolling back to previous commit: $PREV_COMMIT"
    cd "$DEPLOY_DIR"
    git reset --hard "$PREV_COMMIT"
    cd "$DEPLOY_DIR/backend"
    "$UV_BIN" run python manage.py migrate
    sudo systemctl restart soloapi-staging soloapi-staging-worker soloapi-staging-probe
  fi
  exit 1
fi

echo "14. Service status"
sudo systemctl status soloapi-staging soloapi-staging-worker soloapi-staging-probe --no-pager

echo
echo "SoloAPI staging is running at http://localhost:$APP_PORT"
