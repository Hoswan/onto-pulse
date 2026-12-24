#!/bin/bash
# Needs local PostgreSQL 17 binaries + vector and pg_trgm.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../../.. && pwd)"
export PATH="$ROOT/backend/.venv/bin:$PATH"
export R="$(mktemp -d /tmp/op-case.XXXXXXXX)"
export PYTHONDONTWRITEBYTECODE=1
echo "Synthetic lab and results: $R"
export PGUSER=oplab PGDATABASE=oplab PGHOST=127.0.0.1
unset PGHOSTADDR PGSERVICE PGOPTIONS
read -r PGPORT APIPORT MOCK_PORT < <(python - <<'PY'
import socket
socks=[socket.socket() for _ in range(3)]
for s in socks: s.bind(('127.0.0.1',0))
print(*(s.getsockname()[1] for s in socks))
PY
)
export PGPORT MOCK_PORT
export ONTOPULSE_DATABASE_URL="postgresql+asyncpg://oplab@127.0.0.1:$PGPORT/oplab" ONTOPULSE_DATABASE_SYNC_URL="postgresql+psycopg://oplab@127.0.0.1:$PGPORT/oplab"
export BIZ_DSN="postgresql://oplab@127.0.0.1:$PGPORT/biz"
export ONTOPULSE_SERVER_URL="http://127.0.0.1:$APIPORT" ONTOPULSE_WORKSPACE=coldchain ONTOPULSE_ENV=test ONTOPULSE_REQUIRE_BUSINESS_CHECKS=false
export ONTOPULSE_LLM_API_KEY="" ONTOPULSE_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe())')" ONTOPULSE_GRANT_KEY="" ONTOPULSE_TASK_TOKEN="" ONTOPULSE_DATA_DIR="$R/cache"
test -x "$ROOT/backend/.venv/bin/ontopulse"
initdb -U oplab -D "$R/pgdata" -E UTF8 --locale=C --auth=trust >"$R/init.log"
pg_ctl -D "$R/pgdata" -o "-p $PGPORT -h 127.0.0.1 -k $R" -l "$R/pg.log" -w start
stop_lab() {
  if [ -n "${WORKERPID:-}" ]; then kill "$WORKERPID" 2>/dev/null || true; wait "$WORKERPID" 2>/dev/null || true; fi
  if [ -n "${APIPID:-}" ]; then kill "$APIPID" 2>/dev/null || true; fi
  if [ -n "${MOCKPID:-}" ]; then kill "$MOCKPID" 2>/dev/null || true; fi
  if [ -n "${APIPID:-}" ]; then wait "$APIPID" 2>/dev/null || true; fi
  if [ -n "${MOCKPID:-}" ]; then wait "$MOCKPID" 2>/dev/null || true; fi
  pg_ctl -D "$R/pgdata" -m fast -w stop
}
trap stop_lab EXIT
createdb oplab
createdb biz
psql -X -v ON_ERROR_STOP=1 -c 'CREATE EXTENSION vector; CREATE EXTENSION pg_trgm;'
(cd "$ROOT/backend" && alembic upgrade head)
uvicorn ontopulse.main:app --host 127.0.0.1 --port "$APIPORT" >"$R/api.log" 2>&1 &
APIPID=$!
python -u fixture.py >"$R/mock.log" 2>&1 &
MOCKPID=$!
for url in "$ONTOPULSE_SERVER_URL/health" "http://127.0.0.1:$MOCK_PORT/openapi.json"; do
  for i in {1..80}; do
    if curl -fs "$url" >/dev/null; then break; fi
    sleep .25
  done
  curl -fsS "$url" >/dev/null
done
python pipeline.py
export ONTOPULSE_GRANT_KEY="$(cat "$R/reader")"
rm "$R/reader"
python -u replay.py
if [ "${ONTOPULSE_AGENT_LAB:-}" = 1 ]; then
  ontopulse-worker >"$R/worker.log" 2>&1 &
  WORKERPID=$!
  echo "CLI lab ready. Use HOME=$R/sales ontopulse --help from a clean shell. Stop with touch $R/stop."
  touch "$R/ready"
  while [ ! -e "$R/stop" ]; do kill -0 "$WORKERPID"; sleep 1; done
  exit 0
fi
python grants.py
python transport.py
python upstream.py
pg_dump --format=custom -f "$R/backup" oplab
createdb recovered
pg_restore -e -d recovered "$R/backup"
for table in ontology_revisions execution_recipes eval_runs changesets action_requests action_claims; do
  test "$(psql -XAt -d oplab -c "SELECT count(*) FROM $table")" = "$(psql -XAt -d recovered -c "SELECT count(*) FROM $table")"
done
echo "Backup restored"
(cd "$ROOT/backend" && alembic downgrade dc86946a1f65 && alembic upgrade head && alembic check)
echo "Replay artifacts: $R/results"
