"""Whole-document Playbook (procedural scenario guide) & Concept Wiki runtime engine.

Design principle: "Index may chunk, consumption is ALWAYS whole-document."
- Playbooks are procedural multi-step scenario guides (returned as compact cards in resolve/search,
  and as complete untruncated Markdown + structured steps on show).
- Concept Wikis attach to Objects, Relations, Query Operators, Governed Metrics, and Actions
  (exposed as lightweight pointers in schema show, and complete Markdown on demand via schema wiki).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.core.wiki_links import cited
from ontopulse.models.enums import (
    DocBindingRole,
    DocKind,
    DocOrigin,
    DocTargetKind,
    LifecycleStatus,
)
from ontopulse.models.orm import (
    DocumentChunk,
    GovernedMetric,
    KnowledgeBinding,
    KnowledgeDoc,
    Ontology,
    OntologyAction,
    OntologyClass,
    OntologyQueryOperator,
    OntologyRelation,
)

VALID_TARGET_KINDS = frozenset(k.value for k in DocTargetKind)
VALID_DOC_KINDS = frozenset(k.value for k in DocKind)
VALID_DOC_ORIGINS = frozenset(o.value for o in DocOrigin)
VALID_BINDING_ROLES = frozenset(r.value for r in DocBindingRole)

_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")


def slugify_doc_name(raw: str, prefix: str = "doc") -> str:
    """Produce a deterministic URL/CLI-safe slug for a Playbook or Wiki."""
    text = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", (raw or "").strip().lower())
    text = re.sub(r"-{2,}", "-", text).strip("-_")
    if not text:
        text = f"{prefix}-{uuid.uuid4().hex[:8]}"
    return text[:120]


def doc_content_hash(content_markdown: str, title: str = "", summary: str = "") -> str:
    payload = f"{title.strip()}\n{summary.strip()}\n{content_markdown.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _tokenize_bilingual(text: str) -> set[str]:
    """Extract English words/identifiers and Chinese 2-char bigrams for accurate bilingual matching."""
    tokens: set[str] = set()
    for seg in _TOKEN_RE.findall((text or "").lower()):
        if not seg:
            continue
        if seg[0].isascii():
            if len(seg) >= 2:
                tokens.add(seg)
            for part in seg.split("_"):
                if len(part) >= 2:
                    tokens.add(part)
        else:
            if len(seg) <= 4:
                tokens.add(seg)
            for i in range(len(seg) - 1):
                tokens.add(seg[i : i + 2])
            if len(seg) >= 3:
                for i in range(len(seg) - 2):
                    tokens.add(seg[i : i + 3])
    return tokens


def _normalize_bindings(
    raw_bindings: list[dict[str, Any]] | None,
    *,
    default_role: str,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_bindings or []:
        if not isinstance(item, dict):
            continue
        tk = str(item.get("target_kind") or item.get("kind") or "").strip().lower()
        if tk == "class":
            tk = "object"
        tn = str(item.get("target_name") or item.get("name") or "").strip()
        role = str(item.get("binding_role") or item.get("role") or default_role).strip().lower()
        if tk not in VALID_TARGET_KINDS or not tn:
            continue
        if role not in VALID_BINDING_ROLES:
            role = default_role
        key = (tk, tn, role)
        if key not in seen:
            seen.add(key)
            out.append({"target_kind": tk, "target_name": tn, "binding_role": role})
    return out


def serialize_wiki_pointer(doc: KnowledgeDoc, role: str = "primary_wiki") -> dict[str, Any]:
    return {
        "slug": doc.slug,
        "title": doc.title,
        "summary": doc.summary,
        "origin": doc.origin,
        "binding_role": role,
        "is_stale": bool(doc.is_stale),
        "stale_reason": doc.stale_reason or "",
        "human_pinned": bool(doc.human_pinned),
        "source_url": doc.source_url,
    }


def serialize_playbook_card(doc: KnowledgeDoc) -> dict[str, Any]:
    bindings = [
        {
            "target_kind": b.target_kind,
            "target_name": b.target_name,
            "binding_role": b.binding_role,
        }
        for b in (doc.bindings or [])
    ]
    return {
        "id": str(doc.id),
        "slug": doc.slug,
        "kind": doc.kind,
        "origin": doc.origin,
        "title": doc.title,
        "summary": doc.summary,
        "when_to_use": doc.when_to_use,
        "triggers": list(doc.triggers or []),
        "view_slugs": list(doc.view_slugs or []),
        "step_count": len(doc.steps_json or []),
        "bindings": bindings,
        "source_url": doc.source_url,
        "source_anchors": list(doc.source_anchors or []),
        "is_stale": bool(doc.is_stale),
        "stale_reason": doc.stale_reason or "",
        "human_pinned": bool(doc.human_pinned),
        "status": doc.status,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }


def serialize_doc_detail(doc: KnowledgeDoc) -> dict[str, Any]:
    card = serialize_playbook_card(doc)
    card["content_markdown"] = doc.content_markdown
    card["steps"] = list(doc.steps_json or [])
    card["content_hash"] = doc.content_hash
    card["source_asset_id"] = str(doc.source_asset_id) if doc.source_asset_id else None
    card["ontology_id"] = str(doc.ontology_id)
    return card


async def get_wiki_pointers_bulk(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    target_kind: str | None = None,
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Load lightweight Concept Wiki pointers for all published targets in a single query."""
    stmt = (
        select(KnowledgeBinding, KnowledgeDoc)
        .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeBinding.doc_id)
        .where(
            KnowledgeBinding.namespace_id == namespace_id,
            KnowledgeDoc.kind == DocKind.WIKI,
            KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
        )
        .order_by(KnowledgeBinding.binding_role.asc(), KnowledgeDoc.updated_at.desc())
    )
    if target_kind:
        stmt = stmt.where(KnowledgeBinding.target_kind == target_kind)

    rows = (await session.execute(stmt)).all()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for binding, doc in rows:
        key = (binding.target_kind, binding.target_name.lower())
        grouped.setdefault(key, []).append(serialize_wiki_pointer(doc, binding.binding_role))
    return grouped


