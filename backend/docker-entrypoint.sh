#!/usr/bin/env bash
set -euo pipefail

if [[ "${ONTOPULSE_AUTO_MIGRATE:-true}" == "true" ]]; then
  echo "[onto-pulse] Running Alembic database migrations..."
  uv run --no-sync alembic upgrade head
fi

exec "$@"
