"""Lightweight 6-rule semantic quality reviewer for Ontologies, Relations & Views.

Designed to prevent LLM consumer confusion without blocking agile iteration:
  1. naming_clarity         - Avoid raw technical prefixes/noise names (tmp_, bak_, tbl_, t_*)
  2. description_quality    - Published classes should carry non-trivial business definitions
  3. observation_contract   - `observation` classes must declare `required_inputs` or `required_input_groups`
  4. identifier_hygiene     - `entity` classes should declare a stable `identifier_field` (or clear PK property)
  5. relation_executability - Published relations must declare `resolution_spec_json` or parseable `join_hint`
  6. view_consistency       - OntologyViews must not be empty or reference missing/retired classes
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import LifecycleStatus, OntologyKind
from ontopulse.models.orm import (
    Ontology,
    OntologyClass,
    OntologyQueryOperator,
    OntologyRelation,
    OntologyView,
)

_TECH_NOISE_RE = re.compile(r"^(?:tmp|temp|bak|backup|stg|staging|t_|tb_|tbl_|ods_|dwd_)", re.IGNORECASE)
_JOIN_PAIR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\s*=\s*[A-Za-z_][A-Za-z0-9_]*")


async def run_semantic_review(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    ontology_id: uuid.UUID | None = None,
    include_builtin: bool = False,
) -> dict[str, Any]:
    """Run lightweight semantic readability checks over published objects, relations, query operators, and views."""
    now = datetime.now(UTC)
    cls_stmt = (
        select(OntologyClass)
        .join(Ontology, Ontology.id == OntologyClass.ontology_id)
        .where(
            OntologyClass.namespace_id == namespace_id,
            OntologyClass.status == LifecycleStatus.PUBLISHED,
        )
        .options(selectinload(OntologyClass.properties))
    )
    rel_stmt = (
        select(OntologyRelation)
        .join(Ontology, Ontology.id == OntologyRelation.ontology_id)
        .where(
            OntologyRelation.namespace_id == namespace_id,
            OntologyRelation.status == LifecycleStatus.PUBLISHED,
        )
    )
    op_stmt = (
        select(OntologyQueryOperator)
        .join(Ontology, Ontology.id == OntologyQueryOperator.ontology_id)
        .where(
            OntologyQueryOperator.namespace_id == namespace_id,
            OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
        )
    )
    if ontology_id is not None:
        cls_stmt = cls_stmt.where(OntologyClass.ontology_id == ontology_id)
        rel_stmt = rel_stmt.where(OntologyRelation.ontology_id == ontology_id)
        op_stmt = op_stmt.where(OntologyQueryOperator.ontology_id == ontology_id)
    elif not include_builtin:
        cls_stmt = cls_stmt.where(Ontology.kind != OntologyKind.BUILTIN)
        rel_stmt = rel_stmt.where(Ontology.kind != OntologyKind.BUILTIN)
        op_stmt = op_stmt.where(Ontology.kind != OntologyKind.BUILTIN)

    classes = list((await session.scalars(cls_stmt)).all())
    relations = list((await session.scalars(rel_stmt)).all())
    operators = list((await session.scalars(op_stmt)).all())
    views = list(
        (
            await session.scalars(
                select(OntologyView).where(OntologyView.namespace_id == namespace_id)
            )
        ).all()
    )

    active_classes = [c for c in classes if not (c.retire_at and c.retire_at <= now)]
    active_class_names = {c.name for c in active_classes}
    active_class_ids = {c.id: c for c in active_classes}
    active_ops = [op for op in operators if not (op.retire_at and op.retire_at <= now)]
    findings: list[dict[str, Any]] = []

    for c in active_classes:
        # Rule 1: Naming clarity
        if _TECH_NOISE_RE.match(c.name):
            findings.append(
                {
                    "rule": "naming_clarity",
                    "severity": "warning",
                    "target_kind": "class",
                    "target": c.name,
                    "message": f"对象名 `{c.name}` 含有物理表/临时前缀，建议重命名为清晰业务概念并保留 aliases。",
                }
            )
        # Rule 2: Description quality
        if len((c.description or "").strip()) < 6:
            findings.append(
                {
                    "rule": "description_quality",
                    "severity": "warning",
                    "target_kind": "class",
                    "target": c.name,
                    "message": f"对象 `{c.name}` 缺少有信息量的业务定义描述，Agent 检索易产生歧义。",
                }
            )
        # Rule 3: Legacy observation contract completeness (for backward compatibility)
        if (c.entity_kind or "entity") == "observation":
            qc = dict(c.query_contract_json or {})
            if not qc.get("required_inputs") and not qc.get("required_input_groups"):
                findings.append(
                    {
                        "rule": "observation_contract",
                        "severity": "error",
                        "target_kind": "class",
                        "target": c.name,
                        "message": f"对象 `{c.name}` 声明为观测模式但缺少 `query_contract_json` 必填输入，建议补充输入契约或迁移为只读查询算子（query operator）。",
                    }
                )
        # Rule 4: Object identifier hygiene
        elif not c.identifier_field:
            prop_names = {p.name.lower() for p in c.properties}
            if not any(n == "id" or n.endswith("_id") for n in prop_names):
                findings.append(
                    {
                        "rule": "identifier_hygiene",
                        "severity": "warning",
                        "target_kind": "class",
                        "target": c.name,
                        "message": f"业务对象 `{c.name}` 未声明 `identifier_field` 且属性中无明确主键，建议补充以支撑实例级图遍历。",
                    }
                )

    # Rule 5: Relation executability & retirement cascade check
    seen_fields: dict[tuple[uuid.UUID, uuid.UUID, str, str], str] = {}
    for r in relations:
        if r.retire_at and r.retire_at <= now:
            continue
        spec = dict(r.resolution_spec_json or {})
        has_exec = bool(spec.get("strategy")) or bool(_JOIN_PAIR_RE.search(r.join_hint or ""))
        if not has_exec:
            findings.append(
                {
                    "rule": "relation_executability",
                    "severity": "warning",
                    "target_kind": "relation",
                    "target": r.name,
                    "message": f"关系 `{r.name}` 缺少 `resolution_spec_json` 或可解析 `join_hint`，无法参与 `query relation` 实例遍历。",
                }
            )
        src_c = active_class_ids.get(r.source_class_id)
        dst_c = active_class_ids.get(r.target_class_id)
        if src_c and dst_c and spec.get("strategy") == "foreign_key":
            sf, tf = (
                str(spec.get(key) or "").casefold() for key in ("source_field", "target_field")
            )
            key = (src_c.id, dst_c.id, sf, tf)
            if sf and tf and key in seen_fields:
                findings.append(
                    {
                        "rule": "duplicate_join",
                        "severity": "warning",
                        "target_kind": "relation",
                        "target": r.name,
                        "message": f"与 {seen_fields[key]} 使用相同连接字段，请核对业务角色与证据。",
                    }
                )
            seen_fields[key] = r.name
            for node, field in ((src_c, sf), (dst_c, tf)):
                if not field or (
                    node.properties
                    and field not in {col.name.casefold() for col in node.properties}
                ):
                    findings.append(
                        {
                            "rule": "relation_endpoint",
                            "severity": "error",
                            "target_kind": "relation",
                            "target": r.name,
                            "message": f"{node.name} 缺少连接字段 {field or '(未指定)'}，请核对关系端点。",
                        }
                    )
        if src_c is None or dst_c is None:
            findings.append(
                {
                    "rule": "retirement_cascade",
                    "severity": "error",
                    "target_kind": "relation",
                    "target": r.name,
                    "message": f"关系 `{r.name}` 指向已退场或不存在的端点对象，请同步设置 `retire_at` 或更新端点。",
                }
            )

    # Rule 6: Read-only Query Operator contract & binding completeness
    for op in active_ops:
        spec = dict(op.binding_spec_json or {})
        bk = (op.binding_kind or "rest_api").lower()
        has_binding = (
            (bk == "rest_api" and bool(spec.get("path")))
            or (bk == "mcp_tool" and bool(spec.get("tool_name") or op.name))
            or (bk == "sql" and bool(spec.get("sql_template")))
        )
        if not has_binding:
            findings.append(
                {
                    "rule": "operator_contract",
                    "severity": "error",
                    "target_kind": "operator",
                    "target": op.name,
                    "message": f"只读查询算子 `{op.name}` 缺少可执行绑定配置（binding_spec_json）。",
                }
            )
        if op.bound_class_id is not None and op.bound_class_id not in active_class_ids:
            findings.append(
                {
                    "rule": "retirement_cascade",
                    "severity": "error",
                    "target_kind": "operator",
                    "target": op.name,
                    "message": f"只读查询算子 `{op.name}` 挂载的对象已退场或不存在，请同步设置 `retire_at` 或重新绑定。",
                }
            )
        if not (op.input_schema_json or {}).get("properties") and not (op.query_contract_json or {}):
            findings.append(
                {
                    "rule": "operator_contract",
                    "severity": "warning",
                    "target_kind": "operator",
                    "target": op.name,
                    "message": f"只读查询算子 `{op.name}` 未声明入参 Schema 或查询契约，建议补充以便 Agent 首次准确调用。",
                }
            )

    # Rule 7: View consistency
    for v in views:
        cnames = list(v.class_names or [])
        if not cnames:
            findings.append(
                {
                    "rule": "view_consistency",
                    "severity": "warning",
                    "target_kind": "view",
                    "target": v.slug,
                    "message": f"语义视图 `{v.slug}` 未包含任何业务对象。",
                }
            )
            continue
        missing = [n for n in cnames if n not in active_class_names]
        if missing:
            findings.append(
                {
                    "rule": "view_consistency",
                    "severity": "error",
                    "target_kind": "view",
                    "target": v.slug,
                    "message": f"语义视图 `{v.slug}` 引用了不存在或已退场的对象：{', '.join(missing)}。",
                }
            )

    # Rule 8: Playbook & Concept Wiki binding & staleness hygiene
    from ontopulse.models.orm import GovernedMetric, KnowledgeDoc, OntologyAction

    docs = list(
        (
            await session.scalars(
                select(KnowledgeDoc)
                .where(
                    KnowledgeDoc.namespace_id == namespace_id,
                    KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(KnowledgeDoc.bindings))
            )
        ).all()
    )
    rel_names = {r.name for r in relations}
    op_names: set[str] = set()
    for op in active_ops:
        op_names.add(op.name)
        if op.bound_class_id and op.bound_class_id in active_class_ids:
            op_names.add(f"{active_class_ids[op.bound_class_id].name}.{op.name}")
    metric_names = {
        m.name
        for m in (
            await session.scalars(
                select(GovernedMetric).where(
                    GovernedMetric.namespace_id == namespace_id,
                    GovernedMetric.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    }
    action_names = {
        a.name
        for a in (
            await session.scalars(
                select(OntologyAction).where(
                    OntologyAction.namespace_id == namespace_id,
                    OntologyAction.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    }
    known_by_kind = {
        "object": active_class_names,
        "relation": rel_names,
        "operator": op_names,
        "metric": metric_names,
        "action": action_names,
    }
    for doc in docs:
        if doc.is_stale:
            findings.append(
                {
                    "rule": "stale_knowledge_doc",
                    "severity": "warning",
                    "target_kind": doc.kind,
                    "target": doc.slug,
                    "message": f"{'场景手册' if doc.kind == 'playbook' else '概念 Wiki'} `{doc.slug}` 已标记过期：{doc.stale_reason or '底层资产或绑定已变更'}。",
                }
            )
        for b in doc.bindings or []:
            known = known_by_kind.get(b.target_kind)
            if known is not None and b.target_name not in known:
                findings.append(
                    {
                        "rule": "dangling_doc_binding",
                        "severity": "warning",
                        "target_kind": doc.kind,
                        "target": doc.slug,
                        "message": f"{'场景手册' if doc.kind == 'playbook' else '概念 Wiki'} `{doc.slug}` 绑定了不存在或已退场的 {b.target_kind} `{b.target_name}`。",
                    }
                )

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warning"]
    total_checked = len(active_classes) + len(relations) + len(active_ops) + len(views) + len(docs)
    score = round(
        max(0.0, 1.0 - (len(errors) * 0.2 + len(warnings) * 0.05) / max(1, total_checked)), 3
    )
    return {
        "ok": len(errors) == 0,
        "score": score,
        "checked": {
            "classes": len(active_classes),
            "relations": len(relations),
            "operators": len(active_ops),
            "views": len(views),
            "playbooks": sum(1 for d in docs if d.kind == "playbook"),
            "wikis": sum(1 for d in docs if d.kind == "wiki"),
        },
        "error_count": len(errors),
        "warning_count": len(warnings),
        "findings": findings,
    }
