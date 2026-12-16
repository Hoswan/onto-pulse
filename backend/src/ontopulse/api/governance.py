"""Governance, Governed Metrics, Grant Profiles (RBAC/Firewall), Trace Feedback, Eval Suite, and BYOO Import."""

import secrets
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.curation.action_policy import ActionPolicy
from ontopulse.curation.manual import propose
from ontopulse.evaluation.evaluator import auto_generate_eval_scenarios, run_evaluation_suite
from ontopulse.evaluation.trace_miner import mine_traces_to_changeset, record_agent_trace
from ontopulse.models.enums import LifecycleStatus, PersonaRole, RecipeTrustStatus
from ontopulse.models.orm import (
    AgentTrace,
    EvalRun,
    EvalScenario,
    ExecutionRecipe,
    GovernedMetric,
    GrantProfile,
    Ontology,
    OntologyAction,
    OntologyClass,
    OntologyProperty,
)
from ontopulse.retrieval.sql_firewall import validate_sql_firewall
from ontopulse.w3c.importer import import_ontology_turtle

router = APIRouter(prefix="/api/v1/namespaces/{slug}", tags=["governance-and-eval"])


# --- Governed Metrics (Tier 1) ---


class MetricCreate(BaseModel):
    parameters: dict[str, dict[str, Any]] = Field(default_factory=dict)
    ontology_slug: str = "manual"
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
        select(GovernedMetric).where(
            GovernedMetric.namespace_id == ns.id, GovernedMetric.name == body.name
        )
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"Metric '{body.name}' already exists"
        )

    return await propose(session, ns, "metric", body.model_dump(), body.ontology_slug)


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
            "ontology_id": str(m.ontology_id),
            "parameters": m.parameters,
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
    row_filters: dict[str, dict[str, list[str | int]]] = Field(default_factory=dict)


