#!/bin/bash
# SoloAPI — one-click dev server (backend + frontend)
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

cleanup() {
    echo ""
    echo "Shutting down..."
    kill $(jobs -p) 2>/dev/null
    wait 2>/dev/null
}
trap cleanup EXIT INT TERM

# ── Backend ────────────────────────────────────────────────────────────────────
echo "Starting backend on :${BACKEND_PORT}..."
(
    cd "${ROOT}/backend"
    mkdir -p data data/backups
    python3 manage.py migrate --run-syncdb 2>/dev/null
    exec uvicorn soloapi.asgi:application \
        --host 0.0.0.0 --port "${BACKEND_PORT}" --reload --workers 1
) &
BACKEND_PID=$!

# ── Frontend ──────────────────────────────────────────────────────────────────
echo "Starting frontend on :${FRONTEND_PORT}..."
(
    cd "${ROOT}/frontend"
    exec npx vite --host 0.0.0.0 --port "${FRONTEND_PORT}"
) &
FRONTEND_PID=$!

echo ""
echo "SoloAPI dev environment is running:"
echo "  Backend  → http://localhost:${BACKEND_PORT}"
echo "  Frontend → http://localhost:${FRONTEND_PORT}"
echo "  Press Ctrl+C to stop."
echo ""

wait
