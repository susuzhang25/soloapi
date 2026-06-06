# Contributing to SoloAPI

Thanks for your interest in contributing to SoloAPI. This guide keeps the
first-time contribution path predictable and helps maintainers review changes
quickly.

## Getting Started

1. Fork the repository and create a topic branch from `dev`.
2. Keep changes focused on one bug fix, feature, or documentation improvement.
3. Add or update tests when behavior changes.
4. Run the relevant checks before opening a pull request.

## Development Setup

SoloAPI includes a Django backend and a Vue/Vite frontend. For the full local
stack, copy the sample environment file and use Docker Compose:

```bash
cp .env.example .env
docker compose --env-file .env -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

For backend-only work:

```bash
cd backend
uv sync --locked --all-extras
uv run python manage.py migrate --run-syncdb
```

For frontend-only work:

```bash
cd frontend
npm ci
npm run dev
```

## Checks

Run the checks that match the files you changed.

Backend:

```bash
cd backend
uv run python manage.py makemigrations --check --dry-run
uv run pytest tests -v
uv run ruff check apps/ gateway/ soloapi/ tests/
uv run ruff format --check apps/ gateway/ soloapi/ tests/
```

Frontend:

```bash
cd frontend
npm ci
npm run build
```

Docker Compose configuration:

```bash
cp .env.example .env
SOLOAPI_VERSION=local docker compose config --quiet
SOLOAPI_VERSION=local docker compose --profile ops config --quiet
SOLOAPI_VERSION=local docker compose -f docker-compose.yml -f docker-compose.dev.yml config --quiet
```

## Pull Request Guidelines

- Link the issue or describe the problem the PR solves.
- Summarize the important implementation choices.
- List the checks you ran, or explain why a check was skipped.
- Include screenshots for visible frontend changes.
- Do not commit `.env`, database files, local logs, or generated build output.

## Code Style

- Follow the existing patterns in the touched area.
- Keep changes small and reviewable.
- Prefer migrations for schema changes instead of manual database updates.
- Keep public API behavior backward compatible unless the PR explicitly
  documents a breaking change.