@router.post("/grants", status_code=status.HTTP_201_CREATED)
async def create_grant_profile(
    slug: str,
    body: GrantProfileCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    if body.role == "admin" or (body.row_filters and body.role != "consumer"):
        raise HTTPException(422, "管理员使用单独的管理凭据，行权限适用于查询用户")
    if any(not cond or not all(cond.values()) for cond in body.row_filters.values()):
        raise HTTPException(422, "行权限不能为空")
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
        row_filters=body.row_filters,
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
            "row_filters": g.row_filters,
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
    scope: dict[str, Any] = Field(default_factory=dict)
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
    if await session.scalar(
        select(EvalScenario.id).where(
            EvalScenario.namespace_id == ns.id, EvalScenario.name == body.name
        )
    ):
        raise HTTPException(409, "已有同名检查，请先在质量评测中核对")
    if (
        body.scope.get("mode", "fixed") not in ("fixed", "historical", "live")
        or not isinstance(body.scope.get("params", {}), dict)
        or not isinstance(body.scope.get("domain", ""), str)
        and body.scope.get("domain") is not None
    ):
        raise HTTPException(422, "请检查评测范围")
    if body.scope.get("mode") == "historical" and not body.scope.get("params"):
        raise HTTPException(422, "历史对账需要固定的时间条件")
    sc = EvalScenario(
        namespace_id=ns.id,
        name=body.name,
        question=body.question,
        expected_tier=body.expected_tier,
        assertions_json=body.assertions,
        scope_json=body.scope,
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
            "scope": s.scope_json,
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
                "scope": s.scope_json,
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
    request: Request,
    slug: str,
    body: EvalRunRequest = EvalRunRequest(),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    run = await run_evaluation_suite(session, ns.id, changeset_id=body.changeset_id)
    run.task_id = getattr(request.state, "task_id", None)
    return {
        "suite_hash": run.suite_hash,
        "is_preview": run.is_preview,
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
            "suite_hash": r.suite_hash,
            "is_preview": r.is_preview,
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
        draft = await import_ontology_turtle(
            session,
            ns.id,
            slug=body.slug,
            name=body.name,
            turtle_content=body.turtle_content,
            publish_immediately=False,
        )
        return {
            **draft,
            **await propose(session, ns, "import", {"name": body.name, **draft}, body.slug),
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid OWL/Turtle content: {exc}",
        ) from exc


# --- Multi-Protocol Execution Experiences (Recipes) ---


class ExperienceCreate(BaseModel):
    parameters: dict[str, dict[str, Any]] = Field(default_factory=dict)
    ontology_slug: str = "manual"
    name: str = Field(..., min_length=1, max_length=128)
    summary: str = ""
    question_patterns: list[str] = Field(default_factory=list)
    protocol_kinds: list[str] = Field(default_factory=list)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    involved_class_names: list[str] = Field(default_factory=list)
    involved_asset_ids: list[str] = Field(default_factory=list)
    verified: bool = False


def _serialize_recipe(r: ExecutionRecipe) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "name": r.name,
        "ontology_id": str(r.ontology_id) if r.ontology_id else None,
        "parameters": r.parameters,
        "summary": r.summary,
        "question_patterns": r.question_patterns,
        "protocol_kinds": r.protocol_kinds,
        "steps": r.steps_json,
        "involved_class_names": r.involved_class_names,
        "involved_asset_ids": r.involved_asset_ids,
        "trust_status": r.trust_status,
        "stale_reason": r.stale_reason,
        "success_count": r.success_count,
        "failure_count": r.failure_count,
        "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
        "created_at": r.created_at.isoformat(),
    }


@router.get("/experiences")
async def list_experiences(
    slug: str,
    trust_status: str | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    stmt = select(ExecutionRecipe).where(ExecutionRecipe.namespace_id == ns.id)
    if trust_status:
        stmt = stmt.where(ExecutionRecipe.trust_status == trust_status)
    rows = (
        await session.scalars(
            stmt.order_by(ExecutionRecipe.success_count.desc(), ExecutionRecipe.updated_at.desc())
        )
    ).all()
    return [_serialize_recipe(r) for r in rows]


@router.post("/experiences", status_code=status.HTTP_201_CREATED)
async def create_experience(
    slug: str,
    body: ExperienceCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    existing = await session.scalar(
        select(ExecutionRecipe).where(
            ExecutionRecipe.namespace_id == ns.id, ExecutionRecipe.name == body.name
        )
    )
    if existing and existing.ontology_id:
        raise HTTPException(409, "请通过版本评审修改该方案")
    rec = existing or ExecutionRecipe(namespace_id=ns.id, name=body.name, success_count=1)
    rec.summary = body.summary
    rec.question_patterns = body.question_patterns
    rec.steps_json = body.steps
    rec.parameters = body.parameters
    rec.protocol_kinds = body.protocol_kinds
    rec.involved_asset_ids = body.involved_asset_ids
    rec.involved_class_names = body.involved_class_names
    rec.trust_status = RecipeTrustStatus.CANDIDATE
    session.add(rec)
    await session.flush()
    result = _serialize_recipe(rec)
    if body.verified:
        result["changeset_id"] = (
            await propose(session, ns, "recipe", body.model_dump(), body.ontology_slug)
        )["changeset_id"]
    return result


@router.post("/experiences/{recipe_id}/verify")
async def verify_experience(
    slug: str,
    recipe_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    rec = await session.get(ExecutionRecipe, recipe_id)
    if rec is None or rec.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experience not found")
    if rec.ontology_id:
        raise HTTPException(409, "请通过版本评审修改该方案")
    return await propose(
        session,
        ns,
        "recipe",
        {
            "name": rec.name,
            "steps": rec.steps_json,
            "question_patterns": rec.question_patterns,
            "summary": rec.summary,
            "parameters": rec.parameters,
        },
    )


@router.delete("/experiences/{recipe_id}")
async def delete_experience(
    slug: str,
    recipe_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    rec = await session.get(ExecutionRecipe, recipe_id)
    if rec is None or rec.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Experience not found")
    if rec.ontology_id:
        raise HTTPException(409, "请通过版本评审修改该方案")
    await session.delete(rec)
    await session.flush()
    return {"deleted": True, "id": str(recipe_id)}


# --- Governed Ontology Actions (Business Operations) ---


class ActionCreate(BaseModel):
    policy: ActionPolicy = Field(default_factory=ActionPolicy)
    replace_id: uuid.UUID | None = None
    ontology_slug: str = "manual"
    name: str = Field(..., min_length=1, max_length=128)
    display_name: str = ""
    description: str = ""
    target_class_name: str | None = None
    data_source_id: uuid.UUID | None = None
    input_schema: dict[str, Any] = Field(default_factory=dict)
    binding_kind: str = "api_endpoint"
    binding_spec: dict[str, Any] = Field(default_factory=dict)
    requires_confirmation: bool = True


@router.get("/actions")
async def list_actions(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(OntologyAction)
            .where(OntologyAction.namespace_id == ns.id)
            .order_by(OntologyAction.name.asc())
        )
    ).all()
    return [
        {
            "id": str(a.id),
            "name": a.name,
            "display_name": a.display_name or a.name,
            "description": a.description,
            "input_schema": a.input_schema_json,
            "policy": a.policy_json.get("policy", {}),
            "data_source_id": str(a.data_source_id) if a.data_source_id else None,
            "ontology_id": str(a.ontology_id) if a.ontology_id else None,
            "binding_kind": a.binding_kind,
            "binding_spec": a.binding_spec_json,
            "requires_confirmation": a.requires_confirmation,
            "status": a.status,
        }
        for a in rows
    ]


@router.post("/actions", status_code=status.HTTP_201_CREATED)
async def create_action(
    slug: str,
    body: ActionCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await propose(session, ns, "action", body.model_dump(mode="json"), body.ontology_slug)


@router.delete("/actions/{action_id}")
async def delete_action(
    slug: str,
    action_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    act = await session.get(OntologyAction, action_id)
    if act is None or act.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")
    onto = await session.get(Ontology, act.ontology_id) if act.ontology_id else None
    if not onto:
        raise HTTPException(409, "请先将旧动作纳入版本管理")
    return await propose(session, ns, "retire_action", {"name": act.name}, onto.slug)


async def _requests(
    session: AsyncSession,
    ns_id: uuid.UUID,
    history: bool = False,
    mine: bool = False,
    compact: bool = False,
) -> list[dict[str, Any]]:
    from datetime import UTC, datetime

    from ontopulse.core.auth import actor, profile_id
    from ontopulse.core.security import decrypt_config
    from ontopulse.curation.action_policy import policy_for
    from ontopulse.curation.approval import current_grant, evidence
    from ontopulse.models.orm import ActionRequest

    user = actor.get()
    grant = await session.get(GrantProfile, profile_id.get()) if profile_id.get() else None
    if profile_id.get() and (not grant or not grant.is_active or grant.namespace_id != ns_id):
        raise HTTPException(403, "凭据失效")
    now = datetime.now(UTC)
    query = (
        select(ActionRequest)
        .where(ActionRequest.namespace_id == ns_id)
        .order_by(ActionRequest.created_at.desc())
    )
    if mine:
        query = query.where(ActionRequest.actor == user).limit(50)
    elif history:
        query = query.limit(250)
    else:
        query = query.where(
            ActionRequest.expires_at > now, ActionRequest.state.in_(["pending", "approved"])
        )
        if grant and grant.role != "steward":
            query = query.where(ActionRequest.actor == user)
    actions = {
        a.name: a
        for a in await session.scalars(
            select(OntologyAction).where(
                OntologyAction.namespace_id == ns_id, OntologyAction.status == "published"
            )
        )
    }
    result = []
    for row in await session.scalars(query):
        ctx = evidence(row)
        action = actions.get(row.action_name)
        own = row.actor == user and ctx.get("grant") == current_grant()
        active = action is not None and ctx.get("action") == str(action.id)
        reviewable = bool(
            active
            and action
            and policy_for(action).allows(grant, review=True)
            and row.actor != user
            and (not current_grant() or ctx.get("grant") != current_grant())
        )
        if (
            history
            and grant
            and not own
            and (
                grant.role not in ctx.get("review_roles", [])
                or (ctx.get("reviewers") and current_grant() not in ctx["reviewers"])
            )
        ):
            continue
        if mine and not own:
            continue
        if not history and not own and not (reviewable and row.state == "pending"):
            continue
        state = row.state
        if state in ("pending", "approved"):
            if row.expires_at <= now:
                state = "expired"
            elif not active:
                state = "invalidated"
        if not history and not mine and state not in ("pending", "approved"):
            continue
        if compact:
            if (reviewable and state == "pending") or (own and state == "approved"):
                result.append({"id": str(row.id)})
            continue
        result.append(
            dict(
                id=str(row.id),
                applicant_name=ctx.get("applicant_name"),
                reviewer_name=ctx.get("reviewer_name"),
                action=row.action_name,
                label=ctx.get("label", row.action_name),
                state=state,
                actor=row.actor,
                reviewer=row.reviewer,
                expires_at=row.expires_at.isoformat(),
                created_at=row.created_at.isoformat(),
                history=row.history,
                can_review=reviewable and state == "pending",
                can_execute=own and state == "approved",
                own=own,
                params=decrypt_config(row.payload) if not ctx.get("recipe") and not history else {},
                decision={
                    k: ctx[k]
                    for k in (
                        "question",
                        "scope",
                        "version",
                        "basis",
                        "recipe",
                        "unit",
                        "summary",
                        "checks",
                        "items",
                        "fingerprint",
                        "sources",
                        "action",
                        "policy",
                        "issued",
                        "destination",
                        "impact",
                        "target_name",
                        "steps",
                    )
                    if k in ctx
                },
            )
        )
    return result


@router.get("/action-requests")
async def requests_for_review(
    slug: str,
    mine: bool = False,
    count: bool = False,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]] | dict[str, int]:
    ns = await get_namespace_or_404(session, slug)
    if count:
        return {"count": len(await _requests(session, ns.id, compact=True))}
    return await _requests(session, ns.id, mine=mine)


@router.get("/action-history")
async def action_history(
    slug: str, session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    return await _requests(session, ns.id, history=True)


class ReviewNote(BaseModel):
    note: str = Field(default="", max_length=500)


@router.post("/action-requests/{uid}/approve")
async def approve_request(
    request: Request,
    slug: str,
    uid: uuid.UUID,
    approve: bool = True,
    body: ReviewNote | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    from ontopulse.curation.approval import review

    ns = await get_namespace_or_404(session, slug)
    request.state.action_log = {"stage": "review", "outcome": "blocked", "request_id": str(uid)}
    result = await review(session, ns.id, uid, approve, body.note if body else "")
    request.state.action_log["outcome"] = result["state"]
    return result


@router.get("/alerts")
async def alerts(
    slug: str, session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    from ontopulse.models.orm import Alert

    ns = await get_namespace_or_404(session, slug)
    rows = await session.scalars(
        select(Alert)
        .where(Alert.namespace_id == ns.id)
        .order_by(Alert.created_at.desc())
        .limit(100)
    )
    return [
        dict(
            subject=r.subject,
            topic=r.topic,
            created_at=r.created_at,
            attempts=r.attempts,
            delivered=r.delivered,
        )
        for r in rows
    ]
