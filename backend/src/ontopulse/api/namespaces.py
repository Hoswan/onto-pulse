"""Namespace management endpoints (auto-seeding built-in starter ontologies)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.models.builtin_ontologies import seed_builtin_ontologies
from ontopulse.models.orm import Namespace
from ontopulse.models.schemas import NamespaceCreate, NamespaceRead

router = APIRouter(prefix="/api/v1/namespaces", tags=["namespaces"])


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
