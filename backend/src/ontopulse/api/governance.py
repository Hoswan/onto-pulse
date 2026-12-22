"""Governance, Governed Metrics, Grant Profiles (RBAC/Firewall), Trace Feedback, Eval Suite, and BYOO Import."""

import re
import secrets
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.curation.action_policy import ActionPolicy
from ontopulse.curation.manual import propose
from ontopulse.curation.tickets import Settlement, reconcile, requests, ticket
from ontopulse.evaluation.evaluator import auto_generate_eval_scenarios, run_evaluation_suite
from ontopulse.evaluation.trace_miner import mine_traces_to_changeset, record_agent_trace
from ontopulse.models.enums import AssetKind, LifecycleStatus, PersonaRole, RecipeTrustStatus
from ontopulse.models.orm import (
    AgentTrace,
    DataSource,
    EvalRun,
    EvalScenario,
    ExecutionRecipe,
    GovernedMetric,
    GrantProfile,
    Namespace,
    Ontology,
    OntologyAction,
    OntologyClass,
    OntologyProperty,
    PhysicalAsset,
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

    res = await propose(session, ns, "metric", body.model_dump(), body.ontology_slug)
    if body.publish and isinstance(res, dict):
        res = {
            **res,
            "review_required": True,
            "note": "Metric proposal entered review changeset; preview and publish the changeset to activate it.",
        }
    return res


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
    mcp_actions: bool = False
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
        mcp_actions=body.mcp_actions,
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
        "mcp_actions": grant.mcp_actions,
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
            "mcp_actions": g.mcp_actions,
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
    tools_called: list[dict[str, Any]] = Field(default_factory=list)
    retrieved_entities: list[str] = Field(default_factory=list)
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
        tools_called=body.tools_called,
        retrieved_entities=body.retrieved_entities,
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


class ActionCandidatePropose(BaseModel):
    asset_id: uuid.UUID
    preset: Literal["standard_approval", "admin_only", "strict_review"] = "standard_approval"
    display_name: str | None = None
    description: str | None = None
    ontology_slug: str | None = None


def _slugify_action_name(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw.strip()).strip("_").lower()
    if not cleaned:
        return "custom_action"
    if cleaned[0].isdigit():
        cleaned = f"act_{cleaned}"
    return cleaned[:96]


async def discover_action_candidates(
    session: AsyncSession, ns: Namespace
) -> list[dict[str, Any]]:
    """Discover write-capable REST endpoints and MCP tools from connected data sources."""
    sources = list(
        (
            await session.scalars(
                select(DataSource).where(
                    DataSource.namespace_id == ns.id,
                    DataSource.kind.in_(["rest_api", "sap_odata", "mcp_server"]),
                )
            )
        ).all()
    )
    if not sources:
        return []
    src_by_id = {s.id: s for s in sources}
    assets = list(
        (
            await session.scalars(
                select(PhysicalAsset).where(
                    PhysicalAsset.data_source_id.in_(list(src_by_id.keys())),
                    PhysicalAsset.kind.in_([AssetKind.API_ENDPOINT, AssetKind.MCP_TOOL]),
                )
            )
        ).all()
    )
    existing_actions = list(
        (
            await session.scalars(
                select(OntologyAction).where(
                    OntologyAction.namespace_id == ns.id,
                    OntologyAction.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    published_keys: set[tuple[str, str]] = set()
    for act in existing_actions:
        sid = str(act.data_source_id or "")
        spec = act.binding_spec_json or {}
        key_val = str(spec.get("tool_name") or spec.get("path") or "").strip()
        if sid and key_val:
            published_keys.add((sid, key_val))

    # Index potential receipt lookup GET endpoints per REST data source
    receipt_paths_by_src: dict[uuid.UUID, str] = {}
    for a in assets:
        if a.kind != AssetKind.API_ENDPOINT:
            continue
        meta = a.metadata_json or {}
        method_up = str(meta.get("method") or "GET").upper()
        path_str = str(meta.get("path") or "")
        if method_up == "GET" and "{request_id}" in path_str:
            receipt_paths_by_src.setdefault(a.data_source_id, path_str)

    candidates: list[dict[str, Any]] = []
    for a in assets:
        src = src_by_id.get(a.data_source_id)
        if not src:
            continue
        meta = a.metadata_json or {}
        if a.kind == AssetKind.API_ENDPOINT:
            method_up = str(meta.get("method") or "GET").upper()
            path_str = str(meta.get("path") or "")
            is_read_only = meta.get("read_only")
            if is_read_only is True or method_up == "GET" or not path_str.startswith("/"):
                continue
            if method_up not in ("POST", "PUT", "PATCH", "DELETE"):
                continue
            raw_schema = dict(meta.get("input_schema") or {})
            props = dict(raw_schema.get("properties") or {})
            req_list = [str(r) for r in (raw_schema.get("required") or []) if r]
            for pr in meta.get("parameters") or []:
                if isinstance(pr, dict) and pr.get("name"):
                    pname = str(pr["name"])
                    props.setdefault(
                        pname,
                        {"type": "string", "description": str(pr.get("description") or "")},
                    )
                    if pr.get("required") and pname not in req_list:
                        req_list.append(pname)
            # Extract {param} path placeholders as required inputs
            for placeholder in re.findall(r"\{([A-Za-z0-9_]+)\}", path_str):
                props.setdefault(placeholder, {"type": "string"})
                if placeholder not in req_list:
                    req_list.append(placeholder)
            input_schema: dict[str, Any] = {
                "type": "object",
                "properties": props,
                "required": req_list,
            }
            binding_kind = "api_endpoint"
            binding_spec = {"method": method_up, "path": path_str}
            dedup_key = (str(src.id), path_str)
            rec_path = receipt_paths_by_src.get(src.id, "")
            rec_field = "receipt_id" if rec_path else ""
        else:
            if meta.get("read_only") is True:
                continue
            tool_name = str(meta.get("tool_name") or a.name)
            raw_schema = dict(meta.get("input_schema") or {})
            props = dict(raw_schema.get("properties") or {})
            req_list = [str(r) for r in (raw_schema.get("required") or []) if r]
            input_schema = {
                "type": "object",
                "properties": props,
                "required": req_list,
            }
            binding_kind = "mcp_tool"
            binding_spec = {"tool_name": tool_name}
            dedup_key = (str(src.id), tool_name)
            rec_path = ""
            rec_field = ""

        suggested_name = _slugify_action_name(a.name)
        desc = (a.description or "").strip()
        disp = desc if (desc and len(desc) <= 36) else a.name
        candidates.append(
            {
                "asset_id": str(a.id),
                "data_source_id": str(src.id),
                "data_source_name": src.name,
                "source_kind": src.kind,
                "suggested_name": suggested_name,
                "suggested_display_name": disp,
                "description": desc or f"Execute {a.name} via {src.name}",
                "binding_kind": binding_kind,
                "binding_spec": binding_spec,
                "input_schema": input_schema,
                "required_params": req_list,
                "all_params": list(props.keys()),
                "suggested_receipt_path": rec_path,
                "suggested_receipt_field": rec_field,
                "already_published": dedup_key in published_keys,
            }
        )

    candidates.sort(key=lambda c: (c["already_published"], c["data_source_name"], c["suggested_name"]))
    return candidates


@router.get("/actions/candidates")
async def list_action_candidates(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    return await discover_action_candidates(session, ns)


@router.post("/actions/propose-candidate", status_code=status.HTTP_201_CREATED)
async def propose_action_candidate(
    slug: str,
    body: ActionCandidatePropose,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    candidates = await discover_action_candidates(session, ns)
    cand = next((c for c in candidates if c["asset_id"] == str(body.asset_id)), None)
    if cand is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="候选动作资产不存在或非可写接口")

    # Pick active published domain ontology slug unless explicitly specified
    onto_slug = body.ontology_slug
    if not onto_slug:
        dom_onto = await session.scalar(
            select(Ontology)
            .where(
                Ontology.namespace_id == ns.id,
                Ontology.kind == "induced",
                Ontology.status == LifecycleStatus.PUBLISHED,
            )
            .order_by(Ontology.updated_at.desc())
        )
        onto_slug = dom_onto.slug if dom_onto else "manual"

    if body.preset == "admin_only":
        submit_roles: list[Literal["admin", "steward", "data_engineer", "consumer"]] = ["admin", "steward"]
        review_roles: list[Literal["admin", "steward"]] = ["admin"]
        ttl_minutes = 30
    elif body.preset == "strict_review":
        submit_roles = ["steward", "data_engineer"]
        review_roles = ["admin"]
        ttl_minutes = 15
    else:
        submit_roles = ["admin", "steward", "data_engineer"]
        review_roles = ["admin", "steward"]
        ttl_minutes = 30

    policy = ActionPolicy(
        mode="generic",
        submit_roles=submit_roles,
        review_roles=review_roles,
        ttl_minutes=ttl_minutes,
        receipt_path=cand["suggested_receipt_path"],
        receipt_field=cand["suggested_receipt_field"],
    )
    action_body = ActionCreate(
        ontology_slug=onto_slug,
        name=cand["suggested_name"],
        display_name=(body.display_name or cand["suggested_display_name"]).strip(),
        description=(body.description or cand["description"]).strip(),
        data_source_id=uuid.UUID(cand["data_source_id"]),
        binding_kind=cand["binding_kind"],
        binding_spec=cand["binding_spec"],
        input_schema=cand["input_schema"],
        policy=policy,
        requires_confirmation=True,
    )
    return await propose(session, ns, "action", action_body.model_dump(mode="json"), onto_slug)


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


@router.get("/action-requests")
async def requests_for_review(
    slug: str,
    mine: bool = False,
    count: bool = False,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]] | dict[str, int]:
    ns = await get_namespace_or_404(session, slug)
    if count:
        return {"count": len(await requests(session, ns.id, compact=True))}
    return await requests(session, ns.id, mine=mine)


@router.get("/action-history")
async def action_history(
    slug: str, session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    return await requests(session, ns.id, history=True)


@router.get("/action-requests/{uid}")
async def one_request(
    slug: str, uid: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await ticket(session, ns, uid)


@router.get("/action-history/{uid}")
async def audit_request(
    slug: str, uid: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    return await ticket(session, ns, uid, audit=True)


@router.post("/action-requests/{uid}/reconcile")
async def settle_request(
    request: Request,
    slug: str,
    uid: uuid.UUID,
    body: Settlement,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    request.state.action_log = {"stage": "reconcile", "outcome": "blocked", "request_id": str(uid)}
    result = await reconcile(session, ns, uid, body)
    request.state.action_log["outcome"] = result["state"]
    return result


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
    request.state.action_log["outcome"] = result.get("event", result["state"])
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


# ---------------------------------------------------------------------------
# Ontology Views (Semantic Subspaces for Scalable Discovery)
# ---------------------------------------------------------------------------


class OntologyViewCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(..., min_length=1, max_length=256)
    description: str = ""
    class_names: list[str] = Field(default_factory=list)
    relation_names: list[str] = Field(default_factory=list)
    metric_names: list[str] = Field(default_factory=list)
    action_names: list[str] = Field(default_factory=list)


@router.get("/views")
async def list_ontology_views(
    slug: str, session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    from ontopulse.models.orm import OntologyView

    ns = await get_namespace_or_404(session, slug)
    rows = list(
        (
            await session.scalars(
                select(OntologyView)
                .where(OntologyView.namespace_id == ns.id)
                .order_by(OntologyView.slug.asc())
            )
        ).all()
    )
    return [
        {
            "id": str(v.id),
            "slug": v.slug,
            "name": v.name,
            "description": v.description,
            "class_names": v.class_names or [],
            "relation_names": v.relation_names or [],
            "metric_names": v.metric_names or [],
            "action_names": v.action_names or [],
            "created_at": v.created_at.isoformat(),
        }
        for v in rows
    ]


@router.post("/views", status_code=status.HTTP_201_CREATED)
async def upsert_ontology_view(
    slug: str,
    body: OntologyViewCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    from ontopulse.models.orm import OntologyView

    ns = await get_namespace_or_404(session, slug)
    existing = await session.scalar(
        select(OntologyView).where(
            OntologyView.namespace_id == ns.id, OntologyView.slug == body.slug
        )
    )
    if existing is None:
        existing = OntologyView(
            namespace_id=ns.id,
            slug=body.slug,
            name=body.name,
            description=body.description,
            class_names=body.class_names,
            relation_names=body.relation_names,
            metric_names=body.metric_names,
            action_names=body.action_names,
        )
        session.add(existing)
    else:
        existing.name = body.name
        existing.description = body.description
        existing.class_names = body.class_names
        existing.relation_names = body.relation_names
        existing.metric_names = body.metric_names
        existing.action_names = body.action_names
    await session.flush()
    return {
        "id": str(existing.id),
        "slug": existing.slug,
        "name": existing.name,
        "description": existing.description,
        "class_names": existing.class_names or [],
        "relation_names": existing.relation_names or [],
        "metric_names": existing.metric_names or [],
        "action_names": existing.action_names or [],
    }


@router.delete("/views/{view_slug}")
async def delete_ontology_view(
    slug: str,
    view_slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    from ontopulse.models.orm import OntologyView

    ns = await get_namespace_or_404(session, slug)
    v = await session.scalar(
        select(OntologyView).where(
            OntologyView.namespace_id == ns.id, OntologyView.slug == view_slug
        )
    )
    if v is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="View not found")
    await session.delete(v)
    await session.flush()
    return {"deleted": True, "slug": view_slug}


# ---------------------------------------------------------------------------
# Multi-Turn AgentTrace Rubric Grading (RCA & Open-Ended Investigation)
# ---------------------------------------------------------------------------


class TraceGradeRequest(BaseModel):
    trace_id: uuid.UUID | None = None
    question: str = ""
    final_answer: str = ""
    tools_called: list[dict[str, Any]] = Field(default_factory=list)
    retrieved_entities: list[str] = Field(default_factory=list)
    rubric: dict[str, Any] = Field(default_factory=dict)
    use_llm_judge: bool = False


@router.post("/evaluations/traces/grade")
async def grade_trace_endpoint(
    slug: str,
    body: TraceGradeRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Grade a multi-turn consumer Agent trajectory against a blind investigation / RCA rubric."""
    from ontopulse.evaluation.trace_eval import grade_agent_trace_with_judge

    ns = await get_namespace_or_404(session, slug)
    question = body.question
    final_answer = body.final_answer
    tools_called = list(body.tools_called)
    retrieved_entities = list(body.retrieved_entities)

    if body.trace_id is not None:
        tr = await session.get(AgentTrace, body.trace_id)
        if tr is None or tr.namespace_id != ns.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AgentTrace not found")
        question = question or tr.question
        final_answer = final_answer or tr.answer
        tools_called = tools_called or list(tr.tools_called or [])
        retrieved_entities = retrieved_entities or list(tr.retrieved_entities or [])

    return await grade_agent_trace_with_judge(
        question=question,
        final_answer=final_answer,
        tools_called=tools_called,
        retrieved_entities=retrieved_entities,
        rubric=body.rubric,
        use_llm_judge=body.use_llm_judge,
    )


@router.get("/operations/analytics")
async def get_operational_analytics(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Operational telemetry: trace health, ontology & Wiki coverage, action outcomes, and resilience status."""
    from collections import Counter

    from ontopulse.connectors.resilience import get_circuit_breaker
    from ontopulse.models.orm import (
        ActionRequest,
        DataSource,
        KnowledgeBinding,
        KnowledgeDoc,
        OntologyQueryOperator,
        OntologyRelation,
    )

    ns = await get_namespace_or_404(session, slug)

    # 1. Published primitives & knowledge coverage
    ontos = (
        await session.scalars(
            select(Ontology).where(
                Ontology.namespace_id == ns.id,
                Ontology.status == LifecycleStatus.PUBLISHED,
                Ontology.kind != "builtin",
            )
        )
    ).all()
    onto_ids = [o.id for o in ontos]

    classes = (
        (
            await session.scalars(
                select(OntologyClass).where(OntologyClass.ontology_id.in_(onto_ids))
            )
        ).all()
        if onto_ids
        else []
    )
    relations = (
        (
            await session.scalars(
                select(OntologyRelation).where(OntologyRelation.ontology_id.in_(onto_ids))
            )
        ).all()
        if onto_ids
        else []
    )
    operators = (
        (
            await session.scalars(
                select(OntologyQueryOperator).where(
                    OntologyQueryOperator.namespace_id == ns.id,
                    OntologyQueryOperator.ontology_id.in_(onto_ids),
                )
            )
        ).all()
        if onto_ids
        else []
    )
    metrics = (
        await session.scalars(
            select(GovernedMetric).where(
                GovernedMetric.namespace_id == ns.id,
                GovernedMetric.status == LifecycleStatus.PUBLISHED,
            )
        )
    ).all()
    actions_def = (
        await session.scalars(
            select(OntologyAction).where(
                OntologyAction.namespace_id == ns.id,
                OntologyAction.status == LifecycleStatus.PUBLISHED,
            )
        )
    ).all()

    docs = (
        await session.scalars(
            select(KnowledgeDoc).where(
                KnowledgeDoc.namespace_id == ns.id,
                KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
            )
        )
    ).all()
    wikis = [d for d in docs if d.kind == "wiki"]
    playbooks = [d for d in docs if d.kind == "playbook"]

    wiki_ids = [d.id for d in wikis]
    bindings = (
        (
            await session.scalars(
                select(KnowledgeBinding).where(KnowledgeBinding.doc_id.in_(wiki_ids))
            )
        ).all()
        if wiki_ids
        else []
    )
    covered_targets = {(b.target_kind, b.target_name) for b in bindings}
    total_primitives = len(classes) + len(relations) + len(operators) + len(metrics) + len(actions_def)
    covered_primitives = sum(
        1
        for k, n in (
            [("object", c.name) for c in classes]
            + [("relation", r.name) for r in relations]
            + [("operator", f"{op.name}") for op in operators]
            + [("metric", m.name) for m in metrics]
            + [("action", a.name) for a in actions_def]
        )
        if (k, n) in covered_targets
    )
    wiki_coverage_pct = (
        round((covered_primitives / total_primitives) * 100.0, 1) if total_primitives else 0.0
    )

    # 2. Agent trace telemetry (last 500 traces)
    traces = (
        await session.scalars(
            select(AgentTrace)
            .where(AgentTrace.namespace_id == ns.id)
            .order_by(AgentTrace.created_at.desc())
            .limit(500)
        )
    ).all()

    error_counter: Counter[str] = Counter()
    route_counter: Counter[str] = Counter()
    hit_entities: Counter[str] = Counter()
    latencies: list[int] = []
    positive_feedback = 0
    negative_feedback = 0

    for t in traces:
        if t.tier_used:
            route_counter[t.tier_used] += 1
        sig = (t.feedback_signal or "").lower()
        if sig in ("positive", "thumbs_up", "approved"):
            positive_feedback += 1
        elif sig in ("negative", "thumbs_down", "corrected"):
            negative_feedback += 1
        for ent in t.retrieved_entities or []:
            hit_entities[str(ent)] += 1
        for tc in t.tools_called or []:
            if isinstance(tc, dict):
                lat = tc.get("latency_ms")
                if isinstance(lat, (int, float)) and lat >= 0:
                    latencies.append(int(lat))
                ec = tc.get("error_code")
                if not ec and isinstance(tc.get("output"), dict):
                    ec = tc["output"].get("error_code")
                if ec:
                    error_counter[str(ec)] += 1

    unused_objects = [c.name for c in classes if hit_entities.get(c.name, 0) == 0][:20]

    # 3. Controlled Action governance stats
    action_reqs = (
        await session.scalars(
            select(ActionRequest).where(ActionRequest.namespace_id == ns.id).limit(500)
        )
    ).all()
    action_state_counts: Counter[str] = Counter(r.state for r in action_reqs)

    # 4. Data source health
    sources = (
        await session.scalars(select(DataSource).where(DataSource.namespace_id == ns.id))
    ).all()

    return {
        "namespace": ns.slug,
        "coverage": {
            "published_objects": len(classes),
            "published_relations": len(relations),
            "published_operators": len(operators),
            "published_metrics": len(metrics),
            "published_actions": len(actions_def),
            "published_wikis": len(wikis),
            "published_playbooks": len(playbooks),
            "wiki_coverage_pct": wiki_coverage_pct,
            "unused_objects": unused_objects,
        },
        "traces": {
            "total": len(traces),
            "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
            "positive_feedback": positive_feedback,
            "negative_feedback": negative_feedback,
            "routes": dict(route_counter.most_common(10)),
            "top_error_codes": [
                {"error_code": code, "count": cnt} for code, cnt in error_counter.most_common(10)
            ],
            "top_entities": [
                {"name": name, "hits": cnt} for name, cnt in hit_entities.most_common(10)
            ],
        },
        "actions": {
            "total_requests": len(action_reqs),
            "by_state": dict(action_state_counts),
        },
        "sources": {
            "total": len(sources),
            "active": sum(1 for s in sources if s.sync_status != "error"),
        },
        "resilience": get_circuit_breaker().snapshot(),
    }


@router.get("/semantic-review")
async def get_semantic_review(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Run 6-rule semantic readability & consistency audit across published classes, relations, and views."""
    from ontopulse.curation.semantic_review import run_semantic_review

    ns = await get_namespace_or_404(session, slug)
    return await run_semantic_review(session, ns.id)


class HealthCheckRequest(BaseModel):
    probe_interval_hours: int = Field(default=0, ge=0, le=168)


@router.post("/governance/health-check")
async def trigger_governance_health_check(
    slug: str,
    body: HealthCheckRequest | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Run the retirement cascade + remote capability probe health lane immediately for this workspace."""
    from ontopulse.worker.scheduler import run_health_and_retirement_lane

    ns = await get_namespace_or_404(session, slug)
    return await run_health_and_retirement_lane(
        session,
        namespace_id=ns.id,
        probe_interval_hours=body.probe_interval_hours if body else 0,
    )

