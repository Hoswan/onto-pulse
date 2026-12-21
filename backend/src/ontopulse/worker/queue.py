"""Transactional PostgreSQL SKIP LOCKED job queue (zero Redis/broker required)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.enums import JobStatus, JobType
from ontopulse.models.orm import BackgroundJob


async def enqueue_job(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    job_type: JobType,
    payload: dict[str, Any],
    *,
    max_attempts: int | None = None,
) -> BackgroundJob:
    """Insert a new queued job inside the caller's transaction."""
    job = BackgroundJob(
        namespace_id=namespace_id,
        job_type=job_type,
        status=JobStatus.QUEUED,
        progress_stage="queued",
        progress_pct=0,
        payload_json=payload,
    )
    if max_attempts is not None:
        job.max_attempts = max(1, int(max_attempts))
    session.add(job)
    await session.flush()
    return job


async def claim_next_job(
    session: AsyncSession, worker_id: str, job_id: uuid.UUID | None = None
) -> BackgroundJob | None:
    """Atomically claim the oldest queued job using FOR UPDATE SKIP LOCKED."""
    stmt = (
        select(BackgroundJob)
        .where(
            (BackgroundJob.status == JobStatus.QUEUED)
            | (
                (BackgroundJob.status == JobStatus.RUNNING)
                & (BackgroundJob.locked_at < datetime.now(UTC) - timedelta(minutes=15))
            )
        )
        .order_by(BackgroundJob.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job_id is not None:
        stmt = stmt.where(BackgroundJob.id == job_id)
    job = await session.scalar(stmt)
    if job is None:
        return None

    if job.attempts >= job.max_attempts:
        job.status = JobStatus.FAILED
        job.error_message = "任务租约过期，超过最大重试次数"
        await session.flush()
        return None
    job.status = JobStatus.RUNNING
    job.progress_stage = "starting"
    job.progress_pct = 5
    job.locked_by = worker_id
    job.locked_at = datetime.now(UTC)
    job.attempts += 1
    await session.flush()
    return job
