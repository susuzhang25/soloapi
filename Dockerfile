FROM python:3.12-slim

WORKDIR /app

# Install uv
RUN pip install --no-cache-dir uv

# Copy dependency files for layer caching
COPY soloapi-dj/pyproject.toml soloapi-dj/uv.lock ./

# Install production dependencies only
RUN uv sync --locked --no-dev

# Copy application code
COPY soloapi-dj/manage.py soloapi-dj/run.py ./
COPY soloapi-dj/gateway/ gateway/
COPY soloapi-dj/soloapi/ soloapi/
COPY soloapi-dj/static/ static/
COPY soloapi-dj/templates/ templates/

# Runtime directories
RUN mkdir -p data/backups collected_static

# Collect static files
ENV DJANGO_SETTINGS_MODULE=soloapi.settings
RUN uv run python manage.py collectstatic --noinput

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "soloapi.asgi:application", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
