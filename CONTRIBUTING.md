# Contributing

Use Python 3.12, uv, a disposable PostgreSQL 17 database with vector and pg_trgm, and pnpm 10. Install dependencies with `make setup`. Point both database URLs at the disposable database before running `make migrate`. Tests create namespaces and queue jobs.

Run `make lint`, `make typecheck` and `make test`. For an execution, authorization, or release change run `bash examples/cold_chain/replay.sh`. This separate exercise creates a fresh local cluster and needs PostgreSQL binaries and extensions on the host.

Include a reproducible example and expected results. Changes to a migration should cover upgrade, downgrade and restoration from backup. Use synthetic fixtures and remove secrets, customer records and absolute machine paths from logs.
