"""Ontology mining, upstream drift detection, and one-click OMS demo bootstrap endpoints."""

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, status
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
from ontopulse.models.orm import ChangesetItem, DataSource, EvalScenario, GovernedMetric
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


def _locate_oms_demo_root() -> Path | None:
    candidates = [
        Path(__file__).resolve().parents[4] / "examples" / "oms_demo",
        Path("/workspace/examples/oms_demo"),
    ]
    return next((p for p in candidates if p.exists()), None)


@router.post("/demo/bootstrap", status_code=status.HTTP_201_CREATED)
async def bootstrap_oms_demo(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """One-click load OMS enterprise demo (DuckDB lake + Codebase + PRD Docs), scan, and mine."""
    import asyncio

    ns = await get_namespace_or_404(session, slug)
    demo_root = await asyncio.to_thread(_locate_oms_demo_root)
    if demo_root is None:
        return {"ok": False, "error": "OMS demo directory not found"}

    demo_specs = [
        (
            "oms-lake",
            DataSourceKind.DUCKDB,
            {"path": str(demo_root / "lake")},
            "OMS 订单与履约分析湖仓 (DuckDB/CSV)",
        ),
        (
            "oms-codebase",
            DataSourceKind.CODEBASE,
            {"path": str(demo_root / "codebase"), "name": "oms-core"},
            "OMS 后端 ORM/枚举/SQL 代码库",
        ),
        (
            "oms-docs",
            DataSourceKind.DOCUMENTS,
            {"path": str(demo_root / "docs")},
            "OMS PRD 业务规范文档",
        ),
    ]

    source_ids: list[uuid.UUID] = []
    scan_summaries: list[dict[str, Any]] = []
    for name, kind, cfg, desc in demo_specs:
        src = await session.scalar(
            select(DataSource).where(DataSource.namespace_id == ns.id, DataSource.name == name)
        )
        if src is None:
            src = DataSource(
                namespace_id=ns.id,
                name=name,
                kind=kind,
                description=desc,
                encrypted_config=encrypt_config(cfg),
                sync_status=SyncStatus.IDLE,
            )
            session.add(src)
            await session.flush()
        source_ids.append(src.id)
        summary = await sync_data_source(session, src.id)
        scan_summaries.append(summary.model_dump(mode="json"))

    cs = await run_ontology_mining(
        session,
        namespace_id=ns.id,
        ontology_slug="oms-domain",
        ontology_name="OMS 订单与履约领域本体",
        source_ids=source_ids,
        prompt="构建覆盖客户、订单、履约子单与财务结算的企业级业务本体，识别跨源状态码冲突。",
    )

    # Ship the demo calculation as a reviewable proposal. It must not be visible before approval.
    existing_metric = await session.scalar(
        select(GovernedMetric).where(
            GovernedMetric.namespace_id == ns.id, GovernedMetric.name == "net_gmv_cny"
        )
    )
    if existing_metric is None:
        session.add(
            ChangesetItem(
                changeset_id=cs.id,
                entity_kind="metric",
                payload_json=dict(
                    name="net_gmv_cny",
                    bound_class_name="Order",
                    synonyms=["有效GMV", "净GMV", "有效订单总额", "net gmv"],
                    description="剔除逻辑删除订单后的有效订单总金额（人民币元）",
                    sql_dialect="duckdb",
                    sql_expression="SELECT ROUND(SUM(total_amount_cents) / 100.0, 2) AS net_gmv_cny FROM t_ord_main WHERE is_deleted = 0",
                    unit="CNY",
                    time_grain="all_time",
                ),
                decision_dossier={
                    "rationale": "订单示例预设。按主订单统计，排除逻辑删除，金额从分换算成元。",
                    "confidence": 1.0,
                    "evidences": [
                        {
                            "type": "db_schema",
                            "ref": "t_ord_main",
                            "summary": "以主订单金额核算，避免履约拆单重复计入。",
                        }
                    ],
                    "alternatives_rejected": [],
                    "open_questions": [],
                },
            )
        )
        counts = dict(cs.summary_json["triage_counts"])
        counts["p1_core"] += 1
        cs.summary_json = {
            **cs.summary_json,
            "triage_counts": counts,
            "proposals_total": cs.summary_json["proposals_total"] + 1,
        }

    existing_sc = await session.scalar(
        select(EvalScenario).where(
            EvalScenario.namespace_id == ns.id, EvalScenario.name == "gmv_tier1_metric"
        )
    )
    if existing_sc is None:
        session.add(
            EvalScenario(
                namespace_id=ns.id,
                name="gmv_tier1_metric",
                question="帮我查一下当前有效GMV是多少？",
                expected_tier="tier1_governed_metric",
                assertions_json=[
                    {"type": "value_equals", "field": "net_gmv_cny", "value": 2620},
                    {"type": "cites_anchor", "value": "metric:net_gmv_cny"},
                ],
            )
        )
        session.add(
            EvalScenario(
                namespace_id=ns.id,
                name="fulfillment_status_dist",
                question="统计 Fulfillment 履约子单的 status 分布",
                expected_tier="tier2_ontology_sql",
                assertions_json=[
                    {"type": "has_data", "value": "true"},
                    {"type": "cites_anchor", "value": "t_ord_sub"},
                ],
            )
        )

    await session.flush()
    return {
        "ok": True,
        "namespace": ns.slug,
        "sources_scanned": scan_summaries,
        "changeset_id": str(cs.id),
        "mining_summary": cs.summary_json,
    }
