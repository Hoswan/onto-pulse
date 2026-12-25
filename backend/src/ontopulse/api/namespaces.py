"""Namespace management endpoints: CRUD, built-in ontology seeding, and full portable workspace export/import."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.models.builtin_ontologies import seed_builtin_ontologies
from ontopulse.models.enums import ChangesetStatus, DecisionStatus, LifecycleStatus, TriageBucket
from ontopulse.models.orm import (
    BusinessRule,
    Changeset,
    ChangesetItem,
    EvalScenario,
    GovernedMetric,
    KnowledgeDoc,
    Namespace,
    Ontology,
    OntologyAction,
    OntologyClass,
    OntologyQueryOperator,
    OntologyRelation,
    OntologyView,
)
from ontopulse.models.schemas import NamespaceCreate, NamespaceRead

router = APIRouter(prefix="/api/v1/namespaces", tags=["namespaces"])


class NamespaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = None
    language: str | None = Field(default=None, max_length=16)


class WorkspaceImportBundle(BaseModel):
    bundle: dict[str, Any]
    overwrite_existing: bool = False


@router.post("", response_model=NamespaceRead, status_code=status.HTTP_201_CREATED)
async def create_namespace(
    body: NamespaceCreate,
    session: AsyncSession = Depends(get_db_session),
) -> Namespace:
    existing = await session.scalar(select(Namespace).where(Namespace.slug == body.slug))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Namespace slug '{body.slug}' already exists",
        )

    ns = Namespace(
        slug=body.slug,
        name=body.name,
        description=body.description,
        language=body.language,
    )
    session.add(ns)
    await session.flush()

    # Seed the 3 built-in starter ontologies (core-data, core-enterprise, core-business-process)
    await seed_builtin_ontologies(session, ns.id)
    # A new workspace can be used for a source scan as soon as the client sees 201.
    await session.commit()
    return ns


@router.get("", response_model=list[NamespaceRead])
async def list_namespaces(
    session: AsyncSession = Depends(get_db_session),
) -> list[Namespace]:
    rows = (await session.scalars(select(Namespace).order_by(Namespace.created_at.asc()))).all()
    from ontopulse.core.auth import profile_id
    from ontopulse.models.orm import GrantProfile

    if gid := profile_id.get():
        profile = await session.get(GrantProfile, gid)
        return [n for n in rows if profile and n.id == profile.namespace_id]
    return list(rows)


@router.get("/{slug}", response_model=NamespaceRead)
async def get_namespace(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> Namespace:
    return await get_namespace_or_404(session, slug)


@router.patch("/{slug}", response_model=NamespaceRead)
async def update_namespace(
    slug: str,
    body: NamespaceUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> Namespace:
    """Rename or update description/language of a workspace."""
    ns = await get_namespace_or_404(session, slug)
    if body.name is not None:
        cleaned = body.name.strip()
        if not cleaned:
            raise HTTPException(status_code=422, detail="Workspace name cannot be empty")
        ns.name = cleaned
    if body.description is not None:
        ns.description = body.description
    if body.language is not None:
        ns.language = body.language
    await session.flush()
    return ns


@router.delete("/{slug}")
async def delete_namespace(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Delete a workspace and all associated ontology artifacts (cascade)."""
    ns = await get_namespace_or_404(session, slug)
    ns_id = str(ns.id)
    await session.delete(ns)
    await session.flush()
    return {"deleted": True, "id": ns_id, "slug": slug}


