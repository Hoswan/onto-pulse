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
        if (m := _TEMPLATE_VAR_RE.fullmatch(obj)) and m[1] == "params":
            return params[m[2]]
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
    view_slug: str | None = None,
) -> dict[str, Any]:
    """L0 progressive discovery: compact list of published business objects, metrics, and actions.

    Optionally scoped by `view_slug` (OntologyView semantic subspace) or `domain_tag`.
    """
    from ontopulse.models.enums import OntologyKind
    from ontopulse.models.orm import Ontology, OntologyView
    from ontopulse.retrieval.business_scope import visible_classes

    visible = await visible_classes(session, namespace_id)
    allowed_names = set(visible.values()) if visible is not None else None
    all_views = list(
        (
            await session.scalars(
                select(OntologyView)
                .where(OntologyView.namespace_id == namespace_id)
                .order_by(OntologyView.slug.asc())
            )
        ).all()
    )
    if allowed_names is not None:
        all_views = [
            v
            for v in all_views
            if allowed_names and (not v.class_names or allowed_names.intersection(v.class_names))
        ]
    active_view: OntologyView | None = None
    if view_slug:
        active_view = next((v for v in all_views if v.slug == view_slug), None)
        if active_view is None:
            return {
                "found": False,
                "error": f"未找到视角视图：{view_slug}",
                "views": [{"slug": v.slug, "name": v.name} for v in all_views],
                "objects": [],
                "metrics": [],
                "actions": [],
            }

    business_ontologies = list(
        (
            await session.scalars(
                select(Ontology)
                .where(
                    Ontology.namespace_id == namespace_id,
                    Ontology.kind != OntologyKind.BUILTIN,
                )
                .order_by(Ontology.status.desc(), Ontology.version.desc(), Ontology.created_at.asc())
            )
        ).all()
    )
    stmt = select(OntologyClass).where(
        OntologyClass.namespace_id == namespace_id,
        OntologyClass.status == LifecycleStatus.PUBLISHED,
    )
    # Match the graph's active business models. Before the first release,
    # retain the built-in discovery skeleton and draft slugs for the mining CLI.
    published_ids = [o.id for o in business_ontologies if o.status == LifecycleStatus.PUBLISHED]
    if published_ids:
        stmt = stmt.where(OntologyClass.ontology_id.in_(published_ids))
    if domain_tag:
        stmt = stmt.where(OntologyClass.domain_tag == domain_tag)
    if visible is not None:
        stmt = stmt.where(OntologyClass.id.in_(list(visible)))
    if active_view and active_view.class_names:
        stmt = stmt.where(OntologyClass.name.in_(active_view.class_names))
    classes = list(
        (
            await session.scalars(
                stmt.order_by(OntologyClass.is_mapped.desc(), OntologyClass.name.asc())
            )
        ).all()
    )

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
    now = datetime.now(UTC)
    # Load published read-only Query Operators (filtering out retired ones)
    from ontopulse.models.orm import OntologyQueryOperator
    from ontopulse.retrieval.query_operators import (
        _build_operator_example,
        operator_qualified_name,
    )

    all_ops = list(
        (
            await session.scalars(
                select(OntologyQueryOperator)
                .where(
                    OntologyQueryOperator.namespace_id == namespace_id,
                    OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(OntologyQueryOperator.name.asc())
            )
        ).all()
    )
    cls_by_id_all = {c.id: c for c in classes}
    active_ops = [op for op in all_ops if not (op.retire_at and op.retire_at <= now)]
    op_count_by_cls: dict[uuid.UUID, int] = {}
    operators_out: list[dict[str, Any]] = []
    visible_cls_ids = {c.id for c in classes if not (c.retire_at and c.retire_at <= now)}
    for op in active_ops:
        if visible is not None and op.bound_class_id not in visible_cls_ids:
            continue
        if op.bound_class_id is not None:
            op_count_by_cls[op.bound_class_id] = op_count_by_cls.get(op.bound_class_id, 0) + 1
            if (active_view is not None or domain_tag) and op.bound_class_id not in visible_cls_ids:
                continue
        bound_cls = cls_by_id_all.get(op.bound_class_id) if op.bound_class_id else None
        op_qc = dict(op.query_contract_json or {})
        operators_out.append(
            {
                "name": op.name,
                "qualified_name": operator_qualified_name(op, bound_cls),
                "display_name": op.display_name or op.name,
                "bound_object": bound_cls.name if bound_cls else None,
                "binding_kind": op.binding_kind,
                "summary": (op.description or "")[:120],
                "required_inputs": list(op_qc.get("required_inputs") or []),
                "has_input_groups": bool(op_qc.get("required_input_groups")),
                "example_command": _build_operator_example(op, bound_cls),
            }
        )

    for c in classes:
        if c.retire_at and c.retire_at <= now:
            continue
        key = c.name.lower()
        if not c.is_mapped and key in seen_names:
            continue
        seen_names.add(key)
        if c.domain_tag:
            domains.add(c.domain_tag)
        contract = c.query_contract_json or {}
        obj_entry: dict[str, Any] = {
            "name": c.name,
            "display_name": c.display_name or c.name,
            "entity_kind": c.entity_kind or "entity",
            "identifier_field": c.identifier_field,
            "domain": c.domain_tag,
            "summary": "" if "`" in (c.description or "") else (c.description or "")[:60],
            "queryable": bool(c.is_mapped and c.id in active),
            "has_required_inputs": bool(
                contract.get("required_inputs") or contract.get("required_input_groups")
            ),
            "operator_count": op_count_by_cls.get(c.id, 0),
        }
        if c.aliases:
            obj_entry["aliases"] = list(c.aliases)
        if c.retire_at:
            obj_entry["retire_at"] = c.retire_at.isoformat()
        objects_out.append(obj_entry)

    m_stmt = select(GovernedMetric).where(
        GovernedMetric.namespace_id == namespace_id,
        GovernedMetric.status == LifecycleStatus.PUBLISHED,
    )
    if domain_tag:
        m_stmt = m_stmt.where(GovernedMetric.bound_class_id.in_(visible_cls_ids))
    if active_view and active_view.metric_names:
        m_stmt = m_stmt.where(GovernedMetric.name.in_(active_view.metric_names))
    elif active_view and active_view.class_names and not active_view.metric_names:
        m_stmt = m_stmt.where(GovernedMetric.name.in_([]))
    metrics = list((await session.scalars(m_stmt.order_by(GovernedMetric.name.asc()))).all())

    a_stmt = select(OntologyAction).where(
        OntologyAction.namespace_id == namespace_id,
        OntologyAction.status == LifecycleStatus.PUBLISHED,
    )
    if domain_tag:
        a_stmt = a_stmt.where(OntologyAction.target_class_id.in_(visible_cls_ids))
    if active_view and active_view.action_names:
        a_stmt = a_stmt.where(OntologyAction.name.in_(active_view.action_names))
    elif active_view and active_view.class_names and not active_view.action_names:
        a_stmt = a_stmt.where(OntologyAction.name.in_([]))
    actions = list((await session.scalars(a_stmt.order_by(OntologyAction.name.asc()))).all())

    if visible is not None:
        metrics, actions = [], []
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

    from ontopulse.retrieval.playbooks import get_wiki_pointers_bulk, list_playbooks

    wiki_bulk = await get_wiki_pointers_bulk(session, namespace_id)
    pb_res = await list_playbooks(session, namespace_id, view_slug=view_slug)

    for obj_item in objects_out:
        obj_item["has_wiki"] = bool(wiki_bulk.get(("object", obj_item["name"].lower())))
    for op_item in operators_out:
        op_item["has_wiki"] = bool(
            wiki_bulk.get(("operator", op_item["qualified_name"].lower()))
            or wiki_bulk.get(("operator", op_item["name"].lower()))
        )

    out: dict[str, Any] = {
        "ontologies": [
            {
                "slug": o.slug,
                "name": o.name,
                "version": o.version,
                "status": o.status,
            }
            for o in business_ontologies
        ],
        "views": [
            {
                "slug": v.slug,
                "name": v.name,
                "description": v.description if allowed_names is None else "",
                "class_count": len(v.class_names or []) if allowed_names is None else len(allowed_names.intersection(v.class_names or allowed_names)),
            }
            for v in all_views
        ],
        "domains": sorted(domains),
        "objects": objects_out,
        "operators": operators_out,
        "metrics": [
            {
                "name": m.name,
                "synonyms": m.synonyms or [],
                "unit": m.unit,
                "summary": (m.description or "")[:120],
                "has_wiki": bool(wiki_bulk.get(("metric", m.name.lower()))),
            }
            for m in metrics
        ],
        "actions": [
            {
                "name": a.name,
                "display_name": a.display_name or a.name,
                "summary": (a.description or "")[:120],
                "requires_confirmation": a.requires_confirmation,
                "has_wiki": bool(wiki_bulk.get(("action", a.name.lower()))),
            }
            for a in actions
        ],
        "playbooks": [
            {
                "slug": pb["slug"],
                "title": pb["title"],
                "when_to_use": pb["when_to_use"],
                "step_count": pb["step_count"],
                "is_stale": pb["is_stale"],
            }
            for pb in pb_res["playbooks"]
        ],
        "verified_experiences_count": len(verified_recipes),
    }
    if active_view is not None:
        out["active_view"] = {"slug": active_view.slug, "name": active_view.name}
    return out


# ---------------------------------------------------------------------------
# L1: Unified Show (Object + Relations + Operators + Actions, Operator, Metric, or Action)
# ---------------------------------------------------------------------------


async def show_schema_entity(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    name: str,
    hops: int = 1,
    include_groundings: bool = False,
    kind: str = "auto",
) -> dict[str, Any]:
    """L1/L2 progressive inspection: show Object (with properties, relations, operators, actions), Operator, Metric, or Action."""
    from ontopulse.models.orm import OntologyQueryOperator
    from ontopulse.retrieval.query_operators import (
        _build_operator_example,
        describe_query_operator,
        operator_qualified_name,
    )

    kind_low = (kind or "auto").strip().lower()
    target_low = name.strip().lower()

    if kind_low == "operator" or (kind_low == "auto" and "." in name):
        op_desc = await describe_query_operator(session, namespace_id, name)
        if op_desc.get("found") or kind_low == "operator":
            return op_desc

    if kind_low == "action":
        action = await session.scalar(
            select(OntologyAction).where(
                OntologyAction.namespace_id == namespace_id,
                OntologyAction.status == LifecycleStatus.PUBLISHED,
                OntologyAction.name == name,
            )
        )
        if action is None:
            return {"found": False, "kind": "action", "name": name, "message": f"未找到已发布业务动作：{name}"}
        from ontopulse.retrieval.playbooks import get_wiki_pointers_for_target

        return {
            "found": True,
            "kind": "action",
            "name": action.name,
            "display_name": action.display_name or action.name,
            "description": action.description,
            "input_schema": action.input_schema_json,
            "requires_confirmation": True,
            "risk_level": action.policy_json.get("risk_level", 1),
            "decision_recipe": action.policy_json.get("policy", {}).get("recipe"),
            "submission_checks": [
                c["label"] for c in action.policy_json.get("policy", {}).get("conditions", [])
            ],
            "wiki": await get_wiki_pointers_for_target(session, namespace_id, "action", action.name),
            "example_command": f"ontopulse exec plan {action.name}",
        }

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
            or target_low in [a.lower() for a in (c.aliases or [])]
        ),
        None,
    )
    if cls is not None:
        now = datetime.now(UTC)
        is_retired = bool(cls.retire_at and cls.retire_at <= now)
        matched_alias = (
            name
            if target_low in [a.lower() for a in (cls.aliases or [])]
            and cls.name.lower() != target_low
            else None
        )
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
        cls_ops = [
            op
            for op in (
                await session.scalars(
                    select(OntologyQueryOperator)
                    .where(
                        OntologyQueryOperator.namespace_id == namespace_id,
                        OntologyQueryOperator.bound_class_id == cls.id,
                        OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                    )
                    .order_by(OntologyQueryOperator.name.asc())
                )
            ).all()
            if not (op.retire_at and op.retire_at <= now)
        ]
        pub_rels = list(
            (
                await session.scalars(
                    select(OntologyRelation).where(
                        OntologyRelation.namespace_id == namespace_id,
                        OntologyRelation.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        rel_meta_by_name = {r.name: r for r in pub_rels}
        contract = dict(cls.query_contract_json or {})
        if "supported_operators" not in contract:
            contract["supported_operators"] = [
                "eq",
                "ne",
                "in",
                "contains",
                "starts_with",
                "like",
                "gt",
                "gte",
                "lt",
                "lte",
                "is_null",
            ]
        result: dict[str, Any] = {
            "found": True,
            "kind": "object",
            "entity_kind": cls.entity_kind or "entity",
            "identifier_field": cls.identifier_field,
            "name": cls.name,
            "display_name": cls.display_name or cls.name,
            "domain": cls.domain_tag,
            "description": cls.description,
            "synonyms": cls.synonyms or [],
            "aliases": cls.aliases or [],
            "retired": is_retired,
            **({"retire_at": cls.retire_at.isoformat()} if cls.retire_at else {}),
            **({"resolved_from_alias": matched_alias} if matched_alias else {}),
            "queryable": bool(
                not is_retired
                and cls.is_mapped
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
            "query_contract": contract,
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
                    "executable": bool(
                        (r_obj := rel_meta_by_name.get(e["name"]))
                        and (r_obj.resolution_spec_json or "=" in (r_obj.join_hint or ""))
                    ),
                    "resolution_strategy": (
                        (rel_meta_by_name[e["name"]].resolution_spec_json or {}).get(
                            "strategy", "foreign_key"
                        )
                        if e["name"] in rel_meta_by_name
                        and (
                            rel_meta_by_name[e["name"]].resolution_spec_json
                            or "=" in (rel_meta_by_name[e["name"]].join_hint or "")
                        )
                        else None
                    ),
                }
                for e in trav.get("edges", [])
            ],
            "operators": [
                {
                    "name": op.name,
                    "qualified_name": operator_qualified_name(op, cls),
                    "display_name": op.display_name or op.name,
                    "description": op.description,
                    "binding_kind": op.binding_kind,
                    "required_inputs": list((op.query_contract_json or {}).get("required_inputs") or []),
                    "has_input_groups": bool((op.query_contract_json or {}).get("required_input_groups")),
                    "example_command": _build_operator_example(op, cls),
                }
                for op in cls_ops
            ],
            "rules": [
                {"name": r.name, "type": r.rule_type, "description": r.description}
                for r in rules
                if r.target_class_id == cls.id
                or cls.name.lower() in (r.description or "").lower()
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
        from ontopulse.retrieval.playbooks import get_wiki_pointers_bulk

        wiki_bulk = await get_wiki_pointers_bulk(session, namespace_id)
        result["wiki"] = wiki_bulk.get(("object", cls.name.lower()), [])
        for rel_item in result["relations"]:
            rel_item["has_wiki"] = bool(wiki_bulk.get(("relation", rel_item["name"].lower())))
        for op_item in result["operators"]:
            op_item["has_wiki"] = bool(
                wiki_bulk.get(("operator", op_item["qualified_name"].lower()))
                or wiki_bulk.get(("operator", op_item["name"].lower()))
            )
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
        from ontopulse.retrieval.playbooks import get_wiki_pointers_for_target

        out: dict[str, Any] = {
            "found": True,
            "kind": "metric",
            "name": metric.name,
            "synonyms": metric.synonyms or [],
            "unit": metric.unit,
            "time_grain": metric.time_grain,
            "description": metric.description,
            "wiki": await get_wiki_pointers_for_target(session, namespace_id, "metric", metric.name),
        }
        if include_groundings:
            out["sql_expression"] = metric.sql_expression
        return out

    rule = await session.scalar(
        select(BusinessRule).where(
            BusinessRule.namespace_id == namespace_id,
            BusinessRule.name == name,
            BusinessRule.status == "published",
        )
    )
    if rule:
        return {
            "found": True,
            "kind": "rule",
            "name": rule.name,
            "type": rule.rule_type,
            "description": rule.description,
            "human_pinned": rule.human_pinned,
        }

    # 3. Try Published OntologyAction
    action = await session.scalar(
        select(OntologyAction).where(
            OntologyAction.namespace_id == namespace_id,
            OntologyAction.status == LifecycleStatus.PUBLISHED,
            OntologyAction.name == name,
        )
    )
    if action is not None:
        from ontopulse.retrieval.playbooks import get_wiki_pointers_for_target

        return {
            "found": True,
            "kind": "action",
            "name": action.name,
            "display_name": action.display_name or action.name,
            "description": action.description,
            "input_schema": action.input_schema_json,
            "requires_confirmation": True,
            "risk_level": action.policy_json.get("risk_level", 1),
            "decision_recipe": action.policy_json.get("policy", {}).get("recipe"),
            "submission_checks": [
                c["label"] for c in action.policy_json.get("policy", {}).get("conditions", [])
            ],
            "wiki": await get_wiki_pointers_for_target(session, namespace_id, "action", action.name),
            "example_command": f"ontopulse exec plan {action.name}",
        }

    # 4. Try Published Read-Only Query Operator (unqualified name or alias)
    op_fallback = await describe_query_operator(session, namespace_id, name)
    if op_fallback.get("found"):
        return op_fallback

    return {
        "found": False,
        "name": name,
        "message": f"未找到名为「{name}」的已发布业务对象、查询算子、规则、指标或动作",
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
    cursor: str | int | None = None,
    rollup: dict[str, Any] | None = None,
    read_remote_once: bool = False,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Query a published OntologyClass (Entity or Observation) transparently across DB, REST API (GET/POST), or External MCP."""
    from ontopulse.retrieval.filters import (
        compile_sql_predicates,
        match_row_predicates,
        normalize_filters,
        split_remote_filters,
        validate_query_contract,
    )

    t0 = time.monotonic()
    raw_filters = dict(filters or {})
    limit = max(1, min(int(limit), 200))
    if not 0 <= offset <= 10000000:
        return {"ok": False, "error": "分页偏移超出范围"}
    from ontopulse.core.auth import record_object

    record_object(class_name)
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
            or target_low in [a.lower() for a in (c.aliases or [])]
        ),
        None,
    )
    if cls is None:
        return {"ok": False, "error": f"未找到已发布业务对象：{class_name}"}
    if cls.retire_at and cls.retire_at <= datetime.now(UTC):
        from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

        err = StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_RETIRED,
            error=f"业务对象「{cls.name}」已于 {cls.retire_at.isoformat()} 下线退场",
            detail=f"OntologyClass '{cls.name}' retired at {cls.retire_at.isoformat()}",
            suggestion="请运行 `ontopulse schema discover` 查看最新可用替代对象。",
            retryable=False,
        )
        return {**err.to_dict(), "class_name": cls.name, "retired": True}
    if not cls.is_mapped:
        return {"ok": False, "error": f"业务对象「{cls.name}」尚未映射可查询数据源"}

    # Normalize flexible filter syntax & enforce Observation/Entity query input contract
    predicates, filter_err = normalize_filters(raw_filters)
    if filter_err is not None:
        return {**filter_err.to_dict(), "class_name": cls.name}
    if contract_err := validate_query_contract(cls.name, cls.query_contract_json, predicates):
        return {**contract_err.to_dict(), "class_name": cls.name}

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

    # Reject unknown filter fields (prevents silent CLI flag misuse like --url / --filter / typos)
    if predicates and cls.properties:
        known_fields: set[str] = {p.name for p in cls.properties}
        if cls.identifier_field:
            known_fields.add(cls.identifier_field)
        qc = dict(cls.query_contract_json or {})
        for req_f in qc.get("required_inputs") or []:
            known_fields.add(str(req_f))
        for grp in qc.get("required_input_groups") or []:
            if isinstance(grp, dict):
                for gf in grp.get("fields") or []:
                    known_fields.add(str(gf))
        for gl in g_links:
            mspec = dict(gl.mapping_spec or {})
            for pk in mspec.get("param_map") or {}:
                known_fields.add(str(pk))
            for pname in _PATH_PARAM_RE.findall(str(mspec.get("path") or "")):
                known_fields.add(pname)
            if mspec.get("body_template") is not None:
                for bvar in re.findall(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}", str(mspec["body_template"])):
                    known_fields.add(bvar)
        known_low = {f.lower() for f in known_fields}
        unknown_fields = [p.field for p in predicates if p.field.lower() not in known_low]
        if unknown_fields:
            import difflib

            from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

            bad = unknown_fields[0]
            close = difflib.get_close_matches(bad, sorted(known_fields), n=3, cutoff=0.45)
            hint = (
                f"你是想输入 {', '.join('--' + c for c in close)} 吗？"
                if close
                else f"请运行 `ontopulse query {cls.name} --describe` 查看可用字段。"
            )
            err = StructuredError(
                error_code=ConnectorErrorCode.INVALID_FILTER_OPERATOR,
                error=f"对象「{cls.name}」不存在过滤字段 `{bad}`",
                detail=f"Unknown filter field(s) {unknown_fields} for class '{cls.name}'. Known: {sorted(known_fields)}",
                suggestion=hint,
            )
            return {
                **err.to_dict(),
                "class_name": cls.name,
                "unknown_fields": unknown_fields,
                "available_fields": sorted(known_fields),
            }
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

    for p in predicates:
        if p.field.lower() in denied_cols:
            return {
                "ok": False,
                "blocked_by_firewall": True,
                "error": f"禁止按敏感字段「{p.field}」过滤",
            }

    # Path 1: Structured R2RML Table (PostgreSQL / MySQL / DuckDB / SQLite)
    tbl_link = next((g for g in g_links if g.link_type == GroundingLinkType.R2RML_TABLE), None)
    if tbl_link and (tbl_link.mapping_spec or {}).get("table"):
        table_name = str(tbl_link.mapping_spec["table"])
        if not _SAFE_IDENT_RE.match(table_name):
            return {"ok": False, "error": f"不合法的物理表映射标识：{table_name}"}

        all_props = [p.name for p in cls.properties if _SAFE_IDENT_RE.match(p.name)]
        requested = [f for f in (fields or all_props) if _SAFE_IDENT_RE.match(f)]
        pred_fields = {p.field for p in predicates}
        if (
            set(requested) - set(all_props)
            or pred_fields - set(all_props)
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

        where_clauses = compile_sql_predicates(predicates)

        # Apply standard soft-delete safety if property is_deleted exists and user didn't filter it explicitly
        if any(p.name.lower() == "is_deleted" for p in cls.properties) and "is_deleted" not in {
            p.field.lower() for p in predicates
        }:
            where_clauses.append("is_deleted = 0")

        primary = assets_map[tbl_link.asset_id].metadata_json.get("primary_key") or []
        key = primary[0] if len(primary) == 1 and primary[0] in safe_proj and not rollup else None
        if cursor is not None:
            if not key or offset:
                return {"ok": False, "error": "游标需要单列主键且不能同时指定偏移量"}
            where_clauses.append(f"{key} > {_sql_literal(cursor)}")
        where_sql = f" WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        order = [p for p in all_props if p.lower() not in denied_cols]
        order.sort(key=lambda p: (p.lower() != "id", p))
        if key:
            order = [key]
        group = ""
        if rollup is not None:
            keys = rollup.get("keys", [])
            sums = rollup.get("sums", [])
            month = rollup.get("month")
            if (
                not isinstance(keys, list)
                or not isinstance(sums, list)
                or not all(isinstance(f, str) and f in safe_proj for f in [*keys, *sums])
                or (month and month not in keys)
                or len(set([*keys, *sums, "count"])) != len(keys) + len(sums) + 1
            ):
                return {"ok": False, "error": "分组或求和字段不可用"}
            dims = [f"DATE_TRUNC('month',{k})" if k == month else k for k in keys]
            safe_proj = (
                [f"{expr} AS {k}" for k, expr in zip(keys, dims, strict=True)]
                + [f"SUM({k}) AS {k}" for k in sums]
                + ["COUNT(*) AS count"]
            )
            if keys:
                group = " GROUP BY " + ", ".join(dims)
            order = keys or ["count"]
        compiled_sql = f"SELECT {', '.join(safe_proj)} FROM {table_name}{where_sql}{group} ORDER BY {', '.join(order)} LIMIT {limit + 1} OFFSET {offset}"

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
            "entity_kind": cls.entity_kind or "entity",
            "rows": exec_res["rows"][:limit],
            "source_ids": exec_res.get("source_ids", []),
            "next_cursor": exec_res["rows"][limit - 1][key]
            if key and exec_res["row_count"] > limit
            else None,
            "row_count": min(limit, exec_res["row_count"]),
            "has_more": exec_res["row_count"] > limit,
            "next_offset": offset + limit if exec_res["row_count"] > limit else None,
            "redacted_fields": redacted,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    record_object(cls.name)
    if (
        grant
        and grant.table_allowlist
        and cls.name.lower() not in {k.lower() for k in grant.table_allowlist}
    ):
        return {"ok": False, "error": "未授权该对象"}
    policy = (grant.row_filters or {}).get(cls.name.lower()) if grant else None
    if grant and grant.row_filters and not policy:
        return {"ok": False, "error": "未授权该对象的行范围"}

    def scoped(items: list[Any]) -> list[Any] | None:
        if not policy:
            return items
        if any(not isinstance(row, dict) or not policy.keys() <= row.keys() for row in items):
            return None
        return [row for row in items if all(row[k] in values for k, values in policy.items())]

    if rollup is not None or cursor is not None:
        return {"ok": False, "error": "该对象不支持 SQL 聚合或主键游标"}
    if read_remote_once:
        from ontopulse.retrieval.plans import MAX_ROWS

        limit = MAX_ROWS + 1

    # Path 2: Federated Read-Only REST API (GET or POST read-only search)
    api_link = next((g for g in g_links if g.link_type == GroundingLinkType.API_ENDPOINT), None)
    if api_link:
        asset = assets_map.get(api_link.asset_id)
        if asset is not None:
            src = await session.get(DataSource, asset.data_source_id)
            if src is not None:
                connector = build_connector(
                    src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
                )
                mspec = dict(api_link.mapping_spec or {})
                ameta = dict(asset.metadata_json or {})
                path_template = str(mspec.get("path") or ameta.get("path") or "")
                method = str(mspec.get("method") or ameta.get("method") or "GET").upper()
                param_map = dict(ameta.get("param_map") or {}) | dict(mspec.get("param_map") or {})
                body_template = (
                    mspec.get("body_template")
                    if mspec.get("body_template") is not None
                    else ameta.get("body_template")
                )
                items_path = str(mspec.get("items_path") or ameta.get("items_path") or "")

                remote_params, post_preds, pushed_labels, post_labels = split_remote_filters(
                    predicates, param_map
                )
                remaining_params = dict(remote_params)
                resolved_path = path_template
                for p_name in _PATH_PARAM_RE.findall(path_template):
                    if p_name in remaining_params:
                        resolved_path = resolved_path.replace(
                            f"{{{p_name}}}", quote(str(remaining_params.pop(p_name)), safe="")
                        )
                if "{" in resolved_path:
                    from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

                    err = StructuredError(
                        error_code=ConnectorErrorCode.MISSING_REQUIRED_INPUT,
                        error=f"缺少必要路径参数：{resolved_path}",
                        detail=f"Unresolved path template '{resolved_path}'",
                        suggestion=f"请补充路径模板参数后重新查询 `ontopulse query {cls.name}`。",
                    )
                    return {**err.to_dict(), "class_name": cls.name}

                probe_action = "call_post_query" if method == "POST" else "call_get"
                probe_payload: dict[str, Any] = {
                    "path": resolved_path,
                    "params": remaining_params,
                    "items_path": items_path,
                }
                if body_template is not None:
                    probe_payload["body_template"] = body_template
                probe_res = await asyncio.to_thread(connector.probe, probe_action, probe_payload)
                if not probe_res.ok:
                    if probe_res.error_info:
                        return {**probe_res.error_info, "class_name": cls.name}
                    return {"ok": False, "class_name": cls.name, "error": probe_res.summary}
                raw_data = probe_res.data
                rows = (
                    raw_data
                    if isinstance(raw_data, list)
                    else ([raw_data] if isinstance(raw_data, dict) else [{"value": raw_data}])
                )
                if post_preds:
                    rows = [
                        r for r in rows if isinstance(r, dict) and match_row_predicates(r, post_preds)
                    ]
                rows = scoped(rows)
                if rows is None:
                    return {"ok": False, "incomplete": True, "error": "无法验证远端行权限"}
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
                    "entity_kind": cls.entity_kind or "entity",
                    "rows": cleaned_rows,
                    "source_ids": [str(src.id)],
                    "row_count": len(cleaned_rows),
                    "has_more": len(rows) > offset + limit,
                    "next_offset": offset + limit if len(rows) > offset + limit else None,
                    "pushdown_filters": pushed_labels,
                    "post_filters": post_labels,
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
                mspec = dict(mcp_link.mapping_spec or {})
                tool_name = str(mspec.get("tool_name", ""))
                if tool_name:
                    remote_params, post_preds, pushed_labels, post_labels = split_remote_filters(
                        predicates, mspec.get("param_map")
                    )
                    probe_res = await asyncio.to_thread(
                        connector.probe,
                        "call_tool",
                        {"tool_name": tool_name, "arguments": remote_params},
                    )
                    if not probe_res.ok:
                        if probe_res.error_info:
                            return {**probe_res.error_info, "class_name": cls.name}
                        return {"ok": False, "class_name": cls.name, "error": probe_res.summary}
                    raw_data = probe_res.data
                    rows = (
                        raw_data
                        if isinstance(raw_data, list)
                        else ([raw_data] if isinstance(raw_data, dict) else [{"value": raw_data}])
                    )
                    if post_preds:
                        rows = [
                            r
                            for r in rows
                            if isinstance(r, dict) and match_row_predicates(r, post_preds)
                        ]
                    rows = scoped(rows)
                    if rows is None:
                        return {"ok": False, "incomplete": True, "error": "无法验证远端行权限"}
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
                        "entity_kind": cls.entity_kind or "entity",
                        "rows": cleaned_rows,
                        "source_ids": [str(src.id)],
                        "row_count": len(cleaned_rows),
                        "has_more": len(rows) > offset + limit,
                        "next_offset": offset + limit if len(rows) > offset + limit else None,
                        "pushdown_filters": pushed_labels,
                        "post_filters": post_labels,
                        "redacted_fields": sorted(denied_cols),
                        "latency_ms": int((time.monotonic() - t0) * 1000),
                    }

    return {
        "ok": False,
        "class_name": cls.name,
        "error": f"业务对象「{cls.name}」未绑定可执行的查询通道",
    }


# ---------------------------------------------------------------------------
# L2: Executable Instance-Level Graph Traversal (`ontopulse query relation`)
# ---------------------------------------------------------------------------

_JOIN_HINT_PAIR_RE = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\.)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:[A-Za-z_][A-Za-z0-9_]*\.)?([A-Za-z_][A-Za-z0-9_]*)"
)


def _infer_relation_resolution(
    rel: OntologyRelation,
    src_props: set[str],
    dst_props: set[str],
) -> dict[str, Any] | None:
    """Resolve executable edge spec from `resolution_spec_json` or infer from `join_hint`."""
    spec = dict(rel.resolution_spec_json or {})
    if spec.get("strategy"):
        return spec
    hint = (rel.join_hint or "").strip()
    if m := _JOIN_HINT_PAIR_RE.search(hint):
        left_col, right_col = m.group(1), m.group(2)
        if left_col in src_props and right_col in dst_props:
            return {"strategy": "foreign_key", "source_field": left_col, "target_field": right_col}
        if right_col in src_props and left_col in dst_props:
            return {"strategy": "foreign_key", "source_field": right_col, "target_field": left_col}
        return {"strategy": "foreign_key", "source_field": left_col, "target_field": right_col}
    return None


async def traverse_relation_instances(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    source_class: str,
    relation_name: str,
    *,
    source_ids: list[Any] | None = None,
    source_filters: dict[str, Any] | None = None,
    direction: str = "auto",
    target_filters: dict[str, Any] | None = None,
    target_fields: list[str] | None = None,
    limit: int = 50,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Execute instance-level bidirectional graph traversal along a published OntologyRelation."""
    t0 = time.monotonic()
    limit = max(1, min(int(limit), 200))
    src_low = source_class.strip().lower()
    rel_low = relation_name.strip().lower()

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
    cls_by_id = {c.id: c for c in classes}
    start_cls = next(
        (
            c
            for c in sorted(classes, key=lambda x: (not x.is_mapped, x.name))
            if c.name.lower() == src_low
            or target_match_synonym(c, src_low)
        ),
        None,
    )
    if start_cls is None:
        return {"ok": False, "error": f"未找到已发布起始对象：{source_class}"}

    now = datetime.now(UTC)
    if start_cls.retire_at and start_cls.retire_at <= now:
        from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

        err = StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_RETIRED,
            error=f"起始业务对象「{start_cls.name}」已下线退场",
            detail=f"OntologyClass '{start_cls.name}' retired at {start_cls.retire_at.isoformat()}",
            suggestion="请运行 `ontopulse schema discover` 查看替代对象。",
        )
        return {**err.to_dict(), "source_class": start_cls.name, "retired": True}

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
    matched_rel: OntologyRelation | None = None
    effective_dir = direction.lower()
    for r in rels:
        name_hit = (
            r.name.lower() == rel_low
            or (r.inverse_name or "").lower() == rel_low
            or rel_low in [a.lower() for a in (r.aliases or [])]
        )
        if not name_hit:
            continue
        if r.source_class_id == start_cls.id and effective_dir in ("auto", "outgoing"):
            matched_rel = r
            effective_dir = "outgoing"
            break
        if r.target_class_id == start_cls.id and effective_dir in ("auto", "incoming"):
            matched_rel = r
            effective_dir = "incoming"
            break
    if matched_rel is None:
        avail = [
            f"{r.name} ({cls_by_id[r.source_class_id].name}->{cls_by_id[r.target_class_id].name})"
            for r in rels
            if (r.source_class_id == start_cls.id or r.target_class_id == start_cls.id)
            and not (r.retire_at and r.retire_at <= now)
        ]
        return {
            "ok": False,
            "error": f"未找到与「{start_cls.name}」相连的关系「{relation_name}」",
            "available_relations": avail,
        }

    if matched_rel.retire_at and matched_rel.retire_at <= now:
        from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

        err = StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_RETIRED,
            error=f"关系「{matched_rel.name}」已于 {matched_rel.retire_at.isoformat()} 下线退场",
            detail=f"OntologyRelation '{matched_rel.name}' retired at {matched_rel.retire_at.isoformat()}",
            suggestion=f"请运行 `ontopulse schema show {start_cls.name}` 查看最新可用关系。",
        )
        return {**err.to_dict(), "relation": matched_rel.name, "retired": True}

    orig_src = cls_by_id[matched_rel.source_class_id]
    orig_dst = cls_by_id[matched_rel.target_class_id]
    spec = _infer_relation_resolution(
        matched_rel,
        {p.name for p in orig_src.properties},
        {p.name for p in orig_dst.properties},
    )
    if not spec:
        return {
            "ok": False,
            "error": f"关系「{matched_rel.name}」缺少可执行解析规格（resolution_spec 或 join_hint）",
        }

    strategy = str(spec.get("strategy") or "foreign_key").lower()
    target_cls = orig_dst if effective_dir == "outgoing" else orig_src
    if target_cls.retire_at and target_cls.retire_at <= now:
        from ontopulse.connectors.errors import ConnectorErrorCode, StructuredError

        err = StructuredError(
            error_code=ConnectorErrorCode.RESOURCE_RETIRED,
            error=f"目标业务对象「{target_cls.name}」已下线退场",
            detail=f"OntologyClass '{target_cls.name}' retired at {target_cls.retire_at.isoformat()}",
            suggestion="请运行 `ontopulse schema discover` 查看替代对象。",
        )
        return {**err.to_dict(), "target_class": target_cls.name, "retired": True}

    # Determine seed values from explicit `source_ids` or by querying `start_cls` with `source_filters`
    if strategy == "foreign_key":
        src_field = str(spec["source_field"] if effective_dir == "outgoing" else spec["target_field"])
        dst_field = str(spec["target_field"] if effective_dir == "outgoing" else spec["source_field"])
        seeds: list[Any] = []
        if source_ids:
            # If start_cls has identifier_field != src_field, look up src_field from start_cls first
            id_field = start_cls.identifier_field or "id"
            if src_field != id_field and id_field in {p.name for p in start_cls.properties}:
                seed_res = await query_ontology_object(
                    session,
                    namespace_id,
                    start_cls.name,
                    filters={id_field: list(source_ids)},
                    fields=[id_field, src_field],
                    limit=200,
                    grant=grant,
                )
                if not seed_res.get("ok"):
                    return {**seed_res, "relation": matched_rel.name, "stage": "seed_lookup"}
                seeds = [
                    r[src_field]
                    for r in seed_res.get("rows", [])
                    if isinstance(r, dict) and r.get(src_field) is not None
                ]
            else:
                seeds = list(source_ids)
        elif source_filters:
            seed_res = await query_ontology_object(
                session,
                namespace_id,
                start_cls.name,
                filters=source_filters,
                fields=[src_field],
                limit=200,
                grant=grant,
            )
            if not seed_res.get("ok"):
                return {**seed_res, "relation": matched_rel.name, "stage": "seed_lookup"}
            seeds = [
                r[src_field]
                for r in seed_res.get("rows", [])
                if isinstance(r, dict) and r.get(src_field) is not None
            ]
        else:
            return {
                "ok": False,
                "error": "实例级关系遍历必须提供 `source_ids` 或 `source_filters`",
            }

        unique_seeds = list(dict.fromkeys(seeds))[:200]
        if not unique_seeds:
            return {
                "ok": True,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "strategy": strategy,
                "seed_count": 0,
                "rows": [],
                "row_count": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            }

        tgt_filters = dict(target_filters or {})
        tgt_filters[dst_field] = unique_seeds[0] if len(unique_seeds) == 1 else unique_seeds
        tgt_res = await query_ontology_object(
            session,
            namespace_id,
            target_cls.name,
            filters=tgt_filters,
            fields=target_fields,
            limit=limit,
            grant=grant,
        )
        if not tgt_res.get("ok"):
            return {
                **tgt_res,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "stage": "target_lookup",
            }
        return {
            "ok": True,
            "source_class": start_cls.name,
            "relation": matched_rel.name,
            "direction": effective_dir,
            "target_class": target_cls.name,
            "strategy": strategy,
            "seed_count": len(unique_seeds),
            "rows": tgt_res.get("rows", []),
            "row_count": tgt_res.get("row_count", 0),
            "has_more": bool(tgt_res.get("has_more")),
            "redacted_fields": tgt_res.get("redacted_fields", []),
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    if strategy == "resolver":
        bridge_class = str(spec.get("bridge_class") or "")
        if not bridge_class:
            return {"ok": False, "error": f"resolver 关系「{matched_rel.name}」缺少 bridge_class"}
        in_key = str(spec["source_key"] if effective_dir == "outgoing" else spec["target_key"])
        out_key = str(spec["target_key"] if effective_dir == "outgoing" else spec["source_key"])
        src_id_field = str(
            spec.get("source_id_field" if effective_dir == "outgoing" else "target_id_field")
            or start_cls.identifier_field
            or "id"
        )
        dst_id_field = str(
            spec.get("target_id_field" if effective_dir == "outgoing" else "source_id_field")
            or target_cls.identifier_field
            or "id"
        )

        if source_ids:
            seeds = list(source_ids)
        elif source_filters:
            seed_res = await query_ontology_object(
                session,
                namespace_id,
                start_cls.name,
                filters=source_filters,
                fields=[src_id_field],
                limit=200,
                grant=grant,
            )
            if not seed_res.get("ok"):
                return {**seed_res, "relation": matched_rel.name, "stage": "seed_lookup"}
            seeds = [
                r[src_id_field]
                for r in seed_res.get("rows", [])
                if isinstance(r, dict) and r.get(src_id_field) is not None
            ]
        else:
            return {
                "ok": False,
                "error": "实例级关系遍历必须提供 `source_ids` 或 `source_filters`",
            }
        unique_seeds = list(dict.fromkeys(seeds))[:200]
        if not unique_seeds:
            return {
                "ok": True,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "strategy": strategy,
                "seed_count": 0,
                "rows": [],
                "row_count": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            }

        bridge_res = await query_ontology_object(
            session,
            namespace_id,
            bridge_class,
            filters={in_key: unique_seeds[0] if len(unique_seeds) == 1 else unique_seeds},
            limit=200,
            grant=grant,
        )
        if not bridge_res.get("ok"):
            return {
                **bridge_res,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "stage": "bridge_lookup",
            }
        bridged_ids = list(
            dict.fromkeys(
                r[out_key]
                for r in bridge_res.get("rows", [])
                if isinstance(r, dict) and r.get(out_key) is not None
            )
        )[:200]
        if not bridged_ids:
            return {
                "ok": True,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "strategy": strategy,
                "seed_count": len(unique_seeds),
                "rows": [],
                "row_count": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            }
        tgt_filters = dict(target_filters or {})
        tgt_filters[dst_id_field] = bridged_ids[0] if len(bridged_ids) == 1 else bridged_ids
        tgt_res = await query_ontology_object(
            session,
            namespace_id,
            target_cls.name,
            filters=tgt_filters,
            fields=target_fields,
            limit=limit,
            grant=grant,
        )
        if not tgt_res.get("ok"):
            return {
                **tgt_res,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "stage": "target_lookup",
            }
        return {
            "ok": True,
            "source_class": start_cls.name,
            "relation": matched_rel.name,
            "direction": effective_dir,
            "target_class": target_cls.name,
            "strategy": strategy,
            "seed_count": len(unique_seeds),
            "bridge_count": len(bridged_ids),
            "rows": tgt_res.get("rows", []),
            "row_count": tgt_res.get("row_count", 0),
            "has_more": bool(tgt_res.get("has_more")),
            "redacted_fields": tgt_res.get("redacted_fields", []),
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    if strategy == "api_resolver":
        # Adjacent HTTP API resolver (no intermediate bridge class required; supports reverse_resolver)
        active_spec = (
            dict(spec.get("reverse") or spec.get("reverse_resolver") or {})
            if effective_dir == "incoming"
            else dict(spec)
        )
        if not active_spec.get("path"):
            return {
                "ok": False,
                "error": f"api_resolver 关系「{matched_rel.name}」在 {effective_dir} 方向缺少 path 配置",
            }
        src_ref_id = active_spec.get("data_source_id") or spec.get("data_source_id")
        src_ref_name = active_spec.get("data_source_name") or spec.get("data_source_name")
        api_src: DataSource | None = None
        if src_ref_id:
            api_src = await session.get(DataSource, uuid.UUID(str(src_ref_id)))
        elif src_ref_name:
            api_src = await session.scalar(
                select(DataSource).where(
                    DataSource.namespace_id == namespace_id,
                    DataSource.name == str(src_ref_name),
                )
            )
        if api_src is None or api_src.namespace_id != namespace_id:
            return {
                "ok": False,
                "error": f"api_resolver 关系「{matched_rel.name}」引用的数据源不存在或不属于当前工作空间",
            }

        src_id_field = str(
            active_spec.get("source_id_field") or start_cls.identifier_field or "id"
        )
        if source_ids:
            seeds = list(source_ids)
        elif source_filters:
            seed_res = await query_ontology_object(
                session,
                namespace_id,
                start_cls.name,
                filters=source_filters,
                fields=[src_id_field],
                limit=20,
                grant=grant,
            )
            if not seed_res.get("ok"):
                return {**seed_res, "relation": matched_rel.name, "stage": "seed_lookup"}
            seeds = [
                r[src_id_field]
                for r in seed_res.get("rows", [])
                if isinstance(r, dict) and r.get(src_id_field) is not None
            ]
        else:
            return {
                "ok": False,
                "error": "实例级关系遍历必须提供 `source_ids` 或 `source_filters`",
            }
        unique_seeds = list(dict.fromkeys(seeds))[:20]
        if not unique_seeds:
            return {
                "ok": True,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "strategy": strategy,
                "seed_count": 0,
                "rows": [],
                "row_count": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            }

        connector = build_connector(
            api_src.kind, decrypt_config(api_src.encrypted_config), api_src.scope_filter_json
        )
        method = str(active_spec.get("method") or "GET").upper()
        path_tpl = str(active_spec["path"])
        seed_param = str(active_spec.get("seed_param") or "seed")
        items_path = str(active_spec.get("items_path") or "")
        body_tpl = active_spec.get("body_template")
        adj_rows: list[dict[str, Any]] = []
        for s_val in unique_seeds:
            resolved_path = path_tpl
            req_params: dict[str, Any] = {seed_param: s_val, "seed": s_val}
            for p_name in _PATH_PARAM_RE.findall(path_tpl):
                if p_name in req_params:
                    resolved_path = resolved_path.replace(
                        f"{{{p_name}}}", quote(str(req_params.pop(p_name)), safe="")
                    )
            probe_action = "call_post_query" if method == "POST" else "call_get"
            probe_payload: dict[str, Any] = {
                "path": resolved_path,
                "params": req_params,
                "items_path": items_path,
            }
            if body_tpl is not None:
                probe_payload["body_template"] = body_tpl
            p_res = await asyncio.to_thread(connector.probe, probe_action, probe_payload)
            if not p_res.ok:
                if p_res.error_info:
                    return {
                        **p_res.error_info,
                        "source_class": start_cls.name,
                        "relation": matched_rel.name,
                        "stage": "api_resolver_lookup",
                    }
                return {
                    "ok": False,
                    "source_class": start_cls.name,
                    "relation": matched_rel.name,
                    "error": p_res.summary,
                    "stage": "api_resolver_lookup",
                }
            raw_items = p_res.data
            if isinstance(raw_items, list):
                adj_rows.extend(r for r in raw_items if isinstance(r, dict))
            elif isinstance(raw_items, dict):
                adj_rows.append(raw_items)

        if active_spec.get("return_direct"):
            from ontopulse.retrieval.filters import match_row_predicates, normalize_filters

            if target_filters:
                t_preds, t_err = normalize_filters(target_filters)
                if t_err is not None:
                    return {**t_err.to_dict(), "relation": matched_rel.name}
                adj_rows = [r for r in adj_rows if match_row_predicates(r, t_preds)]
            denied_cols = {p.name.lower() for p in target_cls.properties if p.is_pii}
            if grant and grant.column_denylist:
                denied_cols |= {c.lower() for c in grant.column_denylist}
            cleaned = [
                {
                    k: v
                    for k, v in r.items()
                    if k.lower() not in denied_cols
                    and (not target_fields or k in target_fields)
                }
                for r in clean_record(adj_rows[:limit], denied_cols)
            ]
            return {
                "ok": True,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "strategy": strategy,
                "seed_count": len(unique_seeds),
                "rows": cleaned,
                "row_count": len(cleaned),
                "has_more": len(adj_rows) > limit,
                "redacted_fields": sorted(denied_cols),
                "latency_ms": int((time.monotonic() - t0) * 1000),
            }

        target_id_field = str(
            active_spec.get("target_id_field") or target_cls.identifier_field or "id"
        )
        extract_key = str(active_spec.get("extract_field") or target_id_field)
        bridged_ids = list(
            dict.fromkeys(
                r[extract_key] for r in adj_rows if isinstance(r, dict) and r.get(extract_key) is not None
            )
        )[:200]
        if not bridged_ids:
            return {
                "ok": True,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "strategy": strategy,
                "seed_count": len(unique_seeds),
                "rows": [],
                "row_count": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            }
        tgt_filters = dict(target_filters or {})
        tgt_filters[target_id_field] = bridged_ids[0] if len(bridged_ids) == 1 else bridged_ids
        tgt_res = await query_ontology_object(
            session,
            namespace_id,
            target_cls.name,
            filters=tgt_filters,
            fields=target_fields,
            limit=limit,
            grant=grant,
        )
        if not tgt_res.get("ok"):
            return {
                **tgt_res,
                "source_class": start_cls.name,
                "relation": matched_rel.name,
                "direction": effective_dir,
                "target_class": target_cls.name,
                "stage": "target_lookup",
            }
        return {
            "ok": True,
            "source_class": start_cls.name,
            "relation": matched_rel.name,
            "direction": effective_dir,
            "target_class": target_cls.name,
            "strategy": strategy,
            "seed_count": len(unique_seeds),
            "bridge_count": len(bridged_ids),
            "rows": tgt_res.get("rows", []),
            "row_count": tgt_res.get("row_count", 0),
            "has_more": bool(tgt_res.get("has_more")),
            "redacted_fields": tgt_res.get("redacted_fields", []),
            "latency_ms": int((time.monotonic() - t0) * 1000),
        }

    return {"ok": False, "error": f"不支持的关系解析策略：{strategy}"}


def target_match_synonym(cls: OntologyClass, target_low: str) -> bool:
    return bool(
        (cls.display_name and cls.display_name.lower() == target_low)
        or target_low in [s.lower() for s in (cls.synonyms or [])]
        or target_low in [a.lower() for a in (cls.aliases or [])]
    )


# ---------------------------------------------------------------------------
# L2: Governed Operational Action Execution (`op exec <ActionName>`)
# ---------------------------------------------------------------------------


async def execute_ontology_action(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    action_name: str,
    params: dict[str, Any] | None = None,
    dry_run: bool = False,
    submit_request: bool = False,
    resume: bool = False,
    request_id: str | None = None,
    decision_token: str | None = None,
    note: str = "",
    simulation_only: bool = False,
) -> dict[str, Any]:
    """Revalidate and commit the reservation before making a single external call."""
    from ontopulse.curation.action_policy import policy_for
    from ontopulse.curation.approval import current_action, event, reserve, submit

    try:
        action = await current_action(session, namespace_id, action_name)
        if simulation_only and action.binding_kind != "simulation":
            raise ValueError("此入口只允许模拟动作，请核对动作绑定")
        if sum(map(bool, (dry_run, submit_request, request_id))) != 1 or (
            resume and not submit_request
        ):
            raise ValueError("请选择预演、正式申请或执行其中一项。自动续办需在申请时指定")
        if dry_run or submit_request:
            row, validated = await submit(
                session,
                action,
                dict(params or {}),
                decision_token,
                note,
                preview=dry_run,
                resume=resume,
            )
            ctx = decrypt_config(row.evidence) if row.evidence else {}
            return {
                "ok": True,
                "dry_run": dry_run,
                "state": row.state,
                "required_levels": ctx["levels"],
                "resume": resume,
                "checks": ctx.get("checks", []),
                **({"warnings": ctx["warnings"]} if ctx.get("warnings") else {}),
                **({} if dry_run else {"request_id": str(row.id)}),
                "action_name": action.name,
                "display_name": action.display_name,
                "validated_params": validated,
                "expires_at": row.expires_at.isoformat(),
                "requires_confirmation": bool(ctx["levels"]),
                "summary": "预演通过，尚未创建申请"
                if dry_run
                else (
                    "已按低风险规则自动批准"
                    if not ctx["levels"]
                    else f"已提交，需 {ctx['levels']} 级独立审批"
                ),
            }
        if not request_id or decision_token:
            raise ValueError("需要已审批的申请编号")
        src = (
            await session.get(DataSource, action.data_source_id) if action.data_source_id else None
        )
        if not src or src.namespace_id != namespace_id:
            raise ValueError("动作来源已失效")
        row, validated = await reserve(session, action, uuid.UUID(request_id), dict(params or {}))
    except ValueError as exc:
        return {
            "ok": False,
            "state": "blocked",
            "error": str(exc),
            **({"request_id": request_id} if request_id else {}),
        }

    receipt = ""
    try:
        response = await _dispatch(action, src, validated, str(row.id))
        result = response.get("result")
        field = policy_for(action).receipt_field
        if field and isinstance(result, dict) and type(result.get(field)) in (int, str):
            receipt = str(result[field])[:160].strip()
        confirmed = (
            response["ok"]
            and (not field or bool(receipt))
            and not (isinstance(result, dict) and result.get("ok") is False)
        )
    except Exception:
        confirmed = False
    if not confirmed and row.resume:
        # A single read-only check can recover a lost acknowledgement. Never resend.
        from ontopulse.curation.approval import evidence
        from ontopulse.curation.tickets import lookup

        ctx = evidence(row)
        if ctx.get("receipt_path"):
            try:
                reference, _ = await lookup(session, row, ctx)
            except Exception:
                reference = ""
            if reference:
                receipt = reference
                confirmed = True
                event(row, "matched", "自动核对申请号、提交参数与回执", identity="worker")
    event(
        row,
        "succeeded" if confirmed else "uncertain",
        receipt if confirmed else "未取得成功回执，请核对目标系统，勿重复提交",
    )
    await session.commit()
    return {
        "ok": bool(confirmed),
        "request_id": str(row.id),
        "action_name": action.name,
        "state": row.state,
        "receipt": receipt if confirmed else "",
        "summary": (
            "演练完成，未对外发送" if action.binding_kind == "simulation" else "目标系统已确认"
        )
        if confirmed
        else row.history[-1]["note"],
    }


async def _dispatch(
    action: OntologyAction, src: DataSource, params: dict[str, Any], request_id: str
) -> dict[str, Any]:
    if action.binding_kind == "simulation":
        # Exercise the normal approval, reservation and receipt lifecycle without any I/O.
        return {"ok": True, "result": {"simulated": True, "receipt": f"SIM-{request_id}"}}
    t0 = time.monotonic()
    connector = build_connector(
        src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
    )
    spec = action.binding_spec_json or {}

    if action.binding_kind == "mcp_tool":
        t_name = str(spec.get("tool_name") or "")
        if not t_name:
            return {"ok": False, "action_name": action.name, "error": "动作未配置外部 MCP 工具名"}
        from ontopulse.connectors.mcp_source import McpSourceConnector

        if not isinstance(connector, McpSourceConnector):
            return {"ok": False, "error": "动作来源不匹配"}
        probe_res = await asyncio.to_thread(connector.execute_approved, t_name, params)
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
                resolved_path = resolved_path.replace(
                    f"{{{p_name}}}", quote(str(body_params.pop(p_name)), safe="")
                )
        if method == "GET":
            probe_res = await asyncio.to_thread(
                connector.probe, "call_get", {"path": resolved_path, "params": body_params}
            )
        else:
            probe_res = await asyncio.to_thread(
                connector.probe,
                "call_request",
                {
                    "method": method,
                    "path": resolved_path,
                    "json_body": body_params,
                    "idempotency_key": request_id,
                },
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

    from ontopulse.retrieval.plans import (
        MAX_ROWS,
        OPERATORS,
        aggregate,
        explain_rows,
        validate_graph,
    )

    outputs: dict[str, Any] = {}
    summaries: list[dict[str, Any]] = []
    sid = ""
    try:
        import json
        from copy import deepcopy

        from ontopulse.retrieval.intent import dimensions
        from ontopulse.retrieval.operators import watermark

        steps = deepcopy(recipe.steps_json)
        validate_graph(steps)
        spec = dict(getattr(recipe, "parameters", {}) or {})
        by_id = {s.get("id", f"s{i + 1}"): s for i, s in enumerate(steps)}
        for s in steps:
            for src, key in _TEMPLATE_VAR_RE.findall(json.dumps(s.get("filters", {}))):
                if src == "params":
                    spec.setdefault(key, {"required": True, "template": True})
        params = dict(params or {})
        for key, (rule, val) in dimensions(spec, params).items():
            params[key] = val
            if rule.get("template") and ("params", key) in _TEMPLATE_VAR_RE.findall(
                json.dumps(steps)
            ):
                continue
            target = by_id[rule["step"]]
            field = rule["field"]
            if target.get("kind", "object_query") != "object_query" or field in target.setdefault(
                "filters", {}
            ):
                raise ValueError("参数目标无效或与固定条件冲突")
            target["filters"][field] = val
        times = []
        sources: set[str] = set()
        for i, raw in enumerate(steps):
            sid = str(raw.get("id") or f"s{i + 1}")
            kind = raw.get("kind", "object_query")
            step = _resolve_template_obj(raw, outputs, params or {})
            started = datetime.now(UTC)
            rows: list[dict[str, Any]] = []
            if kind in OPERATORS:
                rows = aggregate(step, outputs)
            elif kind == "object_query":
                size = max(1, min(200, int(step.get("limit", 200))))
                cursor = None
                while True:
                    res = await query_ontology_object(
                        session,
                        namespace_id,
                        step["class_name"],
                        filters=step.get("filters"),
                        fields=step.get("fields"),
                        offset=len(rows) if cursor is None else 0,
                        cursor=cursor,
                        rollup=step.get("rollup"),
                        read_remote_once=True,
                        limit=size,
                        grant=grant,
                    )
                    if not res.get("ok"):
                        raise ValueError(res.get("error", "对象读取失败"))
                    cursor = res.get("next_cursor")
                    sources.update(res.get("source_ids", []))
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
            if kind == "object_query":
                times.append(watermark(step, rows, started))
            outputs[sid] = rows
            summaries.append(
                {
                    "step": sid,
                    "kind": kind,
                    "pushdown": step.get("rollup") is not None,
                    **{
                        k: step[k]
                        for k in ("input", "right", "key", "right_key")
                        if k in step and kind in OPERATORS
                    },
                    "class_name": step.get("class_name"),
                    "row_count": len(rows),
                    "started_at": started.isoformat(),
                    "latency_ms": int((datetime.now(UTC) - started).total_seconds() * 1000),
                }
            )
        if "max_skew_seconds" in steps[-1]:
            stamps = [datetime.fromisoformat(m["as_of"]) for m in times if m["as_of"]]
            if (
                not stamps
                or len(stamps) != len(times)
                or (max(stamps) - min(stamps)).total_seconds() > steps[-1]["max_skew_seconds"]
            ):
                raise ValueError("跨源时间偏差超出范围或缺少业务时间")
        return {
            "ok": True,
            "watermarks": times,
            "source_ids": sorted(sources),
            "evidence": explain_rows(steps, outputs),
            "details": outputs[steps[-1]["input"]] if steps[-1].get("kind") == "summarize" else [],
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
    domain: str | None = None,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Fast-Path First resolver:
    1) Governed Metric hit -> instant result
    2) Verified Multi-Protocol ExecutionRecipe hit -> instant multi-step result
    3) Novel question -> single-shot minimal closed Context Pack (classes + relations + rules + actions + candidate recipes).
    """
    t0 = time.monotonic()
    from ontopulse.retrieval.intent import clarify, domain_id, metric_match, scope_labels
    from ontopulse.retrieval.plans import answer_plan

    oid = await domain_id(session, namespace_id, domain)
    if domain and not oid:
        return clarify("该业务域尚未发布")
    if execute_if_fast:
        plan = await answer_plan(session, namespace_id, intent, grant, params, oid)
        if plan is not None:
            return plan
    q_tokens = _tokenize(intent)
    q_specific = q_tokens - _GENERIC_QUERY_STOPWORDS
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
    metrics = [m for m in metrics if not oid or m.ontology_id == oid]
    hit = metric_match(metrics, intent, params)
    if isinstance(hit, dict) and execute_if_fast:
        return hit
    if isinstance(hit, tuple):
        matched_metric, scoped_sql, scope = hit
    else:
        matched_metric, scoped_sql, scope = None, "", {}
    if not matched_metric and params:
        return clarify("当前没有能处理这些条件的已发布口径")
    if matched_metric is not None and execute_if_fast:
        exec_res = await execute_federated_sql(
            session, namespace_id, scoped_sql, grant=grant, max_rows=201
        )
        if exec_res.get("ok") and len(exec_res["rows"]) > 200:
            return clarify("结果超过 200 行，请增加筛选条件或使用分组计算")
        if exec_res.get("ok"):
            return {
                "resolution": "metric_hit",
                "scope": scope,
                "scope_labels": scope_labels(matched_metric.parameters, scope),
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

    from ontopulse.retrieval.playbooks import match_playbooks_for_intent

    matched_playbooks = await match_playbooks_for_intent(
        session, namespace_id, intent, domain=domain, limit=3
    )

    return {
        "resolution": "context_pack",
        "fast_path": False,
        "latency_ms": int((time.monotonic() - t0) * 1000),
        "matched_playbooks": [
            {
                "slug": pb["slug"],
                "title": pb["title"],
                "summary": pb["summary"],
                "when_to_use": pb["when_to_use"],
                "step_count": pb["step_count"],
                "is_stale": pb["is_stale"],
                "relevance_score": pb.get("relevance_score", 0.0),
                "command": f"ontopulse playbook show {pb['slug']}",
            }
            for pb in matched_playbooks
        ],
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
            from ontopulse.worker.alerts import enqueue

            await enqueue(session, namespace_id, "方案已失效", rec.name)
            count += 1
    if count:
        await session.flush()
    return count
