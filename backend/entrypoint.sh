#!/bin/bash
set -e

# SoloAPI Entrypoint Script

echo "=========================================="
echo "SoloAPI Starting"
echo "=========================================="

# Create data directory if it doesn't exist
mkdir -p /app/data
mkdir -p /app/logs

# Check if database exists, if not initialize it
if [ ! -f "/app/data/api_gateway.db" ]; then
    echo "Initializing database..."
    if [ -f "/app/api_gateway_schema.sql" ]; then
        sqlite3 /app/data/api_gateway.db < /app/api_gateway_schema.sql
        echo "Database initialized from schema"
    else
        echo "Warning: No schema file found. Database will be empty."
    fi
fi

echo "Database path: $DB_PATH"
echo "Log level: $LOG_LEVEL"

# Run database migrations if needed
# python -m app.db.migrate

# Start the application
echo "Starting API Gateway..."
exec python -m uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 1 \
    --log-level ${LOG_LEVEL:-info} \
    --access-log \
    --proxy-headers
