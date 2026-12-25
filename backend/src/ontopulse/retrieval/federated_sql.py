"""Keep-Data-In-Place Federated Read-Only SQL Executor (PostgreSQL, MySQL, DuckDB, SQLite).

Architecture:
1. Every SQL query MUST pass the SQLGlot AST Read-Only Firewall (table allowlist,
   column denylist, SELECT-only, SELECT * guard, bounded LIMIT).
2. Single-source pushdown: if all referenced tables reside on one registered PostgreSQL
   or MySQL source, execute directly via a read-only transaction with statement_timeout
   (zero data movement, works in air-gapped intranets without external extension downloads).
3. Cross-source / DuckDB / Lake / SQLite federation: attach the selected sources into an ephemeral
   read-only DuckDB engine (including DuckDB postgres/mysql extensions when available).
"""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlalchemy import create_engine, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp

from ontopulse.connectors.duckdb_connector import SUPPORTED_LAKE_EXTS, _quote_duck
from ontopulse.connectors.rdbms import RdbmsConnector
from ontopulse.core.config import get_settings
from ontopulse.core.security import decrypt_config
from ontopulse.models.enums import AssetKind, DataSourceKind
from ontopulse.models.orm import DataSource, GrantProfile, PhysicalAsset
from ontopulse.retrieval.sql_firewall import validate_sql_firewall

PUSHDOWN = {
    "postgres": "postgres",
    "mysql": "mysql",
    "starrocks": "mysql",
    "clickhouse": "clickhouse",
    "snowflake": "snowflake",
    "hive": "hive",
}


