"""Playbook (procedural scenario guides) & Concept Wiki API endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.core.database import get_db_session
from ontopulse.evaluation.trace_miner import distill_playbooks_from_traces
from ontopulse.retrieval.playbooks import (
    get_wiki_full_for_target,
    list_playbooks,
    list_wikis,
    patch_doc,
    search_playbooks,
    serialize_doc_detail,
    show_playbook,
    upsert_doc,
)
from ontopulse.retrieval.wiki_reading import read_wiki

router = APIRouter(tags=["playbooks-and-wikis"])


class PlaybookSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    view: str | None = None
    limit: int = Field(default=5, ge=1, le=20)


class DocBindingInput(BaseModel):
    target_kind: str = Field(..., pattern=r"^(object|class|relation|operator|metric|action)$")
    target_name: str = Field(..., min_length=1)
    binding_role: str | None = None


class DocUpsertRequest(BaseModel):
    kind: str = Field(default="playbook", pattern=r"^(playbook|wiki)$")
    slug: str | None = None
    title: str = Field(..., min_length=1, max_length=256)
    summary: str = ""
    content_markdown: str = Field(..., min_length=1)
    origin: str = Field(default="manual", pattern=r"^(manual|extracted|synthesized|trace_mined)$")
    when_to_use: str = ""
    triggers: list[str] = Field(default_factory=list)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    view_slugs: list[str] = Field(default_factory=list)
    bindings: list[DocBindingInput] = Field(default_factory=list)
    source_url: str | None = None
    source_anchors: list[str] = Field(default_factory=list)
    human_pinned: bool = True
    ontology_slug: str | None = None


class DocPatchRequest(BaseModel):
    title: str | None = None
    summary: str | None = None
    content_markdown: str | None = None
    when_to_use: str | None = None
    triggers: list[str] | None = None
    steps: list[dict[str, Any]] | None = None
    view_slugs: list[str] | None = None
    bindings: list[DocBindingInput] | None = None
    source_url: str | None = None
    human_pinned: bool | None = None
    clear_stale: bool = False


class DistillPlaybooksRequest(BaseModel):
    ontology_slug: str | None = None
    min_steps: int = Field(default=2, ge=1, le=10)
    include_analyzed: bool = True


@router.get("/api/v1/namespaces/{slug}/playbooks")
async def api_list_playbooks(
    slug: str,
    view: str | None = None,
    about: str | None = None,
    include_drafts: bool = False,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """List Playbook cards (progressive discovery, never full markdown)."""
    ns = await get_namespace_or_404(session, slug)
    return await list_playbooks(
        session, ns.id, view_slug=view, about_target=about, include_drafts=include_drafts
    )


@router.post("/api/v1/namespaces/{slug}/playbooks/search")
async def api_search_playbooks(
    slug: str,
    body: PlaybookSearchRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Search whole-document Playbooks by scenario or intent (deduplicated, never fragmented)."""
    ns = await get_namespace_or_404(session, slug)
    return await search_playbooks(
        session, ns.id, query=body.query, view_slug=body.view, limit=body.limit
    )


