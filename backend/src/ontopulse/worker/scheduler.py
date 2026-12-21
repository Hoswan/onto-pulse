"""Zero-config automatic incremental sync scheduler and drift-triggered draft Changeset generator."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.connectors.service import compute_next_sync_at
from ontopulse.core.logging import get_logger
from ontopulse.core.security import sha256_json
from ontopulse.mining.orchestrator import run_ontology_mining
from ontopulse.models.enums import (
    ChangesetOrigin,
    ChangesetStatus,
    DecisionStatus,
    JobStatus,
    JobType,
    OntologyKind,
)
from ontopulse.models.orm import (
    BackgroundJob,
    Changeset,
    ChangesetItem,
    DataSource,
    Ontology,
    PhysicalAsset,
)
from ontopulse.models.schemas import ScanSummaryResponse
from ontopulse.worker.queue import enqueue_job

logger = get_logger(__name__)


async def enqueue_due_source_scans(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    limit: int = 20,
    namespace_id: uuid.UUID | None = None,
) -> list[BackgroundJob]:
    """Find auto-sync DataSources due for incremental polling and enqueue SKIP LOCKED SOURCE_SCAN jobs."""
    current_time = now or datetime.now(UTC)

    stmt = (
        select(DataSource)
        .where(
            DataSource.auto_sync_enabled.is_(True),
            DataSource.sync_interval_minutes > 0,
            or_(DataSource.next_sync_at.is_(None), DataSource.next_sync_at <= current_time),
        )
        .order_by(DataSource.next_sync_at.asc().nullslast())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    if namespace_id is not None:
        stmt = stmt.where(DataSource.namespace_id == namespace_id)
    due_sources = list((await session.scalars(stmt)).all())
    if not due_sources:
        return []

    # Avoid enqueueing duplicate scan jobs if a source already has a queued/running scan
    active_scan_jobs = list(
        (
            await session.scalars(
                select(BackgroundJob).where(
                    BackgroundJob.job_type == JobType.SOURCE_SCAN,
                    BackgroundJob.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
                )
            )
        ).all()
    )
    in_flight_source_ids = {
        str(j.payload_json.get("data_source_id"))
        for j in active_scan_jobs
        if j.payload_json and j.payload_json.get("data_source_id")
    }

    enqueued: list[BackgroundJob] = []
    for src in due_sources:
        # Advance next_sync_at immediately so concurrent workers won't double-schedule
        src.next_sync_at = compute_next_sync_at(
            src.auto_sync_enabled, src.sync_interval_minutes, current_time
        )
        if str(src.id) in in_flight_source_ids:
            continue

        job = await enqueue_job(
            session,
            namespace_id=src.namespace_id,
            job_type=JobType.SOURCE_SCAN,
            payload={
                "data_source_id": str(src.id),
                "trigger": "scheduled_auto",
                "auto_drift": True,
            },
            max_attempts=1,
        )
        enqueued.append(job)

    if enqueued:
        logger.info("auto_sync_scans_enqueued", count=len(enqueued))
    return enqueued


async def _namespace_active_fingerprint(
    session: AsyncSession, namespace_id: uuid.UUID
) -> str:
    hashes = list(
        (
            await session.scalars(
                select(PhysicalAsset.content_hash).where(
                    PhysicalAsset.namespace_id == namespace_id,
                    PhysicalAsset.is_active.is_(True),
                )
            )
        ).all()
    )
    return sha256_json(sorted(hashes))


async def maybe_trigger_auto_drift_mining(
    session: AsyncSession,
    source: DataSource,
    scan_summary: ScanSummaryResponse,
    *,
    trigger: str = "scheduled_auto",
) -> Changeset | None:
    """Automatically generate a deduplicated incremental Draft Changeset when upstream changes occur.

    Strictly respects CDLC governance: creates/refreshes a reviewable IN_REVIEW Changeset
    preserving all existing human_pinned judgments, and never silently overwrites published ontology.
    """
    if not source.auto_mine_on_drift:
        return None

    # Only generate an automatic incremental proposal when the scan actually observed
    # upstream structural/semantic changes (prevents spamming drafts for deliberately rejected tables).
    if not scan_summary.has_meaningful_changes:
        return None

    # Find target induced ontology (latest updated induced ontology in this namespace)
    onto = await session.scalar(
        select(Ontology)
        .where(
            Ontology.namespace_id == source.namespace_id,
            Ontology.kind == OntologyKind.INDUCED,
        )
        .order_by(Ontology.updated_at.desc())
        .limit(1)
    )
    ontology_slug = onto.slug if onto else "enterprise-domain"
    ontology_name = onto.name if onto else "Enterprise Domain Ontology"

    fingerprint = await _namespace_active_fingerprint(session, source.namespace_id)

    # Deduplicate against existing open auto-drift Changesets so scheduled ticks never spam drafts
    if onto is not None:
        existing_open_auto = list(
            (
                await session.scalars(
                    select(Changeset)
                    .where(
                        Changeset.namespace_id == source.namespace_id,
                        Changeset.ontology_id == onto.id,
                        Changeset.origin == ChangesetOrigin.DRIFT_REINDUCE,
                        Changeset.status.in_([ChangesetStatus.DRAFT, ChangesetStatus.IN_REVIEW]),
                    )
                    .order_by(Changeset.created_at.desc())
                )
            ).all()
        )
        for open_cs in existing_open_auto:
            prev_fp = str((open_cs.summary_json or {}).get("source_fingerprint", ""))
            if prev_fp == fingerprint:
                logger.info(
                    "auto_drift_skipped_duplicate",
                    namespace_id=str(source.namespace_id),
                    changeset_id=str(open_cs.id),
                )
                return None

            # If an older untouched auto-drift draft exists, supersede it cleanly so UI stays uncluttered
            reviewed_count = len(
                (
                    await session.scalars(
                        select(ChangesetItem.id).where(
                            ChangesetItem.changeset_id == open_cs.id,
                            ChangesetItem.decision_status != DecisionStatus.PENDING,
                        )
                    )
                ).all()
            )
            if reviewed_count == 0:
                open_cs.status = ChangesetStatus.SUPPRESSED

    prompt = (
        f"自动增量巡检（触发源: {source.name} / {trigger}）："
        f"新增 {scan_summary.assets_added} 个资产、变更 {scan_summary.assets_modified} 个资产、"
        f"下线 {scan_summary.assets_removed} 个资产，请增量同步本体提案并保留已有 human_pinned 人工裁决。"
    )
    cs = await run_ontology_mining(
        session,
        namespace_id=source.namespace_id,
        ontology_slug=ontology_slug,
        ontology_name=ontology_name,
        source_ids=None,
        prompt=prompt,
        origin=ChangesetOrigin.DRIFT_REINDUCE,
    )
    cs.title = f"自动增量提案: {ontology_name} (v{onto.version + 1 if onto else 1})"
    cs.summary_json = {
        **(cs.summary_json or {}),
        "trigger": trigger,
        "trigger_source": source.name,
        "source_fingerprint": fingerprint,
        "change_summary": {
            "assets_added": scan_summary.assets_added,
            "assets_modified": scan_summary.assets_modified,
            "assets_removed": scan_summary.assets_removed,
            "chunks_added": scan_summary.chunks_added,
            "chunks_modified": scan_summary.chunks_modified,
        },
    }
    await session.flush()

    logger.info(
        "auto_drift_changeset_created",
        namespace_id=str(source.namespace_id),
        source_name=source.name,
        changeset_id=str(cs.id),
    )
    return cs


async def run_health_and_retirement_lane(
    session: AsyncSession,
    *,
    namespace_id: uuid.UUID | None = None,
    probe_interval_hours: int = 6,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Periodic Autopilot Lane: check retired resources (mark dependent recipes stale) and run due Capability Probes."""
    from datetime import timedelta

    from ontopulse.connectors.probe import probe_source_capabilities
    from ontopulse.models.enums import DataSourceKind, LifecycleStatus, RecipeTrustStatus
    from ontopulse.models.orm import (
        ExecutionRecipe,
        OntologyClass,
        OntologyRelation,
    )

    current_time = now or datetime.now(UTC)

    # 1. Retirement Lane: find expired classes & relations, stale any dependent verified recipes
    cls_stmt = select(OntologyClass).where(
        OntologyClass.status == LifecycleStatus.PUBLISHED,
        OntologyClass.retire_at.is_not(None),
        OntologyClass.retire_at <= current_time,
    )
    rel_stmt = select(OntologyRelation).where(
        OntologyRelation.status == LifecycleStatus.PUBLISHED,
        OntologyRelation.retire_at.is_not(None),
        OntologyRelation.retire_at <= current_time,
    )
    if namespace_id is not None:
        cls_stmt = cls_stmt.where(OntologyClass.namespace_id == namespace_id)
        rel_stmt = rel_stmt.where(OntologyRelation.namespace_id == namespace_id)

    retired_classes = list((await session.scalars(cls_stmt)).all())
    retired_relations = list((await session.scalars(rel_stmt)).all())
    retired_class_names_by_ns: dict[uuid.UUID, set[str]] = {}
    for c in retired_classes:
        retired_class_names_by_ns.setdefault(c.namespace_id, set()).add(c.name)

    staled_recipes: list[str] = []
    for ns_id, retired_names in retired_class_names_by_ns.items():
        recipes = list(
            (
                await session.scalars(
                    select(ExecutionRecipe).where(
                        ExecutionRecipe.namespace_id == ns_id,
                        ExecutionRecipe.trust_status == RecipeTrustStatus.VERIFIED,
                    )
                )
            ).all()
        )
        for rec in recipes:
            used_classes = {
                str(s.get("class_name"))
                for s in (rec.steps_json or [])
                if isinstance(s, dict) and s.get("class_name")
            }
            if used_classes & retired_names:
                rec.trust_status = RecipeTrustStatus.STALE
                staled_recipes.append(rec.name)

    # 2. Capability Probe Lane: auto-probe active REST/MCP sources not probed within `probe_interval_hours`
    src_stmt = select(DataSource).where(
        DataSource.kind.in_([DataSourceKind.REST_API, DataSourceKind.MCP_SERVER])
    )
    if namespace_id is not None:
        src_stmt = src_stmt.where(DataSource.namespace_id == namespace_id)
    remote_sources = list((await session.scalars(src_stmt)).all())

    cutoff = current_time - timedelta(hours=max(0, probe_interval_hours))
    probed_sources: list[dict[str, Any]] = []
    for src in remote_sources:
        # Check whether any class grounded to this source needs probing
        cls_rows = list(
            (
                await session.scalars(
                    select(OntologyClass).where(
                        OntologyClass.namespace_id == src.namespace_id,
                        OntologyClass.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        needs_probe = probe_interval_hours == 0
        if not needs_probe:
            for c in cls_rows:
                if c.retire_at and c.retire_at <= current_time:
                    continue
                cap = (c.query_contract_json or {}).get("capabilities") or {}
                probed_at_raw = cap.get("probed_at")
                if not probed_at_raw:
                    needs_probe = True
                    break
                try:
                    pt = datetime.fromisoformat(str(probed_at_raw).replace("Z", "+00:00"))
                    if pt <= cutoff:
                        needs_probe = True
                        break
                except ValueError:
                    needs_probe = True
                    break
        if needs_probe:
            res = await probe_source_capabilities(session, src.namespace_id, src.id)
            if res.get("classes_probed", 0) > 0:
                probed_sources.append(
                    {
                        "source_id": str(src.id),
                        "source_name": src.name,
                        "classes_probed": res["classes_probed"],
                        "healthy_count": res.get("healthy_count", 0),
                    }
                )

    await session.flush()
    summary = {
        "ok": True,
        "checked_at": current_time.isoformat(),
        "retired_classes": [c.name for c in retired_classes],
        "retired_relations": [r.name for r in retired_relations],
        "staled_recipes": staled_recipes,
        "probed_sources": probed_sources,
    }
    if retired_classes or staled_recipes or probed_sources:
        logger.info("health_and_retirement_lane_completed", **summary)
    return summary

