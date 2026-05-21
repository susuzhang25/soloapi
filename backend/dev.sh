#!/bin/bash
# SoloAPI Django Backend — development server
set -e
cd "$(dirname "$0")"

mkdir -p data data/backups
python3 manage.py migrate --run-syncdb 2>/dev/null

PORT="${PORT:-8000}"
echo "Backend → http://localhost:${PORT}"
exec uvicorn soloapi.asgi:application --host 0.0.0.0 --port "${PORT}" --reload --workers 1
