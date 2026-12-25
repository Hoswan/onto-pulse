"""Ontology mining orchestrator persisting Changesets, DecisionDossiers, Conflicts, and initial Co-pilot agenda."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.knowledge_guidance import PLAYBOOK_WRITING_GUIDE, WIKI_WRITING_GUIDE
from ontopulse.core.logging import get_logger
from ontopulse.core.security import decrypt_config
from ontopulse.curation.revisions import basis
from ontopulse.mining.agents import run_multi_agent_synthesis
from ontopulse.models.enums import (
    ChangesetOrigin,
    ChangesetStatus,
    ConflictResolutionStatus,
    DecisionStatus,
    LifecycleStatus,
    OntologyKind,
    TriageBucket,
)
from ontopulse.models.orm import (
    Changeset,
    ChangesetItem,
    CrossSourceConflict,
    CurationMessage,
    DataSource,
    DocumentChunk,
    Namespace,
    Ontology,
    OntologyClass,
    PhysicalAsset,
)

logger = get_logger(__name__)


async def _load_mining_inputs(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    source_ids: list[uuid.UUID] | None = None,
) -> tuple[Namespace, list[PhysicalAsset], list[DocumentChunk], list[DataSource]]:
    ns = await session.get(Namespace, namespace_id)
    if ns is None:
        raise ValueError(f"Namespace not found: {namespace_id}")

    asset_stmt = select(PhysicalAsset).where(
        PhysicalAsset.namespace_id == namespace_id,
        PhysicalAsset.is_active.is_(True),
    )
    if source_ids:
        asset_stmt = asset_stmt.where(PhysicalAsset.data_source_id.in_(source_ids))
    assets = list((await session.scalars(asset_stmt)).all())

    asset_ids = [a.id for a in assets]
    chunks: list[DocumentChunk] = []
    if asset_ids:
        chunks = list(
            (
                await session.scalars(
                    select(DocumentChunk).where(DocumentChunk.asset_id.in_(asset_ids))
                )
            ).all()
        )

    src_stmt = select(DataSource).where(DataSource.namespace_id == namespace_id)
    if source_ids:
        src_stmt = src_stmt.where(DataSource.id.in_(source_ids))
    sources = list((await session.scalars(src_stmt)).all())
    return ns, assets, chunks, sources


async def extract_mining_baseline(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    ontology_slug: str = "enterprise-domain",
    ontology_name: str = "Enterprise Domain Ontology",
    source_ids: list[uuid.UUID] | None = None,
    prompt: str = "",
) -> dict[str, Any]:
    """Run stateless deterministic L1 structural mining without persisting a half-baked Changeset.

    Designed as Stage 1 of the unified `onto-mine` Agent Skill (L1 structural baseline + L2 deep
    semantic/logic mining). Returns an `ExternalProposalItem`-compatible `items` array that the
    coding agent can directly inspect, refine, enrich with L2 rules/metrics/operators/wikis, and
    submit as a single unified Changeset via `ontopulse proposal submit`.
    """
    ns, assets, chunks, sources = await _load_mining_inputs(session, namespace_id, source_ids)

    onto = await session.scalar(
        select(Ontology).where(
            Ontology.namespace_id == namespace_id, Ontology.slug == ontology_slug
        )
    )
    if onto is None:
        # Prefer existing induced domain ontology so incremental mining keeps continuity
        existing_induced = await session.scalar(
            select(Ontology)
            .where(Ontology.namespace_id == namespace_id, Ontology.kind == OntologyKind.INDUCED)
            .order_by(Ontology.status.desc(), Ontology.version.desc(), Ontology.created_at.asc())
        )
        if existing_induced is not None and ontology_slug == "enterprise-domain":
            onto = existing_induced

    effective_slug = onto.slug if onto is not None else ontology_slug
    effective_name = onto.name if onto is not None else ontology_name
    base_iri = (
        onto.base_iri
        if onto is not None
        else f"https://ontopulse.dev/ns/{ns.slug}/{effective_slug}#"
    )

    pinned_classes: set[str] = set()
    if onto is not None:
        pinned_classes = set(
            (
                await session.scalars(
                    select(OntologyClass.name).where(
                        OntologyClass.ontology_id == onto.id,
                        OntologyClass.human_pinned.is_(True),
                    )
                )
            ).all()
        )

    bundle = await run_multi_agent_synthesis(
        assets=assets,
        chunks=chunks,
        base_iri=base_iri,
        pinned_class_names=pinned_classes,
        user_prompt=prompt,
    )

    from ontopulse.mining.knowledge import enrich_mining_with_playbooks_and_wikis

    doc_stats = await enrich_mining_with_playbooks_and_wikis(
        session=session,
        namespace_id=namespace_id,
        assets=assets,
        chunks=chunks,
        bundle=bundle,
    )
    bundle.stats.update(
        {
            "playbooks_mined": doc_stats["playbooks_mined"],
            "wikis_mined": doc_stats["wikis_mined"],
            "wikis_upgraded": doc_stats["wikis_upgraded"],
            "proposals_total": len(bundle.proposals),
            "conflicts_total": len(bundle.conflicts),
        }
    )

    items: list[dict[str, Any]] = []
    for conf in bundle.conflicts:
        items.append(
            {
                "entity_kind": "conflict",
                "operation": "resolve",
                "domain_tag": conf.domain_tag,
                "triage_bucket": TriageBucket.P0_CONFLICT.value,
                "payload": {
                    "title": conf.title,
                    "conflict_type": conf.conflict_type.value,
                    "severity": conf.severity.value,
                    "description": conf.description,
                    "involved_refs": conf.involved_refs,
                },
                "rationale": conf.description,
                "confidence": 0.95,
                "evidences": [e.model_dump() for e in conf.evidences],
                "open_questions": [conf.open_question] if conf.open_question else [],
            }
        )
    for prop in bundle.proposals:
        dossier = prop.dossier.model_dump()
        items.append(
            {
                "entity_kind": prop.entity_kind,
                "operation": prop.operation,
                "domain_tag": prop.domain_tag,
                "triage_bucket": (
                    prop.triage_bucket.value
                    if hasattr(prop.triage_bucket, "value")
                    else str(prop.triage_bucket)
                ),
                "payload": prop.payload,
                "rationale": dossier.get("rationale", ""),
                "confidence": float(dossier.get("confidence", 0.85)),
                "evidences": dossier.get("evidences", []),
                "open_questions": dossier.get("open_questions", []),
            }
        )

    asset_counts: dict[uuid.UUID, int] = {}
    for a in assets:
        asset_counts[a.data_source_id] = asset_counts.get(a.data_source_id, 0) + 1

    source_summaries: list[dict[str, Any]] = []
    codebase_sources: list[dict[str, Any]] = []
    document_sources: list[dict[str, Any]] = []
    for src in sources:
        cfg: dict[str, Any] = {}
        try:
            cfg = decrypt_config(src.encrypted_config)
        except Exception:
            cfg = {}
        local_path = str(cfg.get("path") or cfg.get("repo_path") or "").strip()
        summary_entry = {
            "id": str(src.id),
            "name": src.name,
            "kind": str(src.kind),
            "description": src.description or "",
            "assets_count": asset_counts.get(src.id, 0),
        }
        if local_path:
            summary_entry["local_path"] = local_path
        source_summaries.append(summary_entry)
        if str(src.kind) == "codebase":
            codebase_sources.append(summary_entry)
        elif str(src.kind) == "documents":
            document_sources.append(summary_entry)

    from ontopulse.api.governance import discover_action_candidates

    write_action_candidates = await discover_action_candidates(session, ns)

    return {
        "ok": True,
        "mining_stage": "l1_baseline",
        "mining_mode": "agent_l1_l2",
        "namespace": ns.slug,
        "ontology_slug": effective_slug,
        "ontology_name": effective_name,
        "existing_ontology": onto is not None,
        "pinned_classes": sorted(pinned_classes),
        "stats": bundle.stats,
        "sources": source_summaries,
        "items": items,
        "l2_guidance": {
            "instructions": (
                "Stage 1 (L1) deterministic structural extraction is complete. Preserve valid L1 "
                "objects, columns, PII markers, ORM/FK/business-key relations, and P0 conflicts; "
                "then perform Stage 2 (L2) deep mining on the codebase, documents, and live samples "
                "to enrich bilingual descriptions and add state-machine/SoD rules, governed metrics, "
                "read-only QueryOperators (with sample_params), governed write Actions (entity_kind='action'), "
                "Concept Wikis following l2_guidance.wiki_writing, and complete Scenario Playbooks "
                "following l2_guidance.playbook_writing. "
                "Submit ONE unified proposal with `mining_mode: \"agent_l1_l2\"`."
            ),
            "wiki_writing": WIKI_WRITING_GUIDE,
            "playbook_writing": PLAYBOOK_WRITING_GUIDE,
            "missing_l2_dimensions": [
                "State machines, lifecycle transitions & authorization/SoD rules (entity_kind='rule')",
                "Frontend vs. backend validation discrepancies (entity_kind='conflict' or 'rule')",
                "Governed business KPIs with validated SQL (entity_kind='metric')",
                "Parameterized read-only QueryOperators with sample_params (entity_kind='operator')",
                "Controlled write Actions with guardrails & approval policies (entity_kind='action')",
                "Business names, definitions and distinctions for each concept (entity_kind='wiki')",
                "Whole procedures with decision branches and a verifiable handoff (entity_kind='playbook')",
            ],
            "codebase_sources": codebase_sources,
            "document_sources": document_sources,
            "write_action_candidates": write_action_candidates,
        },
    }


async def run_ontology_mining(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    ontology_slug: str = "enterprise-domain",
    ontology_name: str = "Enterprise Domain Ontology",
    source_ids: list[uuid.UUID] | None = None,
    prompt: str = "",
    origin: ChangesetOrigin = ChangesetOrigin.MINING,
) -> Changeset:
    """Execute built-in deterministic L1 structural mining and produce a reviewable Changeset."""
    ns, assets, chunks, _sources = await _load_mining_inputs(session, namespace_id, source_ids)

    # Create or load target Ontology
    onto = await session.scalar(
        select(Ontology).where(
            Ontology.namespace_id == namespace_id, Ontology.slug == ontology_slug
        )
    )
    if onto is None:
        onto = Ontology(
            namespace_id=namespace_id,
            slug=ontology_slug,
            name=ontology_name,
            base_iri=f"https://ontopulse.dev/ns/{ns.slug}/{ontology_slug}#",
            description=prompt or f"Domain ontology for namespace {ns.slug}",
            kind=OntologyKind.INDUCED,
            status=LifecycleStatus.DRAFT,
            version=1,
        )
        session.add(onto)
        await session.flush()

    base = await basis(session, onto)
    # Respect previously human-pinned classes so re-mining never overwrites human judgments
    pinned_classes = set(
        (
            await session.scalars(
                select(OntologyClass.name).where(
                    OntologyClass.ontology_id == onto.id,
                    OntologyClass.human_pinned.is_(True),
                )
            )
        ).all()
    )

    bundle = await run_multi_agent_synthesis(
        assets=assets,
        chunks=chunks,
        base_iri=onto.base_iri,
        pinned_class_names=pinned_classes,
        user_prompt=prompt,
    )

    from ontopulse.mining.knowledge import enrich_mining_with_playbooks_and_wikis

    doc_stats = await enrich_mining_with_playbooks_and_wikis(
        session=session,
        namespace_id=namespace_id,
        assets=assets,
        chunks=chunks,
        bundle=bundle,
    )
    bundle.stats.update(
        {
            "playbooks_mined": doc_stats["playbooks_mined"],
            "wikis_mined": doc_stats["wikis_mined"],
            "wikis_upgraded": doc_stats["wikis_upgraded"],
            "proposals_total": len(bundle.proposals),
            "conflicts_total": len(bundle.conflicts),
        }
    )

    p0_count = sum(
        1 for p in bundle.proposals if p.triage_bucket == TriageBucket.P0_CONFLICT
    ) + len(bundle.conflicts)
    p1_count = sum(1 for p in bundle.proposals if p.triage_bucket == TriageBucket.P1_CORE)
    p2_count = sum(1 for p in bundle.proposals if p.triage_bucket == TriageBucket.P2_BATCH)

    mining_mode = (
        "structural_l1_llm_polish" if bundle.stats.get("llm_enhanced") else "structural_l1_only"
    )
    changeset = Changeset(
        namespace_id=namespace_id,
        ontology_id=onto.id,
        title=f"结构预扫提案 (L1): {onto.name} (v{onto.version})",
        origin=origin,
        status=ChangesetStatus.IN_REVIEW,
        summary_json={
            **base,
            **bundle.stats,
            "mining_mode": mining_mode,
            "agent_name": "builtin-structural-l1",
            "triage_counts": {
                "p0_conflict": p0_count,
                "p1_core": p1_count,
                "p2_batch": p2_count,
            },
            "prompt": prompt,
        },
    )
    session.add(changeset)
    await session.flush()

    # Persist CrossSourceConflicts as first-class records AND as P0 ChangesetItems for Q&A walkthrough
    for conf in bundle.conflicts:
        conflict_row = CrossSourceConflict(
            namespace_id=namespace_id,
            changeset_id=changeset.id,
            title=conf.title,
            conflict_type=conf.conflict_type,
            severity=conf.severity,
            description=conf.description,
            involved_refs=conf.involved_refs,
            resolution_status=ConflictResolutionStatus.OPEN,
        )
        session.add(conflict_row)
        await session.flush()

        session.add(
            ChangesetItem(
                changeset_id=changeset.id,
                operation="resolve",
                entity_kind="conflict",
                entity_id=conflict_row.id,
                domain_tag=conf.domain_tag,
                triage_bucket=TriageBucket.P0_CONFLICT,
                decision_status=DecisionStatus.PENDING,
                payload_json={
                    "conflict_id": str(conflict_row.id),
                    "title": conf.title,
                    "conflict_type": conf.conflict_type.value,
                    "severity": conf.severity.value,
                    "description": conf.description,
                    "involved_refs": conf.involved_refs,
                },
                decision_dossier={
                    "rationale": conf.description,
                    "confidence": 0.95,
                    "evidences": [e.model_dump() for e in conf.evidences],
                    "alternatives_rejected": [],
                    "open_questions": [conf.open_question],
                    "human_pinned": False,
                },
            )
        )

    # Persist Class / Relation / Rule proposals
    for prop in bundle.proposals:
        session.add(
            ChangesetItem(
                changeset_id=changeset.id,
                operation=prop.operation,
                entity_kind=prop.entity_kind,
                domain_tag=prop.domain_tag,
                triage_bucket=prop.triage_bucket,
                decision_status=DecisionStatus.PENDING,
                payload_json=prop.payload,
                decision_dossier=prop.dossier.model_dump(),
            )
        )

    # Seed the Co-Curation session with an opening guided agenda message from Co-pilot
    metrics_mined = int(bundle.stats.get("metrics_mined", 0))
    opening_lines = [
        f"本次后台多源本体挖掘已完成（共分析 {bundle.stats['tables_analyzed']} 张表、"
        f"{bundle.stats['orm_models_analyzed']} 个 ORM 模型、{bundle.stats['code_enums_analyzed']} 个枚举、"
        f"{bundle.stats['sql_models_analyzed']} 个 SQL 模型与 {bundle.stats['doc_chunks_analyzed']} 段文档"
        + (f"，自动提取出 **{metrics_mined}** 项治理指标" if metrics_mined else "")
        + "）。",
        f"- **P0 关键冲突与歧义**：{p0_count} 项（建议优先逐一确认）",
        f"- **P1 核心本体、指标与规则**：{p1_count} 项（按业务域走查确认）",
        f"- **P2 高置信度映射**：{p2_count} 项（抽检后支持一键批量通过）",
        "",
        "你可以直接点击左侧任意节点、指标或冲突项向我追问（例如“为什么这样定义？”、“查一下真实数据分布”），"
        "也可以直接告诉我你的建模决定（例如“以文档为准”、“确认通过”、“把 P2 批量通过”）。",
    ]
    session.add(
        CurationMessage(
            namespace_id=namespace_id,
            changeset_id=changeset.id,
            role="assistant",
            content="\n".join(opening_lines),
        )
    )

    await session.flush()
    logger.info(
        "ontology_mining_completed",
        namespace=ns.slug,
        changeset_id=str(changeset.id),
        proposals=len(bundle.proposals),
        conflicts=len(bundle.conflicts),
    )
    return changeset
