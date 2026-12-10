"""CDLC Atomic Changeset Publisher: promotes approved Changesets to Published Ontology with W3C validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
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
    GovernedMetric,
    GroundingLink,
    Ontology,
    OntologyClass,
    OntologyProperty,
    OntologyRelation,
)
from ontopulse.retrieval.sql_firewall import validate_sql_firewall
from ontopulse.w3c.codec import export_ontology_w3c, normalize_xsd_type


async def publish_changeset(
    session: AsyncSession,
    changeset_id: uuid.UUID,
    auto_approve_p2: bool = True,
    approve_all_pending: bool = False,
) -> dict[str, Any]:
    """Atomically apply approved/amended ChangesetItems to the live published Ontology."""
    cs = await session.get(Changeset, changeset_id)
    if cs is None:
        raise ValueError(f"Changeset not found: {changeset_id}")
    if cs.ontology_id is None:
        raise ValueError("Changeset is not associated with a target Ontology")

    onto = await session.get(Ontology, cs.ontology_id)
    if onto is None:
        raise ValueError(f"Target Ontology not found: {cs.ontology_id}")

    items = list(
        (
            await session.scalars(
                select(ChangesetItem).where(ChangesetItem.changeset_id == changeset_id)
            )
        ).all()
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

    # Load existing classes for upsert & relation wiring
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

    classes_published = 0
    relations_published = 0
    rules_published = 0
    metrics_published = 0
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
        if cls is None:
            cls = OntologyClass(
                namespace_id=cs.namespace_id,
                ontology_id=onto.id,
                iri=iri,
                name=cls_name,
                display_name=str(p.get("display_name") or cls_name),
                description=str(p.get("description") or ""),
                domain_tag=str(p.get("domain_tag") or it.domain_tag),
                synonyms=list(p.get("synonyms") or []),
                is_mapped=False,
                human_pinned=pinned,
                status=LifecycleStatus.PUBLISHED,
            )
            session.add(cls)
            await session.flush()
            class_by_name[cls_name] = cls
            existing_props: dict[str, OntologyProperty] = {}
        else:
            if not cls.human_pinned or pinned:
                cls.display_name = str(p.get("display_name") or cls.display_name)
                cls.description = str(p.get("description") or cls.description)
                cls.domain_tag = str(p.get("domain_tag") or cls.domain_tag)
                cls.synonyms = list(p.get("synonyms") or cls.synonyms)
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

        cls.is_mapped = cls.is_mapped or has_query_binding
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
                continue
            rel = OntologyRelation(
                namespace_id=cs.namespace_id,
                ontology_id=onto.id,
                iri=str(p.get("iri") or f"{onto.base_iri}{p['name']}"),
                name=str(p["name"]),
                source_class_id=src_cls.id,
                target_class_id=dst_cls.id,
                cardinality=str(p.get("cardinality") or "N:1"),
                description=str(p.get("description") or ""),
                join_hint=str(p.get("join_hint") or ""),
                human_pinned=pinned,
                status=LifecycleStatus.PUBLISHED,
            )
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
            session.add(rule)
            await session.flush()
            it.entity_id = rule.id
            rules_published += 1

        elif it.entity_kind == "metric":
            sql_expr = str(p.get("sql_expression") or "").strip()
            if not sql_expr:
                continue
            verdict = validate_sql_firewall(sql_expr, max_rows=50)
            if not verdict.allowed:
                continue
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
                metric.ontology_id = onto.id
                metric.bound_class_id = bound_cls.id if bound_cls else metric.bound_class_id
                metric.synonyms = list(p.get("synonyms") or metric.synonyms)
                metric.description = str(p.get("description") or metric.description)
                metric.sql_dialect = str(p.get("sql_dialect") or metric.sql_dialect)
                metric.sql_expression = sql_expr
                metric.unit = str(p.get("unit") or metric.unit)
                metric.time_grain = str(p.get("time_grain") or metric.time_grain)
                metric.status = LifecycleStatus.PUBLISHED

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

    # Bump Ontology version & mark Published
    onto.version = (onto.version + 1) if onto.status == LifecycleStatus.PUBLISHED else onto.version
    onto.status = LifecycleStatus.PUBLISHED
    cs.status = ChangesetStatus.PUBLISHED
    cs.published_version = onto.version
    cs.published_at = datetime.now(UTC)
    await session.flush()

    # Validate published W3C OWL 2 / SHACL / R2RML output via Rust pyoxigraph
    w3c_report = await export_ontology_w3c(session, onto.id)

    return {
        "changeset_id": str(cs.id),
        "ontology_slug": onto.slug,
        "published_version": onto.version,
        "classes_published": classes_published,
        "relations_published": relations_published,
        "rules_published": rules_published,
        "metrics_published": metrics_published,
        "groundings_published": groundings_published,
        "w3c_valid": w3c_report.validation.valid,
        "w3c_issues": [i.model_dump() for i in w3c_report.validation.issues],
    }
