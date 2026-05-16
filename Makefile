# SoloAPI — one-command shortcuts
# Usage: make <target>
# Requires: uv, node/npm, docker (optional)

.PHONY: help dev preview build test install docker-up docker-down docker-logs docker-build

# ── Default ───────────────────────────────────────────────────────────────────
help:
	@echo ""
	@echo "  SoloAPI — available commands"
	@echo ""
	@echo "  Development"
	@echo "    make dev          Start backend (hot-reload) + frontend (HMR) in parallel"
	@echo "    make dev-backend  Backend only  (http://localhost:8000)"
	@echo "    make dev-frontend Frontend only (http://localhost:5173)"
	@echo ""
	@echo "  Production preview (local)"
	@echo "    make preview      Build frontend, then serve everything from backend"
	@echo "    make build        Build frontend dist only"
	@echo ""
	@echo "  Testing"
	@echo "    make test         Run backend pytest suite"
	@echo ""
	@echo "  Setup"
	@echo "    make install      Install all dependencies (uv + npm)"
	@echo ""
	@echo "  Docker"
	@echo "    make docker-up    Pull & start via docker compose"
	@echo "    make docker-down  Stop containers"
	@echo "    make docker-logs  Tail container logs"
	@echo "    make docker-build Build local image and start"
	@echo ""

# ── Development ───────────────────────────────────────────────────────────────
dev:
	@command -v concurrently >/dev/null 2>&1 || npm install
	npx concurrently \
		--names "backend,frontend" \
		--prefix-colors "cyan,magenta" \
		"$(MAKE) dev-backend" \
		"$(MAKE) dev-frontend"

dev-backend:
	cd backend && uv run uvicorn app.main:app \
		--host 127.0.0.1 --port 8000 --reload

dev-frontend:
	cd frontend && npm run dev

# ── Production preview ────────────────────────────────────────────────────────
preview: build
	cd backend && uv run uvicorn app.main:app \
		--host 0.0.0.0 --port 8000

build:
	cd frontend && npm run build

# ── Testing ───────────────────────────────────────────────────────────────────
test:
	cd backend && uv run pytest tests -q

# ── Setup ─────────────────────────────────────────────────────────────────────
install:
	@echo "→ Installing root dev tools..."
	npm install
	@echo "→ Installing frontend dependencies..."
	cd frontend && npm install
	@echo "→ Installing backend dependencies..."
	cd backend && uv sync --all-groups
	@echo ""
	@echo "✓ All dependencies installed."
	@echo "  Run 'make dev' to start."

# ── Docker ────────────────────────────────────────────────────────────────────
docker-up:
	docker compose up -d

docker-down:
	docker compose down

docker-logs:
	docker compose logs -f --tail=100

docker-build:
	docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
