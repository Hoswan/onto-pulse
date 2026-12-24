"""Living Ontology Graph aggregator: live topology, Metric->Class lineage, drift radar, usage heat, and Keep-Data-In-Place pulse."""

from __future__ import annotations

import contextlib
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import sqlglot
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload, selectinload
from sqlglot import exp as sql_exp

from ontopulse.mining.drift import detect_namespace_drift
from ontopulse.models.enums import (
    ChangesetOrigin,
    ChangesetStatus,
    GroundingLinkType,
    GroundingTargetKind,
    LifecycleStatus,
    OntologyKind,
)
from ontopulse.models.orm import (
    AgentTrace,
    BusinessRule,
    Changeset,
    DataSource,
    GovernedMetric,
    GroundingLink,
    Ontology,
    OntologyClass,
    OntologyRelation,
    PhysicalAsset,
)
from ontopulse.retrieval.federated_sql import execute_federated_sql


def _serialize_scalar(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, datetime):
        return val.isoformat()
    return val


def _clean_entity_short_name(display_name: str, fallback_name: str) -> str:
    """Strip section numbering and trailing parenthetical English aliases for concise graph labels."""
    raw = (display_name or "").strip()
    if not raw:
        return fallback_name
    # e.g. "1.2 履约子单 (Fulfillment)" -> "履约子单"
    cleaned = re.sub(r"^\d+(?:\.\d+)*\s*", "", raw)
    cleaned = re.sub(r"\s*[（(][A-Za-z0-9_\-\s]+[）)]\s*$", "", cleaned).strip()
    return cleaned or fallback_name


def _split_identifier_words(identifier: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identifier)
    spaced = re.sub(r"[_\-\s]+", " ", spaced).strip()
    return [w.lower() for w in spaced.split(" ") if w]


_EN_NOUN_ZH: dict[str, str] = {
    "customer": "客户",
    "order": "订单",
    "fulfillment": "履约子单",
    "user": "用户",
    "account": "账户",
    "app": "应用",
    "service": "服务",
    "table": "数据表",
    "database": "数据库",
    "dataset": "数据集",
    "column": "字段",
    "release": "发布版本",
    "alert": "告警",
    "case": "案件",
    "report": "报告",
    "comment": "评论",
    "attachment": "附件",
    "metric": "指标",
    "rule": "规则",
    "organization": "组织",
    "person": "人员",
    "product": "商品",
    "warehouse": "仓库",
    "shipment": "运单",
    "payment": "支付单",
    "invoice": "发票",
    "ticket": "工单",
}


