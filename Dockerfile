FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

ENV PATH="/app/.venv/bin:${PATH}"

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --no-dev --frozen

COPY backend/manage.py ./
COPY backend/gateway/ gateway/
COPY backend/soloapi/ soloapi/

RUN mkdir -p data/backups

ENV DJANGO_SETTINGS_MODULE=soloapi.settings

EXPOSE 8000

CMD ["uvicorn", "soloapi.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
