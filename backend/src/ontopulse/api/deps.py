"""Shared API dependencies."""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.orm import Namespace


async def get_namespace_or_404(session: AsyncSession, slug: str) -> Namespace:
    """Resolve a Namespace by slug or raise HTTP 404."""
    ns = await session.scalar(select(Namespace).where(Namespace.slug == slug))
    if ns is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Namespace '{slug}' not found",
        )
    return ns
