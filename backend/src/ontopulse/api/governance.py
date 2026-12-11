"""Governance, Governed Metrics, Grant Profiles (RBAC/Firewall), Trace Feedback, Eval Suite, and BYOO Import."""

import secrets
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.evaluation.evaluator import auto_generate_eval_scenarios, run_evaluation_suite
from ontopulse.evaluation.trace_miner import mine_traces_to_changeset, record_agent_trace
from ontopulse.models.enums import LifecycleStatus, PersonaRole
from ontopulse.models.orm import (
    AgentTrace,
    EvalRun,
    EvalScenario,
    GovernedMetric,
    GrantProfile,
    OntologyClass,
    OntologyProperty,
)
from ontopulse.retrieval.sql_firewall import validate_sql_firewall
from ontopulse.w3c.importer import import_ontology_turtle

router = APIRouter(prefix="/api/v1/namespaces/{slug}", tags=["governance-and-eval"])


# --- Governed Metrics (Tier 1) ---


class MetricCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    synonyms: list[str] = Field(default_factory=list)
    description: str = ""
    sql_dialect: str = "duckdb"
    sql_expression: str = Field(..., min_length=6)
    unit: str = ""
    time_grain: str = ""
    publish: bool = True


@router.post("/metrics", status_code=status.HTTP_201_CREATED)
async def create_governed_metric(
    slug: str,
    body: MetricCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    verdict = validate_sql_firewall(body.sql_expression, dialect=body.sql_dialect)
    if not verdict.allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Metric SQL rejected by AST firewall: {verdict.reason}",
        )

    dup = await session.scalar(
        select(GovernedMetric).where(GovernedMetric.namespace_id == ns.id, GovernedMetric.name == body.name)
    )
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Metric '{body.name}' already exists")

    m = GovernedMetric(
        namespace_id=ns.id,
        name=body.name,
        synonyms=body.synonyms,
        description=body.description,
        sql_dialect=body.sql_dialect,
        sql_expression=body.sql_expression,
        unit=body.unit,
        time_grain=body.time_grain,
        status=LifecycleStatus.PUBLISHED if body.publish else LifecycleStatus.DRAFT,
    )
    session.add(m)
    await session.flush()
    return {
        "id": str(m.id),
        "name": m.name,
        "synonyms": m.synonyms,
        "description": m.description,
        "sql_expression": m.sql_expression,
        "unit": m.unit,
        "status": m.status,
    }


@router.get("/metrics")
async def list_governed_metrics(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(GovernedMetric)
            .where(GovernedMetric.namespace_id == ns.id)
            .order_by(GovernedMetric.name.asc())
        )
    ).all()
    return [
        {
            "id": str(m.id),
            "name": m.name,
            "synonyms": m.synonyms,
            "description": m.description,
            "sql_expression": m.sql_expression,
            "unit": m.unit,
            "status": m.status,
        }
        for m in rows
    ]


# --- Security Grant Profiles (RBAC + SQL Firewall Allowlist/Denylist) ---


class GrantProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    role: PersonaRole = PersonaRole.CONSUMER
    table_allowlist: list[str] = Field(default_factory=list)
    column_denylist: list[str] = Field(default_factory=list)
    doc_acl_tags: list[str] = Field(default_factory=list)
    auto_deny_pii: bool = False


