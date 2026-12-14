"""Background job monitoring endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.models.orm import BackgroundJob
from ontopulse.models.schemas import BackgroundJobRead

router = APIRouter(prefix="/api/v1/namespaces/{slug}/jobs", tags=["jobs"])


@router.get("", response_model=list[BackgroundJobRead])
async def list_jobs(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[BackgroundJob]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(BackgroundJob)
            .where(BackgroundJob.namespace_id == ns.id)
            .order_by(BackgroundJob.created_at.desc())
            .limit(100)
        )
    ).all()
    return list(rows)


@router.get("/summary")
async def job_summary(slug: str, session: AsyncSession = Depends(get_db_session)) -> dict[str, int]:
    """Counts and actionable alerts for a workspace monitor."""
    from datetime import UTC, datetime, timedelta

    ns = await get_namespace_or_404(session, slug)
    counts = dict(
        (
            await session.execute(
                select(BackgroundJob.status, func.count())
                .where(BackgroundJob.namespace_id == ns.id)
                .group_by(BackgroundJob.status)
            )
        ).all()
    )
    counts["running_over_15min"] = int(
        await session.scalar(
            select(func.count())
            .select_from(BackgroundJob)
            .where(
                BackgroundJob.namespace_id == ns.id,
                BackgroundJob.status == "running",
                BackgroundJob.locked_at < datetime.now(UTC) - timedelta(minutes=15),
            )
        )
        or 0
    )
    return counts


@router.get("/{job_id}", response_model=BackgroundJobRead)
async def get_job(
    slug: str,
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> BackgroundJob:
    ns = await get_namespace_or_404(session, slug)
    job = await session.scalar(
        select(BackgroundJob).where(BackgroundJob.id == job_id, BackgroundJob.namespace_id == ns.id)
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job
