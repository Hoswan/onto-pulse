"""Background job monitoring endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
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


@router.get("/{job_id}", response_model=BackgroundJobRead)
async def get_job(
    slug: str,
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> BackgroundJob:
    ns = await get_namespace_or_404(session, slug)
    job = await session.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id, BackgroundJob.namespace_id == ns.id
        )
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job
