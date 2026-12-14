"""Protocol-Transparent Consumer Layer: L0 Catalog, L1 Entity Show, Object Query, Action Execution, and Multi-Protocol Experience Fast-Path (/resolve)."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.connectors.registry import build_connector
from ontopulse.core.llm import get_llm_client
from ontopulse.core.privacy import clean_record
from ontopulse.core.security import decrypt_config
from ontopulse.models.enums import (
    GroundingLinkType,
    GroundingTargetKind,
    LifecycleStatus,
    RecipeTrustStatus,
)
from ontopulse.models.orm import (
    BusinessRule,
    DataSource,
    DocumentChunk,
    ExecutionRecipe,
    GovernedMetric,
    GrantProfile,
    GroundingLink,
    OntologyAction,
    OntologyClass,
    OntologyRelation,
    PhysicalAsset,
)
from ontopulse.retrieval.engine import (
    _GENERIC_QUERY_STOPWORDS,
    _cosine_sim,
    _format_rows_summary,
    _tokenize,
    search_ontology,
    traverse_ontology,
)
from ontopulse.retrieval.federated_sql import execute_federated_sql

_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)\s*\}\}")
_PATH_PARAM_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def _sql_literal(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    escaped = str(val).replace("'", "''")
    return f"'{escaped}'"


def _resolve_template_str(raw: str, step_outputs: dict[str, Any], params: dict[str, Any]) -> str:
    def _repl(match: re.Match[str]) -> str:
        src_key, field = match.group(1), match.group(2)
        if src_key == "params" and field in params:
            return str(params[field])
        out = step_outputs.get(src_key)
        if isinstance(out, list) and len(out) == 1 and isinstance(out[0], dict) and field in out[0]:
            return str(out[0][field])
        if isinstance(out, dict) and field in out:
            return str(out[field])
        raise ValueError("引用字段必须有且仅有一行")

    return _TEMPLATE_VAR_RE.sub(_repl, raw)


def _resolve_template_obj(obj: Any, step_outputs: dict[str, Any], params: dict[str, Any]) -> Any:
    if isinstance(obj, str):
        return _resolve_template_str(obj, step_outputs, params)
    if isinstance(obj, dict):
        return {k: _resolve_template_obj(v, step_outputs, params) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_template_obj(v, step_outputs, params) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# L0: Compact Business Catalog (Zero Storage / Protocol Leakage)
# ---------------------------------------------------------------------------


async def discover_catalog(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    domain_tag: str | None = None,
) -> dict[str, Any]:
    """L0 progressive discovery: compact list of published business objects, metrics, and actions."""
    stmt = select(OntologyClass).where(
        OntologyClass.namespace_id == namespace_id,
        OntologyClass.status == LifecycleStatus.PUBLISHED,
    )
    if domain_tag:
        stmt = stmt.where(OntologyClass.domain_tag == domain_tag)
    classes = list(
        (
            await session.scalars(
                stmt.order_by(OntologyClass.is_mapped.desc(), OntologyClass.name.asc())
            )
        ).all()
    )

    # Deduplicate unmapped core template classes by name to keep L0 ultra-clean
    seen_names: set[str] = set()
    objects_out: list[dict[str, Any]] = []
    domains: set[str] = set()
    active = set(
        (
            await session.scalars(
                select(GroundingLink.target_id)
                .join(PhysicalAsset, PhysicalAsset.id == GroundingLink.asset_id)
                .where(
                    GroundingLink.namespace_id == namespace_id,
                    PhysicalAsset.namespace_id == namespace_id,
                    PhysicalAsset.is_active.is_(True),
                    GroundingLink.status == "published",
                    GroundingLink.target_kind == "class",
                    GroundingLink.link_type.in_(["r2rml_table", "api_endpoint", "mcp_tool"]),
                )
            )
        ).all()
    )
    for c in classes:
        key = c.name.lower()
        if not c.is_mapped and key in seen_names:
            continue
        seen_names.add(key)
        if c.domain_tag:
            domains.add(c.domain_tag)
        objects_out.append(
            {
                "name": c.name,
                "display_name": c.display_name or c.name,
                "domain": c.domain_tag,
                "summary": "" if "`" in (c.description or "") else (c.description or "")[:60],
                "queryable": bool(c.is_mapped and c.id in active),
            }
        )

    metrics = list(
        (
            await session.scalars(
                select(GovernedMetric)
                .where(
                    GovernedMetric.namespace_id == namespace_id,
                    GovernedMetric.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(GovernedMetric.name.asc())
            )
        ).all()
    )
    actions = list(
        (
            await session.scalars(
                select(OntologyAction)
                .where(
                    OntologyAction.namespace_id == namespace_id,
                    OntologyAction.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(OntologyAction.name.asc())
            )
        ).all()
    )
    verified_recipes = list(
        (
            await session.scalars(
                select(ExecutionRecipe).where(
                    ExecutionRecipe.namespace_id == namespace_id,
                    ExecutionRecipe.trust_status == RecipeTrustStatus.VERIFIED,
                )
            )
        ).all()
    )

    return {
        "domains": sorted(domains),
        "objects": objects_out,
        "metrics": [
            {
                "name": m.name,
                "synonyms": m.synonyms or [],
                "unit": m.unit,
                "summary": (m.description or "")[:120],
            }
            for m in metrics
        ],
        "actions": [
            {
                "name": a.name,
                "display_name": a.display_name or a.name,
                "summary": (a.description or "")[:120],
                "requires_confirmation": a.requires_confirmation,
            }
            for a in actions
        ],
        "verified_experiences_count": len(verified_recipes),
    }


# ---------------------------------------------------------------------------
# L1: Unified Show (Class + Direct Relations, Metric, or Action)
# ---------------------------------------------------------------------------


async def show_schema_entity(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    name: str,
    hops: int = 1,
    include_groundings: bool = False,
) -> dict[str, Any]:
    """L1 progressive inspection: show a Class (with properties, rules & relations), Metric, or Action."""
    target_low = name.strip().lower()

    # 1. Try Published OntologyClass
    classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(
                    OntologyClass.namespace_id == namespace_id,
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(OntologyClass.properties))
            )
        ).all()
    )
    cls = next(
        (
            c
            for c in sorted(classes, key=lambda x: (not x.is_mapped, x.name))
            if c.name.lower() == target_low
            or (c.display_name and c.display_name.lower() == target_low)
            or target_low in [s.lower() for s in (c.synonyms or [])]
        ),
        None,
    )
    if cls is not None:
        trav = await traverse_ontology(
            session, namespace_id, cls.name, max_hops=max(1, min(hops, 3))
        )
        rules = list(
            (
                await session.scalars(
                    select(BusinessRule).where(
                        BusinessRule.namespace_id == namespace_id,
                        BusinessRule.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        cls_actions = list(
            (
                await session.scalars(
                    select(OntologyAction).where(
                        OntologyAction.namespace_id == namespace_id,
                        OntologyAction.target_class_id == cls.id,
                        OntologyAction.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        result: dict[str, Any] = {
            "found": True,
            "kind": "object",
            "name": cls.name,
            "display_name": cls.display_name or cls.name,
            "domain": cls.domain_tag,
            "description": cls.description,
            "synonyms": cls.synonyms or [],
            "queryable": bool(
                cls.is_mapped
                and await session.scalar(
                    select(GroundingLink.id)
                    .join(PhysicalAsset, GroundingLink.asset_id == PhysicalAsset.id)
                    .where(
                        GroundingLink.target_id == cls.id,
                        GroundingLink.status == "published",
                        PhysicalAsset.is_active.is_(True),
                        PhysicalAsset.namespace_id == namespace_id,
                        GroundingLink.link_type.in_(["r2rml_table", "api_endpoint", "mcp_tool"]),
                    )
                    .limit(1)
                )
            ),
            "properties": [
                {
                    "name": p.name,
                    "type": p.xsd_type,
                    "description": p.description,
                    "enum_values": p.enum_values or {},
                    "sensitive": bool(p.is_pii),
                }
                for p in cls.properties
            ],
            "relations": [
                {
                    "name": e["name"],
                    "source": e["source"],
                    "target": e["target"],
                    "cardinality": e["cardinality"],
                    "direction": e["direction_from_cursor"],
                }
                for e in trav.get("edges", [])
            ],
            "rules": [
                {"name": r.name, "type": r.rule_type, "description": r.description}
                for r in rules
                if cls.name.lower() in (r.description or "").lower()
                or cls.name.lower() in (r.name or "").lower()
            ],
            "actions": [
                {
                    "name": a.name,
                    "display_name": a.display_name or a.name,
                    "input_schema": a.input_schema_json,
                }
                for a in cls_actions
            ],
        }
        if include_groundings:
            g_links = list(
                (
                    await session.scalars(
                        select(GroundingLink).where(
                            GroundingLink.namespace_id == namespace_id,
                            GroundingLink.target_kind == GroundingTargetKind.CLASS,
                            GroundingLink.target_id == cls.id,
                            GroundingLink.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            result["groundings"] = [
                {"link_type": g.link_type, "mapping_spec": g.mapping_spec} for g in g_links
            ]
        return result

    # 2. Try Published GovernedMetric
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
    metric = next(
        (
            m
            for m in metrics
            if m.name.lower() == target_low or target_low in [s.lower() for s in (m.synonyms or [])]
        ),
        None,
    )
    if metric is not None:
        out: dict[str, Any] = {
            "found": True,
            "kind": "metric",
            "name": metric.name,
            "synonyms": metric.synonyms or [],
            "unit": metric.unit,
            "time_grain": metric.time_grain,
            "description": metric.description,
        }
        if include_groundings:
            out["sql_expression"] = metric.sql_expression
        return out

    # 3. Try Published OntologyAction
    action = await session.scalar(
        select(OntologyAction).where(
            OntologyAction.namespace_id == namespace_id,
            OntologyAction.status == LifecycleStatus.PUBLISHED,
            OntologyAction.name == name,
        )
    )
    if action is not None:
        return {
            "found": True,
            "kind": "action",
            "name": action.name,
            "display_name": action.display_name or action.name,
            "description": action.description,
            "input_schema": action.input_schema_json,
            "requires_confirmation": action.requires_confirmation,
        }

    return {
        "found": False,
        "name": name,
        "message": f"未找到名为「{name}」的已发布业务对象、指标或动作",
    }


# ---------------------------------------------------------------------------
# L2: Protocol-Transparent Object Query (`op query <Class> --attr val`)
# ---------------------------------------------------------------------------


async def query_ontology_object(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    class_name: str,
    filters: dict[str, Any] | None = None,
    fields: list[str] | None = None,
    offset: int = 0,
    limit: int = 20,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Query a published OntologyClass transparently across DB, REST API, or External MCP."""
    t0 = time.monotonic()
    filters = dict(filters or {})
    limit = max(1, min(int(limit), 200))
    if not 0 <= offset <= 10000000:
        return {"ok": False, "error": "分页偏移超出范围"}
    target_low = class_name.strip().lower()

    classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(
                    OntologyClass.namespace_id == namespace_id,
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(OntologyClass.properties))
            )
        ).all()
    )
    cls = next(
        (
            c
            for c in sorted(classes, key=lambda x: (not x.is_mapped, x.name))
            if c.name.lower() == target_low
            or (c.display_name and c.display_name.lower() == target_low)
            or target_low in [s.lower() for s in (c.synonyms or [])]
        ),
        None,
    )
    if cls is None:
        return {"ok": False, "error": f"未找到已发布业务对象：{class_name}"}
    if not cls.is_mapped:
        return {"ok": False, "error": f"业务对象「{cls.name}」尚未映射可查询数据源"}

    g_links = list(
        (
            await session.scalars(
                select(GroundingLink).where(
                    GroundingLink.namespace_id == namespace_id,
                    GroundingLink.target_kind == GroundingTargetKind.CLASS,
                    GroundingLink.target_id == cls.id,
                    GroundingLink.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    asset_ids = [g.asset_id for g in g_links]
    assets_map = (
        {
            a.id: a
            for a in (
                await session.scalars(select(PhysicalAsset).where(PhysicalAsset.id.in_(asset_ids)))
            ).all()
        }
        if asset_ids
        else {}
    )

    g_links = [
        g
        for g in g_links
        if (a := assets_map.get(g.asset_id)) and a.is_active and a.namespace_id == namespace_id
    ]
    if not g_links:
        return {"ok": False, "error": "该对象的来源已下线，需重新映射", "incomplete": True}
    pii_cols = {p.name.lower() for p in cls.properties if p.is_pii}
    denied_cols = set(pii_cols)
    if grant and grant.column_denylist:
        for col in grant.column_denylist:
            denied_cols.add(col.lower().split(".")[-1])

    # Path 1: Structured R2RML Table (PostgreSQL / MySQL / DuckDB / SQLite)
    tbl_link = next((g for g in g_links if g.link_type == GroundingLinkType.R2RML_TABLE), None)
    if tbl_link and (tbl_link.mapping_spec or {}).get("table"):
        table_name = str(tbl_link.mapping_spec["table"])
        if not _SAFE_IDENT_RE.match(table_name):
            return {"ok": False, "error": f"不合法的物理表映射标识：{table_name}"}

        all_props = [p.name for p in cls.properties if _SAFE_IDENT_RE.match(p.name)]
        requested = [f for f in (fields or all_props) if _SAFE_IDENT_RE.match(f)]
        if (
            set(requested) - set(all_props)
            or set(filters) - set(all_props)
            or (fields and len(requested) != len(fields))
        ):
            return {"ok": False, "error": "字段不属于该业务对象"}
        redacted: list[str] = []
        safe_proj: list[str] = []
        for col in requested:
            if col.lower() in denied_cols:
                redacted.append(col)
            else:
                safe_proj.append(col)

        if not safe_proj:
            return {"ok": False, "error": "无可查询的非敏感字段"}

        where_clauses: list[str] = []
        for k, v in filters.items():
            if not _SAFE_IDENT_RE.match(k):
                return {"ok": False, "error": f"非法过滤属性名：{k}"}
            if k.lower() in denied_cols:
                return {
                    "ok": False,
                    "blocked_by_firewall": True,
                    "error": f"禁止按敏感字段「{k}」过滤",
                }
            if isinstance(v, list):
                lits = ", ".join(_sql_literal(item) for item in v)
                where_clauses.append(f"{k} IN ({lits})")
            else:
                where_clauses.append(f"{k} = {_sql_literal(v)}")

        # Apply standard soft-delete safety if property is_deleted exists and user didn't filter it explicitly
        if any(p.name.lower() == "is_deleted" for p in cls.properties) and "is_deleted" not in {
            k.lower() for k in filters
        }:
            where_clauses.append("is_deleted = 0")

        where_sql = f" WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        order = [p for p in all_props if p.lower() not in denied_cols]
        order.sort(key=lambda p: (p.lower() != "id", p))
        compiled_sql = f"SELECT {', '.join(safe_proj)} FROM {table_name}{where_sql} ORDER BY {', '.join(order)} LIMIT {limit + 1} OFFSET {offset}"

        exec_res = await execute_federated_sql(
            session, namespace_id, compiled_sql, grant=grant, max_rows=limit + 1
        )
        if not exec_res.get("ok"):
            return {
                "ok": False,
                "class_name": cls.name,
                "blocked_by_firewall": bool(exec_res.get("blocked_by_firewall")),
                "error": exec_res.get("error", "查询失败"),
            }
        return {
            "ok": True,
            "class_name": cls.name,
            "rows": exec_res["rows"][:limit],
            "row_count": min(limit, exec_res["row_count"]),
            "has_more": exec_res["row_count"] > limit,
            "next_offset": offset + limit if exec_res["row_count"] > limit else None,
            "redacted_fields": redacted,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    # Path 2: Federated Read-Only REST API (GET)
    api_link = next((g for g in g_links if g.link_type == GroundingLinkType.API_ENDPOINT), None)
    if api_link:
        asset = assets_map.get(api_link.asset_id)
        if asset is not None:
            src = await session.get(DataSource, asset.data_source_id)
            if src is not None:
                connector = build_connector(
                    src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
                )
                path_template = str((api_link.mapping_spec or {}).get("path", ""))
                remaining_params = dict(filters)
                resolved_path = path_template
                for p_name in _PATH_PARAM_RE.findall(path_template):
                    if p_name in remaining_params:
                        resolved_path = resolved_path.replace(
                            f"{{{p_name}}}", quote(str(remaining_params.pop(p_name)), safe="")
                        )
                if "{" in resolved_path:
                    return {
                        "ok": False,
                        "class_name": cls.name,
                        "error": f"缺少必要查询参数：{resolved_path}",
                    }
                probe_res = await asyncio.to_thread(
                    connector.probe,
                    "call_get",
                    {"path": resolved_path, "params": remaining_params},
                )
                if not probe_res.ok:
                    return {"ok": False, "class_name": cls.name, "error": probe_res.summary}
                raw_data = probe_res.data
                rows = (
                    raw_data
                    if isinstance(raw_data, list)
                    else ([raw_data] if isinstance(raw_data, dict) else [{"value": raw_data}])
                )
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
                    "class_name": cls.name,
                    "rows": cleaned_rows,
                    "row_count": len(cleaned_rows),
                    "has_more": len(rows) > offset + limit,
                    "next_offset": offset + limit if len(rows) > offset + limit else None,
                    "redacted_fields": sorted(denied_cols),
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                }

    # Path 3: Federated External MCP Read Tool
    mcp_link = next((g for g in g_links if g.link_type == GroundingLinkType.MCP_TOOL), None)
    if mcp_link:
        asset = assets_map.get(mcp_link.asset_id)
        if asset is not None:
            src = await session.get(DataSource, asset.data_source_id)
            if src is not None:
                connector = build_connector(
                    src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
                )
                tool_name = str((mcp_link.mapping_spec or {}).get("tool_name", ""))
                if tool_name:
                    probe_res = await asyncio.to_thread(
                        connector.probe,
                        "call_tool",
                        {"tool_name": tool_name, "arguments": filters},
                    )
                    if not probe_res.ok:
                        return {"ok": False, "class_name": cls.name, "error": probe_res.summary}
                    raw_data = probe_res.data
                    rows = (
                        raw_data
                        if isinstance(raw_data, list)
                        else ([raw_data] if isinstance(raw_data, dict) else [{"value": raw_data}])
                    )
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
                        "class_name": cls.name,
                        "rows": cleaned_rows,
                        "row_count": len(cleaned_rows),
                        "has_more": len(rows) > offset + limit,
                        "next_offset": offset + limit if len(rows) > offset + limit else None,
                        "redacted_fields": sorted(denied_cols),
                        "latency_ms": int((time.monotonic() - t0) * 1000),
                    }

    return {
        "ok": False,
        "class_name": cls.name,
        "error": f"业务对象「{cls.name}」未绑定可执行的查询通道",
    }


# ---------------------------------------------------------------------------
# L2: Governed Operational Action Execution (`op exec <ActionName>`)
# ---------------------------------------------------------------------------


async def execute_ontology_action(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    action_name: str,
    params: dict[str, Any] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Validate and execute a governed OntologyAction transparently over REST API or External MCP."""
    t0 = time.monotonic()
    params = dict(params or {})

    action = await session.scalar(
        select(OntologyAction).where(
            OntologyAction.namespace_id == namespace_id,
            OntologyAction.name == action_name,
            OntologyAction.status == LifecycleStatus.PUBLISHED,
        )
    )
    if action is None:
        return {"ok": False, "error": f"未找到已发布的业务动作：{action_name}"}

    schema = action.input_schema_json or {}
    required_params = list(schema.get("required") or [])
    missing = [p for p in required_params if p not in params or params[p] in (None, "")]
    if missing:
        return {
            "ok": False,
            "action_name": action.name,
            "error": f"缺少必填业务参数：{', '.join(missing)}",
            "input_schema": schema,
        }

    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "action_name": action.name,
            "display_name": action.display_name or action.name,
            "validated_params": params,
            "requires_confirmation": action.requires_confirmation,
            "summary": f"[预演] 参数校验通过，将执行动作「{action.display_name or action.name}」",
        }

    if action.data_source_id is None:
        return {"ok": False, "action_name": action.name, "error": "该动作未绑定下游数据源"}
    src = await session.get(DataSource, action.data_source_id)
    if src is None:
        return {"ok": False, "action_name": action.name, "error": "动作绑定的数据源不存在"}

    connector = build_connector(
        src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
    )
    spec = action.binding_spec_json or {}

    if action.binding_kind == "mcp_tool":
        t_name = str(spec.get("tool_name") or "")
        if not t_name:
            return {"ok": False, "action_name": action.name, "error": "动作未配置外部 MCP 工具名"}
        probe_res = await asyncio.to_thread(
            connector.probe, "call_tool", {"tool_name": t_name, "arguments": params}
        )
        return {
            "ok": probe_res.ok,
            "action_name": action.name,
            "result": probe_res.data,
            "summary": probe_res.summary,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    if action.binding_kind == "api_endpoint":
        method = str(spec.get("method") or "POST").upper()
        path_template = str(spec.get("path") or "")
        body_params = dict(params)
        resolved_path = path_template
        for p_name in _PATH_PARAM_RE.findall(path_template):
            if p_name in body_params:
                resolved_path = resolved_path.replace(f"{{{p_name}}}", str(body_params.pop(p_name)))
        if method == "GET":
            probe_res = await asyncio.to_thread(
                connector.probe, "call_get", {"path": resolved_path, "params": body_params}
            )
        else:
            probe_res = await asyncio.to_thread(
                connector.probe,
                "call_request",
                {"method": method, "path": resolved_path, "json_body": body_params},
            )
        return {
            "ok": probe_res.ok,
            "action_name": action.name,
            "result": probe_res.data,
            "summary": probe_res.summary,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    return {
        "ok": False,
        "action_name": action.name,
        "error": f"不支持的动作绑定类型：{action.binding_kind}",
    }


# ---------------------------------------------------------------------------
# Multi-Protocol Experience Execution & Fast-Path `/resolve`
# ---------------------------------------------------------------------------


async def execute_recipe(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    recipe: ExecutionRecipe,
    params: dict[str, Any] | None = None,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    from decimal import InvalidOperation

    from ontopulse.retrieval.plans import MAX_ROWS, OPERATORS, aggregate, validate_graph

    outputs: dict[str, Any] = {}
    summaries: list[dict[str, Any]] = []
    sid = ""
    try:
        validate_graph(recipe.steps_json)
        for i, raw in enumerate(recipe.steps_json):
            sid = str(raw.get("id") or f"s{i + 1}")
            kind = raw.get("kind", "object_query")
            step = _resolve_template_obj(raw, outputs, params or {})
            started = datetime.now(UTC)
            rows: list[dict[str, Any]] = []
            if kind in OPERATORS:
                rows = aggregate(step, outputs)
            elif kind == "object_query":
                size = max(1, min(200, int(step.get("limit", 200))))
                while True:
                    res = await query_ontology_object(
                        session,
                        namespace_id,
                        step["class_name"],
                        filters=step.get("filters"),
                        fields=step.get("fields"),
                        offset=len(rows),
                        limit=size,
                        grant=grant,
                    )
                    if not res.get("ok"):
                        raise ValueError(res.get("error", "对象读取失败"))
                    rows.extend(res["rows"])
                    if len(rows) > MAX_ROWS or len(rows) >= MAX_ROWS and res.get("has_more"):
                        raise ValueError("超出复算上限，请缩小范围")
                    if not res.get("has_more"):
                        break
                    if not res["rows"]:
                        raise ValueError("分页中断")
            else:
                if kind == "metric":
                    metric = await session.scalar(
                        select(GovernedMetric).where(
                            GovernedMetric.namespace_id == namespace_id,
                            GovernedMetric.name == step["metric_name"],
                            GovernedMetric.status == "published",
                        )
                    )
                    if metric is None:
                        raise ValueError("指标不存在")
                    sql = metric.sql_expression
                else:
                    sql = step["sql"]
                res = await execute_federated_sql(
                    session, namespace_id, sql, grant=grant, max_rows=201
                )
                if not res.get("ok") or res["row_count"] >= 201:
                    raise ValueError("查询失败或结果未取全，请使用对象分页")
                rows = res["rows"]
            outputs[sid] = rows
            summaries.append(
                {
                    "step": sid,
                    "kind": kind,
                    "class_name": step.get("class_name"),
                    "row_count": len(rows),
                    "started_at": started.isoformat(),
                    "latency_ms": int((datetime.now(UTC) - started).total_seconds() * 1000),
                }
            )
        return {
            "ok": True,
            "recipe_name": recipe.name,
            "steps_executed": summaries,
            "data": outputs[sid],
        }
    except (KeyError, ValueError, TypeError, InvalidOperation, OverflowError) as exc:
        return {
            "ok": False,
            "incomplete": True,
            "error": f"步骤 {sid} 无法完成，{exc}",
            "steps_executed": summaries,
        }


async def _match_recipes(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    intent: str,
) -> list[tuple[float, ExecutionRecipe]]:
    recipes = list(
        (
            await session.scalars(
                select(ExecutionRecipe).where(
                    ExecutionRecipe.namespace_id == namespace_id,
                    ExecutionRecipe.trust_status.in_(
                        [RecipeTrustStatus.VERIFIED, RecipeTrustStatus.CANDIDATE]
                    ),
                )
            )
        ).all()
    )
    if not recipes:
        return []

    q_low = intent.lower().strip()
    q_tokens = _tokenize(intent) - _GENERIC_QUERY_STOPWORDS
    query_vec: list[float] | None = None
    llm = get_llm_client()
    if llm.is_configured:
        vecs = await llm.embed_texts([intent])
        if vecs:
            query_vec = vecs[0]

    scored: list[tuple[float, ExecutionRecipe]] = []
    for rec in recipes:
        score = 0.0
        patterns = [rec.name, *(rec.question_patterns or [])]
        if any(p and p.lower() in q_low or (q_low and q_low in p.lower()) for p in patterns):
            score += 8.0
        rec_tokens = (
            _tokenize(" ".join([*patterns, rec.summary, *(rec.involved_class_names or [])]))
            - _GENERIC_QUERY_STOPWORDS
        )
        if q_tokens and rec_tokens:
            overlap = len(q_tokens & rec_tokens)
            jaccard = overlap / max(len(q_tokens | rec_tokens), 1)
            score += overlap * 1.5 + jaccard * 4.0
        if query_vec is not None and rec.embedding is not None:
            sim = _cosine_sim(query_vec, rec.embedding)
            if sim > 0.55:
                score += sim * 6.0
        if score > 0:
            if rec.trust_status == RecipeTrustStatus.VERIFIED:
                score += 1.5
            score += min(rec.success_count * 0.1, 1.0)
            scored.append((score, rec))

    scored.sort(key=lambda pair: (-pair[0], -pair[1].success_count))
    return scored


async def resolve_intent(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    intent: str,
    execute_if_fast: bool = True,
    params: dict[str, Any] | None = None,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Fast-Path First resolver:
    1) Governed Metric hit -> instant result
    2) Verified Multi-Protocol ExecutionRecipe hit -> instant multi-step result
    3) Novel question -> single-shot minimal closed Context Pack (classes + relations + rules + actions + candidate recipes).
    """
    t0 = time.monotonic()
    q_low = intent.lower().strip()
    q_specific = _tokenize(intent) - _GENERIC_QUERY_STOPWORDS

    if execute_if_fast:
        from ontopulse.retrieval.plans import answer_plan

        plan = await answer_plan(session, namespace_id, intent, grant, params)
        if plan is not None:
            return plan
    # 1. Fast-Path 1: Governed Metric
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
    matched_metric: GovernedMetric | None = None
    for m in metrics:
        names = [m.name.lower(), *(s.lower() for s in (m.synonyms or []))]
        if any(n and n in q_low for n in names):
            matched_metric = m
            break
        m_tokens = _tokenize(" ".join([m.name, *(m.synonyms or [])])) - _GENERIC_QUERY_STOPWORDS
        if (
            m_tokens
            and len(q_specific & m_tokens) >= 2
            and (len(q_specific & m_tokens) / len(m_tokens)) >= 0.4
        ):
            matched_metric = m
            break

    if matched_metric is not None and execute_if_fast:
        exec_res = await execute_federated_sql(
            session, namespace_id, matched_metric.sql_expression, grant=grant
        )
        if exec_res.get("ok"):
            return {
                "resolution": "metric_hit",
                "fast_path": True,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "metric": {
                    "name": matched_metric.name,
                    "unit": matched_metric.unit,
                    "description": matched_metric.description,
                },
                "answer": f"指标 **{matched_metric.name}** 实时计算结果：{_format_rows_summary(exec_res['rows'])}",
                "data": exec_res["rows"],
                "next_hint": "已通过标准指标直出，无需探索本体。",
            }

        return {
            "ok": False,
            "incomplete": True,
            "resolution": "metric_hit",
            "data": [],
            "answer": "无法完整读取所需指标，请检查权限和来源。",
        }

    # 2. Fast-Path 2: Verified Multi-Protocol ExecutionRecipe
    matched_recipes = await _match_recipes(session, namespace_id, intent)
    if matched_recipes:
        top_score, top_recipe = matched_recipes[0]
        if (
            top_recipe.trust_status == RecipeTrustStatus.VERIFIED
            and top_recipe.ontology_id is None
            and top_score >= 4.5
            and execute_if_fast
            and top_recipe.steps_json
        ):
            rec_exec = await execute_recipe(
                session, namespace_id, top_recipe, params=params, grant=grant
            )
            if rec_exec.get("ok"):
                top_recipe.success_count += 1
                top_recipe.last_used_at = datetime.now(UTC)
                await session.flush()
                return {
                    "resolution": "recipe_hit",
                    "fast_path": True,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "recipe": {
                        "id": str(top_recipe.id),
                        "name": top_recipe.name,
                        "summary": top_recipe.summary,
                        "trust_status": top_recipe.trust_status,
                        "success_count": top_recipe.success_count,
                    },
                    "data": rec_exec["data"],
                    "steps_executed": rec_exec["steps_executed"],
                    "next_hint": "已命中历史认证经验直接执行完成，无需多轮探索。",
                }

    # 3. Novel Question: Single-shot Minimal Closed Context Pack (<50ms, avoids multi-turn crawling!)
    search_res = await search_ontology(session, namespace_id, intent, limit=4)
    entities = search_res["entities"]
    matched_names = {e["name"] for e in entities}

    # Fetch all relations connecting ANY of the matched classes (multi-entity stitching!)
    all_pub_classes = list(
        (
            await session.scalars(
                select(OntologyClass).where(
                    OntologyClass.namespace_id == namespace_id,
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    cls_by_id = {c.id: c for c in all_pub_classes}
    matched_ids = {c.id for c in all_pub_classes if c.name in matched_names}
    rels = list(
        (
            await session.scalars(
                select(OntologyRelation).where(
                    OntologyRelation.namespace_id == namespace_id,
                    OntologyRelation.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    stitched_relations: list[dict[str, Any]] = []
    for r in rels:
        if r.source_class_id in matched_ids or r.target_class_id in matched_ids:
            src_c = cls_by_id.get(r.source_class_id)
            tgt_c = cls_by_id.get(r.target_class_id)
            if src_c and tgt_c:
                stitched_relations.append(
                    {
                        "name": r.name,
                        "source": src_c.name,
                        "target": tgt_c.name,
                        "cardinality": r.cardinality,
                    }
                )

    pub_rules = list(
        (
            await session.scalars(
                select(BusinessRule).where(
                    BusinessRule.namespace_id == namespace_id,
                    BusinessRule.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    pub_actions = list(
        (
            await session.scalars(
                select(OntologyAction).where(
                    OntologyAction.namespace_id == namespace_id,
                    OntologyAction.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    # Compact doc snippets relevant to intent
    all_chunks = list(
        (
            await session.scalars(
                select(DocumentChunk).where(DocumentChunk.namespace_id == namespace_id).limit(100)
            )
        ).all()
    )
    doc_hits: list[tuple[int, DocumentChunk]] = []
    for ch in all_chunks:
        if grant and ch.acl_tags and not set(ch.acl_tags).intersection(grant.doc_acl_tags):
            continue
        ov = len(q_specific & _tokenize(f"{ch.heading_path} {ch.content}"))
        if ov > 0:
            doc_hits.append((ov, ch))
    doc_hits.sort(key=lambda x: -x[0])

    return {
        "resolution": "context_pack",
        "fast_path": False,
        "latency_ms": int((time.monotonic() - t0) * 1000),
        "objects": [
            {
                "name": e["name"],
                "display_name": e["display_name"] or e["name"],
                "domain": e["domain_tag"],
                "description": (e["description"] or "")[:160],
                "queryable": bool(e["is_mapped"]),
                "properties": [
                    {
                        "name": p["name"],
                        "type": p["xsd_type"],
                        "enum_values": p["enum_values"],
                        "sensitive": bool(p["is_pii"]),
                    }
                    for p in e["properties"]
                ],
            }
            for e in entities
        ],
        "relations": stitched_relations[:8],
        "metrics": [
            {"name": m.name, "synonyms": m.synonyms or [], "unit": m.unit} for m in metrics[:6]
        ],
        "actions": [
            {
                "name": a.name,
                "display_name": a.display_name or a.name,
                "input_schema": a.input_schema_json,
            }
            for a in pub_actions[:6]
        ],
        "rules": [
            {"name": r.name, "type": r.rule_type, "description": r.description}
            for r in pub_rules[:6]
        ],
        "similar_experiences": [
            {
                "name": rec.name,
                "summary": rec.summary,
                "trust_status": rec.trust_status,
                "question_patterns": rec.question_patterns[:3],
                "involved_classes": rec.involved_class_names,
            }
            for _sc, rec in matched_recipes[:2]
        ],
        "doc_notes": [
            {"heading": ch.heading_path, "excerpt": ch.content[:200]} for _s, ch in doc_hits[:2]
        ],
        "next_hint": "已一次性打包该意图相关的业务对象、关系、规则与相似经验；可直接调用 `ontopulse query <Class>` / `ontopulse query metric` / `ontopulse exec <Action>` 完成任务。",
    }


async def invalidate_drifted_recipes(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    affected_asset_ids: set[str],
    reason: str = "上游数据源资产结构或接口签名发生变更",
) -> int:
    """Automatically mark ExecutionRecipes referencing drifted/removed PhysicalAssets as stale."""
    if not affected_asset_ids:
        return 0
    recipes = list(
        (
            await session.scalars(
                select(ExecutionRecipe).where(
                    ExecutionRecipe.namespace_id == namespace_id,
                    ExecutionRecipe.trust_status != RecipeTrustStatus.STALE,
                )
            )
        ).all()
    )
    count = 0
    for rec in recipes:
        ref_ids = set(rec.involved_asset_ids or [])
        if ref_ids & affected_asset_ids:
            rec.trust_status = RecipeTrustStatus.STALE
            rec.stale_reason = reason
            count += 1
    if count:
        await session.flush()
    return count
