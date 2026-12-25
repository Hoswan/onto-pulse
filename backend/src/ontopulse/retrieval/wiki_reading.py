"""Question-directed excerpts from a published article and explicitly cited evidence."""

from __future__ import annotations

import re
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.wiki_links import cited, linked_targets
from ontopulse.models.enums import DocBindingRole, DocKind, LifecycleStatus
from ontopulse.models.orm import BusinessRule, KnowledgeBinding, KnowledgeDoc


def _terms(text: str) -> set[str]:
    tokens = set()
    for word in re.findall(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            tokens.update(word[i : i + 2] for i in range(len(word) - 1))
        elif len(word) > 1 and word not in {
            "this",
            "the",
            "what",
            "and",
            "how",
            "can",
            "is",
            "of",
            "to",
        }:
            tokens.add(word)
    return tokens


def excerpts(target: str, text: str, query: set[str]) -> list[tuple[int, dict[str, str]]]:
    heading = ""
    hits = []
    for section in re.split(r"(?m)(?=^#{1,6} )", text):
        if section.startswith("#"):
            title, _, section = section.partition("\n")
            heading = title.strip("# ")
        for paragraph in re.split(r"\n\s*\n", section.strip()):
            score = len(query & _terms(paragraph))
            if score:
                hits.append(
                    (
                        2 * score + len(query & _terms(heading)),
                        {
                            "target": target,
                            "heading": heading,
                            "text": paragraph,
                        },
                    )
                )
    return sorted(hits, key=lambda pair: -pair[0])


async def read_wiki(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    page: dict[str, Any],
    *,
    focus: str | None,
    evidence: bool,
) -> dict[str, Any]:
    """Never follow URLs or execute rules. Only primary, one-hop published content is eligible."""
    root = page.get("primary_wiki")
    if not root:
        return page
    ontology_id = uuid.UUID(root["ontology_id"])
    anchors = root["source_anchors"]
    names = cited(anchors, "rule")
    rules = (
        list(
            await session.scalars(
                select(BusinessRule)
                .where(
                    BusinessRule.namespace_id == namespace_id,
                    BusinessRule.ontology_id == ontology_id,
                    BusinessRule.status == LifecycleStatus.PUBLISHED,
                    BusinessRule.name.in_(names),
                )
                .order_by(BusinessRule.name)
            )
        )
        if names
        else []
    )
    counts = Counter(r.name for r in rules)
    rules = [r for r in rules if counts[r.name] == 1]
    proof = {
        "source_anchors": anchors,
        "source_url": root.get("source_url"),
        "content_hash": root["content_hash"],
        "rules": [
            {"name": r.name, "description": r.description, "expression": r.expression}
            for r in rules
        ],
        "unresolved_rules": sorted(names - {r.name for r in rules}),
    }
    if focus is None:
        return {**page, "evidence": proof}

    query = _terms(focus) - {"什么", "怎么", "如何", "哪些", "哪个", "哪里", "是否", "可以", "一个"}
    target = page["target_name"]
    result: dict[str, Any] = {
        "found": True,
        "target_name": target,
        "focus": focus,
        "matched": False,
        "is_stale": root["is_stale"],
        "stale_reason": root["stale_reason"],
        "passages": [],
        "rules": [],
        "unresolved_rules": proof["unresolved_rules"],
        "stale_targets": [],
        "partial": True,
    }
    if evidence:
        result["evidence"] = proof
        proof["passages"] = {}
    if root["is_stale"] or not query:
        return result

    body = root["content_markdown"]
    links = linked_targets(anchors, body) - {target}
    primary = excerpts(target, body, query)
    neighbors = []
    if links:
        rows = (
            await session.execute(
                select(KnowledgeBinding.target_name, KnowledgeDoc)
                .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeBinding.doc_id)
                .where(
                    KnowledgeBinding.namespace_id == namespace_id,
                    KnowledgeBinding.binding_role == DocBindingRole.PRIMARY_WIKI,
                    KnowledgeBinding.target_name.in_(links),
                    KnowledgeDoc.namespace_id == namespace_id,
                    KnowledgeDoc.ontology_id == ontology_id,
                    KnowledgeDoc.kind == DocKind.WIKI,
                    KnowledgeDoc.status == LifecycleStatus.PUBLISHED,
                    KnowledgeDoc.id != uuid.UUID(root["id"]),
                )
                .order_by(KnowledgeBinding.target_name)
            )
        ).all()
        multiplicity = Counter(name for name, _ in rows)
        for name, doc in rows:
            if multiplicity[name] != 1:
                continue
            hits = excerpts(name, doc.content_markdown, query)
            if not hits:
                continue
            if doc.is_stale:
                result["stale_targets"].append(name)
                continue
            neighbors.append((*hits[0], doc))
    # Skip repeated boilerplate and weak hits, retaining complete paragraphs.
    neighbors.sort(key=lambda entry: -entry[0])
    candidates = [(s, p, None) for s, p in primary[:3]] + neighbors
    best = max((score for score, _, _ in candidates), default=0)
    seen: set[str] = set()
    cited_rules: set[str] = set()
    extra = 0
    remaining = 2400
    for score, passage, doc in candidates:
        if extra == 2:
            break
        text = passage["text"]
        if score * 3 < best or text in seen:
            continue
        if len(text) > remaining:
            result["omitted_long_passage"] = True
            continue
        result["passages"].append(passage)
        remaining -= len(text)
        seen.add(text)
        if doc is not None:
            extra += 1
            cited_rules.update(cited(doc.source_anchors or [], "rule"))
            if evidence:
                proof["passages"][passage["target"]] = {
                    "content_hash": doc.content_hash,
                    "source_anchors": doc.source_anchors,
                }

    # A single common word can match many unrelated rules in a hub article.
    # Prefer direct evidence also cited by the passages selected for this question.
    ranked = []
    for r in rules:
        overlap = len(query & _terms(r.description + " " + r.name))
        if not r.description or not overlap:
            continue
        if overlap == 1 and cited_rules and r.name not in cited_rules and best >= 4:
            continue
        ranked.append((overlap + int(r.name in cited_rules), r))
    ranked.sort(key=lambda entry: -entry[0])
    result["rules"] = [{"name": r.name, "description": r.description} for _, r in ranked[:3]]
    result["matched"] = bool(result["passages"] or result["rules"])
    return result
