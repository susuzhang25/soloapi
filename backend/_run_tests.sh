#!/usr/bin/env bash
set -uo pipefail
export PATH="/root/.local/bin:$PATH"
export DATABASE_URL="postgresql://soloapi:soloapiyyds520@127.0.0.1:25432/soloapi"
export REDIS_URL="redis://:soloapiyyds520@127.0.0.1:26379/0"
export DJANGO_ENV="development"
cd /root/soloapi/backend

echo "================ PYTEST ================"
uv run pytest -p no:cacheprovider --no-header -v --create-db \
  --timeout=60 --timeout-method=thread -rfE 2>&1
echo "PYTEST_EXIT=$?"
