"""Ontology mining orchestrator persisting Changesets, DecisionDossiers, Conflicts, and initial Co-pilot agenda."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.logging import get_logger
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
    DocumentChunk,
    Namespace,
    Ontology,
    OntologyClass,
    PhysicalAsset,
)

logger = get_logger(__name__)


async def run_ontology_mining(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    ontology_slug: str = "enterprise-domain",
    ontology_name: str = "Enterprise Domain Ontology",
    source_ids: list[uuid.UUID] | None = None,
    prompt: str = "",
    origin: ChangesetOrigin = ChangesetOrigin.MINING,
) -> Changeset:
    """Execute background multi-agent ontology mining and produce a reviewable Changeset."""
    ns = await session.get(Namespace, namespace_id)
    if ns is None:
        raise ValueError(f"Namespace not found: {namespace_id}")

    # Load active physical assets and chunks scoped to requested sources (or whole namespace)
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
            description=prompt or f"Agent-mined ontology for namespace {ns.slug}",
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

    changeset = Changeset(
        namespace_id=namespace_id,
        ontology_id=onto.id,
        title=f"本体挖掘提案: {onto.name} (v{onto.version})",
        origin=origin,
        status=ChangesetStatus.IN_REVIEW,
        summary_json={
            **base,
            **bundle.stats,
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
