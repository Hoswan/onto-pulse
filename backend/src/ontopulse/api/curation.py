"""Human-Agent Co-Curation Studio endpoints: Changesets, DecisionDossiers, Co-pilot Q&A, and CDLC Publish."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.curation.copilot import build_review_agenda, handle_copilot_turn
from ontopulse.curation.publisher import publish_changeset
from ontopulse.curation.revisions import basis
from ontopulse.models.enums import ConflictResolutionStatus, DecisionStatus, TriageBucket
from ontopulse.models.orm import (
    Changeset,
    ChangesetItem,
    CrossSourceConflict,
    CurationMessage,
)
from ontopulse.models.schemas import ChangesetItemRead, ChangesetSummaryRead

router = APIRouter(prefix="/api/v1/namespaces/{slug}/changesets", tags=["curation"])


async def _get_cs_or_404(
    session: AsyncSession, namespace_id: uuid.UUID, changeset_id: uuid.UUID
) -> Changeset:
    cs = await session.scalar(
        select(Changeset).where(
            Changeset.id == changeset_id, Changeset.namespace_id == namespace_id
        )
    )
    if cs is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Changeset not found")
    return cs


@router.get("", response_model=list[ChangesetSummaryRead])
async def list_changesets(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[Changeset]:
    from ontopulse.models.enums import ChangesetStatus

    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(Changeset)
            .where(
                Changeset.namespace_id == ns.id,
                Changeset.status != ChangesetStatus.SUPPRESSED,
            )
            .order_by(Changeset.created_at.desc())
        )
    ).all()
    return list(rows)


@router.get("/{changeset_id}")
async def get_changeset_detail(
    slug: str,
    changeset_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    cs = await _get_cs_or_404(session, ns.id, changeset_id)

    items = list(
        (
            await session.scalars(
                select(ChangesetItem)
                .where(ChangesetItem.changeset_id == cs.id)
                .order_by(ChangesetItem.created_at.asc())
            )
        ).all()
    )
    conflicts = list(
        (
            await session.scalars(
                select(CrossSourceConflict).where(CrossSourceConflict.changeset_id == cs.id)
            )
        ).all()
    )
    messages = list(
        (
            await session.scalars(
                select(CurationMessage)
                .where(CurationMessage.changeset_id == cs.id)
                .order_by(CurationMessage.created_at.asc())
            )
        ).all()
    )
    agenda = await build_review_agenda(session, cs.id)

    return {
        "changeset": ChangesetSummaryRead.model_validate(cs).model_dump(mode="json"),
        "agenda": agenda,
        "items": [ChangesetItemRead.model_validate(i).model_dump(mode="json") for i in items],
        "conflicts": [
            {
                "id": str(c.id),
                "title": c.title,
                "conflict_type": c.conflict_type,
                "severity": c.severity,
                "description": c.description,
                "involved_refs": c.involved_refs,
                "resolution_status": c.resolution_status,
                "resolution_note": c.resolution_note,
            }
            for c in conflicts
        ],
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "focus_item_id": str(m.focus_item_id) if m.focus_item_id else None,
                "evidences": m.evidences_json,
                "probe_results": m.probe_results_json,
                "applied_patches": m.applied_patches_json,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }


@router.get("/{changeset_id}/agenda")
async def get_changeset_agenda(
    slug: str,
    changeset_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    cs = await _get_cs_or_404(session, ns.id, changeset_id)
    return await build_review_agenda(session, cs.id)


class CopilotChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    focus_item_id: uuid.UUID | None = None


@router.post("/{changeset_id}/chat")
async def chat_with_copilot(
    slug: str,
    changeset_id: uuid.UUID,
    body: CopilotChatRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    cs = await _get_cs_or_404(session, ns.id, changeset_id)
    await session.refresh(cs, with_for_update=True)
    if cs.status not in {"draft", "in_review"}:
        raise HTTPException(409, "已归档的评审不可修改")
    return await handle_copilot_turn(
        session,
        changeset_id=cs.id,
        user_message=body.message,
        focus_item_id=body.focus_item_id,
    )


class ItemDecisionUpdate(BaseModel):
    choice: str | None = None
    decision_status: DecisionStatus
    human_rationale: str = ""
    payload_patch: dict[str, Any] = Field(default_factory=dict)


@router.patch("/{changeset_id}/items/{item_id}", response_model=ChangesetItemRead)
async def update_changeset_item(
    slug: str,
    changeset_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemDecisionUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> ChangesetItem:
    ns = await get_namespace_or_404(session, slug)
    cs = await _get_cs_or_404(session, ns.id, changeset_id)
    await session.refresh(cs, with_for_update=True)
    if cs.status not in {"draft", "in_review"}:
        raise HTTPException(409, "已归档的评审不可修改")

    item = await session.scalar(
        select(ChangesetItem).where(
            ChangesetItem.id == item_id, ChangesetItem.changeset_id == cs.id
        )
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ChangesetItem not found")

    if body.choice:
        if body.choice not in ("policy", "model") or item.entity_kind != "conflict":
            raise HTTPException(422, "不支持该裁决")
        refs = {
            x.get("ref")
            for x in item.payload_json.get("involved_refs", [])
            if x.get("source") == "docs"
        }
        metrics = await session.scalars(
            select(ChangesetItem).where(
                ChangesetItem.changeset_id == cs.id, ChangesetItem.entity_kind == "metric"
            )
        )
        matched = False
        for metric in metrics:
            p = metric.payload_json
            if (
                p.get("policy_ref")
                and p["policy_ref"] in refs
                and (sql := (p.get("alternatives") or {}).get(body.choice))
            ):
                metric.payload_json = {**p, "sql_expression": sql, "selected": body.choice}
                metric.decision_status = DecisionStatus.AMENDED
                metric.decision_dossier = {
                    **metric.decision_dossier,
                    "human_pinned": True,
                    "human_rationale": body.human_rationale,
                }
                matched = True
        evidence = item.payload_json.get("involved_refs", [])
        code = next(
            (
                ref
                for ref in evidence
                if ref.get("kind") == "code_enum" and ref.get("code") is not None
            ),
            None,
        )
        source = next(
            (
                ref
                for ref in evidence
                if ref.get("kind") == ("doc_table" if body.choice == "policy" else "code_enum")
            ),
            None,
        )
        if code and source and source.get("value"):
            from copy import deepcopy

            candidates = await session.scalars(
                select(ChangesetItem).where(
                    ChangesetItem.changeset_id == cs.id, ChangesetItem.entity_kind == "class"
                )
            )
            for candidate in candidates:
                data = deepcopy(candidate.payload_json)
                if data.get("name") != code["class_name"]:
                    continue
                for prop in data["properties"]:
                    if prop["name"] == code["field"]:
                        prop.setdefault("enum_values", {})[str(code["code"])] = {
                            "label": source["value"],
                            "meaning": source["value"],
                            "source": source["anchor"],
                        }
                        candidate.payload_json = data
                        candidate.decision_dossier = {
                            **candidate.decision_dossier,
                            "human_pinned": True,
                            "human_rationale": body.human_rationale,
                        }
                        matched = True
        if not matched:
            raise HTTPException(409, "没有可执行的备选口径，请展开专业评审")
        item.payload_json = {**item.payload_json, "selected": body.choice}
    item.decision_status = body.decision_status
    if body.payload_patch:
        merged = dict(item.payload_json)
        merged.update(body.payload_patch)
        item.payload_json = merged

    dossier = dict(item.decision_dossier)
    if body.human_rationale:
        dossier["human_rationale"] = body.human_rationale
    dossier["human_pinned"] = True
    item.decision_dossier = dossier

    if item.entity_kind == "conflict" and item.entity_id:
        conf = await session.get(CrossSourceConflict, item.entity_id)
        if conf:
            conf.resolution_status = (
                ConflictResolutionStatus.DISMISSED
                if body.decision_status == DecisionStatus.REJECTED
                else ConflictResolutionStatus.RESOLVED
            )
            conf.resolution_note = body.human_rationale or str(body.decision_status)

    await session.flush()
    return item


@router.post("/{changeset_id}/batch-approve-p2")
async def batch_approve_p2_items(
    slug: str,
    changeset_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    cs = await _get_cs_or_404(session, ns.id, changeset_id)
    await session.refresh(cs, with_for_update=True)
    if cs.status not in {"draft", "in_review"}:
        raise HTTPException(409, "已归档的评审不可修改")

    items = list(
        (
            await session.scalars(
                select(ChangesetItem).where(
                    ChangesetItem.changeset_id == cs.id,
                    ChangesetItem.triage_bucket == TriageBucket.P2_BATCH,
                    ChangesetItem.decision_status == DecisionStatus.PENDING,
                )
            )
        ).all()
    )
    for it in items:
        it.decision_status = DecisionStatus.APPROVED
        dossier = dict(it.decision_dossier)
        dossier["human_pinned"] = True
        it.decision_dossier = dossier
    await session.flush()
    return {"approved_count": len(items)}


class PublishRequest(BaseModel):
    digest: str | None = None
    auto_approve_p2: bool = True
    approve_all_pending: bool = False
    strict_quality_gate: bool = False


@router.post("/{changeset_id}/publish")
async def publish_changeset_endpoint(
    slug: str,
    changeset_id: uuid.UUID,
    body: PublishRequest = PublishRequest(),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    cs = await _get_cs_or_404(session, ns.id, changeset_id)
    return await publish_changeset(
        session,
        changeset_id=cs.id,
        auto_approve_p2=body.auto_approve_p2,
        approve_all_pending=body.approve_all_pending,
        digest=body.digest,
        strict_quality_gate=body.strict_quality_gate,
    )


class ExternalProposalItem(BaseModel):
    entity_kind: str = Field(
        ..., pattern=r"^(class|relation|rule|metric|conflict|recipe|operator|playbook|wiki|action)$"
    )
    operation: str = "upsert"
    domain_tag: str = "general"
    triage_bucket: str = TriageBucket.P1_CORE
    payload: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    evidences: list[dict[str, Any]] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class ExternalProposalCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=256)
    ontology_slug: str | None = None
    ontology_name: str = "Enterprise Domain Ontology"
    create_ontology: bool = False
    agent_name: str = "external-coding-agent"
    mining_mode: str = Field(
        default="agent_l1_l2",
        description="Provenance tag: agent_l1_l2 (unified L1+L2 skill mining) or agent_proposal",
    )
    summary: str = ""
    dry_run: bool = False
    items: list[ExternalProposalItem] = Field(default_factory=list)


@router.post("/propose", status_code=status.HTTP_201_CREATED)
async def submit_external_proposal(
    request: Request,
    slug: str,
    body: ExternalProposalCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Allow user-owned external Agents (Claude Code / Codex / Antigravity) to submit structured proposals into 变更评审."""
    from ontopulse.models.enums import (
        ChangesetOrigin,
        ChangesetStatus,
        LifecycleStatus,
        OntologyKind,
    )
    from ontopulse.models.orm import Ontology

    ns = await get_namespace_or_404(session, slug)
    if body.dry_run:
        request.state.task_stage_label = "预检候选方案"
    if not body.items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Proposal must contain at least one item",
        )

    for item in body.items:
        if item.entity_kind in ("playbook", "wiki"):
            title_or_name = str(
                item.payload.get("title") or item.payload.get("name") or item.payload.get("slug") or ""
            ).strip()
            if not title_or_name:
                raise HTTPException(422, f"{item.entity_kind} 提案需要提供 payload.title 或 payload.slug")
            item.payload.setdefault("name", title_or_name)
        elif item.entity_kind != "conflict" and not str(item.payload.get("name", "")).strip():
            raise HTTPException(422, "每个提案都需要提供 payload.name")
        if item.entity_kind == "recipe":
            from ontopulse.retrieval.plans import validate_graph

            try:
                steps = item.payload.get("steps")
                if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
                    raise ValueError("计算步骤格式无效")
                validate_graph(steps)
            except (KeyError, TypeError, ValueError) as exc:
                raise HTTPException(422, f"计算步骤无效，{exc}") from exc

    induced_list = list(
        (
            await session.scalars(
                select(Ontology)
                .where(Ontology.namespace_id == ns.id, Ontology.kind == OntologyKind.INDUCED)
                .order_by(Ontology.status.desc(), Ontology.version.desc(), Ontology.created_at.asc())
            )
        ).all()
    )
    requested_slug = (body.ontology_slug or "").strip()
    onto: Ontology | None = None
    will_create_ontology = False

    if not requested_slug:
        if len(induced_list) == 1:
            onto = induced_list[0]
            target_slug = onto.slug
        elif len(induced_list) == 0:
            target_slug = "enterprise-domain"
            will_create_ontology = True
        else:
            existing_slugs = ", ".join(o.slug for o in induced_list)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"当前工作空间存在多个领域本体（{existing_slugs}），请明确指定目标 ontology_slug。"
                ),
            )
    else:
        target_slug = requested_slug
        onto = await session.scalar(
            select(Ontology).where(Ontology.namespace_id == ns.id, Ontology.slug == target_slug)
        )
        if onto is None:
            if body.create_ontology or len(induced_list) == 0:
                will_create_ontology = True
            else:
                existing_slugs = ", ".join(o.slug for o in induced_list)
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"未找到领域本体 '{target_slug}'。当前工作空间已有领域本体：{existing_slugs}。"
                        "请复用已有 ontology_slug 提交增量提案，或在确需拆分新业务域时显式传 create_ontology=true。"
                    ),
                )

    # Upfront item payload validation so field mistakes (e.g. source_class vs source_class_name) fail fast at propose time
    from ontopulse.curation.publisher import _parse_retire_at

    validation_errors: list[str] = []
    for idx, it in enumerate(body.items):
        p = dict(it.payload or {})
        prefix = f"items[{idx}] ({it.entity_kind})"
        if it.entity_kind != "conflict" and not str(p.get("name") or "").strip():
            validation_errors.append(f"{prefix}: 缺少必填字段 `name`")
        if "retire_at" in p and p.get("retire_at") not in (None, ""):
            try:
                _parse_retire_at(p.get("retire_at"))
            except HTTPException:
                validation_errors.append(f"{prefix}: `retire_at` 须为合法的 RFC3339 时间戳")
        if it.entity_kind == "class":
            ek = str(p.get("entity_kind") or "entity").lower()
            if ek not in ("entity", "observation"):
                validation_errors.append(f"{prefix}: `entity_kind` 仅支持 entity 或 observation")
        elif it.entity_kind == "relation":
            if not p.get("source_class_name"):
                hint = (
                    "（检测到 `source_class`，请改用 `source_class_name`）"
                    if p.get("source_class")
                    else ""
                )
                validation_errors.append(f"{prefix}: 缺少必填字段 `source_class_name`{hint}")
            if not p.get("target_class_name"):
                hint = (
                    "（检测到 `target_class`，请改用 `target_class_name`）"
                    if p.get("target_class")
                    else ""
                )
                validation_errors.append(f"{prefix}: 缺少必填字段 `target_class_name`{hint}")
        elif it.entity_kind == "metric":
            if not str(p.get("sql_expression") or "").strip():
                validation_errors.append(f"{prefix}: 指标缺少必填字段 `sql_expression`")
        elif it.entity_kind == "recipe":
            steps = p.get("steps") or p.get("steps_json")
            if not isinstance(steps, list) or not steps:
                validation_errors.append(f"{prefix}: 计算方案缺少非空 `steps` 步骤列表")
        elif it.entity_kind == "operator":
            bk = str(p.get("binding_kind") or "rest_api").lower()
            if bk not in ("rest_api", "mcp_tool", "sql"):
                validation_errors.append(f"{prefix}: `binding_kind` 仅支持 rest_api / mcp_tool / sql")
        elif it.entity_kind == "action":
            from ontopulse.api.governance import ActionCreate

            try:
                ActionCreate.model_validate(p)
            except Exception as exc:
                validation_errors.append(f"{prefix}: 动作定义校验失败 ({exc})")
        elif it.entity_kind in ("playbook", "wiki"):
            if not str(p.get("content_markdown") or p.get("content") or "").strip():
                validation_errors.append(f"{prefix}: 缺少必填正文 `content_markdown`")
            raw_bindings = p.get("bindings")
            if raw_bindings is not None and not isinstance(raw_bindings, list):
                validation_errors.append(f"{prefix}: `bindings` 须为数组")
            elif isinstance(raw_bindings, list):
                for bi, b in enumerate(raw_bindings):
                    tk = str((b or {}).get("target_kind") or (b or {}).get("kind") or "").lower()
                    if tk == "class":
                        tk = "object"
                    if tk not in ("object", "relation", "operator", "metric", "action"):
                        validation_errors.append(
                            f"{prefix}.bindings[{bi}]: `target_kind` 仅支持 object / relation / operator / metric / action"
                        )
    if validation_errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="提案校验未通过：" + "；".join(validation_errors[:5]),
        )

    resolved_buckets: list[tuple[ExternalProposalItem, str]] = []
    for it in body.items:
        bucket = (
            TriageBucket.P0_CONFLICT
            if it.entity_kind in {"recipe", "metric", "conflict", "action"}
            else it.triage_bucket
            if it.triage_bucket
            in (TriageBucket.P0_CONFLICT, TriageBucket.P1_CORE, TriageBucket.P2_BATCH)
            else TriageBucket.P1_CORE
        )
        resolved_buckets.append((it, bucket))
    requires_human_approval_count = sum(
        1 for _it, b in resolved_buckets if b == TriageBucket.P0_CONFLICT
    )

    if body.dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "title": body.title,
            "ontology_slug": target_slug,
            "will_create_ontology": will_create_ontology,
            "items_count": len(body.items),
            "requires_human_approval_count": requires_human_approval_count,
            "kinds": {
                k: sum(1 for it in body.items if it.entity_kind == k)
                for k in sorted({it.entity_kind for it in body.items})
            },
        }

    if onto is None:
        onto = Ontology(
            namespace_id=ns.id,
            slug=target_slug,
            name=body.ontology_name,
            base_iri=f"https://ontopulse.dev/{ns.slug}/{target_slug}#",
            description=f"由外部 Agent ({body.agent_name}) 协同构建的领域本体",
            kind=OntologyKind.INDUCED,
            status=LifecycleStatus.DRAFT,
            version=1,
        )
        session.add(onto)
        await session.flush()

    from ontopulse.core.auth import actor

    cs = Changeset(
        namespace_id=ns.id,
        ontology_id=onto.id,
        task_id=getattr(request.state, "task_id", None),
        title=body.title,
        origin=ChangesetOrigin.EXTERNAL_AGENT,
        status=ChangesetStatus.IN_REVIEW,
        created_by=actor.get(),
        summary_json={
            **await basis(session, onto),
            "agent_name": body.agent_name,
            "mining_mode": body.mining_mode or "agent_l1_l2",
            "summary": body.summary,
            "total_items": len(body.items),
        },
    )
    session.add(cs)
    await session.flush()

    created_items: list[dict[str, Any]] = []
    for it, bucket in resolved_buckets:
        ci = ChangesetItem(
            changeset_id=cs.id,
            operation=it.operation,
            entity_kind=it.entity_kind,
            domain_tag=it.domain_tag,
            triage_bucket=bucket,
            decision_status=DecisionStatus.PENDING,
            payload_json=it.payload,
            decision_dossier={
                "rationale": it.rationale or f"由 {body.agent_name} 提交的增量提案",
                "confidence": it.confidence,
                "evidences": [
                    {
                        "type": e.get("type", "reference"),
                        "ref": e.get("ref", e.get("source", "")),
                        "summary": e.get("summary", e.get("excerpt", "")),
                    }
                    for e in it.evidences
                ],
                "alternatives_rejected": [],
                "open_questions": it.open_questions,
            },
        )
        session.add(ci)
        created_items.append(
            {
                "entity_kind": it.entity_kind,
                "name": str(it.payload.get("name") or it.payload.get("title") or ""),
                "triage_bucket": bucket,
            }
        )

    await session.flush()
    return {
        "ok": True,
        "changeset_id": str(cs.id),
        "ontology_slug": onto.slug,
        "title": cs.title,
        "status": cs.status,
        "mining_mode": body.mining_mode or "agent_l1_l2",
        "items_count": len(created_items),
        "requires_human_approval_count": requires_human_approval_count,
        "items": created_items,
    }


@router.post("/{changeset_id}/preview")
async def preview(
    slug: str,
    changeset_id: uuid.UUID,
    strict_quality_gate: bool = False,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    await _get_cs_or_404(session, ns.id, changeset_id)
    return await publish_changeset(
        session,
        changeset_id,
        approve_all_pending=True,
        preview=True,
        strict_quality_gate=strict_quality_gate,
    )
