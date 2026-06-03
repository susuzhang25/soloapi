#!/usr/bin/env bash
set -uo pipefail
export PATH="/root/.local/bin:$PATH"
export DATABASE_URL="postgresql://soloapi:soloapiyyds520@127.0.0.1:25432/soloapi"
export REDIS_URL="redis://:soloapiyyds520@127.0.0.1:26379/0"
export DJANGO_ENV="development"
cd /root/soloapi/backend

echo "================ DJANGO CHECK ================"
uv run python manage.py check 2>&1
echo "EXIT=$?"

echo "================ MAKEMIGRATIONS --CHECK --DRY-RUN ================"
uv run python manage.py makemigrations --check --dry-run 2>&1
echo "EXIT=$?"

echo "================ RUFF ================"
uv run ruff check apps soloapi 2>&1
echo "EXIT=$?"
