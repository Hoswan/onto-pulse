"""Zero-copy DuckDB & analytical file lake (Parquet/CSV/JSONL) connector."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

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

SUPPORTED_LAKE_EXTS = {".parquet", ".csv", ".tsv", ".jsonl", ".json"}


def _quote_duck(ident: str) -> str:
    return f'"{ident.replace(chr(34), chr(34) * 2)}"'


class DuckDbConnector(BaseConnector):
    """Inspects native .duckdb databases or directories of Parquet/CSV/JSONL files zero-copy."""

    kind = DataSourceKind.DUCKDB

    def _open_conn(self) -> tuple[duckdb.DuckDBPyConnection, list[tuple[str, str]]]:
        """Return a read-only DuckDB connection plus discovered `(table_name, sql_expr)` pairs."""
        path_str = self.config.get("path")
        if not path_str:
            raise ValueError("DuckDB connector requires `path` (a .duckdb file or data directory)")
        target = Path(path_str)

        if target.is_file() and target.suffix.lower() in {".duckdb", ".ddb"}:
            conn = duckdb.connect(str(target), read_only=True)
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema NOT IN ('information_schema', 'pg_catalog')"
            ).fetchall()
            tables = [(f"{s}.{t}", f"{_quote_duck(s)}.{_quote_duck(t)}") for s, t in rows]
            return conn, tables

        # File or directory of analytical files (Parquet / CSV / JSONL) -> zero-copy in-memory views
        conn = duckdb.connect(":memory:")
        files: list[Path] = []
        if target.is_file() and target.suffix.lower() in SUPPORTED_LAKE_EXTS:
            files = [target]
        elif target.is_dir():
            for p in sorted(target.rglob("*")):
                if p.is_file() and p.suffix.lower() in SUPPORTED_LAKE_EXTS:
                    files.append(p)
        else:
            raise FileNotFoundError(f"DuckDB path does not exist or is unsupported: {target}")

        tables = []
        for fpath in files:
            view_name = fpath.stem.replace("-", "_").replace(" ", "_")
            if any(view_name.casefold() == n.casefold() for n, _ in tables):
                conn.close()
                raise ValueError(f"同名湖仓文件无法确定来源：{view_name}")
            safe_path = str(fpath).replace("'", "''")
            ext = fpath.suffix.lower()
            if ext == ".parquet":
                expr = f"read_parquet('{safe_path}')"
            elif ext in {".csv", ".tsv"}:
                expr = f"read_csv_auto('{safe_path}')"
            else:
                expr = f"read_json_auto('{safe_path}')"
            conn.execute(f"CREATE OR REPLACE VIEW {_quote_duck(view_name)} AS SELECT * FROM {expr}")
            tables.append((f"main.{view_name}", _quote_duck(view_name)))
        return conn, tables

    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        try:
            conn, tables = self._open_conn()
            try:
                return True, "DuckDB source accessible", {"tables": [t[0] for t in tables]}
            finally:
                conn.close()
        except Exception as exc:
            return False, f"DuckDB connection failed: {exc}", {}

    def scan(self) -> ScanResult:
        settings = get_settings()
        sample_limit = settings.max_sample_rows
        top_k = settings.max_top_k_values

        conn, tables = self._open_conn()
        result = ScanResult()
        path_label = Path(str(self.config["path"])).name or "duckdb"
        db_qname = f"duckdb:{path_label}"

        table_columns_map: dict[str, list[dict[str, Any]]] = {}

        try:
            result.assets.append(
                DiscoveredAsset(
                    kind=AssetKind.DATABASE,
                    name=path_label,
                    qualified_name=db_qname,
                    source_anchor=db_qname,
                    metadata={"path": str(self.config["path"]), "engine": "duckdb"},
                )
            )

            # Preload declared DuckDB PRIMARY KEY constraints (DESCRIBE SELECT * drops key metadata)
            declared_pks: dict[str, list[str]] = {}
            try:
                pk_rows = conn.execute(
                    "SELECT table_name, constraint_column_names "
                    "FROM duckdb_constraints() WHERE constraint_type = 'PRIMARY KEY'"
                ).fetchall()
                for tname, cnames in pk_rows:
                    if tname and cnames:
                        declared_pks[str(tname).lower()] = [str(c) for c in cnames]
            except Exception:
                pass

            profile_cols_enabled = bool(self.scope_filter.get("profile_columns", True))
            max_profile_cols = int(
                self.scope_filter.get("max_profile_columns") or settings.max_profile_columns
            )
            exact_count = bool(self.scope_filter.get("exact_row_count", False))
            count_cap = int(
                self.scope_filter.get("max_exact_count_rows") or settings.max_exact_count_rows
            )

            for logical_name, sql_ref in tables:
                tbl_qname = f"{path_label}.{logical_name}"
                short_name = logical_name.split(".")[-1]
                if exact_count:
                    row_count_res = conn.execute(f"SELECT COUNT(*) FROM {sql_ref}").fetchone()
                    row_count = int(row_count_res[0]) if row_count_res else 0
                else:
                    row_count_res = conn.execute(
                        f"SELECT COUNT(*) FROM (SELECT 1 FROM {sql_ref} LIMIT {count_cap})"
                    ).fetchone()
                    row_count = int(row_count_res[0]) if row_count_res else 0

                desc_rows = conn.execute(f"DESCRIBE SELECT * FROM {sql_ref}").fetchall()
                table_pk_cols = list(declared_pks.get(short_name.lower()) or [])

                col_records: list[dict[str, Any]] = []
                col_assets: list[DiscoveredAsset] = []
                profiled_so_far = 0
                for col_name, col_type, nullable, key_flag, default_val, _extra in desc_rows:
                    q_col = _quote_duck(col_name)
                    col_stats: dict[str, Any] = {}
                    if row_count > 0 and profile_cols_enabled and profiled_so_far < max_profile_cols:
                        profiled_so_far += 1
                        try:
                            agg = conn.execute(
                                f"SELECT COUNT(*), COUNT({q_col}), COUNT(DISTINCT {q_col}) "
                                f"FROM (SELECT {q_col} FROM {sql_ref} LIMIT {sample_limit})"
                            ).fetchone()
                            if agg:
                                n_tot, n_nn, n_dist = int(agg[0]), int(agg[1]), int(agg[2])
                                col_stats["sample_size"] = n_tot
                                col_stats["null_ratio"] = (
                                    round(1.0 - n_nn / n_tot, 4) if n_tot else 0.0
                                )
                                col_stats["distinct_count"] = n_dist
                                col_stats["is_low_cardinality"] = 0 < n_dist <= top_k
                                if 0 < n_dist <= top_k and profile_values(
                                    col_name, self.scope_filter
                                ):
                                    dist_rows = conn.execute(
                                        f"SELECT CAST({q_col} AS VARCHAR), COUNT(*) AS cnt "
                                        f"FROM (SELECT {q_col} FROM {sql_ref} LIMIT {sample_limit}) "
                                        f"WHERE {q_col} IS NOT NULL "
                                        f"GROUP BY 1 ORDER BY cnt DESC LIMIT {top_k}"
                                    ).fetchall()
                                    col_stats["top_values"] = [
                                        {
                                            "value": str(v),
                                            "count": int(c),
                                            "ratio": round(int(c) / n_nn, 4) if n_nn else 0.0,
                                        }
                                        for v, c in dist_rows
                                    ]
                        except Exception as exc:
                            col_stats["profile_warning"] = str(exc)

                    is_pk = (
                        str(key_flag or "").upper() == "PRI"
                        or col_name in table_pk_cols
                    )
                    if is_pk and col_name not in table_pk_cols:
                        table_pk_cols.append(col_name)
                    col_records.append(
                        {
                            "name": col_name,
                            "data_type": str(col_type),
                            "is_pk": is_pk,
                            "stats": col_stats,
                        }
                    )
                    col_assets.append(
                        DiscoveredAsset(
                            kind=AssetKind.COLUMN,
                            name=col_name,
                            qualified_name=f"{tbl_qname}.{col_name}",
                            parent_qualified_name=tbl_qname,
                            source_anchor=f"duckdb:{tbl_qname}.{col_name}",
                            metadata={
                                "data_type": str(col_type),
                                "nullable": str(nullable).upper() != "NO",
                                "default": str(default_val) if default_val is not None else None,
                                "is_primary_key": is_pk,
                            },
                            stats=col_stats,
                        )
                    )

                # If no physical PK declared, infer identifier from exact id / <entity>_id / unique first *_id column
                if not table_pk_cols and col_records:
                    short_tail = short_name.lower().split("_")[-1]
                    short_sing = short_tail[:-1] if short_tail.endswith("s") and len(short_tail) > 2 else short_tail
                    inferred_pk = next(
                        (
                            c["name"]
                            for c in col_records
                            if c["name"].lower() in ("id", f"{short_sing}_id", f"{short_name.lower()}_id")
                        ),
                        None,
                    )
                    if not inferred_pk:
                        first_c = col_records[0]
                        st = first_c.get("stats") or {}
                        if (
                            first_c["name"].lower().endswith("_id")
                            and st.get("null_ratio", 0.0) == 0.0
                            and st.get("sample_size", 0) > 0
                            and st.get("distinct_count", 0) == st.get("sample_size", 0)
                        ):
                            inferred_pk = first_c["name"]
                    if inferred_pk:
                        table_pk_cols = [inferred_pk]
                        for c_rec in col_records:
                            if c_rec["name"] == inferred_pk:
                                c_rec["is_pk"] = True
                        for c_ast in col_assets:
                            if c_ast.name == inferred_pk:
                                c_ast.metadata["is_primary_key"] = True

                result.assets.append(
                    DiscoveredAsset(
                        kind=AssetKind.TABLE,
                        name=short_name,
                        qualified_name=tbl_qname,
                        parent_qualified_name=db_qname,
                        source_anchor=f"duckdb:{tbl_qname}",
                        metadata={"sql_ref": sql_ref, "primary_key": table_pk_cols},
                        stats={"row_count": row_count, "column_count": len(desc_rows)},
                    )
                )
                result.assets.extend(col_assets)
                table_columns_map[tbl_qname] = col_records

            implicit_fks = infer_implicit_fks(table_columns_map, set(), "duckdb")
            result.assets.extend(implicit_fks)
            result.implicit_fks_found = len(implicit_fks)
            return result
        finally:
            conn.close()

    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        conn, tables = self._open_conn()
        try:
            table_target = str(params["table"])
            sql_ref = next(
                (
                    ref
                    for name, ref in tables
                    if name == table_target or name.endswith(f".{table_target}")
                ),
                None,
            )
            if not sql_ref:
                return ProbeResult(
                    ok=False, summary=f"Table not found in DuckDB source: {table_target}"
                )

            if action == "sample_rows":
                limit = min(int(params.get("limit", 10)), 50)
                cur = conn.execute(f"SELECT * FROM {sql_ref} LIMIT {limit}")
                cols = [d[0] for d in cur.description]
                data = [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]
                return ProbeResult(
                    ok=True,
                    summary=f"Sampled {len(data)} rows from {table_target}",
                    data=data,
                    source_anchor=f"duckdb:{table_target}",
                )
            if action == "value_distribution":
                col = _quote_duck(str(params["column"]))
                limit = min(int(params.get("limit", 25)), 100)
                rows = conn.execute(
                    f"SELECT CAST({col} AS VARCHAR), COUNT(*) AS cnt "
                    f"FROM {sql_ref} GROUP BY 1 ORDER BY cnt DESC LIMIT {limit}"
                ).fetchall()
                data = [{"value": str(v), "count": int(c)} for v, c in rows]
                return ProbeResult(
                    ok=True,
                    summary=f"Top {len(data)} distinct values for {table_target}.{params['column']}",
                    data=data,
                    source_anchor=f"duckdb:{table_target}.{params['column']}",
                )
            return ProbeResult(ok=False, summary=f"Unsupported probe action: {action}")
        except Exception as exc:
            return ProbeResult(ok=False, summary=f"DuckDB probe failed: {exc}")
        finally:
            conn.close()
