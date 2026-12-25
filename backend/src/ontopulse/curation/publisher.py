"""CDLC Atomic Changeset Publisher: promotes approved Changesets to Published Ontology with W3C validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import (
    ChangesetStatus,
    DecisionStatus,
    GroundingLinkType,
    GroundingTargetKind,
    LifecycleStatus,
)
from ontopulse.models.orm import (
    BusinessRule,
    Changeset,
    ChangesetItem,
    CrossSourceConflict,
    GovernedMetric,
    GroundingLink,
    KnowledgeBinding,
    KnowledgeDoc,
    Namespace,
    Ontology,
    OntologyAction,
    OntologyClass,
    OntologyProperty,
    OntologyQueryOperator,
    OntologyRelation,
    PhysicalAsset,
)
from ontopulse.retrieval.sql_firewall import validate_sql_firewall
from ontopulse.w3c.codec import export_ontology_w3c, normalize_xsd_type

SAFE_METADATA_KEYS = frozenset(
    {"name", "display_name", "description", "synonyms", "aliases", "domain_tag"}
)


def _parse_retire_at(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    try:
        s = str(raw).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError as exc:
        raise HTTPException(422, f"retire_at 须为合法的 RFC3339 时间戳：{raw}") from exc


def _is_safe_metadata_only(
    actionable: list[ChangesetItem],
    existing_classes: dict[str, OntologyClass],
    existing_relations: dict[str, OntologyRelation],
) -> bool:
    """True iff every actionable mutation only touches safe metadata on existing published resources."""
    if not actionable:
        return False
    for it in actionable:
        if it.entity_kind == "conflict":
            continue
        p = dict(it.payload_json or {})
        name = str(p.get("name") or "")
        if it.entity_kind == "class":
            if name not in existing_classes or existing_classes[name].status != LifecycleStatus.PUBLISHED:
                return False
            non_empty_keys = {k for k, v in p.items() if v not in (None, "", [], {})}
            if not non_empty_keys.issubset(SAFE_METADATA_KEYS):
                return False
        elif it.entity_kind == "relation":
            rel = existing_relations.get(name)
            if rel is None or rel.status != LifecycleStatus.PUBLISHED:
                return False
            allowed = {"name", "description", "aliases", "source_class_name", "target_class_name"}
            non_empty_keys = {k for k, v in p.items() if v not in (None, "", [], {})}
            if not non_empty_keys.issubset(allowed):
                return False
        else:
            return False
    return True


async def _apply_changeset(
    session: AsyncSession,
    changeset_id: uuid.UUID,
    preview: bool = False,
    auto_approve_p2: bool = True,
    approve_all_pending: bool = False,
) -> dict[str, Any]:
    """Atomically apply approved/amended ChangesetItems to the live published Ontology."""
    from ontopulse.curation.revisions import basis, snapshot

    cs = await session.get(Changeset, changeset_id, with_for_update=True, populate_existing=True)
    if cs is None:
        raise ValueError(f"Changeset not found: {changeset_id}")
    if cs.ontology_id is None:
        raise ValueError("Changeset is not associated with a target Ontology")

    if cs.status not in {"draft", "in_review"}:
        raise HTTPException(409, "该提案已发布或被新提案替代")
    await session.get(Namespace, cs.namespace_id, with_for_update=True)
    onto = await session.get(Ontology, cs.ontology_id, with_for_update=True, populate_existing=True)
    if onto is None:
        raise ValueError(f"Target Ontology not found: {cs.ontology_id}")

    if onto.namespace_id != cs.namespace_id:
        raise HTTPException(409, "工作空间不一致")
    current = await basis(session, onto)
    if any(cs.summary_json.get(k) != v for k, v in current.items()):
        raise HTTPException(409, "来源或线上版本已变更，请基于最新数据重新生成提案")
    if onto.status == "published" and not preview:
        await snapshot(session, onto, "升级前版本")
    items = list(
        (
            await session.scalars(
                select(ChangesetItem).where(ChangesetItem.changeset_id == changeset_id)
            )
        ).all()
    )

    open_conflicts = (
        await session.scalars(
            select(CrossSourceConflict.title).where(
                CrossSourceConflict.changeset_id == cs.id,
                CrossSourceConflict.resolution_status == "open",
            )
        )
    ).all()
    unresolved = [
        i
        for i in items
        if i.decision_status == "pending"
        and (i.triage_bucket == "p0_conflict" or i.entity_kind == "conflict")
    ]
    if not preview and (open_conflicts or unresolved):
        raise HTTPException(
            409,
            "请先裁决口径分歧，再发布。仍有 "
            + str(max(len(open_conflicts), len(unresolved)))
            + " 项待确认",
        )
    if auto_approve_p2 or approve_all_pending:
        for it in items:
            if it.decision_status == DecisionStatus.PENDING and (
                approve_all_pending or it.triage_bucket == "p2_batch"
            ):
                it.decision_status = DecisionStatus.APPROVED

    actionable = [
        i for i in items if i.decision_status in (DecisionStatus.APPROVED, DecisionStatus.AMENDED)
    ]

    if not any(i.entity_kind != "conflict" for i in actionable):
        raise HTTPException(409, "没有可发布的变更")
    available = {
        a.id: a
        for a in (
            await session.scalars(
                select(PhysicalAsset).where(
                    PhysicalAsset.namespace_id == cs.namespace_id, PhysicalAsset.is_active.is_(True)
                )
            )
        ).all()
    }
    for it in actionable:
        if it.entity_kind in ("playbook", "wiki"):
            if not (
                it.payload_json.get("title")
                or it.payload_json.get("name")
                or it.payload_json.get("slug")
            ):
                raise HTTPException(422, f"{it.entity_kind} 提案缺少标题或名称")
        elif it.entity_kind != "conflict" and not it.payload_json.get("name"):
            raise HTTPException(422, "提案缺少名称")
        for spec in [
            *it.payload_json.get("groundings", []),
            *it.payload_json.get("properties", []),
        ]:
            if spec.get("asset_id"):
                asset = available.get(uuid.UUID(str(spec["asset_id"])))
                if not asset:
                    raise HTTPException(409, "映射已失效，请重新扫描")
                if it.entity_kind == "class" and spec.get("link_type") in {
                    "r2rml_table",
                    "mcp_tool",
                    "api_endpoint",
                }:
                    mapping = spec.get("mapping_spec") or {}
                    key = {"r2rml_table": "table", "mcp_tool": "tool_name", "api_endpoint": "path"}[
                        spec["link_type"]
                    ]
                    if mapping.get(key) != (asset.metadata_json.get(key) or asset.name):
                        raise HTTPException(422, "映射与实际来源不匹配")

    async def clear_links(target: uuid.UUID) -> None:
        await session.execute(
            delete(GroundingLink).where(
                GroundingLink.namespace_id == cs.namespace_id, GroundingLink.target_id == target
            )
        )

    # Load existing classes & relations for upsert, relation wiring & SAFE_METADATA_KEYS check
    existing_classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(OntologyClass.ontology_id == onto.id)
                .options(selectinload(OntologyClass.properties))
            )
        ).all()
    )
    class_by_name: dict[str, OntologyClass] = {c.name: c for c in existing_classes}
    existing_relations = {
        r.name: r
        for r in (
            await session.scalars(
                select(OntologyRelation).where(OntologyRelation.ontology_id == onto.id)
            )
        ).all()
    }
    safe_metadata_only = _is_safe_metadata_only(actionable, class_by_name, existing_relations)

    classes_published = 0
    relations_published = 0
    rules_published = 0
    changed_rules: set[str] = set()
    metrics_published = 0
    operators_published = 0
    playbooks_published = 0
    wikis_published = 0
    groundings_published = 0

    # Pass 1: Upsert Classes, Properties & GroundingLinks
    for it in actionable:
        if it.entity_kind != "class":
            continue
        p = it.payload_json
        cls_name = str(p["name"])
        iri = str(p.get("iri") or f"{onto.base_iri}{cls_name}")
        pinned = bool(it.decision_dossier.get("human_pinned", False))

        cls = class_by_name.get(cls_name)
        entity_kind = str(p.get("entity_kind") or "entity").lower()
        if entity_kind not in ("entity", "observation"):
            entity_kind = "entity"
        identifier_field = str(p["identifier_field"]).strip() if p.get("identifier_field") else None
        query_contract = dict(p.get("query_contract") or p.get("query_contract_json") or {})
        aliases = [str(a).strip() for a in (p.get("aliases") or []) if str(a).strip()]
        has_retire_key = "retire_at" in p
        retire_at = _parse_retire_at(p.get("retire_at")) if has_retire_key else None

        if cls is None:
            cls = OntologyClass(
                namespace_id=cs.namespace_id,
                ontology_id=onto.id,
                iri=iri,
                name=cls_name,
                display_name=str(p.get("display_name") or cls_name),
                description=str(p.get("description") or ""),
                domain_tag=str(p.get("domain_tag") or it.domain_tag),
                entity_kind=entity_kind,
                identifier_field=identifier_field,
                query_contract_json=query_contract,
                synonyms=list(p.get("synonyms") or []),
                aliases=aliases,
                retire_at=retire_at,
                is_mapped=False,
                human_pinned=pinned,
                status=LifecycleStatus.PUBLISHED,
            )
            session.add(cls)
            await session.flush()
            class_by_name[cls_name] = cls
            existing_props: dict[str, OntologyProperty] = {}
        else:
            if cls.human_pinned and not pinned:
                continue
            if not cls.human_pinned or pinned:
                cls.display_name = str(p.get("display_name") or cls.display_name)
                cls.description = str(p.get("description") or cls.description)
                cls.domain_tag = str(p.get("domain_tag") or cls.domain_tag)
                if p.get("entity_kind"):
                    cls.entity_kind = entity_kind
                if identifier_field is not None:
                    cls.identifier_field = identifier_field
                if query_contract:
                    cls.query_contract_json = {**(cls.query_contract_json or {}), **query_contract}
                cls.synonyms = list(p.get("synonyms") or cls.synonyms)
                if "aliases" in p:
                    cls.aliases = aliases
                if has_retire_key:
                    cls.retire_at = retire_at
                cls.human_pinned = cls.human_pinned or pinned
                cls.status = LifecycleStatus.PUBLISHED
            existing_props = {pr.name: pr for pr in cls.properties}

        # Upsert Properties + Column R2RML Groundings
        for prop_spec in p.get("properties") or []:
            prop_name = str(prop_spec["name"])
            canonical_xsd, _ = normalize_xsd_type(str(prop_spec.get("xsd_type", "xsd:string")))
            prop_obj = existing_props.get(prop_name)
            if prop_obj is None:
                prop_obj = OntologyProperty(
                    class_id=cls.id,
                    iri=f"{onto.base_iri}{cls_name}.{prop_name}",
                    name=prop_name,
                    xsd_type=canonical_xsd,
                    description=str(prop_spec.get("description") or ""),
                    enum_values=dict(prop_spec.get("enum_values") or {}),
                    is_required=bool(prop_spec.get("is_required", False)),
                    is_pii=bool(prop_spec.get("is_pii", False)),
                    human_pinned=pinned,
                )
                session.add(prop_obj)
                await session.flush()
                existing_props[prop_name] = prop_obj
            else:
                prop_obj.xsd_type = canonical_xsd
                prop_obj.description = str(prop_spec.get("description") or prop_obj.description)
                if prop_spec.get("enum_values"):
                    prop_obj.enum_values = dict(prop_spec["enum_values"])

            if prop_spec.get("asset_id"):
                await clear_links(prop_obj.id)
                session.add(
                    GroundingLink(
                        namespace_id=cs.namespace_id,
                        target_kind=GroundingTargetKind.PROPERTY,
                        target_id=prop_obj.id,
                        asset_id=uuid.UUID(str(prop_spec["asset_id"])),
                        link_type=GroundingLinkType.R2RML_COLUMN,
                        confidence=float(it.decision_dossier.get("confidence", 0.9)),
                        mapping_spec={"column": prop_name},
                        human_pinned=pinned,
                        status=LifecycleStatus.PUBLISHED,
                    )
                )
                groundings_published += 1

        # Upsert Class Table/API/MCP/Code Groundings & enforce server-derived is_mapped trust boundary
        if p.get("groundings"):
            await clear_links(cls.id)
        has_query_binding = False
        for g_spec in p.get("groundings") or []:
            l_type = str(g_spec.get("link_type", GroundingLinkType.R2RML_TABLE))
            if l_type in (
                GroundingLinkType.R2RML_TABLE,
                GroundingLinkType.API_ENDPOINT,
                GroundingLinkType.MCP_TOOL,
            ):
                has_query_binding = True
            session.add(
                GroundingLink(
                    namespace_id=cs.namespace_id,
                    target_kind=GroundingTargetKind.CLASS,
                    target_id=cls.id,
                    asset_id=uuid.UUID(str(g_spec["asset_id"])),
                    link_type=l_type,
                    confidence=float(it.decision_dossier.get("confidence", 0.9)),
                    mapping_spec=dict(g_spec.get("mapping_spec") or {}),
                    human_pinned=pinned,
                    status=LifecycleStatus.PUBLISHED,
                )
            )
            groundings_published += 1

        if p.get("groundings"):
            cls.is_mapped = has_query_binding
        it.entity_id = cls.id
        classes_published += 1

    await session.flush()

    # Populate pgvector embeddings on published ontology classes when an embedding provider is configured
    if class_by_name:
        from ontopulse.core.llm import get_llm_client

        llm = get_llm_client()
        if llm.is_configured:
            cls_list = list(class_by_name.values())
            vecs = await llm.embed_texts(
                [f"{c.name} {c.display_name} ({c.domain_tag}): {c.description}" for c in cls_list]
            )
            if vecs:
                for c_obj, vec in zip(cls_list, vecs, strict=True):
                    c_obj.embedding = vec

    # Pass 2: Publish Relations & BusinessRules
    for it in actionable:
        p = it.payload_json
        pinned = bool(it.decision_dossier.get("human_pinned", False))
        if it.entity_kind == "relation":
            src_cls = class_by_name.get(str(p.get("source_class_name", "")))
            dst_cls = class_by_name.get(str(p.get("target_class_name", "")))
            if src_cls is None or dst_cls is None:
                raise HTTPException(422, "关系缺少可用的起点或终点，请检查提案")
            prior_rel = await session.scalar(
                select(OntologyRelation).where(
                    OntologyRelation.ontology_id == onto.id, OntologyRelation.name == p["name"]
                )
            )
            if prior_rel and prior_rel.human_pinned and not pinned:
                continue
            res_spec = dict(p.get("resolution_spec") or p.get("resolution_spec_json") or {})
            rel_aliases = [str(a).strip() for a in (p.get("aliases") or []) if str(a).strip()]
            rel_has_retire = "retire_at" in p
            rel_retire_at = _parse_retire_at(p.get("retire_at")) if rel_has_retire else None
            from ontopulse.models.enums import normalize_cardinality

            rel = OntologyRelation(
                namespace_id=cs.namespace_id,
                ontology_id=onto.id,
                iri=str(p.get("iri") or f"{onto.base_iri}{p['name']}"),
                name=str(p["name"]),
                source_class_id=src_cls.id,
                target_class_id=dst_cls.id,
                cardinality=normalize_cardinality(p.get("cardinality")).value,
                description=str(p.get("description") or ""),
                join_hint=str(p.get("join_hint") or ""),
                resolution_spec_json=res_spec,
                aliases=rel_aliases,
                retire_at=rel_retire_at,
                human_pinned=pinned,
                status=LifecycleStatus.PUBLISHED,
            )
            if prior_rel:
                for field in (
                    "source_class_id",
                    "target_class_id",
                    "cardinality",
                    "description",
                    "join_hint",
                    "resolution_spec_json",
                    "human_pinned",
                ):
                    if field == "resolution_spec_json" and not res_spec:
                        continue
                    setattr(prior_rel, field, getattr(rel, field))
                if "aliases" in p:
                    prior_rel.aliases = rel_aliases
                if rel_has_retire:
                    prior_rel.retire_at = rel_retire_at
                rel = prior_rel
            session.add(rel)
            await session.flush()
            it.entity_id = rel.id
            relations_published += 1

        elif it.entity_kind == "rule":
            target_cls = class_by_name.get(str(p.get("target_class_name", "")))
            rule = BusinessRule(
                namespace_id=cs.namespace_id,
                ontology_id=onto.id,
                target_class_id=target_cls.id if target_cls else None,
                name=str(p["name"]),
                rule_type=str(p.get("rule_type") or "constraint"),
                description=str(p.get("description") or ""),
                expression=str(p.get("expression") or ""),
                human_pinned=pinned,
                status=LifecycleStatus.PUBLISHED,
            )
            prior_rule = await session.scalar(
                select(BusinessRule).where(
                    BusinessRule.ontology_id == onto.id, BusinessRule.name == p["name"]
                )
            )
            if prior_rule:
                if prior_rule.human_pinned and not pinned:
                    continue
                meaning = ("target_class_id", "rule_type", "description", "expression")
                if any(getattr(prior_rule, f) != getattr(rule, f) for f in meaning):
                    changed_rules.add(rule.name)
                for field in (*meaning, "human_pinned"):
                    setattr(prior_rule, field, getattr(rule, field))
                rule = prior_rule
            session.add(rule)
            await session.flush()
            it.entity_id = rule.id
            rules_published += 1

        elif it.entity_kind in {"action", "retire_action", "import"}:
            from .manual import apply_manual

            await apply_manual(session, onto, cs, it)
        elif it.entity_kind == "metric":
            sql_expr = str(p.get("sql_expression") or "").strip()
            if not sql_expr:
                raise HTTPException(422, "指标缺少计算表达式")
            verdict = validate_sql_firewall(sql_expr, max_rows=50)
            if not verdict.allowed:
                raise HTTPException(422, verdict.reason)
            m_name = str(p["name"]).strip()
            bound_cls = class_by_name.get(str(p.get("bound_class_name") or ""))
            if bound_cls is None:
                for dep_nm in p.get("dependent_classes") or []:
                    bound_cls = class_by_name.get(str(dep_nm))
                    if bound_cls is not None:
                        break

            metric = await session.scalar(
                select(GovernedMetric).where(
                    GovernedMetric.namespace_id == cs.namespace_id,
                    GovernedMetric.name == m_name,
                )
            )
            if metric is None:
                metric = GovernedMetric(
                    namespace_id=cs.namespace_id,
                    ontology_id=onto.id,
                    bound_class_id=bound_cls.id if bound_cls else None,
                    name=m_name,
                    synonyms=list(p.get("synonyms") or []),
                    description=str(p.get("description") or ""),
                    sql_dialect=str(p.get("sql_dialect") or "postgres"),
                    sql_expression=sql_expr,
                    unit=str(p.get("unit") or ""),
                    time_grain=str(p.get("time_grain") or ""),
                    status=LifecycleStatus.PUBLISHED,
                )
                session.add(metric)
                await session.flush()
            else:
                if metric.ontology_id != onto.id:
                    raise HTTPException(409, "同名指标已有其他归属")
                if metric.human_pinned and not pinned:
                    continue
                if p.get("groundings"):
                    await clear_links(metric.id)
                metric.ontology_id = onto.id
                metric.bound_class_id = bound_cls.id if bound_cls else metric.bound_class_id
                metric.synonyms = list(p.get("synonyms") or metric.synonyms)
                metric.description = str(p.get("description") or metric.description)
                metric.sql_dialect = str(p.get("sql_dialect") or metric.sql_dialect)
                metric.sql_expression = sql_expr
                metric.unit = str(p.get("unit") or metric.unit)
                metric.time_grain = str(p.get("time_grain") or metric.time_grain)
                metric.status = LifecycleStatus.PUBLISHED

            if "parameters" in p:
                if not isinstance(p["parameters"], dict) or any(
                    not isinstance(v, dict) or not v.get("field") for v in p["parameters"].values()
                ):
                    raise HTTPException(422, "指标筛选字段不完整")
                metric.parameters = p["parameters"]
            metric.human_pinned = pinned or bool(metric.human_pinned)
            await session.flush()
            for g_spec in p.get("groundings") or []:
                if not g_spec.get("asset_id"):
                    continue
                session.add(
                    GroundingLink(
                        namespace_id=cs.namespace_id,
                        target_kind=GroundingTargetKind.METRIC,
                        target_id=metric.id,
                        asset_id=uuid.UUID(str(g_spec["asset_id"])),
                        link_type=str(g_spec.get("link_type") or GroundingLinkType.CODE_SQL),
                        confidence=float(it.decision_dossier.get("confidence", 0.88)),
                        mapping_spec=dict(g_spec.get("mapping_spec") or {}),
                        human_pinned=pinned,
                        status=LifecycleStatus.PUBLISHED,
                    )
                )
                groundings_published += 1

            it.entity_id = metric.id
            metrics_published += 1

        elif it.entity_kind == "operator":
            op_name = str(p["name"]).strip()
            bound_name = str(p.get("bound_class_name") or p.get("bound_object") or "").strip()
            bound_cls = class_by_name.get(bound_name) if bound_name else None
            prior_op = await session.scalar(
                select(OntologyQueryOperator).where(
                    OntologyQueryOperator.ontology_id == onto.id,
                    OntologyQueryOperator.name == op_name,
                )
            )
            if prior_op and prior_op.human_pinned and not pinned:
                continue
            ds_id_raw = p.get("data_source_id")
            ds_uuid: uuid.UUID | None = None
            if ds_id_raw:
                try:
                    ds_uuid = uuid.UUID(str(ds_id_raw))
                except ValueError:
                    ds_uuid = None
            op_binding_kind = str(p.get("binding_kind") or "rest_api").lower()
            op_binding_spec = dict(p.get("binding_spec") or p.get("binding_spec_json") or {})
            op_input_schema = dict(p.get("input_schema") or p.get("input_schema_json") or {})
            op_qc = dict(p.get("query_contract") or p.get("query_contract_json") or {})
            op_aliases = [str(a).strip() for a in (p.get("aliases") or []) if str(a).strip()]
            op_has_retire = "retire_at" in p
            op_retire_at = _parse_retire_at(p.get("retire_at")) if op_has_retire else None

            if prior_op is None:
                op_row = OntologyQueryOperator(
                    namespace_id=cs.namespace_id,
                    ontology_id=onto.id,
                    bound_class_id=bound_cls.id if bound_cls else None,
                    data_source_id=ds_uuid,
                    iri=str(p.get("iri") or f"{onto.base_iri}op/{op_name}"),
                    name=op_name,
                    display_name=str(
                        p.get("display_name")
                        or (f"{bound_cls.name}.{op_name}" if bound_cls else op_name)
                    ),
                    description=str(p.get("description") or ""),
                    domain_tag=str(p.get("domain_tag") or it.domain_tag or "general"),
                    binding_kind=op_binding_kind,
                    binding_spec_json=op_binding_spec,
                    input_schema_json=op_input_schema,
                    query_contract_json=op_qc,
                    aliases=op_aliases,
                    retire_at=op_retire_at,
                    human_pinned=pinned,
                    status=LifecycleStatus.PUBLISHED,
                )
                session.add(op_row)
            else:
                op_row = prior_op
                if bound_cls is not None:
                    op_row.bound_class_id = bound_cls.id
                if ds_uuid is not None:
                    op_row.data_source_id = ds_uuid
                if p.get("display_name"):
                    op_row.display_name = str(p["display_name"])
                if "description" in p:
                    op_row.description = str(p.get("description") or "")
                if p.get("domain_tag"):
                    op_row.domain_tag = str(p["domain_tag"])
                if p.get("binding_kind"):
                    op_row.binding_kind = op_binding_kind
                if op_binding_spec:
                    op_row.binding_spec_json = op_binding_spec
                if op_input_schema:
                    op_row.input_schema_json = op_input_schema
                if op_qc:
                    op_row.query_contract_json = op_qc
                if "aliases" in p:
                    op_row.aliases = op_aliases
                if op_has_retire:
                    op_row.retire_at = op_retire_at
                op_row.human_pinned = pinned or bool(op_row.human_pinned)
                op_row.status = LifecycleStatus.PUBLISHED
            await session.flush()
            it.entity_id = op_row.id
            operators_published += 1

    # Pass 5: Upsert Governed Playbooks & Concept Wikis + Bindings
    from ontopulse.retrieval.playbooks import (
        VALID_DOC_ORIGINS,
        _normalize_bindings,
        doc_content_hash,
        mark_drifted_docs_stale,
        slugify_doc_name,
    )

    refreshed: set[uuid.UUID] = set()
    for it in actionable:
        if it.entity_kind not in ("playbook", "wiki"):
            continue
        p = dict(it.payload_json or {})
        doc_kind = it.entity_kind
        title = str(p.get("title") or p.get("name") or p.get("slug") or "").strip()
        slug_val = slugify_doc_name(str(p.get("slug") or p.get("name") or title), prefix=doc_kind)
        content_md = str(p.get("content_markdown") or p.get("content") or "")
        summary = str(p.get("summary") or "")
        origin = str(p.get("origin") or ("extracted" if doc_kind == "playbook" else "synthesized")).lower()
        if origin not in VALID_DOC_ORIGINS:
            origin = "manual"
        pinned = bool(p.get("human_pinned", it.decision_dossier.get("human_pinned", False)))
        source_asset_id_val: uuid.UUID | None = None
        if p.get("source_asset_id"):
            try:
                source_asset_id_val = uuid.UUID(str(p["source_asset_id"]))
            except ValueError:
                source_asset_id_val = None

        prior_doc = await session.scalar(
            select(KnowledgeDoc).where(
                KnowledgeDoc.namespace_id == cs.namespace_id,
                KnowledgeDoc.slug == slug_val,
            )
        )
        digest_val = doc_content_hash(content_md, title=title, summary=summary)
        rewritten = prior_doc is None or prior_doc.content_markdown != content_md
        if prior_doc is None:
            doc_row = KnowledgeDoc(
                namespace_id=cs.namespace_id,
                ontology_id=onto.id,
                slug=slug_val,
                kind=doc_kind,
                origin=origin,
                title=title,
                summary=summary,
                content_markdown=content_md,
                when_to_use=str(p.get("when_to_use") or ""),
                triggers=[str(t).strip() for t in (p.get("triggers") or []) if str(t).strip()],
                steps_json=list(p.get("steps") or p.get("steps_json") or []),
                view_slugs=[str(v).strip() for v in (p.get("view_slugs") or []) if str(v).strip()],
                source_url=str(p["source_url"]).strip() if p.get("source_url") else None,
                source_asset_id=source_asset_id_val,
                source_anchors=[str(a).strip() for a in (p.get("source_anchors") or []) if str(a).strip()],
                content_hash=digest_val,
                is_stale=False,
                stale_reason="",
                human_pinned=pinned,
                status=LifecycleStatus.PUBLISHED,
            )
            session.add(doc_row)
        else:
            doc_row = prior_doc
            # Respect human_pinned unless explicitly amended/pinned by human decision
            if not (prior_doc.human_pinned and it.decision_status != DecisionStatus.AMENDED and not pinned):
                doc_row.ontology_id = onto.id
                doc_row.kind = doc_kind
                doc_row.origin = origin
                doc_row.title = title
                doc_row.summary = summary
                doc_row.content_markdown = content_md
                if "when_to_use" in p:
                    doc_row.when_to_use = str(p.get("when_to_use") or "")
                if "triggers" in p:
                    doc_row.triggers = [str(t).strip() for t in (p.get("triggers") or []) if str(t).strip()]
                if "steps" in p or "steps_json" in p:
                    doc_row.steps_json = list(p.get("steps") or p.get("steps_json") or [])
                if "view_slugs" in p:
                    doc_row.view_slugs = [str(v).strip() for v in (p.get("view_slugs") or []) if str(v).strip()]
                if "source_url" in p:
                    doc_row.source_url = str(p["source_url"]).strip() if p.get("source_url") else None
                if source_asset_id_val is not None:
                    doc_row.source_asset_id = source_asset_id_val
                if "source_anchors" in p:
                    doc_row.source_anchors = [
                        str(a).strip() for a in (p.get("source_anchors") or []) if str(a).strip()
                    ]
                doc_row.content_hash = digest_val
                if rewritten or it.decision_status == DecisionStatus.AMENDED:
                    doc_row.is_stale = False
                    doc_row.stale_reason = ""
                doc_row.human_pinned = pinned or bool(doc_row.human_pinned)
                doc_row.status = LifecycleStatus.PUBLISHED
        await session.flush()

        if rewritten and doc_row.content_markdown == content_md:
            refreshed.add(doc_row.id)
        raw_bindings = p.get("bindings")
        if raw_bindings is not None:
            default_role = "playbook_uses" if doc_kind == "playbook" else "primary_wiki"
            norm_b = _normalize_bindings(raw_bindings, default_role=default_role)
            await session.execute(delete(KnowledgeBinding).where(KnowledgeBinding.doc_id == doc_row.id))
            for b in norm_b:
                session.add(
                    KnowledgeBinding(
                        namespace_id=cs.namespace_id,
                        doc_id=doc_row.id,
                        target_kind=b["target_kind"],
                        target_name=b["target_name"],
                        binding_role=b["binding_role"],
                    )
                )
            await session.flush()

        it.entity_id = doc_row.id
        if doc_kind == "playbook":
            playbooks_published += 1
        else:
            wikis_published += 1

    await session.flush()
    if changed_rules:
        await mark_drifted_docs_stale(
            session, cs.namespace_id, set(), changed_rules=changed_rules,
            ontology_id=onto.id, refreshed_ids=refreshed, reason="引用的业务规则已变更，请复核正文",
        )
    samples = []
    for it in actionable:
        if it.entity_kind == "recipe":
            from ontopulse.retrieval.plans import publish_plan

            it.entity_id, answer, checksum = await publish_plan(session, onto, it.payload_json)
            samples.append(
                {"name": it.payload_json["name"], "answer": answer, "checksum": checksum}
            )
    # Bump Ontology version & mark Published
    onto.version = (onto.version + 1) if onto.status == LifecycleStatus.PUBLISHED else onto.version
    # Retirement cascade check: relations must retire no later than their endpoints
    pub_rels_check = list(
        (
            await session.scalars(
                select(OntologyRelation).where(
                    OntologyRelation.ontology_id == onto.id,
                    OntologyRelation.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    cls_by_id_check = {c.id: c for c in class_by_name.values()}
    for r_chk in pub_rels_check:
        for ep_id in (r_chk.source_class_id, r_chk.target_class_id):
            ep_cls = cls_by_id_check.get(ep_id)
            if ep_cls and ep_cls.retire_at is not None and (
                r_chk.retire_at is None or r_chk.retire_at > ep_cls.retire_at
            ):
                raise HTTPException(
                    422,
                    f"级联退场校验失败：关系「{r_chk.name}」的退场时间不得晚于端点对象「{ep_cls.name}」({ep_cls.retire_at.isoformat()})",
                )

    onto.status = LifecycleStatus.PUBLISHED
    cs.status = ChangesetStatus.PUBLISHED
    cs.published_version = onto.version
    cs.published_at = datetime.now(UTC)
    await session.flush()

    # Validate published W3C OWL 2 / SHACL / R2RML output via Rust pyoxigraph
    w3c_report = await export_ontology_w3c(session, onto.id)

    if not w3c_report.validation.valid:
        raise HTTPException(409, "本体结构验证未通过，已取消发布")
    return {
        "samples": samples,
        "unresolved": max(len(open_conflicts), len(unresolved)),
        "changeset_id": str(cs.id),
        "ontology_slug": onto.slug,
        "published_version": onto.version,
        "classes_published": classes_published,
        "relations_published": relations_published,
        "rules_published": rules_published,
        "metrics_published": metrics_published,
        "operators_published": operators_published,
        "playbooks_published": playbooks_published,
        "wikis_published": wikis_published,
        "groundings_published": groundings_published,
        "safe_metadata_only": safe_metadata_only,
        "w3c_valid": w3c_report.validation.valid,
        "w3c_issues": [i.model_dump() for i in w3c_report.validation.issues],
    }


async def _metrics(session: AsyncSession, onto: Ontology) -> dict[str, Any]:
    from ontopulse.retrieval.federated_sql import execute_federated_sql

    values = {}
    for metric in (
        await session.scalars(
            select(GovernedMetric).where(
                GovernedMetric.ontology_id == onto.id, GovernedMetric.status == "published"
            )
        )
    ).all():
        result = await execute_federated_sql(
            session, onto.namespace_id, metric.sql_expression, max_rows=2
        )
        rows = result.get("rows", [])
        values[metric.name] = {
            "value": next(iter(rows[0].values()), None) if rows and len(rows) == 1 else None,
            "field": next(iter(rows[0]), None) if rows and len(rows[0]) == 1 else None,
            "label": next(
                (
                    alias
                    for alias in metric.synonyms or []
                    if isinstance(alias, str)
                    and alias != metric.name
                    and not alias.startswith("指标口径")
                ),
                metric.name,
            ),
            "unit": metric.unit,
            "ok": bool(
                result.get("ok")
                and len(rows) == 1
                and len(rows[0]) == 1
                and next(iter(rows[0].values())) is not None
            ),
        }
    return values


async def publish_changeset(
    session: AsyncSession,
    changeset_id: uuid.UUID,
    auto_approve_p2: bool = True,
    approve_all_pending: bool = False,
    *,
    preview: bool = False,
    digest: str | None = None,
    strict_quality_gate: bool = False,
) -> dict[str, Any]:
    from ontopulse.core.auth import actor
    from ontopulse.core.config import get_settings
    from ontopulse.curation.revisions import snapshot
    from ontopulse.curation.semantic_review import run_semantic_review
    from ontopulse.evaluation.evaluator import run_evaluation_suite
    from ontopulse.models.orm import EvalRun

    if not preview and get_settings().env == "production" and not digest:
        raise HTTPException(409, "请先试算，再携带本次试算摘要发布")
    cs = await session.get(Changeset, changeset_id, with_for_update=True, populate_existing=True)
    if cs is None or cs.ontology_id is None:
        raise HTTPException(404, "提案或目标本体不存在")
    if (
        not preview
        and cs.created_by
        and cs.created_by not in ("local", "admin")
        and actor.get() == cs.created_by
    ):
        raise HTTPException(403, "禁止自审：提案提交人与发布审批人不能为同一身份")
    nsid = cs.namespace_id
    onto = await session.get(Ontology, cs.ontology_id)
    if not onto or onto.namespace_id != nsid:
        raise HTTPException(404, "本体不存在")
    before = await _metrics(session, onto) if preview else {}
    checkpoint = await session.begin_nested()
    try:
        report = await _apply_changeset(
            session, changeset_id, preview, auto_approve_p2, approve_all_pending
        )
        safe_only = bool(report.get("safe_metadata_only"))
        latest_pass = (
            await session.scalar(
                select(EvalRun)
                .where(
                    EvalRun.namespace_id == nsid,
                    EvalRun.is_preview.is_(False),
                    EvalRun.score >= 1.0,
                )
                .order_by(EvalRun.created_at.desc())
                .limit(1)
            )
            if safe_only
            else None
        )
        inherited_pass = bool(safe_only and latest_pass is not None)
        if inherited_pass and latest_pass is not None:
            after = {}
            run = latest_pass
        else:
            after = await _metrics(session, onto)
            run = await run_evaluation_suite(
                session, nsid, changeset_id, auto_generate_if_empty=False, staged=True
            )
        import hashlib
        import json

        reviewed = (
            await session.execute(
                select(ChangesetItem.id, ChangesetItem.decision_status, ChangesetItem.payload_json)
                .where(ChangesetItem.changeset_id == changeset_id)
                .order_by(ChangesetItem.id)
            )
        ).all()
        from ontopulse.evaluation.evaluator import BUSINESS_CHECKS as checks

        live = set()
        fixed = set()
        for r in run.results_json:
            if r.get("target") and any(a["type"] in checks for a in r["assertions"]):
                (live if r["mode"] in ("live", "historical") else fixed).add(r["target"])
        dynamic = live - fixed
        data = [
            changeset_id,
            report["published_version"],
            run.suite_hash,
            {k: v for k, v in after.items() if k not in dynamic},
            [s for s in report["samples"] if s["name"] not in dynamic],
            [tuple(row) for row in reviewed],
        ]
        # Bind approval to the exact recipe and destination exercised during preview.
        if any(row.payload_json.get("binding_kind") for row in reviewed):
            data.append(
                [
                    (a.name, a.policy_json)
                    for a in await session.scalars(
                        select(OntologyAction)
                        .where(OntologyAction.ontology_id == onto.id)
                        .order_by(OntologyAction.name)
                    )
                ]
            )
        report["digest"] = hashlib.sha256(
            json.dumps(data, sort_keys=True, default=str).encode()
        ).hexdigest()
        if digest and digest != report["digest"]:
            raise HTTPException(409, "试算后口径、结果或检查项已变化，请重新试算")
        failures = [r["name"] for r in run.results_json if not r["passed"]]
        failures.extend(name for name, result in after.items() if not result["ok"])
        business = [
            {"question": r["question"], "answer": r["answer_preview"], "passed": r["passed"]}
            for r in run.results_json
            if any(a["type"] in checks for a in r["assertions"])
        ]
        if get_settings().require_business_checks and not business and not inherited_pass:
            failures.append("请添加至少一个精确业务样本")
        elif get_settings().require_business_checks and not inherited_pass:
            for kind, payload in (
                await session.execute(
                    select(ChangesetItem.entity_kind, ChangesetItem.payload_json).where(
                        ChangesetItem.changeset_id == changeset_id,
                        ChangesetItem.decision_status.in_(["approved", "amended"]),
                    )
                )
            ).all():
                if kind in ("recipe", "metric") and payload.get("name") not in live | fixed:
                    failures.append(f"{payload.get('name')} 尚无对应业务检查")

        sem_report = await run_semantic_review(session, nsid, ontology_id=onto.id)
        report["semantic_review"] = sem_report
        changed_relations = set(
            (
                await session.scalars(
                    select(ChangesetItem.payload_json["name"].astext).where(
                        ChangesetItem.changeset_id == changeset_id,
                        ChangesetItem.entity_kind == "relation",
                        ChangesetItem.decision_status.in_(["approved", "amended"]),
                    )
                )
            ).all()
        )
        if not strict_quality_gate:
            failures.extend(
                f["message"]
                for f in sem_report.get("findings", [])
                if f["rule"] == "relation_endpoint" and f["target"] in changed_relations
            )
        if strict_quality_gate and not safe_only:
            for f in sem_report.get("findings") or []:
                if f.get("severity") == "error":
                    failures.append(f"语义门禁[{f.get('rule')}]: {f.get('target')} - {f.get('message')}")
            # Also block if any mapped class in this ontology has a previously-probed `degraded` status
            pub_classes = list(
                (
                    await session.scalars(
                        select(OntologyClass).where(
                            OntologyClass.ontology_id == onto.id,
                            OntologyClass.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            for pc in pub_classes:
                caps = (pc.query_contract_json or {}).get("capabilities")
                if isinstance(caps, dict) and caps.get("status") == "degraded":
                    failures.append(
                        f"能力探测门禁: 对象「{pc.name}」最近一次探活状态为 degraded ({caps.get('error_code') or 'unknown'})"
                    )
        report.update(
            inherited_pass=inherited_pass,
            business=business,
            before=before,
            after=after,
            failures=failures,
            checks=run.total_scenarios,
            passed=run.passed_scenarios,
            ready=not failures and not report["unresolved"],
        )
        if preview:
            values = {
                k: getattr(run, k)
                for k in (
                    "namespace_id",
                    "changeset_id",
                    "suite_hash",
                    "total_scenarios",
                    "passed_scenarios",
                    "score",
                    "results_json",
                    "delta_score",
                    "baseline_run_id",
                )
            }
            values["changeset_id"] = changeset_id
            await checkpoint.rollback()
            trial = EvalRun(**values, is_preview=True)
            session.add(trial)
            await session.flush()
            report["eval_run_id"] = str(trial.id)
        else:
            if failures:
                raise HTTPException(409, "以下验证未通过，保留线上版本：" + "、".join(failures))
            cs.summary_json = {
                **cs.summary_json,
                "checks": run.total_scenarios,
                "passed": run.passed_scenarios,
                "inherited_pass": inherited_pass,
            }
            await snapshot(session, onto, cs.title)
            await checkpoint.commit()
        return report
    except Exception:
        if checkpoint.is_active:
            await checkpoint.rollback()
        raise