def _humanize_relation_labels(
    rel_name: str,
    description: str,
    target_display_name: str,
    target_name: str,
    resolution_spec: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Return (zh_display_name, en_display_name) for concise, human-friendly graph edge labels."""
    spec = resolution_spec or {}
    explicit = str(spec.get("display_name") or "").strip()
    words = _split_identifier_words(rel_name)
    en_readable = " ".join(words).capitalize() if words else rel_name

    if explicit:
        return explicit, str(spec.get("display_name_en") or en_readable)

    desc = (description or "").strip().rstrip("。.")
    # If description is already a crisp short phrase without code/SQL noise, use it directly
    if desc and len(desc) <= 16 and "`" not in desc and "=" not in desc and "\n" not in desc:
        return desc, en_readable

    target_short = _clean_entity_short_name(target_display_name, target_name)
    # If target_short is still plain English, translate common enterprise nouns for Chinese label
    target_zh = _EN_NOUN_ZH.get(target_short.lower(), target_short)
    joined = " ".join(words)

    # Match common enterprise semantic relation patterns
    patterns_zh: list[tuple[str, str]] = [
        ("baseline reviewed by", "底线复核"),
        ("reviewed by", "复核人"),
        ("analyzed by", "分析人"),
        ("evaluated by", "评估人"),
        ("submitted by", "提交人"),
        ("approved by", "审批人"),
        ("registered by", "登记人"),
        ("created by", "创建人"),
        ("updated by", "更新人"),
        ("operated by", "操作人"),
        ("uploaded by", "上传人"),
        ("owned by", f"归属{target_zh}"),
        ("managed by", f"管理于{target_zh}"),
        ("assigned to", f"指派给{target_zh}"),
        ("triggered by", f"触发自{target_zh}"),
        ("governed by", f"受控于{target_zh}"),
        ("belongs to", f"归属{target_zh}"),
        ("works for", f"归属{target_zh}"),
        ("linked to", f"关联{target_zh}"),
        ("references", f"关联{target_zh}"),
        ("depends on", f"依赖{target_zh}"),
        ("contains", f"包含{target_zh}"),
        ("has ", f"包含{target_zh}"),
        ("computes", f"计算{target_zh}"),
        ("defines", f"定义{target_zh}"),
        ("stewards", f"负责{target_zh}"),
        ("owns", f"拥有{target_zh}"),
        ("calls", f"调用{target_zh}"),
        ("uses", f"使用{target_zh}"),
    ]
    for pat, zh_label in patterns_zh:
        if pat in joined:
            return zh_label, en_readable

    return f"关联{target_zh}", en_readable


def _extract_tables_from_sql(sql_text: str) -> list[str]:
    cleaned = sql_text.strip().rstrip(";")
    if not cleaned:
        return []
    try:
        stmt = sqlglot.parse_one(cleaned)
    except Exception:
        return []
    out: list[str] = []
    for tbl in stmt.find_all(sql_exp.Table):
        name = (tbl.name or "").strip().strip('"').strip("`").lower()
        if name and name not in out:
            out.append(name)
    return out


async def build_living_graph(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    run_pulse: bool = False,
    compact: bool = False,
) -> dict[str, Any]:
    """Assemble the live published ontology graph, first-class metric lineage, telemetry, and evolution timeline."""
    now_iso = datetime.now(UTC).isoformat()

    # 1. Load published ontologies (prefer user-induced/BYOO over builtin seed when present)
    all_ontos = list(
        (
            await session.scalars(
                select(Ontology)
                .where(Ontology.namespace_id == namespace_id)
                .order_by(Ontology.updated_at.desc())
            )
        ).all()
    )
    published_ontos = [o for o in all_ontos if o.status == LifecycleStatus.PUBLISHED]
    non_builtin = [o for o in published_ontos if o.kind != OntologyKind.BUILTIN]
    active_ontos = non_builtin or published_ontos
    active_onto_ids = [o.id for o in active_ontos]
    onto_by_id = {o.id: o for o in active_ontos}

    classes: list[OntologyClass] = []
    relations: list[OntologyRelation] = []
    rules: list[BusinessRule] = []
    if active_onto_ids:
        classes = list(
            (
                await session.scalars(
                    select(OntologyClass)
                    .where(
                        OntologyClass.ontology_id.in_(active_onto_ids),
                        OntologyClass.status == LifecycleStatus.PUBLISHED,
                    )
                    .options((raiseload if compact else selectinload)(OntologyClass.properties))
                    .order_by(OntologyClass.name.asc())
                )
            ).all()
        )
        relations = list(
            (
                await session.scalars(
                    select(OntologyRelation).where(
                        OntologyRelation.ontology_id.in_(active_onto_ids),
                        OntologyRelation.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        rules = list(
            (
                await session.scalars(
                    select(BusinessRule).where(
                        BusinessRule.ontology_id.in_(active_onto_ids),
                        BusinessRule.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )

    metrics = list(
        (
            await session.scalars(
                select(GovernedMetric)
                .where(
                    GovernedMetric.namespace_id == namespace_id,
                    GovernedMetric.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(GovernedMetric.created_at.desc())
            )
        ).all()
    )

    # 2. Load GroundingLinks, PhysicalAssets, and DataSources
    groundings = list(
        (
            await session.scalars(
                select(GroundingLink).where(
                    GroundingLink.namespace_id == namespace_id,
                    GroundingLink.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    assets = list(
        (
            await session.scalars(
                select(PhysicalAsset).where(PhysicalAsset.namespace_id == namespace_id)
            )
        ).all()
    )
    asset_by_id = {a.id: a for a in assets}

    sources = list(
        (
            await session.scalars(
                select(DataSource)
                .where(DataSource.namespace_id == namespace_id)
                .order_by(DataSource.created_at.asc())
            )
        ).all()
    )
    source_by_id = {s.id: s for s in sources}

    # 3. Live Drift Radar & Pending Evolution Changesets
    drift_report = await detect_namespace_drift(session, namespace_id)
    broken_target_ids = {str(b["target_id"]) for b in drift_report.get("broken_groundings") or []}
    changed_source_ids = {str(c["source_id"]) for c in drift_report.get("changed_sources") or []}

    recent_changesets = list(
        (
            await session.scalars(
                select(Changeset)
                .where(Changeset.namespace_id == namespace_id)
                .order_by(desc(Changeset.created_at))
                .limit(20)
            )
        ).all()
    )
    pending_changesets = [
        cs
        for cs in recent_changesets
        if cs.status in (ChangesetStatus.DRAFT, ChangesetStatus.IN_REVIEW)
    ]
    pending_evolution_cs = [
        cs
        for cs in pending_changesets
        if cs.origin in (ChangesetOrigin.DRIFT_REINDUCE, ChangesetOrigin.TRACE_FEEDBACK)
    ]

    # 4. Agent Usage Heat from AgentTrace
    traces = list(
        (
            await session.scalars(
                select(AgentTrace)
                .where(AgentTrace.namespace_id == namespace_id)
                .order_by(desc(AgentTrace.created_at))
                .limit(200)
            )
        ).all()
    )

    # Index groundings by target_id and map physical table names -> class IDs
    groundings_by_target: dict[uuid.UUID, list[GroundingLink]] = {}
    for g in groundings:
        groundings_by_target.setdefault(g.target_id, []).append(g)

    rules_by_class: dict[uuid.UUID, list[BusinessRule]] = {}
    for r in rules:
        if r.target_class_id is not None:
            rules_by_class.setdefault(r.target_class_id, []).append(r)

    class_by_id = {c.id: c for c in classes}
    table_to_class_ids: dict[str, list[uuid.UUID]] = {}
    class_primary_table: dict[uuid.UUID, str] = {}

    for cls in classes:
        for g in groundings_by_target.get(cls.id, []):
            if g.target_kind != GroundingTargetKind.CLASS:
                continue
            asset = asset_by_id.get(g.asset_id)
            if g.link_type == GroundingLinkType.R2RML_TABLE:
                t_name = str(g.mapping_spec.get("table") or (asset.name if asset else "")).split(".")[-1].lower()
                if t_name:
                    table_to_class_ids.setdefault(t_name, [])
                    if cls.id not in table_to_class_ids[t_name]:
                        table_to_class_ids[t_name].append(cls.id)
                    class_primary_table.setdefault(cls.id, t_name)

    # 5. Build Metric Nodes & Metric -> Class Lineage (`measures` edges)
    from ontopulse.retrieval.playbooks import get_wiki_pointers_bulk

    wiki_bulk = {} if compact else await get_wiki_pointers_bulk(session, namespace_id)

    metric_nodes: list[dict[str, Any]] = []
    lineage_edges: list[dict[str, Any]] = []
    dependent_metrics_by_class: dict[uuid.UUID, list[dict[str, Any]]] = {}
    from ontopulse.models.orm import OntologyQueryOperator

    published_ops = list(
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
    now_ops = datetime.now(UTC)
    operators_by_class: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for op in published_ops:
        if op.retire_at and op.retire_at <= now_ops:
            continue
        if op.bound_class_id is None:
            continue
        bound_cls_obj = class_by_id.get(op.bound_class_id)
        qc = dict(op.query_contract_json or {})
        cap_st = (qc.get("capabilities") or {}).get("status") if isinstance(qc.get("capabilities"), dict) else None
        operators_by_class.setdefault(op.bound_class_id, []).append(
            {
                "id": str(op.id),
                "name": op.name,
                "qualified_name": f"{bound_cls_obj.name}.{op.name}" if bound_cls_obj else op.name,
                "display_name": op.display_name or op.name,
                "description": op.description,
                "binding_kind": op.binding_kind,
                "required_inputs": list(qc.get("required_inputs") or []),
                "capability_status": cap_st,
            }
        )

    for m in metrics:
        m_tables = _extract_tables_from_sql(m.sql_expression)
        dep_class_ids: list[uuid.UUID] = []
        for t_nm in m_tables:
            for cid in table_to_class_ids.get(t_nm, []):
                if cid not in dep_class_ids:
                    dep_class_ids.append(cid)
        if not dep_class_ids and m.bound_class_id and m.bound_class_id in class_by_id:
            dep_class_ids.append(m.bound_class_id)

        dep_class_names = [class_by_id[cid].name for cid in dep_class_ids if cid in class_by_id]

        # Groundings & source kinds for metric
        m_groundings_out: list[dict[str, Any]] = []
        m_source_kinds: list[str] = []
        m_drifted = str(m.id) in broken_target_ids
        for g in groundings_by_target.get(m.id, []):
            if g.target_kind != GroundingTargetKind.METRIC:
                continue
            asset = asset_by_id.get(g.asset_id)
            src = source_by_id.get(asset.data_source_id) if asset else None
            if src and src.kind not in m_source_kinds:
                m_source_kinds.append(src.kind)
            if src and str(src.id) in changed_source_ids:
                m_drifted = True
            m_groundings_out.append(
                {
                    "link_type": g.link_type,
                    "asset_name": asset.name if asset else str(g.asset_id),
                    "source_anchor": asset.source_anchor if asset else "",
                    "source_kind": src.kind if src else "",
                }
            )
        # Also inherit drift status if any dependent class is backed by a changed source
        for cid in dep_class_ids:
            for cg in groundings_by_target.get(cid, []):
                c_asset = asset_by_id.get(cg.asset_id)
                if c_asset and str(c_asset.data_source_id) in changed_source_ids:
                    m_drifted = True

        # Usage heat for metric
        m_tokens = {m.name.lower(), *[str(s).lower() for s in (m.synonyms or []) if s]}
        m_hits = 0
        m_last_used: str | None = None
        for tr in traces:
            hay = f"{tr.question} {' '.join(tr.retrieved_entities or [])} {tr.sql_executed or ''}".lower()
            if any(tok in hay for tok in m_tokens if len(tok) >= 2):
                m_hits += 1
                if m_last_used is None:
                    m_last_used = tr.created_at.isoformat()

        # Optional Keep-Data-In-Place Live Pulse execution
        live_value: Any = None
        live_rows: list[dict[str, Any]] = []
        latency_ms: int | None = None
        execution_mode: str | None = None
        live_error: str | None = None
        pulsed_at: str | None = None

        if run_pulse:
            res = await execute_federated_sql(session, namespace_id, m.sql_expression, max_rows=5)
            pulsed_at = now_iso
            if res.get("ok"):
                raw_rows = res.get("rows") or []
                live_rows = [{k: _serialize_scalar(v) for k, v in row.items()} for row in raw_rows]
                if live_rows:
                    first_row = live_rows[0]
                    if m.name in first_row:
                        live_value = first_row[m.name]
                    elif first_row:
                        live_value = next(iter(first_row.values()))
                latency_ms = int(res.get("latency_ms", 0))
                execution_mode = str(res.get("execution_mode") or "federated")
            else:
                live_error = str(res.get("error") or "Pulse query failed")

        m_drift_status = "drifted" if m_drifted else ("pending_review" if pending_evolution_cs else "healthy")
        mined_by = "agent" if ("agent" in m.description.lower() or bool(m_groundings_out)) else "manual"

        metric_nodes.append(
            {
                "id": f"metric:{m.id}",
                "metric_id": str(m.id),
                "name": m.name,
                "display_name": (m.synonyms[0] if m.synonyms and m.synonyms[0] != m.name else m.name),
                "synonyms": list(m.synonyms or []),
                "description": m.description,
                "sql_dialect": m.sql_dialect,
                "sql_expression": m.sql_expression,
                "unit": m.unit,
                "time_grain": m.time_grain,
                "dependent_classes": dep_class_names,
                "dependent_class_ids": [f"class:{cid}" for cid in dep_class_ids],
                "groundings": m_groundings_out,
                "source_kinds": m_source_kinds or ["postgres"],
                "drift_status": m_drift_status,
                "usage_hits": m_hits,
                "last_used_at": m_last_used,
                "mined_by": mined_by,
                "live_value": live_value,
                "live_rows": live_rows,
                "latency_ms": latency_ms,
                "execution_mode": execution_mode,
                "live_error": live_error,
                "pulsed_at": pulsed_at,
                "wiki": wiki_bulk.get(("metric", m.name.lower()), []),
            }
        )

        for cid in dep_class_ids:
            lineage_edges.append(
                {
                    "id": f"measures:{m.id}:{cid}",
                    "kind": "measures",
                    "source": f"metric:{m.id}",
                    "target": f"class:{cid}",
                    "label": "度量聚合",
                    "cardinality": "KPI→Class",
                    "join_hint": m.sql_expression[:160],
                }
            )
            dependent_metrics_by_class.setdefault(cid, []).append(
                {
                    "metric_id": str(m.id),
                    "node_id": f"metric:{m.id}",
                    "name": m.name,
                    "unit": m.unit,
                    "live_value": live_value,
                }
            )

    # 6. Build Published Class Nodes with Live Row Counts, Groundings, Impact & Usage Heat
    class_nodes: list[dict[str, Any]] = []
    for cls in classes:
        cls_groundings: list[dict[str, Any]] = []
        cls_source_kinds: list[str] = []
        cls_drifted = str(cls.id) in broken_target_ids
        row_count: int | None = None
        last_synced_at: str | None = None
        auto_sync_interval: int | None = None

        for g in groundings_by_target.get(cls.id, []):
            if g.target_kind != GroundingTargetKind.CLASS:
                continue
            asset = asset_by_id.get(g.asset_id)
            src = source_by_id.get(asset.data_source_id) if asset else None
            if src:
                if src.kind not in cls_source_kinds:
                    cls_source_kinds.append(src.kind)
                if str(src.id) in changed_source_ids:
                    cls_drifted = True
                if src.last_synced_at:
                    iso = src.last_synced_at.isoformat()
                    if last_synced_at is None or iso > last_synced_at:
                        last_synced_at = iso
                if src.auto_sync_enabled and (
                    auto_sync_interval is None or src.sync_interval_minutes < auto_sync_interval
                ):
                    auto_sync_interval = src.sync_interval_minutes
            if asset and row_count is None and asset.stats_json.get("row_count") is not None:
                with contextlib.suppress(TypeError, ValueError):
                    row_count = int(asset.stats_json["row_count"])
            cls_groundings.append(
                {
                    "link_type": g.link_type,
                    "asset_name": asset.name if asset else str(g.asset_id),
                    "source_anchor": asset.source_anchor if asset else "",
                    "source_kind": src.kind if src else "",
                    "source_name": src.name if src else "",
                }
            )

        # Live Pulse count pushdown for SQL-backed classes (Keep Data In Place)
        live_count_latency_ms: int | None = None
        primary_table = class_primary_table.get(cls.id)
        if run_pulse and primary_table:
            cnt_res = await execute_federated_sql(
                session,
                namespace_id,
                f"SELECT COUNT(*) AS cnt FROM {primary_table}",
                max_rows=1,
            )
            if cnt_res.get("ok") and cnt_res.get("rows"):
                raw_cnt = cnt_res["rows"][0].get("cnt")
                if raw_cnt is not None:
                    row_count = int(raw_cnt)
                live_count_latency_ms = int(cnt_res.get("latency_ms", 0))

        # Usage heat for class
        cls_tokens = {
            cls.name.lower(),
            cls.display_name.lower(),
            *(primary_table and [primary_table] or []),
            *[str(s).lower() for s in (cls.synonyms or []) if s],
        }
        cls_hits = 0
        cls_corrections = 0
        cls_last_used: str | None = None
        for tr in traces:
            hay = f"{tr.question} {' '.join(tr.retrieved_entities or [])} {tr.sql_executed or ''}".lower()
            if any(tok in hay for tok in cls_tokens if len(tok) >= 2):
                cls_hits += 1
                if tr.feedback_signal == "corrected":
                    cls_corrections += 1
                if cls_last_used is None:
                    cls_last_used = tr.created_at.isoformat()

        onto_obj = onto_by_id.get(cls.ontology_id)
        cls_drift_status = "drifted" if cls_drifted else ("pending_review" if pending_evolution_cs else "healthy")
        class_nodes.append(
            {
                "id": f"class:{cls.id}",
                "class_id": str(cls.id),
                "ontology_slug": onto_obj.slug if onto_obj else "",
                "ontology_version": onto_obj.version if onto_obj else 1,
                "name": cls.name,
                "display_name": cls.display_name or cls.name,
                "description": cls.description,
                "domain_tag": cls.domain_tag,
                "synonyms": list(cls.synonyms or []),
                "is_mapped": cls.is_mapped,
                "human_pinned": cls.human_pinned,
                "properties": [
                    {
                        "name": pr.name,
                        "xsd_type": pr.xsd_type,
                        "description": pr.description,
                        "enum_values": pr.enum_values,
                        "is_required": pr.is_required,
                        "is_pii": pr.is_pii,
                    }
                    for pr in ([] if compact else cls.properties)
                ],
                "rules": [
                    {
                        "name": r.name,
                        "rule_type": r.rule_type,
                        "description": r.description,
                        "expression": r.expression,
                    }
                    for r in rules_by_class.get(cls.id, [])
                ],
                "groundings": cls_groundings,
                "source_kinds": cls_source_kinds,
                "primary_table": primary_table,
                "row_count": row_count,
                "live_count_latency_ms": live_count_latency_ms,
                "last_synced_at": last_synced_at,
                "auto_sync_interval_minutes": auto_sync_interval,
                "drift_status": cls_drift_status,
                "usage_hits": cls_hits,
                "correction_count": cls_corrections,
                "last_used_at": cls_last_used,
                "dependent_metrics": dependent_metrics_by_class.get(cls.id, []),
                "operators": operators_by_class.get(cls.id, []),
                "wiki": wiki_bulk.get(("object", cls.name.lower()), []),
            }
        )

    # 7. Relation Edges (Class -> Class) + Metric Lineage Edges (Metric -> Class)
    relation_edges: list[dict[str, Any]] = []
    valid_class_ids = set(class_by_id.keys())
    for rel in relations:
        if rel.source_class_id not in valid_class_ids or rel.target_class_id not in valid_class_ids:
            continue
        src_cls = class_by_id[rel.source_class_id]
        dst_cls = class_by_id[rel.target_class_id]
        rel_onto = onto_by_id.get(rel.ontology_id)
        disp_zh, disp_en = _humanize_relation_labels(
            rel.name,
            rel.description,
            dst_cls.display_name or dst_cls.name,
            dst_cls.name,
            rel.resolution_spec_json,
        )
        relation_edges.append(
            {
                "id": f"rel:{rel.id}",
                "relation_id": str(rel.id),
                "ontology_slug": rel_onto.slug if rel_onto else "",
                "kind": "relation",
                "source": f"class:{rel.source_class_id}",
                "target": f"class:{rel.target_class_id}",
                "source_class_name": src_cls.name,
                "source_display_name": src_cls.display_name or src_cls.name,
                "target_class_name": dst_cls.name,
                "target_display_name": dst_cls.display_name or dst_cls.name,
                "label": rel.name,
                "display_name": disp_zh,
                "display_name_en": disp_en,
                "inverse_name": rel.inverse_name,
                "cardinality": rel.cardinality,
                "join_hint": rel.join_hint,
                "resolution_spec": rel.resolution_spec_json or {},
                "aliases": list(rel.aliases or []),
                "human_pinned": rel.human_pinned,
                "description": rel.description,
                "wiki": wiki_bulk.get(("relation", rel.name.lower()), []),
            }
        )

    # 8. Build Evolution Timeline (latest 15 events across auto-sync, drift, releases, trace feedback)
    timeline: list[dict[str, Any]] = []
    for cs in recent_changesets[:8]:
        if cs.status == ChangesetStatus.PUBLISHED and cs.published_at is not None:
            timeline.append(
                {
                    "id": f"cs-pub:{cs.id}",
                    "kind": "release",
                    "timestamp": cs.published_at.isoformat(),
                    "title": f"发布本体 v{cs.published_version or 1}：{cs.title}",
                    "detail": f"来源 {cs.origin}",
                    "status": "published",
                    "changeset_id": str(cs.id),
                }
            )
        elif cs.status in (ChangesetStatus.DRAFT, ChangesetStatus.IN_REVIEW):
            timeline.append(
                {
                    "id": f"cs-open:{cs.id}",
                    "kind": "evolution_proposal" if cs.origin != ChangesetOrigin.MINING else "draft_review",
                    "timestamp": cs.created_at.isoformat(),
                    "title": f"待审演进提案：{cs.title}",
                    "detail": f"触发源：{cs.origin}",
                    "status": "pending",
                    "changeset_id": str(cs.id),
                }
            )

    for src in sources:
        if src.last_synced_at is None:
            continue
        chg = src.last_change_summary_json or {}
        has_chg = bool(chg.get("has_meaningful_changes"))
        timeline.append(
            {
                "id": f"sync:{src.id}",
                "kind": "auto_sync",
                "timestamp": src.last_synced_at.isoformat(),
                "title": f"数据源巡检：{src.name}",
                "detail": (
                    f"检测到结构/语义变更 (+{chg.get('assets_added', 0)}/~{chg.get('assets_modified', 0)}/-{chg.get('assets_removed', 0)})"
                    if has_chg
                    else f"无结构漂移（每 {src.sync_interval_minutes} 分钟自动巡检）"
                ),
                "status": "drifted" if has_chg else "healthy",
                "source_id": str(src.id),
            }
        )

    for tr in traces[:6]:
        if tr.feedback_signal == "corrected":
            timeline.append(
                {
                    "id": f"trace:{tr.id}",
                    "kind": "trace_feedback",
                    "timestamp": tr.created_at.isoformat(),
                    "title": f"下游 Agent 纠偏反馈（{tr.agent_name}）",
                    "detail": tr.correction_note or tr.question[:100],
                    "status": "feedback",
                }
            )

    timeline.sort(key=lambda e: e["timestamp"], reverse=True)
    timeline = timeline[:15]

    drifted_nodes_count = sum(1 for n in class_nodes if n["drift_status"] == "drifted") + sum(
        1 for m in metric_nodes if m["drift_status"] == "drifted"
    )
    total_usage_hits = sum(int(n["usage_hits"]) for n in class_nodes) + sum(
        int(m["usage_hits"]) for m in metric_nodes
    )

    return {
        "pulsed": run_pulse,
        "pulsed_at": now_iso if run_pulse else None,
        "ontologies": [
            {
                "slug": o.slug,
                "name": o.name,
                "version": o.version,
                "kind": o.kind,
                "updated_at": o.updated_at.isoformat(),
            }
            for o in active_ontos
        ],
        "stats": {
            "published_classes": len(class_nodes),
            "published_metrics": len(metric_nodes),
            "published_relations": len(relation_edges),
            "lineage_edges": len(lineage_edges),
            "drifted_nodes": drifted_nodes_count,
            "pending_evolution_changesets": len(pending_evolution_cs),
            "pending_changesets": len(pending_changesets),
            "total_agent_hits": total_usage_hits,
            "active_auto_sync_sources": sum(1 for s in sources if s.auto_sync_enabled),
        },
        "drift_summary": {
            "has_drift": drift_report["has_drift"],
            "broken_groundings_count": drift_report["broken_groundings_count"],
            "ungrounded_new_assets_count": drift_report["ungrounded_new_assets_count"],
            "changed_sources_count": drift_report["changed_sources_count"],
            "recommended_action": drift_report["recommended_action"],
            "pending_changeset_id": str(pending_evolution_cs[0].id)
            if pending_evolution_cs
            else (str(pending_changesets[0].id) if pending_changesets else None),
        },
        "classes": class_nodes,
        "metrics": metric_nodes,
        "edges": [*relation_edges, *lineage_edges],
        "timeline": timeline,
    }
