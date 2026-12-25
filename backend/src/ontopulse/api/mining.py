"""Ontology mining, upstream drift detection, and one-click enterprise sample bootstrap endpoints."""

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.connectors.service import sync_data_source
from ontopulse.core.database import get_db_session
from ontopulse.core.security import encrypt_config
from ontopulse.mining.drift import detect_namespace_drift
from ontopulse.mining.orchestrator import extract_mining_baseline, run_ontology_mining
from ontopulse.models.enums import DataSourceKind, JobType, SyncStatus
from ontopulse.models.orm import DataSource, EvalScenario, GovernedMetric
from ontopulse.models.schemas import BackgroundJobRead, ChangesetSummaryRead
from ontopulse.worker.queue import enqueue_job

router = APIRouter(prefix="/api/v1/namespaces/{slug}", tags=["mining"])


class MiningRequest(BaseModel):
    ontology_slug: str = Field(default="enterprise-domain", pattern=r"^[a-z0-9][a-z0-9_-]*$")
    ontology_name: str = "Enterprise Domain Ontology"
    source_ids: list[uuid.UUID] | None = None
    prompt: str = ""


@router.post("/mining/baseline")
async def extract_ontology_mining_baseline(
    slug: str,
    body: MiningRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Run stateless L1 deterministic structural extraction (Stage 1 of unified L1+L2 `onto-mine`)."""
    ns = await get_namespace_or_404(session, slug)
    return await extract_mining_baseline(
        session,
        namespace_id=ns.id,
        ontology_slug=body.ontology_slug,
        ontology_name=body.ontology_name,
        source_ids=body.source_ids,
        prompt=body.prompt,
    )


@router.post("/mining/run", response_model=ChangesetSummaryRead | BackgroundJobRead)
async def trigger_ontology_mining(
    slug: str,
    body: MiningRequest,
    async_job: bool = Query(default=False, description="Run asynchronously on SKIP LOCKED worker"),
    session: AsyncSession = Depends(get_db_session),
) -> ChangesetSummaryRead | BackgroundJobRead:
    ns = await get_namespace_or_404(session, slug)

    if async_job:
        job = await enqueue_job(
            session,
            namespace_id=ns.id,
            job_type=JobType.ONTOLOGY_MINE,
            payload={
                "ontology_slug": body.ontology_slug,
                "ontology_name": body.ontology_name,
                "source_ids": [str(s) for s in body.source_ids] if body.source_ids else None,
                "prompt": body.prompt,
            },
        )
        return BackgroundJobRead.model_validate(job)

    cs = await run_ontology_mining(
        session,
        namespace_id=ns.id,
        ontology_slug=body.ontology_slug,
        ontology_name=body.ontology_name,
        source_ids=body.source_ids,
        prompt=body.prompt,
    )
    return ChangesetSummaryRead.model_validate(cs)


@router.get("/mining/drift")
async def get_namespace_drift(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await detect_namespace_drift(session, ns.id)


def _sample_root() -> Path | None:
    for parent in (Path(__file__).resolve().parents[4] / "examples", Path("/workspace/examples")):
        if (parent / "adventure_works/lake").is_dir():
            return parent / "adventure_works"
    return None


@router.post("/demo/bootstrap", status_code=status.HTTP_201_CREATED)
async def bootstrap_demo(
    request: Request,
    slug: str,
    sources_only: bool = False,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Only seed a clean sandbox. Sample assets never mix with customer sources."""
    from ontopulse.api.curation import ExternalProposalCreate, submit_external_proposal
    from ontopulse.mining.adventure import (
        SAMPLE_VERSION,
        evaluation_scenarios,
        replay,
        verify_structure,
    )
    from ontopulse.models.orm import Changeset, Namespace, Ontology, OntologyView, PhysicalAsset

    ns = await get_namespace_or_404(session, slug)
    await session.execute(select(Namespace).where(Namespace.id == ns.id).with_for_update())
    prior = await session.scalar(
        select(Changeset).where(
            Changeset.namespace_id == ns.id,
            Changeset.summary_json["sample"].astext == "adventure-works",
        )
    )
    if prior and not sources_only:
        if prior.summary_json.get("sample_version") != SAMPLE_VERSION:
            raise HTTPException(409, "此空间保留了旧版示例。请在新的空白空间打开当前版本。")
        return {
            "ok": True,
            "namespace": slug,
            "changeset_id": str(prior.id),
            "status": prior.status,
            "existing": True,
        }
    for table in (DataSource, Changeset, OntologyView, EvalScenario, GovernedMetric):
        if await session.scalar(select(table.id).where(table.namespace_id == ns.id).limit(1)):
            raise HTTPException(409, "请为制造集团示例创建独立的空白空间。")
    if await session.scalar(
        select(Ontology.id).where(Ontology.namespace_id == ns.id, Ontology.kind != "builtin")
    ):
        raise HTTPException(409, "示例只能加载到空白空间。")
    import asyncio

    root = await asyncio.to_thread(_sample_root)
    if root is None:
        raise HTTPException(503, "缺少 examples/adventure_works，请检查部署挂载。")
    sources = {}
    scans = []
    for folder, kind, title in [
        ("lake", DataSourceKind.DUCKDB, "制造集团业务数据"),
        ("codebase", DataSourceKind.CODEBASE, "质量、财务与运维核查 SQL"),
        ("docs", DataSourceKind.DOCUMENTS, "质量、应收与故障复核手册"),
    ]:
        src = DataSource(
            namespace_id=ns.id,
            name="aw-" + folder,
            kind=kind,
            description=title,
            encrypted_config=encrypt_config({"path": str(root / folder)}),
            sync_status=SyncStatus.IDLE,
            auto_sync_enabled=False,
        )
        session.add(src)
        await session.flush()
        sources[folder] = src.id
        scans.append((await sync_data_source(session, src.id)).model_dump(mode="json"))
    if sources_only:
        # Studio immediately fetches the scanned catalog when it receives the 201.
        await session.commit()
        return {"ok": True, "namespace": slug, "status": "scanned", "sources_scanned": scans}
    baseline = await extract_mining_baseline(session, ns.id, source_ids=list(sources.values()))
    rows = await session.execute(
        select(
            PhysicalAsset.data_source_id,
            PhysicalAsset.qualified_name,
            PhysicalAsset.id,
            PhysicalAsset.source_anchor,
        ).where(PhysicalAsset.data_source_id.in_(sources.values()))
    )
    assets = {(sid, name): (aid, anchor) for sid, name, aid, anchor in rows}
    try:
        payload, provenance = await asyncio.to_thread(replay, root, slug, sources, assets)
        verify_structure(baseline, payload)
        checks = await asyncio.to_thread(evaluation_scenarios, ns.id, root)
    except (ValueError, KeyError, OSError) as exc:
        raise HTTPException(409, f"无法回放示例提案，{exc}") from exc
    proposal = ExternalProposalCreate.model_validate(payload)
    await submit_external_proposal(
        request, slug, proposal.model_copy(update={"dry_run": True}), session
    )
    result = await submit_external_proposal(request, slug, proposal, session)
    # Checks are independent regression expectations, never mining inputs.
    session.add_all(checks)
    cs = await session.get(Changeset, uuid.UUID(result["changeset_id"]))
    assert cs
    cs.summary_json = {
        **cs.summary_json,
        "sample": "adventure-works",
        "sample_version": SAMPLE_VERSION,
        "recorded_run": provenance,
    }
    # Request-scoped dependency teardown can run after the response has been sent.
    # Commit all scans, checks and the proposal together before returning its ID.
    await session.commit()
    return {
        **result,
        "namespace": slug,
        "sources_scanned": scans,
        "mining_summary": cs.summary_json,
    }
