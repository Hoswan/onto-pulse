"""Read-only Query Operator and direct Governed Metric execution engine.

Query Operators model live, parameterized read capabilities attached to a business
Object (e.g. `ServiceApp.search_logs`, `ServiceApp.query_metrics`,
`CodeRepository.search_code`) or domain-global read tools (`search_trace`), without
polluting the core object graph with artificial "Observation" classes.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError
from ontopulse.connectors.registry import build_connector
from ontopulse.core.auth import record_object
from ontopulse.core.privacy import clean_record
from ontopulse.core.security import decrypt_config
from ontopulse.models.enums import LifecycleStatus
from ontopulse.models.orm import (
    DataSource,
    GovernedMetric,
    GrantProfile,
    OntologyClass,
    OntologyQueryOperator,
)
from ontopulse.retrieval.federated_sql import execute_federated_sql
from ontopulse.retrieval.filters import (
    match_row_predicates,
    normalize_filters,
    split_remote_filters,
    validate_query_contract,
)

_PATH_PARAM_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_SQL_PLACEHOLDER_RE = re.compile(
    r"(?:\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}|:([A-Za-z_][A-Za-z0-9_]*))"
)


def operator_qualified_name(op: OntologyQueryOperator, bound_cls: OntologyClass | None) -> str:
    """Return canonical `<Object>.<operator>` when bound to an object, else `<operator>`."""
    if bound_cls is not None:
        return f"{bound_cls.name}.{op.name}"
    return op.name


def _sql_safe_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


def _denied_cols_for_grant(grant: GrantProfile | None) -> set[str]:
    if grant is None:
        return set()
    return {str(c).split(".")[-1].lower() for c in (grant.column_denylist or [])}


async def resolve_query_operator(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    operator_ref: str,
) -> tuple[OntologyQueryOperator | None, OntologyClass | None, list[str]]:
    """Resolve `ServiceApp.search_logs`, `search_logs`, or an alias to a published Query Operator."""
    ref = (operator_ref or "").strip()
    if not ref:
        return None, None, []

    ops = list(
        (
            await session.scalars(
                select(OntologyQueryOperator).where(
                    OntologyQueryOperator.namespace_id == namespace_id,
                    OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    if not ops:
        return None, None, []

    cls_ids = {op.bound_class_id for op in ops if op.bound_class_id is not None}
    cls_map: dict[uuid.UUID, OntologyClass] = {}
    if cls_ids:
        classes = list(
            (
                await session.scalars(select(OntologyClass).where(OntologyClass.id.in_(cls_ids)))
            ).all()
        )
        cls_map = {c.id: c for c in classes}

    available = [
        operator_qualified_name(op, cls_map.get(op.bound_class_id) if op.bound_class_id else None)
        for op in ops
    ]

    ref_low = ref.lower()
    if "." in ref_low:
        cls_part, op_part = ref_low.split(".", 1)
        for op in ops:
            bound = cls_map.get(op.bound_class_id) if op.bound_class_id else None
            if bound is None:
                continue
            cls_names = {bound.name.lower(), *[a.lower() for a in (bound.aliases or [])]}
            op_names = {op.name.lower(), *[a.lower() for a in (op.aliases or [])]}
            if cls_part in cls_names and op_part in op_names:
                return op, bound, available

    # Unqualified match on name, alias, or full qualified name
    for op in ops:
        bound = cls_map.get(op.bound_class_id) if op.bound_class_id else None
        qname = operator_qualified_name(op, bound).lower()
        op_names = {op.name.lower(), qname, *[a.lower() for a in (op.aliases or [])]}
        if ref_low in op_names:
            return op, bound, available

    return None, None, available


def _known_operator_params(op: OntologyQueryOperator) -> set[str]:
    known: set[str] = set()
    schema = dict(op.input_schema_json or {})
    props = schema.get("properties")
    if isinstance(props, dict):
        for k in props:
            known.add(str(k))
    qc = dict(op.query_contract_json or {})
    for req in qc.get("required_inputs") or []:
        known.add(str(req))
    for grp in qc.get("required_input_groups") or []:
        if isinstance(grp, dict):
            for f in grp.get("fields") or []:
                known.add(str(f))
    spec = dict(op.binding_spec_json or {})
    for pk in spec.get("param_map") or {}:
        known.add(str(pk))
    for pname in _PATH_PARAM_RE.findall(str(spec.get("path") or "")):
        known.add(pname)
    if spec.get("body_template") is not None:
        for tvar in _TEMPLATE_VAR_RE.findall(str(spec.get("body_template"))):
            known.add(tvar)
    for m in _SQL_PLACEHOLDER_RE.finditer(str(spec.get("sql_template") or "")):
        known.add(m.group(1) or m.group(2))
    for rf in spec.get("response_fields") or []:
        if isinstance(rf, dict) and rf.get("name"):
            known.add(str(rf["name"]))
    return known


def _build_operator_example(op: OntologyQueryOperator, bound_cls: OntologyClass | None) -> str:
    qname = operator_qualified_name(op, bound_cls)
    qc = dict(op.query_contract_json or {})
    flags: list[str] = []
    for req in qc.get("required_inputs") or []:
        flags.append(f"--{req} <val>")
    for grp in qc.get("required_input_groups") or []:
        if isinstance(grp, dict) and grp.get("fields"):
            first = str(grp["fields"][0])
            if f"--{first} <val>" not in flags:
                flags.append(f"--{first} <val>")
    if not flags:
        props = (op.input_schema_json or {}).get("properties")
        if isinstance(props, dict):
            for k in list(props.keys())[:2]:
                flags.append(f"--{k} <val>")
    suffix = (" " + " ".join(flags)) if flags else ""
    return f"ontopulse query operator {qname}{suffix} --limit 20 --compact"


async def describe_query_operator(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    operator_ref: str,
) -> dict[str, Any]:
    """Return L2 contract & schema description for a published read-only Query Operator."""
    op, bound_cls, available = await resolve_query_operator(session, namespace_id, operator_ref)
    if op is None:
        close = difflib.get_close_matches(operator_ref, available, n=3, cutoff=0.4)
        return {
            "found": False,
            "error": f"未找到已发布的只读查询算子：{operator_ref}",
            "available_operators": available[:25],
            "suggestion": (
                f"你是想查 {', '.join(close)} 吗？"
                if close
                else "请运行 `ontopulse schema discover` 查看可用算子。"
            ),
        }

    from ontopulse.retrieval.playbooks import get_wiki_pointers_for_target

    qname = operator_qualified_name(op, bound_cls)
    wiki_ptrs = await get_wiki_pointers_for_target(
        session,
        namespace_id,
        "operator",
        qname,
        aliases=[op.name, *(op.aliases or [])],
    )
    return {
        "found": True,
        "kind": "operator",
        "name": op.name,
        "qualified_name": qname,
        "display_name": op.display_name or op.name,
        "bound_object": bound_cls.name if bound_cls else None,
        "description": op.description,
        "domain_tag": op.domain_tag,
        "binding_kind": op.binding_kind,
        "input_schema": op.input_schema_json or {},
        "query_contract": op.query_contract_json or {},
        "aliases": op.aliases or [],
        "retire_at": op.retire_at.isoformat() if op.retire_at else None,
        "wiki": wiki_ptrs,
        "example_command": _build_operator_example(op, bound_cls),
    }


async def execute_query_operator(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    operator_ref: str,
    params: dict[str, Any] | None = None,
    *,
    fields: list[str] | None = None,
    limit: int = 50,
    offset: int = 0,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Execute a published read-only Query Operator (REST / MCP / SQL) with contract & error taxonomy."""
    t0 = time.monotonic()
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))

    op, bound_cls, available = await resolve_query_operator(session, namespace_id, operator_ref)
    if op is None:
        close = difflib.get_close_matches(operator_ref, available, n=3, cutoff=0.4)
        return {
            "ok": False,
            "error_code": ConnectorErrorCode.RESOURCE_NOT_FOUND.value,
            "error": f"未找到已发布的只读查询算子：{operator_ref}",
            "available_operators": available[:25],
            "suggestion": (
                f"你是想调用 `ontopulse query operator {close[0]}` 吗？"
                if close
                else "请运行 `ontopulse schema discover` 查看可用只读查询算子。"
            ),
        }

    qname = operator_qualified_name(op, bound_cls)
    record_object(bound_cls.name if bound_cls else qname)

    now = datetime.now(UTC)
    if op.retire_at and op.retire_at <= now:
        err = StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_RETIRED,
            error=f"只读查询算子「{qname}」已下线退场",
            detail=f"OntologyQueryOperator '{qname}' retired at {op.retire_at.isoformat()}",
            suggestion="请运行 `ontopulse schema discover` 查看替代查询算子。",
        )
        return {**err.to_dict(), "operator": qname, "retired": True}

    if bound_cls is not None and bound_cls.retire_at and bound_cls.retire_at <= now:
        err = StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_RETIRED,
            error=f"所属业务对象「{bound_cls.name}」已下线退场，算子「{qname}」不可用",
            detail=f"Bound class '{bound_cls.name}' retired at {bound_cls.retire_at.isoformat()}",
            suggestion="请运行 `ontopulse schema discover` 查看替代对象与算子。",
        )
        return {**err.to_dict(), "operator": qname, "retired": True}

    denied_cols = _denied_cols_for_grant(grant)

    predicates, norm_err = normalize_filters(params)
    if norm_err is not None:
        return {**norm_err.to_dict(), "operator": qname}

    # Validate unknown parameter names when schema/contract declares explicit parameters
    known_params = _known_operator_params(op)
    if known_params and predicates:
        known_low = {k.lower(): k for k in known_params}
        unknown = [p.field for p in predicates if p.field.lower() not in known_low]
        if unknown:
            hints: list[str] = []
            for uf in unknown[:3]:
                close_f = difflib.get_close_matches(uf, sorted(known_params), n=2, cutoff=0.5)
                hints.append(
                    f"`{uf}` → {', '.join(f'`{m}`' for m in close_f)}" if close_f else f"`{uf}`"
                )
            err = StructuredError(
                error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                error=f"只读查询算子「{qname}」不支持参数：{', '.join(unknown)}",
                detail=f"Unknown operator parameters {unknown}; declared parameters: {sorted(known_params)[:25]}",
                suggestion=(
                    f"请检查参数拼写（{'；'.join(hints)}），或运行 `ontopulse schema operator {qname}` 查看完整入参契约。"
                ),
            )
            return {
                **err.to_dict(),
                "operator": qname,
                "unknown_fields": unknown,
                "available_fields": sorted(known_params),
            }

    # Validate required_inputs & required_input_groups contract
    contract_err = validate_query_contract(qname, op.query_contract_json, predicates)
    if contract_err is not None:
        d = contract_err.to_dict()
        base_sug = str(d.get("suggestion") or "").replace(
            f"ontopulse query {qname}", f"ontopulse query operator {qname}"
        )
        ex_cmd = _build_operator_example(op, bound_cls)
        if ex_cmd not in base_sug:
            base_sug = f"{base_sug} 示例：`{ex_cmd}`".strip()
        d["suggestion"] = base_sug
        return {**d, "operator": qname, "query_contract": op.query_contract_json or {}}

    spec = dict(op.binding_spec_json or {})
    binding_kind = (op.binding_kind or "rest_api").lower()

    # Execution Path 1: REST API (GET / POST declarative read-only query)
    if binding_kind == "rest_api":
        if op.data_source_id is None:
            return {
                "ok": False,
                "operator": qname,
                "error_code": ConnectorErrorCode.RESOURCE_NOT_FOUND.value,
                "error": f"算子「{qname}」未绑定数据源",
            }
        src = await session.get(DataSource, op.data_source_id)
        if src is None:
            return {
                "ok": False,
                "operator": qname,
                "error_code": ConnectorErrorCode.RESOURCE_NOT_FOUND.value,
                "error": f"算子「{qname}」绑定的数据源不存在",
            }
        connector = build_connector(
            src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
        )
        method = str(spec.get("method") or "GET").upper()
        ep_path = str(spec.get("path") or "/")
        param_map = spec.get("param_map") if isinstance(spec.get("param_map"), dict) else None
        remote_params, post_preds, pushed_labels, post_labels = split_remote_filters(
            predicates, param_map
        )
        # Path parameter substitution
        path_params: dict[str, Any] = {}
        for pname in _PATH_PARAM_RE.findall(ep_path):
            if pname in remote_params:
                path_params[pname] = remote_params.pop(pname)
            else:
                match_p = next((p for p in predicates if p.field == pname and p.op == "eq"), None)
                if match_p is not None:
                    path_params[pname] = match_p.value
                else:
                    err = StructuredError(
                        error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT,
                        error=f"调用算子「{qname}」缺少路径参数 `{pname}`",
                        detail=f"Endpoint path '{ep_path}' requires parameter '{pname}'",
                        suggestion=f"请补充 `--{pname} <值>` 后重试。",
                    )
                    return {**err.to_dict(), "operator": qname}
        resolved_path = _PATH_PARAM_RE.sub(lambda m: str(path_params[m.group(1)]), ep_path)

        probe_action = "call_post_query" if method == "POST" else "call_get"
        probe_payload: dict[str, Any] = {
            "path": resolved_path,
            "params": remote_params,
            "items_path": str(spec.get("items_path") or ""),
        }
        if spec.get("body_template") is not None:
            probe_payload["body_template"] = spec["body_template"]

        probe_res = await asyncio.to_thread(connector.probe, probe_action, probe_payload)
        if not probe_res.ok:
            if probe_res.error_info:
                return {
                    **probe_res.error_info,
                    "operator": qname,
                    "bound_object": bound_cls.name if bound_cls else None,
                }
            return {
                "ok": False,
                "operator": qname,
                "error_code": ConnectorErrorCode.INTERNAL_ERROR.value,
                "error": probe_res.summary,
            }

        raw_data = probe_res.data
        rows: list[Any] = (
            raw_data
            if isinstance(raw_data, list)
            else ([raw_data] if isinstance(raw_data, dict) else [{"value": raw_data}])
        )
        if post_preds:
            rows = [r for r in rows if isinstance(r, dict) and match_row_predicates(r, post_preds)]
        cleaned_rows = [
            {
                k: v
                for k, v in r.items()
                if k.lower() not in denied_cols and (not fields or k in fields)
            }
            if isinstance(r, dict)
            else {"value": r}
            for r in clean_record(rows[offset : offset + limit], denied_cols)
        ]
        return {
            "ok": True,
            "operator": qname,
            "bound_object": bound_cls.name if bound_cls else None,
            "binding_kind": binding_kind,
            "rows": cleaned_rows,
            "row_count": len(cleaned_rows),
            "has_more": len(rows) > offset + limit,
            "next_offset": offset + limit if len(rows) > offset + limit else None,
            "pushdown_filters": pushed_labels,
            "post_filters": post_labels,
            "source_ids": [str(src.id)],
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    # Execution Path 2: External MCP Read-Only Tool
    if binding_kind == "mcp_tool":
        if op.data_source_id is None:
            return {
                "ok": False,
                "operator": qname,
                "error_code": ConnectorErrorCode.RESOURCE_NOT_FOUND.value,
                "error": f"算子「{qname}」未绑定 MCP 数据源",
            }
        src = await session.get(DataSource, op.data_source_id)
        if src is None:
            return {
                "ok": False,
                "operator": qname,
                "error_code": ConnectorErrorCode.RESOURCE_NOT_FOUND.value,
                "error": f"算子「{qname}」绑定的 MCP 数据源不存在",
            }
        tool_name = str(spec.get("tool_name") or op.name)
        connector = build_connector(
            src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
        )
        param_map = spec.get("param_map") if isinstance(spec.get("param_map"), dict) else None
        remote_params, post_preds, pushed_labels, post_labels = split_remote_filters(
            predicates, param_map
        )
        probe_res = await asyncio.to_thread(
            connector.probe,
            "call_tool",
            {"tool_name": tool_name, "arguments": remote_params},
        )
        if not probe_res.ok:
            if probe_res.error_info:
                return {
                    **probe_res.error_info,
                    "operator": qname,
                    "bound_object": bound_cls.name if bound_cls else None,
                }
            return {"ok": False, "operator": qname, "error": probe_res.summary}

        raw_data = probe_res.data
        rows = (
            raw_data
            if isinstance(raw_data, list)
            else ([raw_data] if isinstance(raw_data, dict) else [{"value": raw_data}])
        )
        if post_preds:
            rows = [r for r in rows if isinstance(r, dict) and match_row_predicates(r, post_preds)]
        cleaned_rows = [
            {
                k: v
                for k, v in r.items()
                if k.lower() not in denied_cols and (not fields or k in fields)
            }
            if isinstance(r, dict)
            else {"value": r}
            for r in clean_record(rows[offset : offset + limit], denied_cols)
        ]
        return {
            "ok": True,
            "operator": qname,
            "bound_object": bound_cls.name if bound_cls else None,
            "binding_kind": binding_kind,
            "rows": cleaned_rows,
            "row_count": len(cleaned_rows),
            "has_more": len(rows) > offset + limit,
            "next_offset": offset + limit if len(rows) > offset + limit else None,
            "pushdown_filters": pushed_labels,
            "post_filters": post_labels,
            "source_ids": [str(src.id)],
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    # Execution Path 3: Parameterized Read-Only SQL Template (through SQLGlot AST firewall)
    if binding_kind == "sql":
        sql_tpl = str(spec.get("sql_template") or "").strip()
        if not sql_tpl:
            return {
                "ok": False,
                "operator": qname,
                "error_code": ConnectorErrorCode.INVALID_FILTER_OPERATOR.value,
                "error": f"SQL 算子「{qname}」缺少 sql_template",
            }
        flat_vals = {p.field: p.value for p in predicates if p.op == "eq"}

        def _replace_sql_param(m: re.Match[str]) -> str:
            key = m.group(1) or m.group(2)
            return _sql_safe_literal(flat_vals.get(key))

        rendered_sql = _SQL_PLACEHOLDER_RE.sub(_replace_sql_param, sql_tpl)
        sql_res = await execute_federated_sql(
            session,
            namespace_id,
            rendered_sql,
            max_rows=limit + 1,
            page_offset=offset,
            grant=grant,
        )
        if not sql_res.get("ok"):
            return {
                "ok": False,
                "operator": qname,
                "binding_kind": binding_kind,
                "error_code": sql_res.get("error_code") or ConnectorErrorCode.INTERNAL_ERROR.value,
                "error": sql_res.get("error") or "SQL 算子执行失败",
            }
        page = sql_res.get("rows") or []
        rows = [
            {
                k: v
                for k, v in row.items()
                if k.lower() not in denied_cols and (not fields or k in fields)
            }
            for row in page[:limit]
        ]
        return {
            "ok": True,
            "operator": qname,
            "bound_object": bound_cls.name if bound_cls else None,
            "binding_kind": binding_kind,
            "rows": rows,
            "row_count": len(rows),
            "has_more": len(page) > limit,
            "next_offset": offset + limit if len(page) > limit else None,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    return {
        "ok": False,
        "operator": qname,
        "error_code": ConnectorErrorCode.INVALID_FILTER_OPERATOR.value,
        "error": f"暂不支持的算子绑定类型：{binding_kind}",
    }


async def execute_governed_metric(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    metric_name: str,
    params: dict[str, Any] | None = None,
    *,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Execute a published first-class GovernedMetric directly by name (or synonym)."""
    t0 = time.monotonic()
    target_low = (metric_name or "").strip().lower()
    metrics = list(
        (
            await session.scalars(
                select(GovernedMetric).where(
                    GovernedMetric.namespace_id == namespace_id,
                    GovernedMetric.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    matched = next(
        (
            m
            for m in metrics
            if m.name.lower() == target_low
            or any(str(s).lower() == target_low for s in (m.synonyms or []))
        ),
        None,
    )
    if matched is None:
        avail = [m.name for m in metrics]
        return {
            "ok": False,
            "error_code": ConnectorErrorCode.RESOURCE_NOT_FOUND.value,
            "error": f"未找到已发布的治理指标：{metric_name}",
            "available_metrics": avail[:25],
            "suggestion": "请运行 `ontopulse schema discover` 查看已发布指标列表。",
        }

    sql = matched.sql_expression
    if params:
        param_specs = dict(matched.parameters or {})
        clauses: list[str] = []
        for k, v in params.items():
            if v is None:
                continue
            col = (
                str(param_specs.get(k, {}).get("column") or k)
                if isinstance(param_specs.get(k), dict)
                else k
            )
            if re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", col):
                clauses.append(f"{col} = {_sql_safe_literal(v)}")
        if clauses and " where " not in sql.lower():
            sql = f"{sql} WHERE {' AND '.join(clauses)}"

    res = await execute_federated_sql(
        session,
        namespace_id,
        sql,
        max_rows=50,
        grant=grant,
    )
    if not res.get("ok"):
        return {
            "ok": False,
            "metric": matched.name,
            "error_code": res.get("error_code") or ConnectorErrorCode.INTERNAL_ERROR.value,
            "error": res.get("error") or "指标计算失败",
        }
    rows = res.get("rows") or []
    scalar_val = (
        next(iter(rows[0].values()), None)
        if len(rows) == 1 and isinstance(rows[0], dict) and len(rows[0]) == 1
        else None
    )
    return {
        "ok": True,
        "metric": matched.name,
        "description": matched.description,
        "unit": matched.unit,
        "value": scalar_val,
        "rows": rows,
        "row_count": len(rows),
        "latency_ms": int((time.monotonic() - t0) * 1000),
    }
