"""Multica-style Agent Runtime & Task Dispatch API (Bring Your Own Agent Runtime: Claude Code / Codex / Antigravity / Cursor)."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.models.enums import AgentTaskStatus, AgentTaskType, RuntimeProvider, RuntimeStatus
from ontopulse.models.orm import AgentRuntime, AgentTask, Changeset, EvalRun

router = APIRouter(prefix="/api/v1/namespaces/{slug}", tags=["agent-runtimes"])

HEARTBEAT_OFFLINE_SECONDS = 90
TASK_TOKEN_TTL_MINUTES = 30


def _effective_runtime_status(rt: AgentRuntime) -> str:
    now = datetime.now(UTC)
    hb = rt.last_heartbeat_at
    if hb.tzinfo is None:
        hb = hb.replace(tzinfo=UTC)
    if (now - hb).total_seconds() > HEARTBEAT_OFFLINE_SECONDS:
        return RuntimeStatus.OFFLINE
    return rt.status


def _serialize_runtime(rt: AgentRuntime) -> dict[str, Any]:
    return {
        "id": str(rt.id),
        "machine_id": rt.machine_id,
        "hostname": rt.hostname,
        "display_name": rt.display_name or f"{rt.provider} @ {rt.hostname or rt.machine_id}",
        "provider": rt.provider,
        "cli_command": rt.cli_command,
        "cli_version": rt.cli_version,
        "status": _effective_runtime_status(rt),
        "capabilities": rt.capabilities_json,
        "last_heartbeat_at": rt.last_heartbeat_at.isoformat(),
        "created_at": rt.created_at.isoformat(),
    }


def _serialize_task(
    t: AgentTask, runtime_map: dict[uuid.UUID, AgentRuntime] | None = None
) -> dict[str, Any]:
    rt = runtime_map.get(t.runtime_id) if (runtime_map and t.runtime_id) else None
    return {
        "id": str(t.id),
        "runtime_id": str(t.runtime_id) if t.runtime_id else None,
        "runtime_name": (rt.display_name or f"{rt.provider} @ {rt.hostname}") if rt else None,
        "runtime_provider": rt.provider if rt else None,
        "task_type": t.task_type,
        "status": t.status,
        "title": t.title,
        "prompt": t.prompt,
        "context": t.context_json,
        "log_tail": t.log_tail,
        "result_summary": t.result_summary,
        "result_changeset_id": str(t.result_changeset_id) if t.result_changeset_id else None,
        "result_eval_run_id": str(t.result_eval_run_id) if t.result_eval_run_id else None,
        "error_message": t.error_message,
        "claimed_at": t.claimed_at.isoformat() if t.claimed_at else None,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        "created_at": t.created_at.isoformat(),
    }


class RuntimeRegisterRequest(BaseModel):
    machine_id: str = Field(..., min_length=1, max_length=128)
    hostname: str = ""
    display_name: str = ""
    provider: RuntimeProvider = RuntimeProvider.CLAUDE
    cli_command: str = ""
    cli_version: str = ""
    capabilities: dict[str, Any] = Field(default_factory=dict)


@router.post("/runtimes/register", status_code=status.HTTP_201_CREATED)
async def register_runtime(
    slug: str,
    body: RuntimeRegisterRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Idempotently register or refresh a local user AgentRuntime detected by `ontopulse daemon`."""
    ns = await get_namespace_or_404(session, slug)
    now = datetime.now(UTC)
    existing = await session.scalar(
        select(AgentRuntime).where(
            AgentRuntime.namespace_id == ns.id,
            AgentRuntime.machine_id == body.machine_id,
            AgentRuntime.provider == body.provider,
        )
    )
    if existing is not None:
        existing.hostname = body.hostname or existing.hostname
        existing.display_name = (
            body.display_name
            or existing.display_name
            or f"{body.provider} @ {body.hostname or body.machine_id}"
        )
        existing.cli_command = body.cli_command or existing.cli_command
        existing.cli_version = body.cli_version or existing.cli_version
        existing.capabilities_json = body.capabilities or existing.capabilities_json
        existing.status = RuntimeStatus.ONLINE
        existing.last_heartbeat_at = now
        await session.flush()
        return _serialize_runtime(existing)

    rt = AgentRuntime(
        namespace_id=ns.id,
        machine_id=body.machine_id,
        hostname=body.hostname,
        display_name=body.display_name or f"{body.provider} @ {body.hostname or body.machine_id}",
        provider=body.provider,
        cli_command=body.cli_command,
        cli_version=body.cli_version,
        status=RuntimeStatus.ONLINE,
        capabilities_json=body.capabilities,
        last_heartbeat_at=now,
    )
    session.add(rt)
    await session.flush()
    return _serialize_runtime(rt)


class HeartbeatRequest(BaseModel):
    status: RuntimeStatus = RuntimeStatus.ONLINE