@router.post("/grants", status_code=status.HTTP_201_CREATED)
async def create_grant_profile(
    slug: str,
    body: GrantProfileCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    merged_denylist = list(dict.fromkeys(c.strip() for c in body.column_denylist if c.strip()))
    if body.auto_deny_pii:
        pii_props = (
            await session.scalars(
                select(OntologyProperty.name)
                .join(OntologyClass, OntologyProperty.class_id == OntologyClass.id)
                .where(
                    OntologyClass.namespace_id == ns.id,
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                    OntologyProperty.is_pii.is_(True),
                )
            )
        ).all()
        for col in pii_props:
            if col and col not in merged_denylist:
                merged_denylist.append(col)

    plaintext_key = f"opk_{secrets.token_urlsafe(24)}"
    grant = GrantProfile(
        namespace_id=ns.id,
        name=body.name,
        role=body.role,
        api_key_hash=sha256_text(plaintext_key),
        table_allowlist=body.table_allowlist,
        column_denylist=merged_denylist,
        doc_acl_tags=body.doc_acl_tags,
        is_active=True,
    )
    session.add(grant)
    await session.flush()
    return {
        "id": str(grant.id),
        "name": grant.name,
        "role": grant.role,
        "api_key": plaintext_key,  # Returned once at creation time
        "table_allowlist": grant.table_allowlist,
        "column_denylist": grant.column_denylist,
        "doc_acl_tags": grant.doc_acl_tags,
    }


@router.get("/grants")
async def list_grant_profiles(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(select(GrantProfile).where(GrantProfile.namespace_id == ns.id))
    ).all()
    return [
        {
            "id": str(g.id),
            "name": g.name,
            "role": g.role,
            "table_allowlist": g.table_allowlist,
            "column_denylist": g.column_denylist,
            "doc_acl_tags": g.doc_acl_tags,
            "is_active": g.is_active,
        }
        for g in rows
    ]


@router.delete("/grants/{grant_id}")
async def delete_grant_profile(
    slug: str,
    grant_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    grant = await session.get(GrantProfile, grant_id)
    if grant is None or grant.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grant profile not found")
    await session.delete(grant)
    await session.flush()
    return {"deleted": True, "id": str(grant_id)}


# --- Agent Trace Feedback Loop ---


class TraceCreate(BaseModel):
    question: str
    answer: str = ""
    tier_used: str = ""
    sql_executed: str | None = None
    feedback_signal: str = "neutral"
    correction_note: str = ""
    agent_name: str = "external-agent"
    session_id: str = ""


@router.post("/traces", status_code=status.HTTP_201_CREATED)
async def submit_agent_trace(
    slug: str,
    body: TraceCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    tr = await record_agent_trace(
        session,
        ns.id,
        question=body.question,
        answer=body.answer,
        tier_used=body.tier_used,
        sql_executed=body.sql_executed,
        feedback_signal=body.feedback_signal,
        correction_note=body.correction_note,
        agent_name=body.agent_name,
        session_id=body.session_id,
    )
    return {"id": str(tr.id), "analyzed": tr.analyzed}


@router.get("/traces")
async def list_agent_traces(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(AgentTrace)
            .where(AgentTrace.namespace_id == ns.id)
            .order_by(AgentTrace.created_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "id": str(t.id),
            "agent_name": t.agent_name,
            "question": t.question,
            "sql_executed": t.sql_executed,
            "feedback_signal": t.feedback_signal,
            "correction_note": t.correction_note,
            "analyzed": t.analyzed,
            "created_at": t.created_at.isoformat(),
        }
        for t in rows
    ]


@router.post("/traces/mine")
async def trigger_trace_mining(
    slug: str,
    ontology_slug: str | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await mine_traces_to_changeset(session, ns.id, ontology_slug=ontology_slug)


# --- Assertion-Based Evaluation Suite ---


class EvalScenarioCreate(BaseModel):
    name: str
    question: str
    expected_tier: str | None = None
    assertions: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/evaluations/scenarios", status_code=status.HTTP_201_CREATED)
async def create_eval_scenario(
    slug: str,
    body: EvalScenarioCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    sc = EvalScenario(
        namespace_id=ns.id,
        name=body.name,
        question=body.question,
        expected_tier=body.expected_tier,
        assertions_json=body.assertions,
    )
    session.add(sc)
    await session.flush()
    return {"id": str(sc.id), "name": sc.name, "question": sc.question}


@router.get("/evaluations/scenarios")
async def list_eval_scenarios(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(EvalScenario)
            .where(EvalScenario.namespace_id == ns.id, EvalScenario.is_active.is_(True))
            .order_by(EvalScenario.name.asc())
        )
    ).all()
    return [
        {
            "id": str(s.id),
            "name": s.name,
            "question": s.question,
            "expected_tier": s.expected_tier,
            "assertions": s.assertions_json,
        }
        for s in rows
    ]


@router.post("/evaluations/scenarios/auto-generate", status_code=status.HTTP_201_CREATED)
async def api_auto_generate_eval_scenarios(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    created = await auto_generate_eval_scenarios(session, ns.id)
    return {
        "created_count": len(created),
        "scenarios": [
            {
                "id": str(s.id),
                "name": s.name,
                "question": s.question,
                "expected_tier": s.expected_tier,
                "assertions": s.assertions_json,
            }
            for s in created
        ],
    }


@router.delete("/evaluations/scenarios/{scenario_id}")
async def delete_eval_scenario(
    slug: str,
    scenario_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    sc = await session.get(EvalScenario, scenario_id)
    if sc is None or sc.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eval scenario not found")
    await session.delete(sc)
    await session.flush()
    return {"deleted": True, "id": str(scenario_id)}


class EvalRunRequest(BaseModel):
    changeset_id: uuid.UUID | None = None


@router.post("/evaluations/runs", status_code=status.HTTP_201_CREATED)
async def start_eval_run(
    slug: str,
    body: EvalRunRequest = EvalRunRequest(),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    run = await run_evaluation_suite(session, ns.id, changeset_id=body.changeset_id)
    return {
        "id": str(run.id),
        "total_scenarios": run.total_scenarios,
        "passed_scenarios": run.passed_scenarios,
        "score": run.score,
        "delta_score": run.delta_score,
        "results": run.results_json,
        "created_at": run.created_at.isoformat(),
    }


@router.get("/evaluations/runs")
async def list_eval_runs(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(EvalRun)
            .where(EvalRun.namespace_id == ns.id)
            .order_by(EvalRun.created_at.desc())
            .limit(20)
        )
    ).all()
    return [
        {
            "id": str(r.id),
            "total_scenarios": r.total_scenarios,
            "passed_scenarios": r.passed_scenarios,
            "score": r.score,
            "delta_score": r.delta_score,
            "results": r.results_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


# --- BYOO W3C OWL 2 Turtle Import ---


class ByooImportRequest(BaseModel):
    slug: str = Field(..., pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str
    turtle_content: str
    publish_immediately: bool = False


@router.post("/ontologies/import/w3c", status_code=status.HTTP_201_CREATED)
async def import_byoo_w3c(
    slug: str,
    body: ByooImportRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    try:
        return await import_ontology_turtle(
            session,
            ns.id,
            slug=body.slug,
            name=body.name,
            turtle_content=body.turtle_content,
            publish_immediately=body.publish_immediately,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid OWL/Turtle content: {exc}",
        ) from exc