@router.post("/api/v1/namespaces/{slug}/playbooks/distill")
async def api_distill_playbooks(
    slug: str,
    body: DistillPlaybooksRequest = DistillPlaybooksRequest(),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Living Graph distillation: turn verified multi-step AgentTraces into reviewable Playbook proposals."""
    ns = await get_namespace_or_404(session, slug)
    return await distill_playbooks_from_traces(
        session,
        ns.id,
        ontology_slug=body.ontology_slug,
        min_steps=body.min_steps,
        include_analyzed=body.include_analyzed,
    )


@router.get("/api/v1/namespaces/{slug}/playbooks/{doc_slug}")
async def api_show_playbook(
    slug: str,
    doc_slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Read complete, untruncated Playbook Markdown, structured steps, and bound ontology elements."""
    ns = await get_namespace_or_404(session, slug)
    return await show_playbook(session, ns.id, doc_slug)


@router.post("/api/v1/namespaces/{slug}/playbooks", status_code=status.HTTP_201_CREATED)
async def api_upsert_doc(
    slug: str,
    body: DocUpsertRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Create or update a Playbook or Concept Wiki directly in Studio."""
    ns = await get_namespace_or_404(session, slug)
    doc = await upsert_doc(
        session,
        ns.id,
        kind=body.kind,
        slug=body.slug,
        title=body.title,
        summary=body.summary,
        content_markdown=body.content_markdown,
        origin=body.origin,
        when_to_use=body.when_to_use,
        triggers=body.triggers,
        steps=body.steps,
        view_slugs=body.view_slugs,
        bindings=[b.model_dump() for b in body.bindings],
        source_url=body.source_url,
        source_anchors=body.source_anchors,
        human_pinned=body.human_pinned,
        ontology_slug=body.ontology_slug,
    )
    return {"ok": True, "doc": serialize_doc_detail(doc)}


@router.patch("/api/v1/namespaces/{slug}/playbooks/{doc_slug}")
async def api_patch_doc(
    slug: str,
    doc_slug: str,
    body: DocPatchRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Edit, pin/unpin, or clear stale flag on an existing Playbook or Concept Wiki."""
    ns = await get_namespace_or_404(session, slug)
    doc = await patch_doc(
        session,
        ns.id,
        doc_slug,
        title=body.title,
        summary=body.summary,
        content_markdown=body.content_markdown,
        when_to_use=body.when_to_use,
        triggers=body.triggers,
        steps=body.steps,
        view_slugs=body.view_slugs,
        bindings=[b.model_dump() for b in body.bindings] if body.bindings is not None else None,
        source_url=body.source_url,
        human_pinned=body.human_pinned,
        clear_stale=body.clear_stale,
    )
    if doc is None:
        raise HTTPException(status_code=404, detail=f"未找到文档：{doc_slug}")
    return {"ok": True, "doc": serialize_doc_detail(doc)}


@router.delete("/api/v1/namespaces/{slug}/playbooks/{doc_slug}")
async def api_delete_doc(
    slug: str,
    doc_slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Delete a Playbook or Concept Wiki and its object/relation bindings."""
    from sqlalchemy import select

    from ontopulse.models.orm import KnowledgeDoc

    ns = await get_namespace_or_404(session, slug)
    doc = await session.scalar(
        select(KnowledgeDoc).where(
            KnowledgeDoc.namespace_id == ns.id,
            KnowledgeDoc.slug == doc_slug,
        )
    )
    if doc is None:
        raise HTTPException(status_code=404, detail=f"未找到文档：{doc_slug}")
    await session.delete(doc)
    await session.flush()
    return {"deleted": True, "slug": doc_slug}


@router.get("/api/v1/namespaces/{slug}/wikis")
async def api_list_wikis(
    slug: str,
    target_kind: str | None = None,
    origin: str | None = None,
    stale_only: bool = False,
    search: str | None = None,
    include_drafts: bool = True,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """List Concept Wikis across Objects, Relations, Operators, Metrics, and Actions."""
    ns = await get_namespace_or_404(session, slug)
    return await list_wikis(
        session,
        ns.id,
        target_kind=target_kind,
        origin=origin,
        stale_only=stale_only,
        search=search,
        include_drafts=include_drafts,
    )


@router.get("/api/v1/namespaces/{slug}/schema/wiki/{target_ref:path}")
async def api_schema_wiki(
    slug: str,
    target_ref: str,
    kind: str = "auto",
    focus: str | None = Query(default=None, min_length=1, max_length=512),
    evidence: bool = False,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Read complete, untruncated Concept Wiki bound to an Object, Relation, Operator, Metric, or Action."""
    ns = await get_namespace_or_404(session, slug)
    page = await get_wiki_full_for_target(session, ns.id, target_ref, target_kind=kind)
    if focus is None and not evidence:
        return page
    return await read_wiki(session, ns.id, page, focus=focus, evidence=evidence)
