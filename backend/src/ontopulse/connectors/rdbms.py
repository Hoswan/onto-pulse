"""Read-only RDBMS connector (PostgreSQL, MySQL/MariaDB, SQLite) with safe profiling."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from ontopulse.connectors.base import (
    BaseConnector,
    DiscoveredAsset,
    ProbeResult,
    ScanResult,
    infer_implicit_fks,
)
from ontopulse.core.config import get_settings
from ontopulse.core.privacy import profile_values
from ontopulse.models.enums import AssetKind, DataSourceKind


def _quote_ident(ident: str, dialect: str) -> str:
    if dialect in {"mysql", "hive", "clickhouse", "clickhousedb"}:
        return f"`{ident.replace('`', '``')}`"
    return f'"{ident.replace(chr(34), chr(34) * 2)}"'


class RdbmsConnector(BaseConnector):
    """Zero-copy schema introspection and bounded statistical profiler for RDBMS."""

    def __init__(
        self,
        kind: DataSourceKind,
        config: dict[str, Any],
        scope_filter: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(config=config, scope_filter=scope_filter)
        self.kind = kind

    def _build_url(self) -> str:
        if self.kind in {"hive", "snowflake", "starrocks", "clickhouse"}:
            from sqlalchemy.engine import make_url

            url = str(self.config.get("url") or "")
            dialect = {"starrocks": "mysql", "clickhouse": "clickhousedb"}.get(self.kind, self.kind)
            if not url or make_url(url).get_backend_name() != dialect:
                raise ValueError(f"请提供 {dialect} 的只读 SQLAlchemy 连接地址")
            return url
        if url := self.config.get("url"):
            return str(url)

        if self.kind == DataSourceKind.SQLITE:
            path = self.config.get("path", ":memory:")
            return f"sqlite:///{path}"

        host = self.config.get("host", "localhost")
        user = self.config.get("username", "")
        password = self.config.get("password", "")
        database = self.config.get("database", "")

        if self.kind == DataSourceKind.POSTGRES:
            port = self.config.get("port", 5432)
            return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{database}"
        if self.kind == DataSourceKind.MYSQL:
            port = self.config.get("port", 3306)
            return f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}"

        raise ValueError(f"Unsupported RDBMS kind: {self.kind}")

    def _create_engine(self) -> Engine:
        settings = get_settings()
        connect_args: dict[str, Any] = {}
        if self.kind == DataSourceKind.POSTGRES:
            connect_args["options"] = (
                f"-c statement_timeout={settings.query_timeout_seconds * 1000}"
            )
        elif self.kind == DataSourceKind.SQLITE:
            connect_args["timeout"] = settings.query_timeout_seconds
        elif self.kind == DataSourceKind.MYSQL:
            connect_args["read_timeout"] = settings.query_timeout_seconds
            connect_args["connect_timeout"] = min(settings.query_timeout_seconds, 10)

        return create_engine(self._build_url(), pool_pre_ping=True, connect_args=connect_args)

    def _is_schema_included(self, schema: str) -> bool:
        ignored = {
            "information_schema",
            "pg_catalog",
            "pg_toast",
            "mysql",
            "performance_schema",
            "sys",
        }
        if schema in ignored:
            return False
        include_schemas = self.scope_filter.get("schemas")
        return not (include_schemas and schema not in include_schemas)

    def _is_table_included(self, table: str) -> bool:
        include_tables = self.scope_filter.get("include_tables")
        exclude_tables = set(self.scope_filter.get("exclude_tables", []))
        if table in exclude_tables:
            return False
        return not (include_tables and table not in include_tables)

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        engine = self._create_engine()
        t0 = time.monotonic()
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                insp = inspect(conn)
                schemas = [s for s in insp.get_schema_names() if self._is_schema_included(s)]
            latency_ms = int((time.monotonic() - t0) * 1000)
            return True, "Connection successful", {"schemas": schemas, "latency_ms": latency_ms}
        except Exception as exc:
            return False, f"Connection failed: {exc}", {}
        finally:
            engine.dispose()

    def _estimate_row_count(
        self,
        conn: Any,
        dialect: str,
        schema: str | None,
        table: str,
        q_tbl: str,
    ) -> tuple[int, bool]:
        """Estimate row count via O(1) catalog metadata on PG/MySQL or bounded probe, avoiding full-table COUNT(*)."""
        settings = get_settings()
        exact_requested = bool(self.scope_filter.get("exact_row_count", False))
        cap = int(self.scope_filter.get("max_exact_count_rows") or settings.max_exact_count_rows)

        if exact_requested:
            return int(conn.execute(text(f"SELECT COUNT(*) FROM {q_tbl}")).scalar() or 0), False

        if dialect == "postgresql":
            try:
                est = conn.execute(
                    text(
                        "SELECT c.reltuples::bigint FROM pg_catalog.pg_class c "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE c.relname = :tbl AND n.nspname = :sch"
                    ),
                    {"tbl": table, "sch": schema or "public"},
                ).scalar()
                if est is not None and int(est) > 0:
                    return int(est), True
            except Exception:
                pass
        elif dialect in ("mysql", "starrocks"):
            try:
                est = conn.execute(
                    text(
                        "SELECT TABLE_ROWS FROM information_schema.tables "
                        "WHERE table_schema = COALESCE(:sch, DATABASE()) AND table_name = :tbl"
                    ),
                    {"tbl": table, "sch": schema},
                ).scalar()
                if est is not None and int(est) > 0:
                    return int(est), True
            except Exception:
                pass

        # Safe bounded probe for small/unanalyzed tables or SQLite/warehouse dialects
        bounded = int(
            conn.execute(
                text(f"SELECT COUNT(*) FROM (SELECT 1 FROM {q_tbl} LIMIT :cap) AS _c"),
                {"cap": cap},
            ).scalar()
            or 0
        )
        return bounded, bounded >= cap

    @staticmethod
    def _prioritize_profile_columns(columns: Any, limit: int) -> list[dict[str, Any]]:
        """Keep PK/FK/status/type/code/time columns first when capping ultra-wide enterprise tables."""
        cols = list(columns)
        if len(cols) <= limit:
            return cols

        def _score(col: dict[str, Any]) -> int:
            name = str(col.get("name", "")).lower()
            if name == "id" or name.endswith("_id"):
                return 0
            if any(k in name for k in ("status", "state", "type", "code", "kind", "tier", "env", "region")):
                return 1
            if any(k in name for k in ("time", "date", "_at", "amount", "price", "total", "count")):
                return 2
            return 3

        return sorted(cols, key=_score)[:limit]

    def _profile_table(
        self,
        conn: Any,
        dialect: str,
        schema: str | None,
        table: str,
        columns: Any,
    ) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        settings = get_settings()
        sample_limit = int(self.scope_filter.get("max_sample_rows") or settings.max_sample_rows)
        top_k = settings.max_top_k_values
        profile_cols_enabled = bool(self.scope_filter.get("profile_columns", True))
        max_profile_cols = int(
            self.scope_filter.get("max_profile_columns") or settings.max_profile_columns
        )

        q_tbl = (
            f"{_quote_ident(schema, dialect)}.{_quote_ident(table, dialect)}"
            if schema and dialect != "sqlite"
            else _quote_ident(table, dialect)
        )

        row_count, row_count_estimated = self._estimate_row_count(conn, dialect, schema, table, q_tbl)
        table_stats: dict[str, Any] = {
            "row_count": row_count,
            "row_count_estimated": row_count_estimated,
            "profiled_sample_limit": sample_limit,
        }

        col_stats: dict[str, dict[str, Any]] = {}
        if row_count == 0 or not profile_cols_enabled:
            table_stats["profiled_columns_count"] = 0
            return table_stats, col_stats

        target_cols = self._prioritize_profile_columns(columns, max_profile_cols)
        table_stats["profiled_columns_count"] = len(target_cols)
        if len(list(columns)) > len(target_cols):
            table_stats["columns_profiling_capped"] = True

        for col in target_cols:
            col_name = col["name"]
            q_col = _quote_ident(col_name, dialect)
            stats: dict[str, Any] = {}
            try:
                agg_sql = text(
                    f"SELECT COUNT(*) AS n_total, COUNT({q_col}) AS n_non_null, "
                    f"COUNT(DISTINCT {q_col}) AS n_distinct "
                    f"FROM (SELECT {q_col} FROM {q_tbl} LIMIT :lim) AS _s"
                )
                row = conn.execute(agg_sql, {"lim": sample_limit}).mappings().first()
                if row:
                    n_total = int(row["n_total"] or 0)
                    n_non_null = int(row["n_non_null"] or 0)
                    n_distinct = int(row["n_distinct"] or 0)
                    stats["sample_size"] = n_total
                    stats["null_ratio"] = round(1.0 - (n_non_null / n_total), 4) if n_total else 0.0
                    stats["distinct_count"] = n_distinct
                    stats["is_low_cardinality"] = 0 < n_distinct <= top_k

                    # Capture Top-K value distribution for low-cardinality / potential enum columns
                    if 0 < n_distinct <= top_k and profile_values(col_name, self.scope_filter):
                        top_sql = text(
                            f"SELECT {q_col} AS val, COUNT(*) AS cnt "
                            f"FROM (SELECT {q_col} FROM {q_tbl} LIMIT :lim) AS _s "
                            f"WHERE {q_col} IS NOT NULL "
                            f"GROUP BY {q_col} ORDER BY cnt DESC LIMIT :topk"
                        )
                        dist_rows = (
                            conn.execute(top_sql, {"lim": sample_limit, "topk": top_k})
                            .mappings()
                            .all()
                        )
                        stats["top_values"] = [
                            {
                                "value": str(r["val"]),
                                "count": int(r["cnt"]),
                                "ratio": round(int(r["cnt"]) / n_non_null, 4)
                                if n_non_null
                                else 0.0,
                            }
                            for r in dist_rows
                        ]
            except Exception as exc:
                stats["profile_warning"] = str(exc)

            col_stats[col_name] = stats

        return table_stats, col_stats

    def scan(self) -> ScanResult:
        engine = self._create_engine()
        dialect = engine.dialect.name
        db_label = str(self.config.get("database") or self.config.get("path") or self.kind)
        source_prefix = self.kind.value
        result = ScanResult()

        table_columns_map: dict[str, list[dict[str, Any]]] = {}
        explicit_fks: set[tuple[str, str, str, str]] = set()
        profile_enabled = bool(self.scope_filter.get("enable_profiling", True))

        try:
            with engine.connect() as conn:
                insp = inspect(conn)
                db_qname = f"{source_prefix}:{db_label}"
                result.assets.append(
                    DiscoveredAsset(
                        kind=AssetKind.DATABASE,
                        name=db_label,
                        qualified_name=db_qname,
                        source_anchor=db_qname,
                        metadata={"dialect": dialect},
                    )
                )

                schemas = [s for s in insp.get_schema_names() if self._is_schema_included(s)]
                if not schemas:
                    schemas = [None]  # type: ignore[list-item]

                for schema in schemas:
                    schema_name = schema or "main"
                    schema_qname = f"{db_label}.{schema_name}"
                    result.assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.SCHEMA,
                            name=schema_name,
                            qualified_name=schema_qname,
                            parent_qualified_name=db_qname,
                            source_anchor=f"{source_prefix}:{schema_qname}",
                        )
                    )

                    table_names = insp.get_table_names(schema=schema)
                    try:
                        view_names = insp.get_view_names(schema=schema)
                    except NotImplementedError:
                        view_names = []

                    for tbl_name, asset_kind in [
                        *((t, AssetKind.TABLE) for t in table_names),
                        *((v, AssetKind.VIEW) for v in view_names),
                    ]:
                        if not self._is_table_included(tbl_name):
                            continue

                        tbl_qname = f"{schema_qname}.{tbl_name}"
                        try:
                            pk_info = insp.get_pk_constraint(tbl_name, schema=schema) or {}
                        except NotImplementedError:
                            pk_info = {}
                        pk_cols = set(pk_info.get("constrained_columns") or [])
                        try:
                            fk_list = insp.get_foreign_keys(tbl_name, schema=schema) or []
                        except NotImplementedError:
                            fk_list = []
                        try:
                            indexes = insp.get_indexes(tbl_name, schema=schema) or []
                        except NotImplementedError:
                            indexes = []

                        try:
                            tbl_comment = (
                                insp.get_table_comment(tbl_name, schema=schema) or {}
                            ).get("text") or ""
                        except NotImplementedError:
                            tbl_comment = ""

                        fk_by_col: dict[str, dict[str, Any]] = {}
                        for fk in fk_list:
                            ref_schema = fk.get("referred_schema") or schema_name
                            ref_table = fk.get("referred_table")
                            ref_cols = fk.get("referred_columns") or []
                            for idx_c, src_col in enumerate(fk.get("constrained_columns") or []):
                                dst_col = ref_cols[idx_c] if idx_c < len(ref_cols) else "id"
                                ref_qname = f"{db_label}.{ref_schema}.{ref_table}"
                                explicit_fks.add((tbl_qname, src_col, ref_qname, dst_col))
                                fk_by_col[src_col] = {
                                    "referred_table": ref_qname,
                                    "referred_column": dst_col,
                                }

                        raw_cols = insp.get_columns(tbl_name, schema=schema)
                        table_stats: dict[str, Any] = {}
                        col_stats_map: dict[str, dict[str, Any]] = {}
                        if profile_enabled:
                            table_stats, col_stats_map = self._profile_table(
                                conn, dialect, schema, tbl_name, raw_cols
                            )

                        result.assets.append(
                            DiscoveredAsset(
                                kind=asset_kind,
                                name=tbl_name,
                                qualified_name=tbl_qname,
                                parent_qualified_name=schema_qname,
                                source_anchor=f"{source_prefix}:{tbl_qname}",
                                description=tbl_comment,
                                metadata={
                                    "primary_key": sorted(pk_cols),
                                    "foreign_keys": fk_by_col,
                                    "indexes": [
                                        {
                                            "name": ix.get("name"),
                                            "columns": ix.get("column_names"),
                                            "unique": bool(ix.get("unique")),
                                        }
                                        for ix in indexes
                                    ],
                                },
                                stats=table_stats,
                            )
                        )

                        col_records_for_fk: list[dict[str, Any]] = []
                        for col in raw_cols:
                            col_name = col["name"]
                            col_type = str(col["type"])
                            col_qname = f"{tbl_qname}.{col_name}"
                            is_pk = col_name in pk_cols
                            c_stats = col_stats_map.get(col_name, {})

                            col_records_for_fk.append(
                                {
                                    "name": col_name,
                                    "data_type": col_type,
                                    "is_pk": is_pk,
                                    "stats": c_stats,
                                }
                            )

                            result.assets.append(
                                DiscoveredAsset(
                                    kind=AssetKind.COLUMN,
                                    name=col_name,
                                    qualified_name=col_qname,
                                    parent_qualified_name=tbl_qname,
                                    source_anchor=f"{source_prefix}:{col_qname}",
                                    description=str(col.get("comment") or ""),
                                    metadata={
                                        "data_type": col_type,
                                        "nullable": bool(col.get("nullable", True)),
                                        "default": str(col["default"])
                                        if col.get("default") is not None
                                        else None,
                                        "is_primary_key": is_pk,
                                        "foreign_key": fk_by_col.get(col_name),
                                    },
                                    stats=c_stats,
                                )
                            )

                        table_columns_map[tbl_qname] = col_records_for_fk

            implicit_fks = infer_implicit_fks(table_columns_map, explicit_fks, source_prefix)
            result.assets.extend(implicit_fks)
            result.implicit_fks_found = len(implicit_fks)
            return result
        finally:
            engine.dispose()

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        """Bounded read-only probe supporting sample_rows and value_distribution."""
        engine = self._create_engine()
        dialect = engine.dialect.name
        try:
            table = str(params["table"])
            schema = params.get("schema")
            q_tbl = (
                f"{_quote_ident(schema, dialect)}.{_quote_ident(table, dialect)}"
                if schema and dialect != "sqlite"
                else _quote_ident(table, dialect)
            )
            with engine.connect() as conn:
                if action == "sample_rows":
                    limit = min(int(params.get("limit", 10)), 50)
                    rows = (
                        conn.execute(text(f"SELECT * FROM {q_tbl} LIMIT :lim"), {"lim": limit})
                        .mappings()
                        .all()
                    )
                    data = [dict(r) for r in rows]
                    return ProbeResult(
                        ok=True,
                        summary=f"Sampled {len(data)} rows from {table}",
                        data=data,
                        source_anchor=f"{self.kind.value}:{table}",
                    )
                if action == "value_distribution":
                    col = str(params["column"])
                    q_col = _quote_ident(col, dialect)
                    limit = min(int(params.get("limit", 25)), 100)
                    rows = (
                        conn.execute(
                            text(
                                f"SELECT {q_col} AS value, COUNT(*) AS count "
                                f"FROM {q_tbl} GROUP BY {q_col} ORDER BY count DESC LIMIT :lim"
                            ),
                            {"lim": limit},
                        )
                        .mappings()
                        .all()
                    )
                    data = [{"value": str(r["value"]), "count": int(r["count"])} for r in rows]
                    return ProbeResult(
                        ok=True,
                        summary=f"Top {len(data)} distinct values for {table}.{col}",
                        data=data,
                        source_anchor=f"{self.kind.value}:{table}.{col}",
                    )
            return ProbeResult(ok=False, summary=f"Unsupported probe action: {action}")
        except Exception as exc:
            return ProbeResult(ok=False, summary=f"Probe failed: {exc}")
        finally:
            engine.dispose()
