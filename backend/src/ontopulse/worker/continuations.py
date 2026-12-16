"""Approved requests are a durable queue. Never retry an attempted dispatch."""

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from ontopulse.core.auth import actor, objects, profile_id
from ontopulse.core.database import get_session_factory
from ontopulse.curation.approval import event, evidence
from ontopulse.models.orm import ActionRequest, AuditEntry, Namespace
from ontopulse.retrieval.resolver import execute_ontology_action


async def resume_one() -> bool:
    async with get_session_factory()() as db:
        row = await db.scalar(
            select(ActionRequest)
            .where(ActionRequest.resume.is_(True), ActionRequest.state == "approved")
            .order_by(ActionRequest.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not row:
            return False
        ns = await db.get(Namespace, row.namespace_id)
        if not ns:
            return False
        ctx = evidence(row)
        principal = actor.set(row.actor)
        profile = profile_id.set(uuid.UUID(ctx["grant"]) if ctx.get("grant") else None)
        names: list[str] = []
        scope = objects.set(names)
        try:
            if row.expires_at <= datetime.now(UTC):
                event(row, "expired", "自动续办时已超过申请有效期")
            elif not ctx.get("resume") or ctx.get("applicant") != row.actor:
                event(row, "invalidated", "缺少原申请人续办授权")
            else:
                result = await execute_ontology_action(
                    db, row.namespace_id, row.action_name, request_id=str(row.id)
                )
                if not result["ok"] and row.state == "approved":
                    event(row, "invalidated", result.get("error", "未通过执行检查"))
            db.add(
                AuditEntry(
                    workspace=ns.slug,
                    actor=row.actor,
                    operation="worker resume",
                    detail={
                        "objects": names,
                        "stage": "execute",
                        "outcome": row.state,
                        "request_id": str(row.id),
                    },
                    status=200 if row.state == "succeeded" else 409,
                )
            )
            await db.commit()
            return True
        finally:
            actor.reset(principal)
            profile_id.reset(profile)
            objects.reset(scope)


async def listen_for_approvals(wake: asyncio.Event) -> None:
    """Postgres wakes idle workers on commit. The durable queue also survives a lost notification."""
    import asyncpg

    from ontopulse.core.config import get_settings
    from ontopulse.core.logging import get_logger

    config = get_settings()
    while True:
        try:
            con = await asyncpg.connect(
                config.database_url.replace("postgresql+asyncpg://", "postgresql://", 1), timeout=5
            )
            try:
                disconnected = asyncio.Event()
                con.add_termination_listener(lambda *_, done=disconnected: done.set())
                await con.add_listener("ontopulse_approval", lambda *_: wake.set())
                wake.set()
                await disconnected.wait()
            finally:
                await con.close(timeout=3)
        except Exception:
            get_logger(__name__).warning("approval_listener_unavailable_using_queue")
        await asyncio.sleep(10)
