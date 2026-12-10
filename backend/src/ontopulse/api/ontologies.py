"""Ontology browsing, graph retrieval, and W3C OWL 2 / R2RML / SHACL export endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.models.orm import Ontology, OntologyClass, OntologyRelation
from ontopulse.models.schemas import (
    OntologyClassRead,
    OntologyGraphRead,
    OntologyRead,
    OntologyRelationRead,
    W3CExportResponse,
)
from ontopulse.retrieval.live_graph import build_living_graph
from ontopulse.w3c.codec import export_ontology_w3c

router = APIRouter(prefix="/api/v1/namespaces/{slug}/ontologies", tags=["ontologies"])
live_graph_router = APIRouter(prefix="/api/v1/namespaces/{slug}/live-graph", tags=["living-graph"])


async def _get_ontology_or_404(
    session: AsyncSession, namespace_slug: str, ontology_slug: str
) -> Ontology:
    ns = await get_namespace_or_404(session, namespace_slug)
    onto = await session.scalar(
        select(Ontology).where(Ontology.namespace_id == ns.id, Ontology.slug == ontology_slug)
    )
    if onto is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ontology '{ontology_slug}' not found in namespace '{namespace_slug}'",
        )
    return onto


@router.get("", response_model=list[OntologyRead])
async def list_ontologies(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[Ontology]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(Ontology).where(Ontology.namespace_id == ns.id).order_by(Ontology.slug.asc())
        )
    ).all()
    return list(rows)


@router.get("/{ontology_slug}/graph", response_model=OntologyGraphRead)
async def get_ontology_graph(
    slug: str,
    ontology_slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> OntologyGraphRead:
    onto = await _get_ontology_or_404(session, slug, ontology_slug)
    classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(OntologyClass.ontology_id == onto.id)
                .options(selectinload(OntologyClass.properties))
                .order_by(OntologyClass.name.asc())
            )
        ).all()
    )
    relations = list(
        (
            await session.scalars(
                select(OntologyRelation)
                .where(OntologyRelation.ontology_id == onto.id)
                .order_by(OntologyRelation.name.asc())
            )
        ).all()
    )
    return OntologyGraphRead(
        ontology=OntologyRead.model_validate(onto),
        classes=[OntologyClassRead.model_validate(c) for c in classes],
        relations=[OntologyRelationRead.model_validate(r) for r in relations],
    )


@router.get("/{ontology_slug}/export/w3c", response_model=W3CExportResponse)
async def export_w3c(
    slug: str,
    ontology_slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> W3CExportResponse:
    onto = await _get_ontology_or_404(session, slug, ontology_slug)
    return await export_ontology_w3c(session, onto.id)


@live_graph_router.get("")
async def get_living_graph(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Return the published Living Ontology Graph with Metric->Class lineage, drift radar, usage heat, and timeline."""
    ns = await get_namespace_or_404(session, slug)
    return await build_living_graph(session, ns.id, run_pulse=False)


@live_graph_router.post("/pulse")
async def pulse_living_graph(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Execute Keep-Data-In-Place read-only federated probes to populate live metric values and class row counts."""
    ns = await get_namespace_or_404(session, slug)
    return await build_living_graph(session, ns.id, run_pulse=True)
