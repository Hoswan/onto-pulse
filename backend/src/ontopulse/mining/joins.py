"""Resolve simple SQL equality joins inside their SELECT, never by global table order."""

from collections.abc import Iterator

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import traverse_scope


def join_pairs(sql: str) -> Iterator[tuple[str, str, str, str]]:
    """Only emit unambiguous column pairs. Composite/derived joins need a resolver."""
    try:
        statements = sqlglot.parse(sql)
    except SqlglotError:
        return
    for stmt in statements:
        if stmt is None:
            continue
        for scope in traverse_scope(stmt):
            for join in scope.expression.args.get("joins", []):
                condition = join.args.get("on")
                if not isinstance(condition, exp.EQ) or not isinstance(join.this, exp.Table):
                    continue
                a, b = condition.left, condition.right
                if not isinstance(a, exp.Column) or not isinstance(b, exp.Column):
                    continue
                if not a.table or not b.table or a.table == b.table:
                    continue
                if join.this.alias_or_name not in (a.table, b.table):
                    continue
                left, right = scope.sources.get(a.table), scope.sources.get(b.table)
                if not isinstance(left, exp.Table) or not isinstance(right, exp.Table):
                    continue
                # Orient the edge from the referencing field to the identifier.
                if a.name.lower() == "id" or (
                    not a.name.lower().endswith("_id") and b.name.lower().endswith("_id")
                ):
                    a, b, left, right = b, a, right, left
                yield left.name.lower(), a.name, right.name.lower(), b.name
