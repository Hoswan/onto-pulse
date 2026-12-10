"""Zero-copy DuckDB federated read-only SQL executor protected by SQLGlot AST Firewall."""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any

import duckdb
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.connectors.duckdb_connector import SUPPORTED_LAKE_EXTS, _quote_duck
from ontopulse.core.security import decrypt_config
from ontopulse.models.enums import DataSourceKind
from ontopulse.models.orm import DataSource, GrantProfile
from ontopulse.retrieval.sql_firewall import validate_sql_firewall


def _run_duckdb_federated_sync(
    sources_spec: list[tuple[str, str, dict[str, Any]]],
    sanitized_sql: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Attach all structured sources into an ephemeral read-only DuckDB engine and run SQL."""
    conn = duckdb.connect(":memory:")
    try:
        for src_name, kind, cfg in sources_spec:
            alias = src_name.replace("-", "_").replace(" ", "_")
            if kind == DataSourceKind.DUCKDB:
                path_str = str(cfg.get("path", ""))
                target = Path(path_str)
                if target.is_file() and target.suffix.lower() in {".duckdb", ".ddb"}:
                    safe = str(target).replace("'", "''")
                    conn.execute(f"ATTACH '{safe}' AS {_quote_duck(alias)} (READ_ONLY)")
                    rows = conn.execute(
                        f"SELECT table_schema, table_name FROM information_schema.tables "
                        f"WHERE table_catalog = '{alias}'"
                    ).fetchall()
                    for sch, tbl in rows:
                        conn.execute(
                            f"CREATE OR REPLACE VIEW {_quote_duck(tbl)} AS "
                            f"SELECT * FROM {_quote_duck(alias)}.{_quote_duck(sch)}.{_quote_duck(tbl)}"
                        )
                elif target.exists():
                    files = (
                        [target]
                        if target.is_file()
                        else [p for p in sorted(target.rglob("*")) if p.is_file() and p.suffix.lower() in SUPPORTED_LAKE_EXTS]
                    )
                    for fpath in files:
                        view_name = fpath.stem.replace("-", "_").replace(" ", "_")
                        safe = str(fpath).replace("'", "''")
                        ext = fpath.suffix.lower()
                        if ext == ".parquet":
                            expr = f"read_parquet('{safe}')"
                        elif ext in {".csv", ".tsv"}:
                            expr = f"read_csv_auto('{safe}')"
                        else:
                            expr = f"read_json_auto('{safe}')"
                        conn.execute(f"CREATE OR REPLACE VIEW {_quote_duck(view_name)} AS SELECT * FROM {expr}")

            elif kind == DataSourceKind.SQLITE:
                path_str = str(cfg.get("path", "")).replace("'", "''")
                if path_str and path_str != ":memory:":
                    try:
                        conn.execute("LOAD sqlite;")
                    except Exception:
                        conn.execute("INSTALL sqlite; LOAD sqlite;")
                    conn.execute(f"ATTACH '{path_str}' AS {_quote_duck(alias)} (TYPE SQLITE, READ_ONLY)")
                    rows = conn.execute(
                        f"SELECT table_name FROM information_schema.tables WHERE table_catalog = '{alias}'"
                    ).fetchall()
                    for (tbl,) in rows:
                        conn.execute(
                            f"CREATE OR REPLACE VIEW {_quote_duck(tbl)} AS "
                            f"SELECT * FROM {_quote_duck(alias)}.{_quote_duck(tbl)}"
                        )

        cur = conn.execute(sanitized_sql)
        cols = [d[0] for d in (cur.description or [])]
        raw_rows = cur.fetchall()
        rows_out = [dict(zip(cols, r, strict=True)) for r in raw_rows]
        return cols, rows_out
    finally:
        conn.close()


async def execute_federated_sql(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    sql: str,
    grant: GrantProfile | None = None,
    max_rows: int = 200,
) -> dict[str, Any]:
    """Validate SQL through AST Firewall then run zero-copy federated query via DuckDB."""
    verdict = validate_sql_firewall(
        sql,
        table_allowlist=grant.table_allowlist if grant else None,
        column_denylist=grant.column_denylist if grant else None,
        max_rows=max_rows,
    )
    if not verdict.allowed:
        return {
            "ok": False,
            "blocked_by_firewall": True,
            "error": verdict.reason,
            "tables_referenced": verdict.tables_referenced,
        }

    sources = list(
        (
            await session.scalars(
                select(DataSource).where(
                    DataSource.namespace_id == namespace_id,
                    DataSource.kind.in_(
                        [DataSourceKind.DUCKDB, DataSourceKind.SQLITE, DataSourceKind.POSTGRES, DataSourceKind.MYSQL]
                    ),
                )
            )
        ).all()
    )
    sources_spec = [(s.name, s.kind, decrypt_config(s.encrypted_config)) for s in sources]

    t0 = time.monotonic()
    try:
        cols, rows = await asyncio.to_thread(
            _run_duckdb_federated_sync, sources_spec, verdict.sanitized_sql
        )
        return {
            "ok": True,
            "blocked_by_firewall": False,
            "sanitized_sql": verdict.sanitized_sql,
            "tables_referenced": verdict.tables_referenced,
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
    except Exception as exc:
        return {
            "ok": False,
            "blocked_by_firewall": False,
            "sanitized_sql": verdict.sanitized_sql,
            "tables_referenced": verdict.tables_referenced,
            "error": str(exc),
        }
