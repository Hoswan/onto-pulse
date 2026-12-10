"""Human-Agent Co-Curation Studio endpoints: Changesets, DecisionDossiers, Co-pilot Q&A, and CDLC Publish."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.curation.copilot import build_review_agenda, handle_copilot_turn
from ontopulse.curation.publisher import publish_changeset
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
        select(Changeset).where(Changeset.id == changeset_id, Changeset.namespace_id == namespace_id)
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
    return await handle_copilot_turn(
        session,
        changeset_id=cs.id,
        user_message=body.message,
        focus_item_id=body.focus_item_id,
    )


class ItemDecisionUpdate(BaseModel):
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

    item = await session.scalar(
        select(ChangesetItem).where(ChangesetItem.id == item_id, ChangesetItem.changeset_id == cs.id)
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ChangesetItem not found")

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
    auto_approve_p2: bool = True
    approve_all_pending: bool = False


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
    )
