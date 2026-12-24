#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[1/2] Seeding simulated PostgreSQL database 'sim_saas_billing'..."
docker exec -i ontopulse-postgres psql -U "${POSTGRES_USER:-ontopulse}" -d postgres <<'SQL'
SELECT 'CREATE DATABASE sim_saas_billing'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'sim_saas_billing')\gexec
SQL
docker exec -i ontopulse-postgres psql -U "${POSTGRES_USER:-ontopulse}" -d sim_saas_billing < "${SCRIPT_DIR}/seed_postgres.sql"

echo "[2/2] Running 8-stage onto-pulse E2E walkthrough inside API container..."
docker cp "${SCRIPT_DIR}/." ontopulse-api:/tmp/onto-billing-test
docker exec ${SIM_NAMESPACE_SLUG:+-e SIM_NAMESPACE_SLUG="${SIM_NAMESPACE_SLUG}"} \
  ontopulse-api uv run --no-sync python /tmp/onto-billing-test/run_demo.py
