"""Permission-filtered work queue and per-request audit, shared by Studio, CLI and MCP."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import actor, profile_id
from ontopulse.core.security import decrypt_config, sha256_json
from ontopulse.curation.action_policy import policy_for
from ontopulse.curation.approval import already_reviewed, current_grant, event, evidence
from ontopulse.models.orm import (
    ActionClaim,
    ActionRequest,
    AuditEntry,
    DataSource,
    GrantProfile,
    Namespace,
    OntologyAction,
)

Row = dict[str, Any]


def needs_check(row: ActionRequest) -> bool:
    if row.state == "uncertain":
        return True
    return bool(
        row.state == "dispatching"
        and row.history
        and datetime.fromisoformat(row.history[-1]["at"]) < datetime.now(UTC) - timedelta(minutes=5)
    )


def authorized_reviewer(grant: GrantProfile | None, ctx: Row) -> bool:
    ids = ctx.get("reviewers", []) + ctx.get("second_reviewers", [])
    if grant is None:
        return not ids and "admin" in ctx.get("review_roles", [])
    return grant.role in ctx.get("review_roles", []) and (not ids or str(grant.id) in ids)


async def requests(
    session: AsyncSession,
    ns_id: uuid.UUID,
    history: bool = False,
    mine: bool = False,
    compact: bool = False,
    uid: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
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
    if uid:
        query = query.where(ActionRequest.id == uid)
    elif mine:
        query = query.where(ActionRequest.actor == user).limit(50)
    elif history:
        query = query.limit(250)
    else:
        query = query.where(
            or_(
                and_(
                    ActionRequest.expires_at > now, ActionRequest.state.in_(["pending", "approved"])
                ),
                ActionRequest.state.in_(["uncertain", "dispatching"]),
            )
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
        reviewer = authorized_reviewer(grant, ctx)
        independent = row.actor != user and (
            not current_grant() or ctx.get("grant") != current_grant()
        )
        chain = ctx.get("approvals", [])
        reviewable = bool(
            active
            and action
            and independent
            and not already_reviewed(ctx)
            and policy_for(action).allows(grant, review=True, second=bool(chain))
        )
        can_reconcile = independent and reviewer and needs_check(row)
        if mine and not own:
            continue
        if not own and not (
            (history or uid)
            and (grant is None or reviewer)
            or reviewable
            and row.state == "pending"
            or can_reconcile
        ):
            continue
        state = row.state
        if state in ("pending", "approved"):
            if row.expires_at <= now:
                state = "expired"
            elif not active:
                state = "invalidated"
        if (
            not history
            and not mine
            and not uid
            and not can_reconcile
            and state not in ("pending", "approved")
        ):
            continue
        if compact:
            if (
                can_reconcile
                or (reviewable and state == "pending")
                or (own and state == "approved" and not row.resume)
            ):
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
                can_execute=own and state == "approved" and not row.resume,
                can_reconcile=can_reconcile,
                lookup_available=bool(ctx.get("receipt_path")),
                resume=row.resume,
                required_levels=ctx.get("levels", 1),
                completed_levels=len(chain) if "approvals" in ctx else int(bool(row.reviewer)),
                approvals=chain,
                receipt=next(
                    (e["note"] for e in reversed(row.history) if e["state"] == "succeeded"), None
                ),
                own=own,
                params=decrypt_config(row.payload) if not ctx.get("recipe") and not history else {},
                decision={
                    k: ctx[k]
                    for k in (
                        "question",
                        "scope",
                        "scope_labels",
                        "version",
                        "basis",
                        "recipe",
                        "unit",
                        "summary",
                        "checks",
                        "warnings",
                        "fact_evidence",
                        "items",
                        "evidence",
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


async def ticket(db: AsyncSession, ns: Namespace, uid: uuid.UUID, *, audit: bool = False) -> Row:
    records = await requests(db, ns.id, uid=uid, history=audit)
    if not records:
        raise HTTPException(404, "申请不存在或无权查看")
    if not audit:
        return records[0]
    entries = await db.scalars(
        select(AuditEntry)
        .where(
            AuditEntry.workspace == ns.slug,
            or_(
                AuditEntry.detail["request_id"].astext == str(uid),
                AuditEntry.operation
                == f"POST /api/v1/namespaces/{ns.slug}/action-requests/{uid}/approve",
            ),
        )
        .order_by(AuditEntry.created_at)
    )
    return {
        "request": records[0],
        "events": [
            {
                "at": e.created_at.isoformat(),
                "actor": e.actor,
                "operation": e.operation,
                "status": e.status,
                "detail": e.detail,
            }
            for e in entries
        ],
    }


class Settlement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    receipt: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=500)


async def lookup(db: AsyncSession, row: ActionRequest, ctx: Row) -> tuple[str, bool]:
    """Match the original destination, request UUID and entire typed payload before accepting a receipt."""
    from ontopulse.retrieval.resolver import build_connector

    if not ctx.get("receipt_path") or not ctx.get("destination_digest"):
        raise HTTPException(409, "未配置回执查询，请人工核对账本并补录回执")
    src = await db.get(DataSource, uuid.UUID(ctx["destination"]), with_for_update={"read": True})
    if (
        not src
        or src.namespace_id != row.namespace_id
        or sha256_json(src.encrypted_config) != ctx["destination_digest"]
    ):
        raise HTTPException(409, "原目标配置已变更，请人工核对")
    connector = build_connector(
        src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
    )
    path = ctx["receipt_path"].replace("{request_id}", str(row.id))
    result = await asyncio.to_thread(connector.probe, "call_get", {"path": path})
    data = result.data if result.ok and isinstance(result.data, dict) else {}
    matches = (
        data.get("request_id") == str(row.id)
        and data.get("ok") is not False
        and sha256_json(data.get("params")) == sha256_json(decrypt_config(row.payload))
    )
    ref = data.get(ctx["receipt_field"])
    if matches and data.get("status") == "not_executed" and not ref and data.get("final") is True:
        return "", True
    if (
        matches
        and data.get("status") == "confirmed"
        and type(ref) in (str, int)
        and 0 < len(str(ref).strip()) <= 160
    ):
        return str(ref).strip(), False
    return "", False


async def reconcile(db: AsyncSession, ns: Namespace, uid: uuid.UUID, body: Settlement) -> Row:
    """A lookup is read-only at the destination. Only definitive failure frees object claims."""
    from ontopulse.curation.approval import participant

    row = await db.scalar(
        select(ActionRequest)
        .where(ActionRequest.id == uid, ActionRequest.namespace_id == ns.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not row or not needs_check(row):
        raise HTTPException(409, "仅可核对待核实或发送超过五分钟的申请")
    ctx = evidence(row)
    try:
        grant = await participant(db, ns.id, actor.get(), current_grant())
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc
    if (
        not authorized_reviewer(grant, ctx)
        or row.actor == actor.get()
        or (current_grant() and current_grant() == ctx.get("grant"))
    ):
        raise HTTPException(403, "需要独立的授权复核人对账")
    receipt = body.receipt
    if receipt:
        if not body.note:
            raise HTTPException(422, "手工核销必须提供外部回执和核对依据")
        event(row, "manual_check", body.note)
    else:
        receipt, negative = await lookup(db, row, ctx)
        if negative:
            await db.execute(delete(ActionClaim).where(ActionClaim.request_id == uid))
            event(row, "not_executed", "目标已确认最终未执行，允许重新申请")
            return {"ok": True, "state": row.state, "request_id": str(uid)}
        if not receipt:
            event(row, "uncertain", "目标未提供一致的申请号、明细与终态，禁止重发")
            return {
                "ok": False,
                "state": row.state,
                "error": row.history[-1]["note"],
                "request_id": str(uid),
            }
        event(row, "matched", "目标申请号、提交参数和回执已核对")
    event(row, "succeeded", receipt)
    return {"ok": True, "state": row.state, "receipt": receipt, "request_id": str(uid)}
