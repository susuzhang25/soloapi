#!/bin/bash
echo "SoloAPI Django Development Server (ASGI / uvicorn)"
echo "==================================================="

mkdir -p data data/backups

python manage.py migrate --run-syncdb 2>/dev/null

PORT="${PORT:-2026}"

echo "Starting ASGI server on http://localhost:${PORT}"
uvicorn soloapi.asgi:application --host 0.0.0.0 --port "${PORT}" --reload --workers 1