@router.post("/runtimes/{runtime_id}/heartbeat")
async def heartbeat_runtime(
    slug: str,
    runtime_id: uuid.UUID,
    body: HeartbeatRequest = HeartbeatRequest(),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    rt = await session.get(AgentRuntime, runtime_id)
    if rt is None or rt.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent runtime not found")
    rt.status = body.status
    rt.last_heartbeat_at = datetime.now(UTC)
    await session.flush()
    return _serialize_runtime(rt)


@router.get("/runtimes")
async def list_runtimes(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(AgentRuntime)
            .where(AgentRuntime.namespace_id == ns.id)
            .order_by(AgentRuntime.last_heartbeat_at.desc())
        )
    ).all()
    return [_serialize_runtime(rt) for rt in rows]


@router.delete("/runtimes/{runtime_id}")
async def delete_runtime(
    slug: str,
    runtime_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    rt = await session.get(AgentRuntime, runtime_id)
    if rt is None or rt.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent runtime not found")
    await session.delete(rt)
    await session.flush()
    return {"deleted": True, "id": str(runtime_id)}


# --- Agent Task Queue & Daemon Claim / Log / Complete ---


class AgentTaskCreate(BaseModel):
    task_type: AgentTaskType = AgentTaskType.MINE_ONTOLOGY
    runtime_id: uuid.UUID | None = None
    title: str = ""
    prompt: str = ""
    context: dict[str, Any] = Field(default_factory=dict)


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_agent_task(
    slug: str,
    body: AgentTaskCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Queue a mining / drift reconciliation / eval diagnosis / review assist task for a user's AgentRuntime."""
    ns = await get_namespace_or_404(session, slug)
    rt: AgentRuntime | None = None
    if body.runtime_id is not None:
        rt = await session.get(AgentRuntime, body.runtime_id)
        if rt is None or rt.namespace_id != ns.id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Target AgentRuntime not found"
            )

    default_titles = {
        AgentTaskType.MINE_ONTOLOGY: "本机 Agent 本体与指标挖掘",
        AgentTaskType.RECONCILE_DRIFT: "本机 Agent 漂移分析与修订提案",
        AgentTaskType.EVAL_DIAGNOSE: "本机 Agent 回归评测与失败修复",
        AgentTaskType.REVIEW_ASSIST: "本机 Agent 变更评审深度核验",
    }
    task = AgentTask(
        namespace_id=ns.id,
        runtime_id=rt.id if rt else None,
        task_type=body.task_type,
        status=AgentTaskStatus.QUEUED,
        title=body.title or default_titles.get(body.task_type, "Agent 任务"),
        prompt=body.prompt,
        context_json=body.context,
    )
    session.add(task)
    await session.flush()
    rt_map = {rt.id: rt} if rt else {}
    return _serialize_task(task, rt_map)


@router.get("/tasks")
async def list_agent_tasks(
    slug: str,
    limit: int = 30,
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    ns = await get_namespace_or_404(session, slug)
    rows = list(
        (
            await session.scalars(
                select(AgentTask)
                .where(AgentTask.namespace_id == ns.id)
                .order_by(AgentTask.created_at.desc())
                .limit(max(1, min(limit, 100)))
            )
        ).all()
    )
    rt_ids = {t.runtime_id for t in rows if t.runtime_id is not None}
    rt_map = (
        {
            r.id: r
            for r in (
                await session.scalars(select(AgentRuntime).where(AgentRuntime.id.in_(list(rt_ids))))
            ).all()
        }
        if rt_ids
        else {}
    )
    return [_serialize_task(t, rt_map) for t in rows]


class TaskClaimRequest(BaseModel):
    runtime_id: uuid.UUID


@router.post("/tasks/claim")
async def claim_agent_task(
    slug: str,
    body: TaskClaimRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Claim the next queued task for this AgentRuntime and mint a short-lived task-scoped token (`opt_...`)."""
    ns = await get_namespace_or_404(session, slug)
    rt = await session.get(AgentRuntime, body.runtime_id)
    if rt is None or rt.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent runtime not found")

    now = datetime.now(UTC)
    rt.last_heartbeat_at = now

    stmt = (
        select(AgentTask)
        .where(
            AgentTask.namespace_id == ns.id,
            or_(
                AgentTask.status == AgentTaskStatus.QUEUED,
                (AgentTask.status.in_(["claimed", "running"])) & (AgentTask.token_expires_at < now),
            ),
            or_(AgentTask.runtime_id == rt.id, AgentTask.runtime_id.is_(None)),
        )
        .order_by(AgentTask.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    task = await session.scalar(stmt)
    if task is None:
        await session.flush()
        return {"claimed": False, "task": None}

    ephemeral_token = f"opt_{secrets.token_urlsafe(24)}"
    expires_at = now + timedelta(minutes=TASK_TOKEN_TTL_MINUTES)
    task.runtime_id = rt.id
    task.status = AgentTaskStatus.CLAIMED
    task.claimed_at = now
    task.task_token_hash = sha256_text(ephemeral_token)
    task.token_expires_at = expires_at
    rt.status = RuntimeStatus.BUSY
    await session.flush()

    return {
        "claimed": True,
        "task_token": ephemeral_token,
        "token_expires_at": expires_at.isoformat(),
        "task": _serialize_task(task, {rt.id: rt}),
    }


class TaskLogAppendRequest(BaseModel):
    chunk: str = ""
    status: AgentTaskStatus | None = None


@router.post("/tasks/{task_id}/logs")
async def append_task_logs(
    slug: str,
    task_id: uuid.UUID,
    body: TaskLogAppendRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    task = await session.get(AgentTask, task_id, with_for_update=True)
    if task is None or task.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent task not found")
    if task.status not in ("claimed", "running") or body.status not in (None, "running"):
        raise HTTPException(409, "任务已结束或状态无效")
    task.token_expires_at = datetime.now(UTC) + timedelta(minutes=TASK_TOKEN_TTL_MINUTES)
    if body.status is not None:
        task.status = body.status
    elif task.status == AgentTaskStatus.CLAIMED:
        task.status = AgentTaskStatus.RUNNING
    if body.chunk:
        combined = f"{task.log_tail}\n{body.chunk}".strip()
        task.log_tail = combined[-16000:]
    await session.flush()
    return {"ok": True, "status": task.status, "log_length": len(task.log_tail)}


class TaskCompleteRequest(BaseModel):
    no_changes: bool = False
    ok: bool = True
    result_summary: str = ""
    result_changeset_id: uuid.UUID | None = None
    result_eval_run_id: uuid.UUID | None = None
    error_message: str | None = None
    log_tail: str | None = None


@router.post("/tasks/{task_id}/complete")
async def complete_agent_task(
    slug: str,
    task_id: uuid.UUID,
    body: TaskCompleteRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    ns = await get_namespace_or_404(session, slug)
    task = await session.get(AgentTask, task_id, with_for_update=True)
    if task is None or task.namespace_id != ns.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent task not found")

    now = datetime.now(UTC)
    if task.status not in ("claimed", "running"):
        raise HTTPException(409, "任务已完成或未领取")
    if body.ok:
        if body.result_changeset_id:
            cs = await session.get(Changeset, body.result_changeset_id)
            if not cs or cs.namespace_id != ns.id or cs.task_id != task.id:
                raise HTTPException(409, "提案不属于当前任务")
        if body.result_eval_run_id:
            run = await session.get(EvalRun, body.result_eval_run_id)
            if not run or run.namespace_id != ns.id or run.task_id != task.id:
                raise HTTPException(409, "评测不属于当前任务")
        if task.task_type == "eval_diagnose" and not body.result_eval_run_id:
            raise HTTPException(409, "需要本次任务的评测结果")
        if (
            task.task_type != "eval_diagnose"
            and not body.result_changeset_id
            and not (body.no_changes and body.result_summary.strip())
        ):
            raise HTTPException(409, "需要提交提案，或说明无需变更的原因")
    else:
        body.result_changeset_id = None
        body.result_eval_run_id = None
    task.status = AgentTaskStatus.COMPLETED if body.ok else AgentTaskStatus.FAILED
    task.result_summary = body.result_summary
    task.result_changeset_id = body.result_changeset_id
    task.result_eval_run_id = body.result_eval_run_id
    task.error_message = body.error_message
    if body.log_tail is not None:
        task.log_tail = body.log_tail[-16000:]
    task.completed_at = now
    # Immediately revoke ephemeral task token on completion
    task.task_token_hash = None
    task.token_expires_at = None

    rt_map: dict[uuid.UUID, AgentRuntime] = {}
    if task.runtime_id is not None:
        rt = await session.get(AgentRuntime, task.runtime_id)
        if rt is not None:
            rt.status = RuntimeStatus.ONLINE
            rt.last_heartbeat_at = now
            rt_map[rt.id] = rt

    await session.flush()
    return _serialize_task(task, rt_map)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    slug: str, task_id: uuid.UUID, session: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    """Revoke the lease immediately. A running daemon stops at its next heartbeat."""
    ns = await get_namespace_or_404(session, slug)
    task = await session.get(AgentTask, task_id, with_for_update=True)
    if not task or task.namespace_id != ns.id:
        raise HTTPException(404, "未找到任务")
    if task.status not in ("queued", "claimed", "running"):
        raise HTTPException(409, "任务已结束")
    task.status = AgentTaskStatus.CANCELLED
    task.task_token_hash = None
    task.token_expires_at = None
    task.completed_at = datetime.now(UTC)
    await session.flush()
    return _serialize_task(task, {})


@router.get("/tasks/events")
async def watch_tasks(slug: str, request: Request) -> Any:
    import asyncio
    import json
    from collections.abc import AsyncIterator

    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import StreamingResponse

    from ontopulse.core.database import get_session_factory

    async def events() -> AsyncIterator[str]:
        last = ""
        # Reconnect periodically so a revoked session cannot stream indefinitely.
        for i in range(30):
            if await request.is_disconnected():
                break
            async with get_session_factory()() as db:
                payload = json.dumps(
                    jsonable_encoder(
                        {
                            "tasks": await list_agent_tasks(slug, 10, db),
                            "runtimes": await list_runtimes(slug, db),
                        }
                    ),
                    ensure_ascii=False,
                )
            if payload != last:
                yield "data: " + payload + "\n\n"
                last = payload
            elif i % 10 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
