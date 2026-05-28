# ── Stage 1: Install Python dependencies ─────────────────────────────
FROM python:3.12-slim AS python-deps

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV PATH="/app/.venv/bin:${PATH}"

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --no-dev --frozen

# ── Stage 2: Runtime image ──────────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv \
    && groupadd -r soloapi && useradd -r -g soloapi soloapi

ENV PATH="/app/.venv/bin:${PATH}"

COPY --from=python-deps /app/.venv /app/.venv

COPY backend/manage.py ./
COPY backend/apps/ apps/
COPY backend/gateway/ gateway/
COPY backend/soloapi/ soloapi/

# Frontend static files (pre-built by CI or locally via: cd frontend && npm ci && npm run build)
COPY frontend/dist/ ./frontend_dist/

ENV DJANGO_SETTINGS_MODULE=soloapi.settings
RUN DJANGO_SECRET_KEY=django-insecure-build-only-not-for-runtime python manage.py collectstatic --noinput \
    && (find /app -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true)

RUN mkdir -p data/backups \
    && chown -R soloapi:soloapi /app

USER soloapi

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

CMD ["sh", "-c", "uvicorn soloapi.asgi:application --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2}"]
