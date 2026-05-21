FROM node:20-slim AS css-build
WORKDIR /build
COPY package.json package-lock.json tailwind.config.js ./
COPY soloapi-dj/static/css/src.css soloapi-dj/static/css/src.css
COPY soloapi-dj/templates/ soloapi-dj/templates/
RUN npm ci && npm run build:css

FROM python:3.12-slim

WORKDIR /app

# Install uv
RUN pip install --no-cache-dir uv

ENV PATH="/app/.venv/bin:${PATH}"

# Copy dependency files for layer caching
COPY soloapi-dj/pyproject.toml soloapi-dj/uv.lock ./

# Install production dependencies only
RUN uv sync --no-dev --frozen

# Copy application code
COPY soloapi-dj/manage.py soloapi-dj/run.py ./
COPY soloapi-dj/gateway/ gateway/
COPY soloapi-dj/soloapi/ soloapi/
RUN test -f /app/manage.py && test -f /app/soloapi/asgi.py
RUN mkdir -p static
COPY soloapi-dj/templates/ templates/

# Copy static assets (JS, fonts, built CSS)
COPY soloapi-dj/static/js/ static/js/
COPY soloapi-dj/static/fonts/ static/fonts/
COPY --from=css-build /build/soloapi-dj/static/css/app.css static/css/app.css

# Runtime directories
RUN mkdir -p data/backups collected_static

# Collect static files
ENV DJANGO_SETTINGS_MODULE=soloapi.settings
RUN python manage.py collectstatic --noinput

EXPOSE 2026

CMD ["uvicorn", "soloapi.asgi:application", "--host", "0.0.0.0", "--port", "2026", "--workers", "2"]
