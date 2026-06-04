#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR/backend"

if [[ -z "${PADDLE_API_KEY:-}" ]]; then
  echo "PADDLE_API_KEY is required" >&2
  exit 1
fi

uv run python manage.py seed_paddle_sandbox "$@"
