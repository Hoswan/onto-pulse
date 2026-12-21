"""Unified filter operator engine and Observation query-contract validator."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

SUPPORTED_OPERATORS = frozenset(
    {"eq", "ne", "in", "contains", "starts_with", "like", "gt", "gte", "lt", "lte", "is_null"}
)
_SAFE_FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(slots=True)
class FilterPredicate:
    field: str
    op: str
    value: Any


def _sql_lit(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, (int, float)):
        return str(val)
    escaped = str(val).replace("'", "''")
    return f"'{escaped}'"


def normalize_filters(raw_filters: dict[str, Any] | None) -> tuple[list[FilterPredicate], StructuredError | None]:
    """Parse flexible filter dicts into typed FilterPredicates.

    Supported forms:
      - {"status": "ACTIVE"}                          -> eq
      - {"status": ["ACTIVE", "TRIAL"]}               -> in
      - {"latency_ms": {"gt": 5000}}                  -> gt
      - {"timestamp": {"gte": "t1", "lte": "t2"}}     -> gte + lte
      - {"message:contains": "timeout"}               -> contains (CLI-friendly suffix)
      - {"deleted_at:is_null": True}                  -> is_null
    """
    predicates: list[FilterPredicate] = []
    for raw_key, raw_val in (raw_filters or {}).items():
        key_str = str(raw_key).strip()
        if ":" in key_str:
            field, op = key_str.split(":", 1)
            field, op = field.strip(), op.strip().lower()
            if not _SAFE_FIELD_RE.match(field):
                return [], StructuredError(
                    error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                    error=f"非法过滤属性名：{field}",
                    detail=f"Invalid field identifier '{field}' in filter '{key_str}'",
                    suggestion="过滤字段名仅允许字母、数字与下划线，且须属于该业务对象已发布属性。",
                )
            if op not in SUPPORTED_OPERATORS:
                return [], StructuredError(
                    error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                    error=f"不支持的过滤算子：{op}",
                    detail=f"Operator '{op}' is not in {sorted(SUPPORTED_OPERATORS)}",
                    suggestion=f"请使用支持的算子：{', '.join(sorted(SUPPORTED_OPERATORS))}。",
                )
            if op == "in" and not isinstance(raw_val, list):
                raw_val = [x.strip() for x in str(raw_val).split(",") if x.strip()]
            predicates.append(FilterPredicate(field=field, op=op, value=raw_val))
            continue

        if not _SAFE_FIELD_RE.match(key_str):
            return [], StructuredError(
                error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                error=f"非法过滤属性名：{key_str}",
                detail=f"Invalid field identifier '{key_str}'",
                suggestion="过滤字段名仅允许字母、数字与下划线。",
            )
        if isinstance(raw_val, dict):
            if not raw_val:
                return [], StructuredError(
                    error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                    error=f"字段「{key_str}」的过滤条件为空",
                    detail=f"Empty operator object for field '{key_str}'",
                    suggestion=f"请指定至少一个算子：{', '.join(sorted(SUPPORTED_OPERATORS))}。",
                )
            for op_key, op_val in raw_val.items():
                op = str(op_key).strip().lower()
                if op not in SUPPORTED_OPERATORS:
                    return [], StructuredError(
                        error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                        error=f"不支持的过滤算子：{op}",
                        detail=f"Operator '{op}' on field '{key_str}' is not supported",
                        suggestion=f"请使用支持的算子：{', '.join(sorted(SUPPORTED_OPERATORS))}。",
                    )
                if op == "in" and not isinstance(op_val, list):
                    op_val = [op_val]
                predicates.append(FilterPredicate(field=key_str, op=op, value=op_val))
        elif isinstance(raw_val, list):
            predicates.append(FilterPredicate(field=key_str, op="in", value=raw_val))
        else:
            predicates.append(FilterPredicate(field=key_str, op="eq", value=raw_val))
    return predicates, None


def validate_query_contract(
    class_name: str,
    contract: dict[str, Any] | None,
    predicates: list[FilterPredicate],
) -> StructuredError | None:
    """Enforce required_inputs and required_input_groups (any_of / exactly_one_of / at_most_one_of)."""
    if not contract:
        return None
    present = {p.field for p in predicates if p.value not in (None, "", [])}

    # 1. Flat required_inputs
    req_inputs = [str(f) for f in (contract.get("required_inputs") or []) if str(f).strip()]
    missing = [f for f in req_inputs if f not in present]
    if missing:
        return StructuredError(
            error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT,
            error=f"查询「{class_name}」缺少必填参数：{', '.join(missing)}",
            detail=f"required_inputs={req_inputs}, provided={sorted(present)}",
            suggestion=(
                f"请补充必填参数（例如 `ontopulse query {class_name} "
                + " ".join(f"--{f} <value>" for f in missing)
                + "`），或先执行 `ontopulse schema show "
                + class_name
                + "` 查看完整查询契约。"
            ),
        )

    # 2. Grouped constraints: any_of / exactly_one_of / at_most_one_of
    for grp in contract.get("required_input_groups") or []:
        if not isinstance(grp, dict):
            continue
        mode = str(grp.get("mode") or "any_of").lower()
        fields = [str(f) for f in (grp.get("fields") or []) if str(f).strip()]
        if not fields:
            continue
        matched = [f for f in fields if f in present]
        if mode == "any_of" and len(matched) == 0:
            return StructuredError(
                error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT,
                error=f"查询「{class_name}」至少需要提供以下参数之一：{', '.join(fields)}",
                detail=f"group_mode=any_of fields={fields} provided={sorted(present)}",
                suggestion=f"请至少指定 {', '.join(f'--{f}' for f in fields)} 中的一个参数。",
            )
        if mode == "exactly_one_of" and len(matched) != 1:
            return StructuredError(
                error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT,
                error=f"查询「{class_name}」必须且只能提供以下参数中的一个：{', '.join(fields)}",
                detail=f"group_mode=exactly_one_of fields={fields} matched={matched}",
                suggestion=f"请在 {', '.join(fields)} 中恰好选择一个参数传入。",
            )
        if mode == "at_most_one_of" and len(matched) > 1:
            return StructuredError(
                error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT,
                error=f"查询「{class_name}」中以下参数互斥，最多提供一个：{', '.join(fields)}",
                detail=f"group_mode=at_most_one_of fields={fields} matched={matched}",
                suggestion=f"请仅保留 {', '.join(matched)} 中的一个参数。",
            )
    return None


def compile_sql_predicates(predicates: list[FilterPredicate]) -> list[str]:
    """Compile normalized predicates into safe SQL WHERE clauses."""
    clauses: list[str] = []
    for p in predicates:
        col = p.field
        if p.op == "eq":
            clauses.append(f"{col} = {_sql_lit(p.value)}")
        elif p.op == "ne":
            clauses.append(f"{col} <> {_sql_lit(p.value)}")
        elif p.op == "in":
            vals = p.value if isinstance(p.value, list) else [p.value]
            if not vals:
                clauses.append("1 = 0")
            else:
                clauses.append(f"{col} IN ({', '.join(_sql_lit(v) for v in vals)})")
        elif p.op == "contains":
            escaped = (
                str(p.value)
                .replace("\\", "\\\\")
                .replace("'", "''")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            clauses.append(
                f"LOWER(CAST({col} AS VARCHAR)) LIKE LOWER('%{escaped}%') ESCAPE '\\'"
            )
        elif p.op == "starts_with":
            escaped = (
                str(p.value)
                .replace("\\", "\\\\")
                .replace("'", "''")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            clauses.append(
                f"LOWER(CAST({col} AS VARCHAR)) LIKE LOWER('{escaped}%') ESCAPE '\\'"
            )
        elif p.op == "like":
            escaped = str(p.value).replace("'", "''")
            clauses.append(f"CAST({col} AS VARCHAR) LIKE '{escaped}'")
        elif p.op == "gt":
            clauses.append(f"{col} > {_sql_lit(p.value)}")
        elif p.op == "gte":
            clauses.append(f"{col} >= {_sql_lit(p.value)}")
        elif p.op == "lt":
            clauses.append(f"{col} < {_sql_lit(p.value)}")
        elif p.op == "lte":
            clauses.append(f"{col} <= {_sql_lit(p.value)}")
        elif p.op == "is_null":
            want_null = str(p.value).lower() not in ("false", "0", "no") if not isinstance(p.value, bool) else p.value
            clauses.append(f"{col} IS NULL" if want_null else f"{col} IS NOT NULL")
    return clauses


def _compare_values(left: Any, right: Any) -> int | None:
    if left is None or right is None:
        return None
    try:
        dl = Decimal(str(left))
        dr = Decimal(str(right))
        return -1 if dl < dr else (1 if dl > dr else 0)
    except (InvalidOperation, ValueError):
        sl, sr = str(left), str(right)
        return -1 if sl < sr else (1 if sl > sr else 0)


def match_row_predicates(row: dict[str, Any], predicates: list[FilterPredicate]) -> bool:
    """Evaluate normalized FilterPredicates in memory (used for non-pushed-down remote filters)."""
    for p in predicates:
        val = row.get(p.field)
        if p.op == "is_null":
            want_null = str(p.value).lower() not in ("false", "0", "no") if not isinstance(p.value, bool) else p.value
            if (val is None) != want_null:
                return False
            continue
        if p.op == "eq":
            if str(val) != str(p.value):
                return False
        elif p.op == "ne":
            if str(val) == str(p.value):
                return False
        elif p.op == "in":
            vals = p.value if isinstance(p.value, list) else [p.value]
            if str(val) not in {str(x) for x in vals}:
                return False
        elif p.op == "contains":
            if val is None or str(p.value).lower() not in str(val).lower():
                return False
        elif p.op == "starts_with":
            if val is None or not str(val).lower().startswith(str(p.value).lower()):
                return False
        elif p.op == "like":
            if val is None:
                return False
            glob_pat = str(p.value).replace("%", "*").replace("_", "?")
            if not fnmatch.fnmatchcase(str(val).lower(), glob_pat.lower()):
                return False
        elif p.op in ("gt", "gte", "lt", "lte"):
            cmp = _compare_values(val, p.value)
            if cmp is None:
                return False
            if p.op == "gt" and not (cmp > 0):
                return False
            if p.op == "gte" and not (cmp >= 0):
                return False
            if p.op == "lt" and not (cmp < 0):
                return False
            if p.op == "lte" and not (cmp <= 0):
                return False
    return True


def split_remote_filters(
    predicates: list[FilterPredicate],
    param_map: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[FilterPredicate], list[str], list[str]]:
    """Split predicates into remote query/body parameters and residual in-memory post-filters.

    `param_map` optionally maps `<field>` or `<field>:<op>` -> remote parameter name
    (e.g. `{"timestamp:gte": "start_time", "timestamp:lte": "end_time", "message:contains": "keyword"}`).
    """
    pmap = {str(k): str(v) for k, v in (param_map or {}).items()}
    remote_params: dict[str, Any] = {}
    post_preds: list[FilterPredicate] = []
    pushed_labels: list[str] = []
    post_labels: list[str] = []

    for p in predicates:
        key_op = f"{p.field}:{p.op}"
        if key_op in pmap:
            remote_params[pmap[key_op]] = p.value
            pushed_labels.append(key_op)
        elif p.op == "eq":
            remote_params[pmap.get(p.field, p.field)] = p.value
            pushed_labels.append(key_op)
            # Keep eq in post-filter too only if remote ignored it? No, trust pushdown for eq unless needed;
            # actually keeping post_preds for non-eq ensures exactness even if upstream approximates.
        elif p.op in ("gte", "gt") and p.field in ("timestamp", "time", "created_at", "occurred_at"):
            remote_params[pmap.get(key_op, "start_time")] = p.value
            pushed_labels.append(key_op)
            post_preds.append(p)
            post_labels.append(key_op)
        elif p.op in ("lte", "lt") and p.field in ("timestamp", "time", "created_at", "occurred_at"):
            remote_params[pmap.get(key_op, "end_time")] = p.value
            pushed_labels.append(key_op)
            post_preds.append(p)
            post_labels.append(key_op)
        elif p.op == "contains" and p.field in ("message", "content", "log", "text", "keyword"):
            remote_params[pmap.get(key_op, "keyword")] = p.value
            pushed_labels.append(key_op)
            post_preds.append(p)
            post_labels.append(key_op)
        else:
            post_preds.append(p)
            post_labels.append(key_op)
    return remote_params, post_preds, pushed_labels, post_labels
