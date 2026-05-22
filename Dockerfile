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

RUN pip install --no-cache-dir uv

ENV PATH="/app/.venv/bin:${PATH}"

COPY --from=python-deps /app/.venv /app/.venv

COPY backend/manage.py ./
COPY backend/gateway/ gateway/
COPY backend/soloapi/ soloapi/

# Frontend static files (pre-built by CI or locally via: cd frontend && npm ci && npm run build)
COPY frontend/dist/ ./frontend_dist/

ENV DJANGO_SETTINGS_MODULE=soloapi.settings
RUN python manage.py collectstatic --noinput

RUN mkdir -p data/backups

EXPOSE 8000

CMD ["uvicorn", "soloapi.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
