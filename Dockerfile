# ── Stage 1: Build frontend ─────────────────────────────────────────
FROM node:20-slim AS frontend-build

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ── Stage 2: Install Python dependencies ────────────────────────────
FROM python:3.12-slim AS python-deps

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV PATH="/app/.venv/bin:${PATH}"

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --no-dev --frozen

# ── Stage 3: Runtime image ──────────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV PATH="/app/.venv/bin:${PATH}"

COPY --from=python-deps /app/.venv /app/.venv

COPY backend/manage.py ./
COPY backend/gateway/ gateway/
COPY backend/soloapi/ soloapi/

COPY --from=frontend-build /app/frontend/dist ./frontend_dist/

ENV DJANGO_SETTINGS_MODULE=soloapi.settings
RUN python manage.py collectstatic --noinput

RUN mkdir -p data/backups

EXPOSE 8000

CMD ["uvicorn", "soloapi.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