async def get_wiki_pointers_for_target(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    target_kind: str,
    target_name: str,
    aliases: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return lightweight Wiki pointers for a single Object, Relation, Operator, Metric, or Action."""
    bulk = await get_wiki_pointers_bulk(session, namespace_id, target_kind=target_kind)
    candidates = [target_name, *(aliases or [])]
    seen_slugs: set[str] = set()
    pointers: list[dict[str, Any]] = []
    for cand in candidates:
        for ptr in bulk.get((target_kind, str(cand).strip().lower()), []):
            if ptr["slug"] not in seen_slugs:
                seen_slugs.add(ptr["slug"])
                pointers.append(ptr)
    return pointers


async def _resolve_target_identity(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    target_ref: str,
    target_kind: str = "auto",
) -> tuple[str, str, list[str]] | None:
    """Resolve a user-supplied target ref to canonical (target_kind, target_name, lookup_keys)."""
    raw = target_ref.strip()
    low = raw.lower()
    kinds_order = (
        [target_kind.lower()]
        if target_kind and target_kind.lower() != "auto"
        else ["object", "operator", "relation", "metric", "action"]
    )

    for tk in kinds_order:
        if tk == "object":
            classes = list(
                (
                    await session.scalars(
                        select(OntologyClass).where(
                            OntologyClass.namespace_id == namespace_id,
                            OntologyClass.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            for c in classes:
                keys = [c.name, *(c.aliases or [])]
                if any(k.lower() == low for k in keys) or (c.display_name and c.display_name.lower() == low):
                    return ("object", c.name, keys)
        elif tk == "relation":
            rels = list(
                (
                    await session.scalars(
                        select(OntologyRelation).where(
                            OntologyRelation.namespace_id == namespace_id,
                            OntologyRelation.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            for r in rels:
                keys = [r.name, *(r.aliases or [])]
                if any(k.lower() == low for k in keys):
                    return ("relation", r.name, keys)
        elif tk == "operator":
            ops = list(
                (
                    await session.scalars(
                        select(OntologyQueryOperator).where(
                            OntologyQueryOperator.namespace_id == namespace_id,
                            OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            cls_ids = {op.bound_class_id for op in ops if op.bound_class_id}
            cls_names: dict[uuid.UUID, str] = {}
            if cls_ids:
                for c in (
                    await session.scalars(select(OntologyClass).where(OntologyClass.id.in_(cls_ids)))
                ).all():
                    cls_names[c.id] = c.name
            for op in ops:
                bound_cls = cls_names.get(op.bound_class_id) if op.bound_class_id else None
                qualified = f"{bound_cls}.{op.name}" if bound_cls else op.name
                keys = [qualified, op.name, *(op.aliases or [])]
                if any(k.lower() == low for k in keys):
                    return ("operator", qualified, keys)
        elif tk == "metric":
            metrics = list(
                (
                    await session.scalars(
                        select(GovernedMetric).where(
                            GovernedMetric.namespace_id == namespace_id,
                            GovernedMetric.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            for m in metrics:
                keys = [m.name, *(m.synonyms or [])]
                if any(str(k).lower() == low for k in keys):
                    return ("metric", m.name, [str(k) for k in keys])
        elif tk == "action":
            actions = list(
                (
                    await session.scalars(
                        select(OntologyAction).where(
                            OntologyAction.namespace_id == namespace_id,
                            OntologyAction.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            for a in actions:
                keys = [a.name]
                if a.name.lower() == low or (a.display_name and a.display_name.lower() == low):
                    return ("action", a.name, keys)
    return None


async def get_wiki_full_for_target(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    target_ref: str,
    target_kind: str = "auto",
) -> dict[str, Any]:
    """Return full, untruncated Concept Wiki document(s) bound to an Object/Relation/Operator/Metric/Action."""
    resolved = await _resolve_target_identity(session, namespace_id, target_ref, target_kind=target_kind)
    if resolved is None:
        # Fallback: direct slug lookup on wiki doc
        direct = await session.scalar(
            select(KnowledgeDoc)
            .where(
                KnowledgeDoc.namespace_id == namespace_id,
                KnowledgeDoc.slug == target_ref.strip(),
                KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
                KnowledgeDoc.kind == DocKind.WIKI,
            )
            .options(selectinload(KnowledgeDoc.bindings))
        )
        if direct is not None:
            return {
                "found": True,
                "target_kind": direct.bindings[0].target_kind if direct.bindings else "object",
                "target_name": direct.bindings[0].target_name if direct.bindings else direct.slug,
                "primary_wiki": serialize_doc_detail(direct),
                "reference_wikis": [],
            }
        return {
            "found": False,
            "target_kind": target_kind,
            "target_name": target_ref,
            "error": f"未找到与 `{target_ref}` 匹配的已发布概念或 Wiki 文档。",
            "primary_wiki": None,
            "reference_wikis": [],
        }

    tk, canonical_name, lookup_keys = resolved
    low_keys = {k.lower() for k in lookup_keys if k}

    stmt = (
        select(KnowledgeBinding, KnowledgeDoc)
        .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeBinding.doc_id)
        .where(
            KnowledgeBinding.namespace_id == namespace_id,
            KnowledgeDoc.namespace_id == namespace_id,
            KnowledgeBinding.target_kind == tk,
            func.lower(KnowledgeBinding.target_name).in_(low_keys),
            KnowledgeDoc.kind == DocKind.WIKI,
            KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
        )
        .options(selectinload(KnowledgeDoc.bindings))
        .order_by(KnowledgeBinding.binding_role.asc(), KnowledgeDoc.updated_at.desc())
    )
    rows = (await session.execute(stmt)).all()

    primary: dict[str, Any] | None = None
    refs: list[dict[str, Any]] = []
    seen_ids: set[uuid.UUID] = set()
    for binding, doc in rows:
        if binding.target_name.lower() not in low_keys:
            continue
        if doc.id in seen_ids:
            continue
        seen_ids.add(doc.id)
        detail = serialize_doc_detail(doc)
        detail["binding_role"] = binding.binding_role
        if binding.binding_role == DocBindingRole.PRIMARY_WIKI and primary is None:
            primary = detail
        else:
            refs.append(detail)
    if primary is None and refs:
        primary = refs.pop(0)

    return {
        "found": primary is not None,
        "target_kind": tk,
        "target_name": canonical_name,
        "primary_wiki": primary,
        "reference_wikis": refs,
    }


async def list_playbooks(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    view_slug: str | None = None,
    about_target: str | None = None,
    include_drafts: bool = False,
) -> dict[str, Any]:
    """List Playbook cards (compact progressive discovery, never full markdown)."""
    stmt = (
        select(KnowledgeDoc)
        .where(
            KnowledgeDoc.namespace_id == namespace_id,
            KnowledgeDoc.kind == DocKind.PLAYBOOK,
        )
        .options(selectinload(KnowledgeDoc.bindings))
        .order_by(KnowledgeDoc.updated_at.desc())
    )
    if not include_drafts:
        stmt = stmt.where(KnowledgeDoc.status == LifecycleStatus.PUBLISHED)

    docs = list((await session.scalars(stmt)).all())
    filtered: list[dict[str, Any]] = []
    about_low = (about_target or "").strip().lower()
    view_low = (view_slug or "").strip().lower()

    for doc in docs:
        if view_low:
            vslugs = [str(v).lower() for v in (doc.view_slugs or [])]
            if view_low not in vslugs:
                continue
        if about_low and not any(
            b.target_name.lower() == about_low or about_low in b.target_name.lower()
            for b in doc.bindings
        ):
            continue
        filtered.append(serialize_playbook_card(doc))

    return {"playbooks": filtered, "count": len(filtered)}


async def _score_playbooks(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    query: str,
    *,
    view_slug: str | None = None,
    limit: int = 5,
    min_score: float = 0.08,
) -> list[dict[str, Any]]:
    """Hybrid whole-doc Playbook ranking: doc text/triggers/bindings + rolled-up DocumentChunk matches."""
    q = (query or "").strip()
    if not q:
        res = await list_playbooks(session, namespace_id, view_slug=view_slug)
        return res["playbooks"][:limit]

    q_tokens = _tokenize_bilingual(q)
    q_low = q.lower()

    docs = list(
        (
            await session.scalars(
                select(KnowledgeDoc)
                .where(
                    KnowledgeDoc.namespace_id == namespace_id,
                    KnowledgeDoc.kind == DocKind.PLAYBOOK,
                    KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(KnowledgeDoc.bindings))
            )
        ).all()
    )
    if not docs:
        return []

    # Roll-up chunk index boost: if underlying DocumentChunks match the query, boost their whole Playbook
    asset_ids = [d.source_asset_id for d in docs if d.source_asset_id is not None]
    chunk_boost: dict[uuid.UUID, float] = {}
    if asset_ids and q_tokens:
        chunks = list(
            (
                await session.scalars(
                    select(DocumentChunk).where(
                        DocumentChunk.namespace_id == namespace_id,
                        DocumentChunk.asset_id.in_(asset_ids),
                    )
                )
            ).all()
        )
        for ch in chunks:
            ch_tokens = _tokenize_bilingual(f"{ch.heading_path} {ch.content}")
            overlap = len(q_tokens & ch_tokens)
            if overlap > 0:
                boost = min(0.35, overlap / max(len(q_tokens), 1) * 0.35)
                prev = chunk_boost.get(ch.asset_id, 0.0)
                if boost > prev:
                    chunk_boost[ch.asset_id] = boost

    view_low = (view_slug or "").strip().lower()
    scored: list[tuple[float, dict[str, Any]]] = []
    for doc in docs:
        if view_low and view_low not in [str(v).lower() for v in (doc.view_slugs or [])]:
            continue
        title_tokens = _tokenize_bilingual(f"{doc.title} {doc.slug}")
        trigger_text = " ".join([doc.when_to_use or "", *(doc.triggers or [])])
        trigger_tokens = _tokenize_bilingual(trigger_text)
        binding_tokens = _tokenize_bilingual(" ".join(b.target_name for b in (doc.bindings or [])))
        body_tokens = _tokenize_bilingual(f"{doc.summary} {doc.content_markdown[:3000]}")

        score = 0.0
        matched_triggers: list[str] = []
        if q_low in doc.title.lower() or doc.title.lower() in q_low:
            score += 0.55
        for trig in doc.triggers or []:
            t_low = str(trig).lower()
            if not t_low:
                continue
            if t_low in q_low or q_low in t_low:
                score += 0.45
                matched_triggers.append(str(trig))
            else:
                t_toks = _tokenize_bilingual(t_low)
                if t_toks and q_tokens:
                    ov = len(t_toks & q_tokens) / max(len(t_toks), 1)
                    if ov >= 0.35:
                        score += 0.35 * ov
                        matched_triggers.append(str(trig))

        if q_tokens:
            denom = max(len(q_tokens), 1)
            score += 0.35 * (len(q_tokens & title_tokens) / denom)
            score += 0.30 * (len(q_tokens & trigger_tokens) / denom)
            score += 0.20 * (len(q_tokens & binding_tokens) / denom)
            score += 0.20 * (len(q_tokens & body_tokens) / denom)

        if doc.source_asset_id and doc.source_asset_id in chunk_boost:
            score += chunk_boost[doc.source_asset_id]

        if score >= min_score:
            card = serialize_playbook_card(doc)
            card["relevance_score"] = round(min(score, 1.0), 3)
            card["matched_triggers"] = matched_triggers[:4]
            scored.append((score, card))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["slug"]))
    return [card for _, card in scored[:limit]]


async def search_playbooks(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    query: str,
    *,
    view_slug: str | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Search whole Playbooks by scenario/intent without ever returning truncated chunks."""
    matches = await _score_playbooks(
        session, namespace_id, query, view_slug=view_slug, limit=limit, min_score=0.05
    )
    return {
        "query": query,
        "playbooks": matches,
        "count": len(matches),
        "hint": (
            f"请调用 `ontopulse playbook show {matches[0]['slug']}` 读取完整场景手册后再执行查询或动作。"
            if matches
            else "未匹配到现成场景手册，可先通过 `schema discover` 查看对象与算子，完成排查后用 `playbook distill` 自动沉淀手册。"
        ),
    }


async def match_playbooks_for_intent(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    intent: str,
    *,
    domain: str | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Fast lightweight Playbook recommendations attached to `resolve` responses."""
    return await _score_playbooks(
        session,
        namespace_id,
        intent,
        view_slug=domain,
        limit=limit,
        min_score=0.14,
    )


async def show_playbook(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    slug: str,
) -> dict[str, Any]:
    """Return the complete, untruncated Playbook Markdown, structured steps, and bound entities."""
    doc = await session.scalar(
        select(KnowledgeDoc)
        .where(
            KnowledgeDoc.namespace_id == namespace_id,
            KnowledgeDoc.slug == slug.strip(),
            KnowledgeDoc.kind == DocKind.PLAYBOOK,
        )
        .options(selectinload(KnowledgeDoc.bindings))
    )
    if doc is None:
        return {"found": False, "slug": slug, "error": f"未找到场景手册 `{slug}`。"}
    return {"found": True, "playbook": serialize_doc_detail(doc)}


async def list_wikis(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    target_kind: str | None = None,
    origin: str | None = None,
    stale_only: bool = False,
    search: str | None = None,
    include_drafts: bool = True,
) -> dict[str, Any]:
    """List Concept Wikis for Studio governance overview & maintenance."""
    stmt = (
        select(KnowledgeDoc)
        .where(
            KnowledgeDoc.namespace_id == namespace_id,
            KnowledgeDoc.kind == DocKind.WIKI,
        )
        .options(selectinload(KnowledgeDoc.bindings))
        .order_by(KnowledgeDoc.is_stale.desc(), KnowledgeDoc.updated_at.desc())
    )
    if not include_drafts:
        stmt = stmt.where(KnowledgeDoc.status == LifecycleStatus.PUBLISHED)
    if origin:
        stmt = stmt.where(KnowledgeDoc.origin == origin)
    if stale_only:
        stmt = stmt.where(KnowledgeDoc.is_stale.is_(True))

    docs = list((await session.scalars(stmt)).all())
    q_low = (search or "").strip().lower()
    tk_low = (target_kind or "").strip().lower()

    items: list[dict[str, Any]] = []
    for doc in docs:
        if tk_low and not any(b.target_kind == tk_low for b in doc.bindings):
            continue
        if q_low:
            hay = " ".join(
                [doc.slug, doc.title, doc.summary, *(b.target_name for b in doc.bindings)]
            ).lower()
            if q_low not in hay:
                continue
        items.append(serialize_doc_detail(doc))

    return {"wikis": items, "count": len(items)}


async def _pick_target_ontology(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    ontology_slug: str | None = None,
) -> Ontology:
    stmt = select(Ontology).where(Ontology.namespace_id == namespace_id)
    if ontology_slug:
        stmt = stmt.where(Ontology.slug == ontology_slug)
    else:
        stmt = stmt.order_by(
            (Ontology.kind != "builtin").desc(),
            (Ontology.status == LifecycleStatus.PUBLISHED).desc(),
            Ontology.updated_at.desc(),
        )
    onto = await session.scalar(stmt)
    if onto is None:
        onto = Ontology(
            namespace_id=namespace_id,
            slug=ontology_slug or "manual",
            name="业务本体",
            base_iri=f"https://ontopulse.dev/{namespace_id}/manual#",
            description="工作空间领域本体",
            kind="induced",
            status=LifecycleStatus.PUBLISHED,
            version=1,
        )
        session.add(onto)
        await session.flush()
    return onto


async def upsert_doc(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    kind: str,
    title: str,
    content_markdown: str,
    slug: str | None = None,
    summary: str = "",
    origin: str = DocOrigin.MANUAL,
    when_to_use: str = "",
    triggers: list[str] | None = None,
    steps: list[dict[str, Any]] | None = None,
    view_slugs: list[str] | None = None,
    bindings: list[dict[str, Any]] | None = None,
    source_url: str | None = None,
    source_asset_id: uuid.UUID | None = None,
    source_anchors: list[str] | None = None,
    human_pinned: bool = False,
    status: str = LifecycleStatus.PUBLISHED,
    ontology_slug: str | None = None,
) -> KnowledgeDoc:
    """Create or update a Playbook or Concept Wiki along with its bindings."""
    doc_kind = kind if kind in VALID_DOC_KINDS else DocKind.WIKI
    doc_origin = origin if origin in VALID_DOC_ORIGINS else DocOrigin.MANUAL
    doc_slug = slugify_doc_name(slug or title, prefix=doc_kind)
    onto = await _pick_target_ontology(session, namespace_id, ontology_slug=ontology_slug)

    doc = await session.scalar(
        select(KnowledgeDoc)
        .where(KnowledgeDoc.namespace_id == namespace_id, KnowledgeDoc.slug == doc_slug)
        .options(selectinload(KnowledgeDoc.bindings))
    )
    digest = doc_content_hash(content_markdown, title=title, summary=summary)
    if doc is None:
        doc = KnowledgeDoc(
            namespace_id=namespace_id,
            ontology_id=onto.id,
            slug=doc_slug,
            kind=doc_kind,
            origin=doc_origin,
            title=title.strip(),
            summary=summary.strip(),
            content_markdown=content_markdown,
            when_to_use=when_to_use.strip(),
            triggers=[str(t).strip() for t in (triggers or []) if str(t).strip()],
            steps_json=list(steps or []),
            view_slugs=[str(v).strip() for v in (view_slugs or []) if str(v).strip()],
            source_url=source_url,
            source_asset_id=source_asset_id,
            source_anchors=[str(a).strip() for a in (source_anchors or []) if str(a).strip()],
            content_hash=digest,
            is_stale=False,
            stale_reason="",
            human_pinned=human_pinned,
            status=status,
        )
        session.add(doc)
        await session.flush()
    else:
        doc.kind = doc_kind
        doc.origin = doc_origin
        doc.title = title.strip()
        doc.summary = summary.strip()
        doc.content_markdown = content_markdown
        doc.when_to_use = when_to_use.strip()
        if triggers is not None:
            doc.triggers = [str(t).strip() for t in triggers if str(t).strip()]
        if steps is not None:
            doc.steps_json = list(steps)
        if view_slugs is not None:
            doc.view_slugs = [str(v).strip() for v in view_slugs if str(v).strip()]
        if source_url is not None:
            doc.source_url = source_url
        if source_asset_id is not None:
            doc.source_asset_id = source_asset_id
        if source_anchors is not None:
            doc.source_anchors = [str(a).strip() for a in source_anchors if str(a).strip()]
        doc.content_hash = digest
        doc.is_stale = False
        doc.stale_reason = ""
        doc.human_pinned = human_pinned or doc.human_pinned
        doc.status = status
        await session.flush()

    if bindings is not None:
        default_role = (
            DocBindingRole.PLAYBOOK_USES
            if doc_kind == DocKind.PLAYBOOK
            else DocBindingRole.PRIMARY_WIKI
        )
        norm = _normalize_bindings(bindings, default_role=default_role)
        await session.execute(delete(KnowledgeBinding).where(KnowledgeBinding.doc_id == doc.id))
        for b in norm:
            session.add(
                KnowledgeBinding(
                    namespace_id=namespace_id,
                    doc_id=doc.id,
                    target_kind=b["target_kind"],
                    target_name=b["target_name"],
                    binding_role=b["binding_role"],
                )
            )
        await session.flush()

    await session.refresh(doc, attribute_names=["bindings", "updated_at", "created_at"])
    return doc


async def patch_doc(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    slug: str,
    *,
    title: str | None = None,
    summary: str | None = None,
    content_markdown: str | None = None,
    when_to_use: str | None = None,
    triggers: list[str] | None = None,
    steps: list[dict[str, Any]] | None = None,
    view_slugs: list[str] | None = None,
    bindings: list[dict[str, Any]] | None = None,
    source_url: str | None = None,
    human_pinned: bool | None = None,
    clear_stale: bool = False,
) -> KnowledgeDoc | None:
    """Partial update / human pinning / stale acknowledgment on a Playbook or Concept Wiki."""
    doc = await session.scalar(
        select(KnowledgeDoc)
        .where(KnowledgeDoc.namespace_id == namespace_id, KnowledgeDoc.slug == slug.strip())
        .options(selectinload(KnowledgeDoc.bindings))
    )
    if doc is None:
        return None

    content_changed = False
    if title is not None:
        doc.title = title.strip()
        content_changed = True
    if summary is not None:
        doc.summary = summary.strip()
        content_changed = True
    if content_markdown is not None:
        doc.content_markdown = content_markdown
        content_changed = True
    if when_to_use is not None:
        doc.when_to_use = when_to_use.strip()
    if triggers is not None:
        doc.triggers = [str(t).strip() for t in triggers if str(t).strip()]
    if steps is not None:
        doc.steps_json = list(steps)
    if view_slugs is not None:
        doc.view_slugs = [str(v).strip() for v in view_slugs if str(v).strip()]
    if source_url is not None:
        doc.source_url = source_url or None
    if human_pinned is not None:
        doc.human_pinned = human_pinned
    if content_changed:
        doc.content_hash = doc_content_hash(
            doc.content_markdown, title=doc.title, summary=doc.summary
        )
        if doc.origin == DocOrigin.SYNTHESIZED:
            doc.origin = DocOrigin.MANUAL
        doc.is_stale = False
        doc.stale_reason = ""
    elif clear_stale:
        doc.is_stale = False
        doc.stale_reason = ""

    if bindings is not None:
        default_role = (
            DocBindingRole.PLAYBOOK_USES
            if doc.kind == DocKind.PLAYBOOK
            else DocBindingRole.PRIMARY_WIKI
        )
        norm = _normalize_bindings(bindings, default_role=default_role)
        await session.execute(delete(KnowledgeBinding).where(KnowledgeBinding.doc_id == doc.id))
        for b in norm:
            session.add(
                KnowledgeBinding(
                    namespace_id=namespace_id,
                    doc_id=doc.id,
                    target_kind=b["target_kind"],
                    target_name=b["target_name"],
                    binding_role=b["binding_role"],
                )
            )
    await session.flush()
    await session.refresh(doc, attribute_names=["bindings", "updated_at", "created_at"])
    return doc


async def mark_drifted_docs_stale(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    inactive_asset_ids: set[str],
    affected_targets: set[tuple[str, str]] | None = None,
    *,
    changed_rules: set[str] | None = None,
    ontology_id: uuid.UUID | None = None,
    refreshed_ids: set[uuid.UUID] | None = None,
    reason: str = "关联的底层数据资产或本体元素已发生漂移或下线，请复核内容",
) -> int:
    """Automatically flag Playbooks & Concept Wikis as stale when their source assets or bound targets drift."""
    docs = list(
        (
            await session.scalars(
                select(KnowledgeDoc)
                .where(
                    KnowledgeDoc.namespace_id == namespace_id,
                    KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
                    KnowledgeDoc.is_stale.is_(False),
                )
                .options(selectinload(KnowledgeDoc.bindings))
            )
        ).all()
    )
    norm_targets = {(tk.lower(), tn.lower()) for tk, tn in (affected_targets or set())}
    linked_names = {tn for _, tn in norm_targets}
    marked = 0
    for doc in docs:
        if (ontology_id and doc.ontology_id != ontology_id) or (refreshed_ids and doc.id in refreshed_ids):
            continue
        anchors = doc.source_anchors or []
        hit = bool(changed_rules and changed_rules.intersection(cited(anchors, "rule")))
        if linked_names and any(name.lower() in linked_names for name in cited(anchors, "wiki")):
            hit = True
        if doc.source_asset_id and str(doc.source_asset_id) in inactive_asset_ids:
            hit = True
        if not hit and norm_targets:
            for b in doc.bindings or []:
                if (b.target_kind.lower(), b.target_name.lower()) in norm_targets:
                    hit = True
                    break
        if hit:
            doc.is_stale = True
            doc.stale_reason = reason
            marked += 1
    if marked:
        await session.flush()
    return marked
