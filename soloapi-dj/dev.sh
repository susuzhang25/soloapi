#!/bin/bash
echo "SoloAPI Django Development Server (ASGI / uvicorn)"
echo "==================================================="

mkdir -p data data/backups

python manage.py migrate --run-syncdb 2>/dev/null

echo "Starting ASGI server on http://localhost:8000"
uvicorn soloapi.asgi:application --host 0.0.0.0 --port 8000 --reload --workers 1
