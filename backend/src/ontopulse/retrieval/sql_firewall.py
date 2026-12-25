"""SQLGlot AST Read-Only SQL Firewall enforcing table allowlists, column denylists, and safe limits."""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp


@dataclass(slots=True)
class FirewallVerdict:
    allowed: bool
    reason: str
    sanitized_sql: str = ""
    tables_referenced: list[str] = field(default_factory=list)


def _normalize_ident(name: str) -> str:
    return name.strip().strip('"').strip("`").lower()


def validate_sql_firewall(
    sql: str,
    *,
    table_allowlist: list[str] | None = None,
    column_denylist: list[str] | None = None,
    max_rows: int = 500,
    page_offset: int = 0,
    dialect: str = "duckdb",
) -> FirewallVerdict:
    """Strictly validate read-only SELECT SQL at the AST level before execution.

    Security invariants (modeled after AWS Context Ontology Accelerator):
    1. Reject unparseable SQL and multi-statement queries.
    2. Allow ONLY SELECT / UNION queries (reject DDL, DML, COPY, ATTACH, PRAGMA, CALL).
    3. If `table_allowlist` is non-empty, every referenced physical table must be allowlisted.
    4. Block projecting any column in `column_denylist` (supports `col` or `table.col`).
    5. Block `SELECT *` / `t.*` whenever any referenced table has denied columns (`COUNT(*)` is allowed).
    6. Enforce a bounded `LIMIT <= max_rows`.
    """
    stripped = sql.strip().rstrip(";")
    if not stripped:
        return FirewallVerdict(allowed=False, reason="Empty SQL query is not allowed.")

    try:
        statements = sqlglot.parse(stripped, read=dialect)
    except Exception as exc:
        return FirewallVerdict(allowed=False, reason=f"SQL syntax could not be parsed: {exc}")

    valid_stmts = [s for s in statements if s is not None]
    if len(valid_stmts) != 1:
        return FirewallVerdict(
            allowed=False,
            reason=f"Exactly one SQL statement is allowed; received {len(valid_stmts)}.",
        )

    stmt = valid_stmts[0]
    if not isinstance(stmt, (exp.Select, exp.Union)):
        return FirewallVerdict(
            allowed=False,
            reason=f"Only read-only SELECT queries are permitted; rejected statement type '{type(stmt).__name__}'.",
        )

    # Reject dangerous nested commands or mutating expressions
    forbidden_nodes = (
        exp.Into,
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Drop,
        exp.Alter,
        exp.Create,
        exp.Command,
        exp.Copy,
        exp.Merge,
    )
    for node in stmt.walk():
        if isinstance(node, exp.Anonymous) and node.name.lower() not in {
            "date_trunc",
            "strftime",
            "ifnull",
            "round",
            "year",
            "month",
            "day",
            "median",
            "approx_count_distinct",
        }:
            return FirewallVerdict(False, "仅支持已知只读函数")
        if isinstance(node, exp.Table) and (
            not isinstance(node.this, exp.Identifier) or node.catalog
        ):
            return FirewallVerdict(False, "只允许已登记的表和视图")
        if isinstance(node, forbidden_nodes):
            return FirewallVerdict(
                allowed=False,
                reason=f"Forbidden SQL operation detected in AST: {type(node).__name__}",
            )

    # Collect CTE names so they aren't mistaken for physical tables
    cte_names = {_normalize_ident(cte.alias) for cte in stmt.find_all(exp.CTE) if cte.alias}

    tables_ref: list[str] = []
    alias_to_table: dict[str, str] = {}
    for tbl in stmt.find_all(exp.Table):
        t_name = _normalize_ident(tbl.name)
        if not t_name or (t_name in cte_names and not tbl.db):
            continue
        if t_name not in tables_ref:
            tables_ref.append(t_name)
        if tbl.alias:
            alias_to_table[_normalize_ident(tbl.alias)] = t_name
        alias_to_table[t_name] = t_name

    # 3. Table Allowlist Check
    if table_allowlist:
        allowed_set = {_normalize_ident(t).split(".")[-1] for t in table_allowlist}
        for t in tables_ref:
            if t not in allowed_set:
                return FirewallVerdict(
                    allowed=False,
                    reason=f"Access denied: table '{t}' is not in caller's table_allowlist.",
                    tables_referenced=tables_ref,
                )

    # 4 & 5. Column Denylist & SELECT * Check
    if column_denylist:
        denied_global: set[str] = set()
        denied_by_table: dict[str, set[str]] = {}
        for entry in column_denylist:
            norm = _normalize_ident(entry)
            if "." in norm:
                t_part, c_part = norm.rsplit(".", 1)
                denied_by_table.setdefault(t_part, set()).add(c_part)
            else:
                denied_global.add(norm)

        def _table_has_denied(t_name: str) -> bool:
            return bool(denied_global) or bool(denied_by_table.get(t_name))

        # Check wildcard projections (SELECT * or t.*), allowing COUNT(*)
        for star in stmt.find_all(exp.Star):
            parent = star.parent
            if isinstance(parent, exp.Count):
                continue
            if isinstance(parent, exp.Column) and parent.table:
                resolved = alias_to_table.get(
                    _normalize_ident(parent.table), _normalize_ident(parent.table)
                )
                if _table_has_denied(resolved):
                    return FirewallVerdict(
                        allowed=False,
                        reason=f"Access denied: wildcard '{parent.sql()}' cannot be used on table '{resolved}' because it has denied columns.",
                        tables_referenced=tables_ref,
                    )
            else:
                if any(_table_has_denied(t) for t in tables_ref) or bool(denied_global):
                    return FirewallVerdict(
                        allowed=False,
                        reason="Access denied: SELECT * is forbidden when referenced tables have denied columns.",
                        tables_referenced=tables_ref,
                    )

        # Check explicit column references
        for col in stmt.find_all(exp.Column):
            if isinstance(col.this, exp.Star):
                continue
            c_name = _normalize_ident(col.name)
            t_alias = _normalize_ident(col.table) if col.table else ""
            resolved_tbl = alias_to_table.get(t_alias, t_alias) if t_alias else ""

            if c_name in denied_global:
                return FirewallVerdict(
                    allowed=False,
                    reason=f"Access denied: column '{c_name}' is restricted by caller's column_denylist.",
                    tables_referenced=tables_ref,
                )
            if resolved_tbl and c_name in denied_by_table.get(resolved_tbl, set()):
                return FirewallVerdict(
                    allowed=False,
                    reason=f"Access denied: column '{resolved_tbl}.{c_name}' is restricted by caller's column_denylist.",
                    tables_referenced=tables_ref,
                )
            if not resolved_tbl:
                for t in tables_ref:
                    if c_name in denied_by_table.get(t, set()):
                        return FirewallVerdict(
                            allowed=False,
                            reason=f"Access denied: column '{t}.{c_name}' is restricted by caller's column_denylist.",
                            tables_referenced=tables_ref,
                        )

    # Page within the template's result window. Never lift an existing LIMIT
    # or shift an OFFSET inside a subquery, CTE or UNION branch.
    if page_offset < 0:
        return FirewallVerdict(False, "分页偏移量必须为非负整数")
    limit = max_rows
    if (limit_node := stmt.args.get("limit")) is not None:
        lit = limit_node.expression
        if not isinstance(lit, exp.Literal) or not lit.is_int or int(lit.this) < 0:
            return FirewallVerdict(False, "LIMIT 必须为非负整数")
        limit = min(limit, max(0, int(lit.this) - page_offset))
    if page_offset:
        start = 0
        if (offset_node := stmt.args.get("offset")) is not None:
            lit = offset_node.expression
            if not isinstance(lit, exp.Literal) or not lit.is_int or int(lit.this) < 0:
                return FirewallVerdict(False, "OFFSET 必须为非负整数")
            start = int(lit.this)
        stmt = stmt.offset(start + page_offset)
    stmt = stmt.limit(limit)

    return FirewallVerdict(
        allowed=True,
        reason="Passed AST SQL firewall",
        sanitized_sql=stmt.sql(dialect=dialect),
        tables_referenced=tables_ref,
    )