@router.get("/{slug}/export")
async def export_workspace_bundle(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Export a complete portable workspace bundle (ontologies, classes, relations, rules, operators, metrics, views, playbooks/wikis, actions, eval datasets) for GitOps Dev->Staging->Prod promotion."""
    ns = await get_namespace_or_404(session, slug)
    ontologies = (
        await session.scalars(
            select(Ontology)
            .where(Ontology.namespace_id == ns.id, Ontology.kind != "builtin")
            .order_by(Ontology.slug.asc())
        )
    ).all()
    onto_ids = [o.id for o in ontologies]
    onto_slug_by_id = {o.id: o.slug for o in ontologies}

    classes = (
        (
            await session.scalars(
                select(OntologyClass)
                .where(
                    OntologyClass.namespace_id == ns.id,
                    OntologyClass.ontology_id.in_(onto_ids),
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(OntologyClass.properties))
                .order_by(OntologyClass.name.asc())
            )
        ).all()
        if onto_ids
        else []
    )
    cls_name_by_id = {c.id: c.name for c in classes}

    relations = (
        (
            await session.scalars(
                select(OntologyRelation)
                .where(
                    OntologyRelation.namespace_id == ns.id,
                    OntologyRelation.ontology_id.in_(onto_ids),
                    OntologyRelation.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(OntologyRelation.name.asc())
            )
        ).all()
        if onto_ids
        else []
    )
    rules = (
        (
            await session.scalars(
                select(BusinessRule)
                .where(
                    BusinessRule.namespace_id == ns.id,
                    BusinessRule.ontology_id.in_(onto_ids),
                    BusinessRule.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(BusinessRule.name.asc())
            )
        ).all()
        if onto_ids
        else []
    )
    operators = (
        (
            await session.scalars(
                select(OntologyQueryOperator)
                .where(
                    OntologyQueryOperator.namespace_id == ns.id,
                    OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(OntologyQueryOperator.name.asc())
            )
        ).all()
    )
    metrics = (
        await session.scalars(
            select(GovernedMetric)
            .where(
                GovernedMetric.namespace_id == ns.id,
                GovernedMetric.status == LifecycleStatus.PUBLISHED,
            )
            .order_by(GovernedMetric.name.asc())
        )
    ).all()
    views = (
        await session.scalars(
            select(OntologyView).where(OntologyView.namespace_id == ns.id).order_by(OntologyView.slug.asc())
        )
    ).all()
    docs = (
        await session.scalars(
            select(KnowledgeDoc)
            .where(KnowledgeDoc.namespace_id == ns.id)
            .options(selectinload(KnowledgeDoc.bindings))
            .order_by(KnowledgeDoc.kind.asc(), KnowledgeDoc.slug.asc())
        )
    ).all()
    actions = (
        await session.scalars(
            select(OntologyAction)
            .where(OntologyAction.namespace_id == ns.id)
            .order_by(OntologyAction.name.asc())
        )
    ).all()
    eval_cases = (
        await session.scalars(
            select(EvalScenario)
            .where(EvalScenario.namespace_id == ns.id)
            .order_by(EvalScenario.suite.asc(), EvalScenario.name.asc())
        )
    ).all()

    return {
        "schema_version": "ontopulse.workspace.v1",
        "exported_at": datetime.now(UTC).isoformat(),
        "workspace": {
            "slug": ns.slug,
            "name": ns.name,
            "description": ns.description,
            "language": ns.language,
        },
        "ontologies": [
            {
                "slug": o.slug,
                "name": o.name,
                "description": o.description,
                "version": o.version,
                "kind": o.kind,
            }
            for o in ontologies
        ],
        "classes": [
            {
                "ontology_slug": onto_slug_by_id.get(c.ontology_id, "manual"),
                "name": c.name,
                "display_name": c.display_name,
                "description": c.description,
                "synonyms": list(c.synonyms or []),
                "aliases": list(c.aliases or []),
                "identifier_field": c.identifier_field,
                "properties": [
                    {
                        "name": p.name,
                        "xsd_type": p.xsd_type,
                        "description": p.description,
                        "is_required": p.is_required,
                        "is_pii": p.is_pii,
                        "enum_values": dict(p.enum_values or {}),
                    }
                    for p in c.properties
                ],
            }
            for c in classes
        ],
        "relations": [
            {
                "ontology_slug": onto_slug_by_id.get(r.ontology_id, "manual"),
                "name": r.name,
                "source_class_name": cls_name_by_id.get(r.source_class_id, ""),
                "target_class_name": cls_name_by_id.get(r.target_class_id, ""),
                "cardinality": r.cardinality,
                "inverse_name": r.inverse_name,
                "description": r.description,
                "join_hint": r.join_hint,
                "resolution_spec": dict(r.resolution_spec_json or {}),
            }
            for r in relations
        ],
        "rules": [
            {
                "ontology_slug": onto_slug_by_id.get(r.ontology_id, "manual"),
                "name": r.name,
                "rule_type": r.rule_type,
                "description": r.description,
                "expression": r.expression,
                "target_class_name": cls_name_by_id.get(r.target_class_id) if r.target_class_id else None,
            }
            for r in rules
        ],
        "operators": [
            {
                "class_name": cls_name_by_id.get(op.bound_class_id, "") if op.bound_class_id else "",
                "name": op.name,
                "display_name": op.display_name,
                "description": op.description,
                "binding_kind": op.binding_kind,
                "binding_spec_json": dict(op.binding_spec_json or {}),
                "input_schema_json": dict(op.input_schema_json or {}),
                "query_contract_json": dict(op.query_contract_json or {}),
            }
            for op in operators
        ],
        "metrics": [
            {
                "name": m.name,
                "synonyms": list(m.synonyms or []),
                "description": m.description,
                "sql_expression": m.sql_expression,
                "sql_dialect": m.sql_dialect,
                "unit": m.unit,
                "time_grain": m.time_grain,
                "bound_class_name": cls_name_by_id.get(m.bound_class_id) if m.bound_class_id else None,
            }
            for m in metrics
        ],
        "views": [
            {
                "slug": v.slug,
                "name": v.name,
                "description": v.description,
                "class_names": list(v.class_names or []),
                "relation_names": list(v.relation_names or []),
                "metric_names": list(v.metric_names or []),
                "action_names": list(v.action_names or []),
            }
            for v in views
        ],
        "knowledge_docs": [
            {
                "slug": d.slug,
                "kind": d.kind,
                "origin": d.origin,
                "title": d.title,
                "summary": d.summary,
                "content_markdown": d.content_markdown,
                "when_to_use": d.when_to_use,
                "triggers": list(d.triggers or []),
                "steps": list(d.steps_json or []),
                "view_slugs": list(d.view_slugs or []),
                "human_pinned": d.human_pinned,
                "bindings": [
                    {"target_kind": b.target_kind, "target_name": b.target_name} for b in d.bindings
                ],
            }
            for d in docs
        ],
        "actions": [
            {
                "name": a.name,
                "display_name": a.display_name,
                "description": a.description,
                "input_schema_json": dict(a.input_schema_json or {}),
                "policy_json": dict(a.policy_json or {}),
                "binding_kind": a.binding_kind,
                "binding_spec_json": dict(a.binding_spec_json or {}),
                "requires_confirmation": a.requires_confirmation,
                "status": a.status,
            }
            for a in actions
        ],
        "eval_scenarios": [
            {
                "name": s.name,
                "suite": s.suite,
                "eval_kind": s.eval_kind,
                "tags": list(s.tags_json or []),
                "question": s.question,
                "expected_tier": s.expected_tier,
                "assertions": list(s.assertions_json or []),
                "rubric": dict(s.rubric_json or {}),
                "scope": dict(s.scope_json or {}),
                "is_active": s.is_active,
            }
            for s in eval_cases
        ],
    }


@router.post("/{slug}/import", status_code=status.HTTP_201_CREATED)
async def import_workspace_bundle(
    slug: str,
    body: WorkspaceImportBundle,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Import a portable workspace bundle (views, playbooks/wikis, eval scenarios, and a unified Changeset proposal for classes/relations/rules/operators/metrics)."""
    from ontopulse.retrieval.playbooks import upsert_doc

    ns = await get_namespace_or_404(session, slug)
    bundle = body.bundle or {}
    summary: dict[str, Any] = {
        "views_imported": 0,
        "docs_imported": 0,
        "eval_scenarios_imported": 0,
        "changeset_id": None,
        "proposal_items": 0,
    }

    # 1. Import Semantic Views
    existing_views = {
        v.slug: v
        for v in (await session.scalars(select(OntologyView).where(OntologyView.namespace_id == ns.id))).all()
    }
    for v_item in bundle.get("views") or []:
        v_slug = str(v_item.get("slug") or "").strip()
        if not v_slug:
            continue
        if v_slug in existing_views:
            if body.overwrite_existing:
                v_row = existing_views[v_slug]
                v_row.name = str(v_item.get("name") or v_slug)
                v_row.description = str(v_item.get("description") or "")
                v_row.class_names = list(v_item.get("class_names") or [])
                v_row.relation_names = list(v_item.get("relation_names") or [])
                v_row.metric_names = list(v_item.get("metric_names") or [])
                v_row.action_names = list(v_item.get("action_names") or [])
                summary["views_imported"] += 1
        else:
            session.add(
                OntologyView(
                    namespace_id=ns.id,
                    slug=v_slug,
                    name=str(v_item.get("name") or v_slug),
                    description=str(v_item.get("description") or ""),
                    class_names=list(v_item.get("class_names") or []),
                    relation_names=list(v_item.get("relation_names") or []),
                    metric_names=list(v_item.get("metric_names") or []),
                    action_names=list(v_item.get("action_names") or []),
                )
            )
            summary["views_imported"] += 1

    # 2. Import Playbooks & Concept Wikis
    for d_item in bundle.get("knowledge_docs") or []:
        d_slug = str(d_item.get("slug") or "").strip()
        if not d_slug:
            continue
        await upsert_doc(
            session,
            ns.id,
            slug=d_slug,
            kind=str(d_item.get("kind") or "wiki"),
            title=str(d_item.get("title") or d_slug),
            summary=str(d_item.get("summary") or ""),
            content_markdown=str(d_item.get("content_markdown") or ""),
            when_to_use=str(d_item.get("when_to_use") or ""),
            triggers=list(d_item.get("triggers") or []),
            steps=list(d_item.get("steps") or []),
            view_slugs=list(d_item.get("view_slugs") or []),
            bindings=list(d_item.get("bindings") or []),
            human_pinned=bool(d_item.get("human_pinned", False)),
            origin=str(d_item.get("origin") or "manual"),
        )
        summary["docs_imported"] += 1

    # 3. Import Eval Scenarios
    existing_evals = {
        s.name: s
        for s in (await session.scalars(select(EvalScenario).where(EvalScenario.namespace_id == ns.id))).all()
    }
    for sc_item in bundle.get("eval_scenarios") or []:
        sc_name = str(sc_item.get("name") or "").strip()
        sc_q = str(sc_item.get("question") or "").strip()
        if not sc_name or not sc_q:
            continue
        if sc_name in existing_evals:
            if body.overwrite_existing:
                row = existing_evals[sc_name]
                row.suite = str(sc_item.get("suite") or "default")
                row.eval_kind = str(sc_item.get("eval_kind") or "qa_assertion")
                row.tags_json = list(sc_item.get("tags") or [])
                row.question = sc_q
                row.expected_tier = sc_item.get("expected_tier")
                row.assertions_json = list(sc_item.get("assertions") or [])
                row.rubric_json = dict(sc_item.get("rubric") or {})
                row.scope_json = dict(sc_item.get("scope") or {})
                row.is_active = bool(sc_item.get("is_active", True))
                summary["eval_scenarios_imported"] += 1
        else:
            session.add(
                EvalScenario(
                    namespace_id=ns.id,
                    name=sc_name,
                    suite=str(sc_item.get("suite") or "default"),
                    eval_kind=str(sc_item.get("eval_kind") or "qa_assertion"),
                    tags_json=list(sc_item.get("tags") or []),
                    question=sc_q,
                    expected_tier=sc_item.get("expected_tier"),
                    assertions_json=list(sc_item.get("assertions") or []),
                    rubric_json=dict(sc_item.get("rubric") or {}),
                    scope_json=dict(sc_item.get("scope") or {}),
                    is_active=bool(sc_item.get("is_active", True)),
                )
            )
            summary["eval_scenarios_imported"] += 1

    # 4. Stage Classes / Relations / Rules / Operators / Metrics via governed Changeset proposal
    proposal_items: list[tuple[str, dict[str, Any]]] = []
    for c in bundle.get("classes") or []:
        proposal_items.append(("class", c))
    for r in bundle.get("relations") or []:
        proposal_items.append(("relation", r))
    for rl in bundle.get("rules") or []:
        proposal_items.append(("rule", rl))
    for op in bundle.get("operators") or []:
        proposal_items.append(("operator", op))
    for m in bundle.get("metrics") or []:
        proposal_items.append(("metric", m))

    if proposal_items:
        target_onto_slug = "imported"
        ontos = bundle.get("ontologies") or []
        if ontos and isinstance(ontos[0], dict) and ontos[0].get("slug"):
            target_onto_slug = str(ontos[0]["slug"])
        onto = await session.scalar(
            select(Ontology).where(
                Ontology.namespace_id == ns.id, Ontology.slug == target_onto_slug
            )
        )
        if onto is None:
            onto = Ontology(
                namespace_id=ns.id,
                slug=target_onto_slug,
                name=str((ontos[0] if ontos else {}).get("name") or target_onto_slug),
                description="Imported from workspace bundle",
                kind="induced",
                status=LifecycleStatus.DRAFT,
            )
            session.add(onto)
            await session.flush()

        cs = Changeset(
            namespace_id=ns.id,
            ontology_id=onto.id,
            title=f"工作空间迁移导入：{bundle.get('workspace', {}).get('name', slug)}",
            summary="通过工作空间迁移包（ontopulse.workspace.v1）导入，评审后可原子发布。",
            status=ChangesetStatus.DRAFT,
            stats_json={"total_items": len(proposal_items)},
        )
        session.add(cs)
        await session.flush()
        for kind_str, payload in proposal_items:
            session.add(
                ChangesetItem(
                    changeset_id=cs.id,
                    entity_kind=kind_str,
                    operation="upsert",
                    triage_bucket=TriageBucket.P1_CORE,
                    decision_status=DecisionStatus.PENDING,
                    payload_json=payload,
                    rationale="Imported from portable workspace bundle",
                )
            )
        summary["changeset_id"] = str(cs.id)
        summary["proposal_items"] = len(proposal_items)

    await session.flush()
    return summary