def _run_direct_rdbms_readonly_sync(
    kind: DataSourceKind,
    cfg: dict[str, Any],
    sanitized_sql: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Execute read-only SELECT directly against PostgreSQL or MySQL without copying data."""
    conn_helper = RdbmsConnector(kind=kind, config=cfg)
    settings = get_settings()
    connect_args: dict[str, Any] = {}
    if kind == DataSourceKind.POSTGRES:
        connect_args["options"] = f"-c statement_timeout={settings.query_timeout_seconds * 1000}"
    elif kind == DataSourceKind.MYSQL:
        connect_args["read_timeout"] = settings.query_timeout_seconds

    engine = create_engine(conn_helper._build_url(), pool_pre_ping=True, connect_args=connect_args)
    try:
        with engine.connect() as conn:
            if kind == DataSourceKind.POSTGRES:
                conn.execute(text("SET TRANSACTION READ ONLY"))
            elif kind == DataSourceKind.MYSQL:
                conn.execute(text("SET SESSION TRANSACTION READ ONLY"))
            res = conn.execute(text(sanitized_sql))
            cols = list(res.keys())
            rows = [dict(r) for r in res.mappings().all()]
            return cols, rows
    finally:
        engine.dispose()


def _build_pg_libpq_dsn(cfg: dict[str, Any]) -> str:
    if url := cfg.get("url"):
        return (
            str(url)
            .replace("postgresql+psycopg://", "postgresql://")
            .replace("postgresql+asyncpg://", "postgresql://")
        )
    host = cfg.get("host", "localhost")
    port = cfg.get("port", 5432)
    user = cfg.get("username", "")
    pwd = cfg.get("password", "")
    db = cfg.get("database", "")
    return f"dbname={db} user={user} password={pwd} host={host} port={port}"


def _build_mysql_dsn(cfg: dict[str, Any]) -> str:
    host = cfg.get("host", "localhost")
    port = cfg.get("port", 3306)
    user = cfg.get("username", "")
    pwd = cfg.get("password", "")
    db = cfg.get("database", "")
    return f"host={host} port={port} user={user} password={pwd} database={db}"


def _run_duckdb_federated_sync(
    sources_spec: list[tuple[str, str, dict[str, Any], dict[str, str]]],
    sanitized_sql: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Attach all structured sources into an ephemeral read-only DuckDB engine and run SQL."""
    conn = duckdb.connect(":memory:")
    try:
        for idx, (_, kind, cfg, allowed) in enumerate(sources_spec):
            alias = f"source_{idx}"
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
                        if tbl.lower() not in allowed or allowed[tbl.lower()] != sch:
                            continue
                        conn.execute(
                            f"CREATE VIEW {_quote_duck(tbl)} AS "
                            f"SELECT * FROM {_quote_duck(alias)}.{_quote_duck(sch)}.{_quote_duck(tbl)}"
                        )
                elif target.exists():
                    files = (
                        [target]
                        if target.is_file()
                        else [
                            p
                            for p in sorted(target.rglob("*"))
                            if p.is_file() and p.suffix.lower() in SUPPORTED_LAKE_EXTS
                        ]
                    )
                    for fpath in files:
                        view_name = fpath.stem.replace("-", "_").replace(" ", "_")
                        if view_name.lower() not in allowed:
                            continue
                        safe = str(fpath).replace("'", "''")
                        ext = fpath.suffix.lower()
                        if ext == ".parquet":
                            expr = f"read_parquet('{safe}')"
                        elif ext in {".csv", ".tsv"}:
                            expr = f"read_csv_auto('{safe}')"
                        else:
                            expr = f"read_json_auto('{safe}')"
                        conn.execute(
                            f"CREATE VIEW {_quote_duck(view_name)} AS SELECT * FROM {expr}"
                        )

            elif kind == DataSourceKind.SQLITE:
                path_str = str(cfg.get("path", "")).replace("'", "''")
                if path_str and path_str != ":memory:":
                    try:
                        conn.execute("LOAD sqlite;")
                    except Exception:
                        conn.execute("INSTALL sqlite; LOAD sqlite;")
                    conn.execute(
                        f"ATTACH '{path_str}' AS {_quote_duck(alias)} (TYPE SQLITE, READ_ONLY)"
                    )
                    rows = conn.execute(
                        f"SELECT table_name FROM information_schema.tables WHERE table_catalog = '{alias}'"
                    ).fetchall()
                    for (tbl,) in rows:
                        if tbl.lower() not in allowed:
                            continue
                        conn.execute(
                            f"CREATE VIEW {_quote_duck(tbl)} AS "
                            f"SELECT * FROM {_quote_duck(alias)}.{_quote_duck(tbl)}"
                        )

            elif kind == DataSourceKind.POSTGRES:
                try:
                    conn.execute("LOAD postgres;")
                except Exception:
                    conn.execute("INSTALL postgres; LOAD postgres;")
                dsn = _build_pg_libpq_dsn(cfg).replace("'", "''")
                conn.execute(f"ATTACH '{dsn}' AS {_quote_duck(alias)} (TYPE POSTGRES, READ_ONLY)")
                rows = conn.execute(
                    f"SELECT table_schema, table_name FROM information_schema.tables "
                    f"WHERE table_catalog = '{alias}' AND table_schema NOT IN ('pg_catalog', 'information_schema')"
                ).fetchall()
                for sch, tbl in rows:
                    if tbl.lower() not in allowed or allowed[tbl.lower()] != sch:
                        continue
                    conn.execute(
                        f"CREATE VIEW {_quote_duck(tbl)} AS "
                        f"SELECT * FROM {_quote_duck(alias)}.{_quote_duck(sch)}.{_quote_duck(tbl)}"
                    )

            elif kind == DataSourceKind.MYSQL:
                try:
                    conn.execute("LOAD mysql;")
                except Exception:
                    conn.execute("INSTALL mysql; LOAD mysql;")
                dsn = _build_mysql_dsn(cfg).replace("'", "''")
                conn.execute(f"ATTACH '{dsn}' AS {_quote_duck(alias)} (TYPE MYSQL, READ_ONLY)")
                rows = conn.execute(
                    f"SELECT table_schema, table_name FROM information_schema.tables "
                    f"WHERE table_catalog = '{alias}' AND table_schema NOT IN ('information_schema', 'mysql', 'performance_schema', 'sys')"
                ).fetchall()
                for sch, tbl in rows:
                    if tbl.lower() not in allowed or allowed[tbl.lower()] != sch:
                        continue
                    conn.execute(
                        f"CREATE VIEW {_quote_duck(tbl)} AS "
                        f"SELECT * FROM {_quote_duck(alias)}.{_quote_duck(sch)}.{_quote_duck(tbl)}"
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
    page_offset: int = 0,
) -> dict[str, Any]:
    """Validate SQL through AST Firewall then execute Keep-Data-In-Place via Pushdown or DuckDB Federation."""
    verdict = validate_sql_firewall(
        sql,
        table_allowlist=grant.table_allowlist if grant else None,
        column_denylist=grant.column_denylist if grant else None,
        max_rows=max_rows,
        page_offset=page_offset,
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
                        [
                            DataSourceKind.DUCKDB,
                            DataSourceKind.SQLITE,
                            *PUSHDOWN,
                        ]
                    ),
                )
            )
        ).all()
    )
    source_by_id = {s.id: s for s in sources}
    permitted: dict[uuid.UUID, dict[str, str]] = {}
    if not verdict.tables_referenced:
        sources = []
    tree = sqlglot.parse_one(verdict.sanitized_sql, read="duckdb")

    # Check if all referenced tables map cleanly to a single PostgreSQL or MySQL source -> Direct Read-Only Pushdown
    t0 = time.monotonic()
    if verdict.tables_referenced:
        table_assets = list(
            (
                await session.scalars(
                    select(PhysicalAsset).where(
                        PhysicalAsset.namespace_id == namespace_id,
                        PhysicalAsset.kind.in_([AssetKind.TABLE, AssetKind.VIEW]),
                        PhysicalAsset.is_active.is_(True),
                    )
                )
            ).all()
        )
        owner_sources: set[uuid.UUID] = set()
        for t_ref in verdict.tables_referenced:
            nodes = [node for node in tree.find_all(exp.Table) if node.name.lower() == t_ref]
            schemas = {node.db.lower() for node in nodes if node.db}
            candidates = []
            for asset in table_assets:
                if asset.name.lower() != t_ref or asset.data_source_id not in source_by_id:
                    continue
                source = source_by_id[asset.data_source_id]
                schema = asset.qualified_name.rsplit(".", 2)[-2]
                if source.kind == "duckdb" and not str(
                    decrypt_config(source.encrypted_config).get("path", "")
                ).lower().endswith((".duckdb", ".ddb")):
                    schema = "main"
                if not schemas or schemas == {schema.lower()}:
                    candidates.append((asset.data_source_id, schema))
            if len(candidates) != 1:
                return {
                    "ok": False,
                    "incomplete": True,
                    "error": f"表 {t_ref} 未登记、已下线或有同名来源，请限定 schema",
                }
            source_id, schema = candidates[0]
            if (
                grant
                and grant.table_allowlist
                and not {t_ref, f"{schema.lower()}.{t_ref}"}.intersection(
                    x.lower() for x in grant.table_allowlist
                )
            ):
                return {"ok": False, "blocked_by_firewall": True, "error": "无权查询该表"}
            owner_sources.add(source_id)
            permitted.setdefault(source_id, {})[t_ref] = schema
        sources = [s for s in sources if s.id in owner_sources]
        from ontopulse.core.auth import record_object

        for node in list(tree.find_all(exp.Table)):
            if node.name.lower() not in verdict.tables_referenced:
                continue
            if len(sources) == 1 and sources[0].kind in PUSHDOWN:
                node.set(
                    "db",
                    exp.to_identifier(permitted[sources[0].id][node.name.lower()], quoted=True),
                )
            else:
                node.set("db", None)

            record_object(node.name)
            if grant and grant.row_filters:
                predicates = grant.row_filters.get(node.name.lower())
                if not predicates:
                    return {"ok": False, "blocked_by_firewall": True, "error": "该表未授权行范围"}
                alias = node.args.get("alias") or exp.TableAlias(this=node.this.copy())
                physical = node.copy()
                physical.set("alias", None)
                filtered = exp.select("*").from_(physical)
                for column, values in predicates.items():
                    filtered = filtered.where(
                        exp.column(column, quoted=True).isin(*[exp.convert(x) for x in values])
                    )
                node.replace(filtered.subquery(alias=alias))
        if len(owner_sources) == 1:
            sole_src = source_by_id[next(iter(owner_sources))]
            if sole_src.kind in PUSHDOWN:
                # Re-validate dialect-accurate SQL for target RDBMS
                dialect = PUSHDOWN[sole_src.kind]
                rdbms_verdict = validate_sql_firewall(
                    tree.sql(dialect=dialect),
                    table_allowlist=grant.table_allowlist if grant else None,
                    column_denylist=None,  # user-specified expressions already checked before injecting policy subqueries
                    max_rows=max_rows,
                    dialect=dialect,
                )
                if rdbms_verdict.allowed:
                    try:
                        cols, rows = await asyncio.to_thread(
                            _run_direct_rdbms_readonly_sync,
                            DataSourceKind(sole_src.kind),
                            decrypt_config(sole_src.encrypted_config),
                            rdbms_verdict.sanitized_sql,
                        )
                        return {
                            "ok": True,
                            "blocked_by_firewall": False,
                            "execution_mode": f"direct_readonly_{dialect}",
                            "data_source_name": sole_src.name,
                            "data_sources": [sole_src.name],
                            "source_ids": [str(sole_src.id)],
                            "sanitized_sql": rdbms_verdict.sanitized_sql,
                            "tables_referenced": rdbms_verdict.tables_referenced,
                            "columns": cols,
                            "rows": rows,
                            "row_count": len(rows),
                            "latency_ms": int((time.monotonic() - t0) * 1000),
                        }
                    except Exception:
                        return {
                            "ok": False,
                            "blocked_by_firewall": False,
                            "execution_mode": f"direct_readonly_{dialect}",
                            "data_source_name": sole_src.name,
                            "data_sources": [sole_src.name],
                            "source_ids": [str(sole_src.id)],
                            "sanitized_sql": rdbms_verdict.sanitized_sql,
                            "tables_referenced": rdbms_verdict.tables_referenced,
                            "incomplete": True,
                            "error": "查询未完成，请核对来源可用性、字段和本机数据库扩展",
                        }

        if any(s.kind in {"starrocks", "clickhouse", "hive", "snowflake"} for s in sources):
            return {"ok": False, "incomplete": True, "error": "请使用分步对象方案关联该来源"}
    # Cross-source or DuckDB/SQLite federated query
    sources_spec = [
        (s.name, s.kind, decrypt_config(s.encrypted_config), permitted[s.id]) for s in sources
    ]
    source_names = [s.name for s in sources]
    try:
        cols, rows = await asyncio.to_thread(
            _run_duckdb_federated_sync, sources_spec, tree.sql(dialect="duckdb")
        )
        return {
            "ok": True,
            "blocked_by_firewall": False,
            "execution_mode": "duckdb_federated",
            "data_source_name": ", ".join(source_names) if source_names else "DuckDB 联邦引擎",
            "data_sources": source_names,
            "source_ids": [str(s.id) for s in sources],
            "sanitized_sql": verdict.sanitized_sql,
            "tables_referenced": verdict.tables_referenced,
            "columns": cols,
            "rows": rows,
            "row_count": len(rows),
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }
    except Exception:
        return {
            "ok": False,
            "blocked_by_firewall": False,
            "execution_mode": "duckdb_federated",
            "data_source_name": ", ".join(source_names) if source_names else "DuckDB 联邦引擎",
            "data_sources": source_names,
            "source_ids": [str(s.id) for s in sources],
            "sanitized_sql": verdict.sanitized_sql,
            "tables_referenced": verdict.tables_referenced,
            "incomplete": True,
            "error": "查询未完成，请核对来源可用性、字段和本机数据库扩展",
        }
