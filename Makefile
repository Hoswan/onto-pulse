.PHONY: up-db down-db migrate api worker mcp web test lint typecheck setup install-cli

install-cli:
	./scripts/install-cli.sh

setup:
	cd backend && uv sync --all-extras
	cd frontend && pnpm install
	./scripts/install-cli.sh

up-db:
	docker compose up -d postgres

down-db:
	docker compose down

migrate:
	cd backend && uv run alembic upgrade head

api:
	cd backend && uv run uvicorn ontopulse.main:app --reload --host 127.0.0.1 --port 8000

worker:
	cd backend && uv run ontopulse-worker

mcp:
	cd backend && uv run ontopulse-mcp

web:
	cd frontend && pnpm dev

test:
	cd backend && uv run pytest -v

lint:
	cd backend && uv run ruff check src tests

typecheck:
	cd backend && uv run pyright src
	cd frontend && pnpm build
