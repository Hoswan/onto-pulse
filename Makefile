.PHONY: up-db down-db migrate api worker test lint typecheck setup

setup:
	cd backend && uv sync --all-extras

up-db:
	docker compose up -d postgres

down-db:
	docker compose down

migrate:
	cd backend && uv run alembic upgrade head

api:
	cd backend && uv run uvicorn ontopulse.main:app --reload --host 0.0.0.0 --port 8000

worker:
	cd backend && uv run ontopulse-worker

test:
	cd backend && uv run pytest -v

lint:
	cd backend && uv run ruff check src tests

typecheck:
	cd backend && uv run pyright src
