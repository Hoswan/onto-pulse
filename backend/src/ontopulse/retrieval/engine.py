"""3-Tier Deterministic Retrieval Engine + Low-Level Graph Search & Traversal Primitives.

Reads strictly from PUBLISHED ontology artifacts (never leaking draft/pending proposals):
- Tier 1: Zero-LLM Governed Metric Resolution (pre-compiled SQL, ms latency)
- Tier 2: Ontology-Guided Structured Query (strictly scoped to `is_mapped=True` classes + SQL Firewall)
- Tier 3: Multi-Modal Agentic GraphRAG (graph traversal + ACL-filtered doc chunks + code symbols)
"""

from __future__ import annotations

import re
import time
import uuid
from collections import deque
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.core.llm import get_llm_client
from ontopulse.models.enums import GroundingLinkType, GroundingTargetKind, LifecycleStatus
from ontopulse.models.orm import (
    BusinessRule,
    DocumentChunk,
    GovernedMetric,
    GrantProfile,
    GroundingLink,
    OntologyClass,
    OntologyRelation,
    PhysicalAsset,
)
from ontopulse.retrieval.federated_sql import execute_federated_sql

_ASCII_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
_CJK_SPAN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _tokenize(text: str) -> set[str]:
    tokens: set[str] = {t.lower() for t in _ASCII_TOKEN_RE.findall(text)}
    for span in _CJK_SPAN_RE.findall(text):
        if len(span) == 1:
            tokens.add(span)
        else:
            for i in range(len(span) - 1):
                tokens.add(span[i : i + 2])
    return tokens


def _cosine_sim(a: list[float] | Any, b: list[float] | Any) -> float:
    try:
        dot = sum(float(x) * float(y) for x, y in zip(a, b, strict=False))
        na = sum(float(x) * float(x) for x in a) ** 0.5
        nb = sum(float(y) * float(y) for y in b) ** 0.5
        return (dot / (na * nb)) if (na > 0 and nb > 0) else 0.0
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Low-Level Primitives: Search & Multi-Hop Traverse (Published Only)
# ---------------------------------------------------------------------------


async def search_ontology(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    query: str,
    domain_tag: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Hybrid search (lexical CJK bigrams + pgvector cosine when configured) over PUBLISHED classes."""
    q_tokens = _tokenize(query)
    q_low = query.lower().strip()

    query_vec: list[float] | None = None
    if q_low:
        llm = get_llm_client()
        if llm.is_configured:
            vecs = await llm.embed_texts([query])
            if vecs:
                query_vec = vecs[0]

    stmt = (
        select(OntologyClass)
        .where(
            OntologyClass.namespace_id == namespace_id,
            OntologyClass.status == LifecycleStatus.PUBLISHED,
        )
        .options(selectinload(OntologyClass.properties))
    )
    if domain_tag:
        stmt = stmt.where(OntologyClass.domain_tag == domain_tag)
    classes = list((await session.scalars(stmt)).all())

    scored: list[tuple[float, OntologyClass]] = []
    for cls in classes:
        hay = " ".join(
            [
                cls.name,
                cls.display_name,
                cls.description,
                cls.domain_tag,
                " ".join(cls.synonyms or []),
                " ".join(p.name for p in cls.properties),
            ]
        ).lower()
        score = 0.0
        if q_low and q_low in hay:
            score += 3.0
        if q_tokens:
            overlap = len(q_tokens & _tokenize(hay))
            score += overlap * 1.2
        if query_vec is not None and cls.embedding is not None:
            sim = _cosine_sim(query_vec, cls.embedding)
            if sim > 0.35:
                score += sim * 4.0
        if score > 0 or not q_low:
            scored.append((score, cls))

    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    top_classes = scored[:limit]

    # Attach grounding anchors for matched classes
    cls_ids = [c.id for _, c in top_classes]
    groundings_by_cls: dict[uuid.UUID, list[dict[str, Any]]] = {}
    if cls_ids:
        g_rows = list(
            (
                await session.scalars(
                    select(GroundingLink).where(
                        GroundingLink.namespace_id == namespace_id,
                        GroundingLink.target_kind == GroundingTargetKind.CLASS,
                        GroundingLink.target_id.in_(cls_ids),
                        GroundingLink.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        asset_ids = [g.asset_id for g in g_rows]
        assets_map = (
            {
                a.id: a
                for a in (await session.scalars(select(PhysicalAsset).where(PhysicalAsset.id.in_(asset_ids)))).all()
            }
            if asset_ids
            else {}
        )
        for g in g_rows:
            a = assets_map.get(g.asset_id)
            groundings_by_cls.setdefault(g.target_id, []).append(
                {
                    "link_type": g.link_type,
                    "asset_id": str(g.asset_id),
                    "data_source_id": str(a.data_source_id) if a else "",
                    "anchor": a.source_anchor if a else "",
                    "mapping_spec": g.mapping_spec,
                }
            )

    return {
        "query": query,
        "count": len(top_classes),
        "entities": [
            {
                "id": str(c.id),
                "name": c.name,
                "display_name": c.display_name,
                "iri": c.iri,
                "domain_tag": c.domain_tag,
                "description": c.description,
                "is_mapped": c.is_mapped,
                "human_pinned": c.human_pinned,
                "synonyms": c.synonyms,
                "properties": [
                    {
                        "name": p.name,
                        "xsd_type": p.xsd_type,
                        "enum_values": p.enum_values,
                        "is_pii": p.is_pii,
                    }
                    for p in c.properties
                ],
                "groundings": groundings_by_cls.get(c.id, []),
                "score": round(score, 2),
            }
            for score, c in top_classes
        ],
    }


async def traverse_ontology(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    start_class_name: str,
    max_hops: int = 2,
) -> dict[str, Any]:
    """Multi-hop BFS traversal over PUBLISHED ontology relations starting from a class."""
    classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(
                    OntologyClass.namespace_id == namespace_id,
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(OntologyClass.properties))
            )
        ).all()
    )
    relations = list(
        (
            await session.scalars(
                select(OntologyRelation).where(
                    OntologyRelation.namespace_id == namespace_id,
                    OntologyRelation.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )

    cls_by_id = {c.id: c for c in classes}
    start = next(
        (
            c
            for c in classes
            if c.name.lower() == start_class_name.lower()
            or start_class_name.lower() in [s.lower() for s in (c.synonyms or [])]
        ),
        None,
    )
    if start is None:
        return {"found": False, "start": start_class_name, "nodes": [], "edges": []}

    adj: dict[uuid.UUID, list[tuple[OntologyRelation, uuid.UUID, str]]] = {}
    for rel in relations:
        adj.setdefault(rel.source_class_id, []).append((rel, rel.target_class_id, "outgoing"))
        adj.setdefault(rel.target_class_id, []).append((rel, rel.source_class_id, "incoming"))

    visited: set[uuid.UUID] = {start.id}
    queue: deque[tuple[uuid.UUID, int]] = deque([(start.id, 0)])
    edges_seen: set[uuid.UUID] = set()
    edges_out: list[dict[str, Any]] = []

    while queue:
        curr_id, depth = queue.popleft()
        if depth >= max_hops:
            continue
        for rel, nbr_id, direction in adj.get(curr_id, []):
            if rel.id not in edges_seen and nbr_id in cls_by_id:
                edges_seen.add(rel.id)
                edges_out.append(
                    {
                        "id": str(rel.id),
                        "name": rel.name,
                        "source": cls_by_id[rel.source_class_id].name,
                        "target": cls_by_id[rel.target_class_id].name,
                        "cardinality": rel.cardinality,
                        "join_hint": rel.join_hint,
                        "direction_from_cursor": direction,
                    }
                )
            if nbr_id not in visited and nbr_id in cls_by_id:
                visited.add(nbr_id)
                queue.append((nbr_id, depth + 1))

    nodes_out = [
        {
            "id": str(cls_by_id[cid].id),
            "name": cls_by_id[cid].name,
            "display_name": cls_by_id[cid].display_name,
            "domain_tag": cls_by_id[cid].domain_tag,
            "is_mapped": cls_by_id[cid].is_mapped,
            "description": cls_by_id[cid].description,
        }
        for cid in visited
    ]
    return {
        "found": True,
        "start": start.name,
        "max_hops": max_hops,
        "nodes": nodes_out,
        "edges": edges_out,
    }


# ---------------------------------------------------------------------------
# 3-Tier Deterministic Resolution Engine
# ---------------------------------------------------------------------------


async def agentic_retrieve(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    question: str,
    grant: GrantProfile | None = None,
) -> dict[str, Any]:
    """Resolve a natural-language question through Tier 1 -> Tier 2 (SQL/API/MCP) -> Tier 3 with citations."""
    import asyncio

    from ontopulse.connectors.registry import build_connector
    from ontopulse.core.security import decrypt_config
    from ontopulse.models.orm import DataSource

    t0 = time.monotonic()
    q_low = question.lower().strip()
    q_tokens = _tokenize(question)

    # =========================================================================
    # TIER 1: Deterministic Governed Metrics (0 LLM calls, ms latency)
    # =========================================================================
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
    matched_metric: GovernedMetric | None = None
    best_metric_score = 0.0
    for m in metrics:
        names = [m.name.lower(), *(s.lower() for s in (m.synonyms or []))]
        if any(n and n in q_low for n in names):
            matched_metric = m
            best_metric_score = 10.0
            break
        m_tokens = _tokenize(" ".join([m.name, m.description, *(m.synonyms or [])]))
        overlap = len(q_tokens & m_tokens)
        if overlap >= 2 and overlap > best_metric_score:
            best_metric_score = float(overlap)
            matched_metric = m

    if matched_metric is not None:
        exec_res = await execute_federated_sql(
            session, namespace_id, matched_metric.sql_expression, grant=grant
        )
        if exec_res.get("ok"):
            return {
                "tier": "tier1_governed_metric",
                "llm_calls": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "metric_name": matched_metric.name,
                "answer": (
                    f"[Tier 1 治理指标直出] 指标 **{matched_metric.name}**"
                    f"（单位: {matched_metric.unit or 'N/A'}）查询结果: `{exec_res['rows']}`"
                ),
                "sql": exec_res["sanitized_sql"],
                "data": exec_res["rows"],
                "citations": [
                    {
                        "type": "governed_metric",
                        "ref": f"metric:{matched_metric.name}",
                        "summary": matched_metric.description or matched_metric.sql_expression,
                    }
                ],
            }
        if exec_res.get("blocked_by_firewall"):
            return {
                "tier": "tier1_governed_metric",
                "llm_calls": 0,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "blocked_by_firewall": True,
                "answer": f"权限拦截：无法执行治理指标 `{matched_metric.name}` — {exec_res['error']}",
                "citations": [{"type": "governed_metric", "ref": f"metric:{matched_metric.name}", "summary": exec_res["error"]}],
            }

    # =========================================================================
    # TIER 2: Keep-Data-In-Place Ontology Federation (SQL / REST API / External MCP)
    # =========================================================================
    wants_structured_agg = any(
        k in q_low for k in ("多少", "总数", "数量", "统计", "分布", "count", "sum", "total", "list", "列出", "明细", "哪些", "查询", "获取", "get")
    )
    search_res = await search_ontology(session, namespace_id, question, limit=5)
    mapped_entities = [e for e in search_res["entities"] if e["is_mapped"]]

    if wants_structured_agg and mapped_entities:
        top_entity = mapped_entities[0]

        # 2A. Federated REST API Dispatch (Keep Data In Place)
        api_grounding = next(
            (g for g in top_entity["groundings"] if g["link_type"] == GroundingLinkType.API_ENDPOINT),
            None,
        )
        if api_grounding and api_grounding.get("data_source_id"):
            src = await session.get(DataSource, uuid.UUID(str(api_grounding["data_source_id"])))
            if src is not None:
                connector = build_connector(src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json)
                path_str = str(api_grounding["mapping_spec"].get("path", ""))
                if path_str and "{" not in path_str:
                    probe_res = await asyncio.to_thread(connector.probe, "call_get", {"path": path_str})
                    if probe_res.ok:
                        return {
                            "tier": "tier2_federated_api",
                            "llm_calls": 0,
                            "latency_ms": int((time.monotonic() - t0) * 1000),
                            "answer": f"[Tier 2 联邦 REST API 直连] 基于本体类 **{top_entity['name']}** 实时调用 `{path_str}`：`{str(probe_res.data)[:500]}`",
                            "data": probe_res.data,
                            "citations": [
                                {
                                    "type": "api_endpoint",
                                    "ref": probe_res.source_anchor or api_grounding["anchor"],
                                    "summary": f"{top_entity['name']} -> GET {path_str}",
                                }
                            ],
                        }

        # 2B. Federated External MCP Server Dispatch (Keep Data In Place)
        mcp_grounding = next(
            (g for g in top_entity["groundings"] if g["link_type"] == GroundingLinkType.MCP_TOOL),
            None,
        )
        if mcp_grounding and mcp_grounding.get("data_source_id"):
            src = await session.get(DataSource, uuid.UUID(str(mcp_grounding["data_source_id"])))
            if src is not None:
                connector = build_connector(src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json)
                t_name = str(mcp_grounding["mapping_spec"].get("tool_name", ""))
                if t_name:
                    probe_res = await asyncio.to_thread(
                        connector.probe, "call_tool", {"tool_name": t_name, "arguments": {}}
                    )
                    if probe_res.ok:
                        return {
                            "tier": "tier2_federated_mcp",
                            "llm_calls": 0,
                            "latency_ms": int((time.monotonic() - t0) * 1000),
                            "answer": f"[Tier 2 联邦 MCP 直连] 基于本体类 **{top_entity['name']}** 实时调用上游 MCP 工具 `{t_name}`：`{str(probe_res.data)[:500]}`",
                            "data": probe_res.data,
                            "citations": [
                                {
                                    "type": "mcp_tool",
                                    "ref": probe_res.source_anchor or mcp_grounding["anchor"],
                                    "summary": f"{top_entity['name']} -> MCP {t_name}",
                                }
                            ],
                        }

        # 2C. Federated SQL Dispatch (PostgreSQL / MySQL / DuckDB / SQLite)
        tbl_grounding = next(
            (g for g in top_entity["groundings"] if g["link_type"] == GroundingLinkType.R2RML_TABLE),
            None,
        )
        if tbl_grounding and tbl_grounding["mapping_spec"].get("table"):
            table_name = str(tbl_grounding["mapping_spec"]["table"])
            # Fetch applicable published filter BusinessRules for this class
            rules = list(
                (
                    await session.scalars(
                        select(BusinessRule).where(
                            BusinessRule.namespace_id == namespace_id,
                            BusinessRule.status == LifecycleStatus.PUBLISHED,
                        )
                    )
                ).all()
            )
            generated_sql: str | None = None
            llm_calls = 0

            llm = get_llm_client()
            if llm.is_configured:
                llm_calls = 1
                sql_json = await llm.chat_json(
                    system_prompt=(
                        "Generate a single DuckDB read-only SELECT SQL query answering the user question "
                        "using ONLY the provided ontology-mapped table, columns, and business rules. "
                        'Return JSON: {"sql": "SELECT ..."}'
                    ),
                    user_prompt=(
                        f"Question: {question}\n"
                        f"Table: {table_name}\n"
                        f"Entity: {top_entity}\n"
                        f"Rules: {[r.expression for r in rules]}"
                    ),
                )
                if sql_json and sql_json.get("sql"):
                    generated_sql = str(sql_json["sql"])

            # Deterministic ontology-backed SQL fallback when offline/unconfigured
            if not generated_sql:
                prop_names = [p["name"] for p in top_entity["properties"]]
                if ("分布" in q_low or "distribution" in q_low or "status" in q_low) and "status" in prop_names:
                    generated_sql = f"SELECT status, COUNT(*) AS cnt FROM {table_name} GROUP BY status ORDER BY cnt DESC"
                elif any(k in q_low for k in ("多少", "总数", "数量", "count", "total")):
                    generated_sql = f"SELECT COUNT(*) AS total_count FROM {table_name}"
                else:
                    safe_cols = [c for c in prop_names if not any(p["name"] == c and p["is_pii"] for p in top_entity["properties"])]
                    proj = ", ".join(safe_cols[:8]) if safe_cols else "*"
                    generated_sql = f"SELECT {proj} FROM {table_name} LIMIT 20"

            exec_res = await execute_federated_sql(session, namespace_id, generated_sql, grant=grant)
            if exec_res.get("ok"):
                return {
                    "tier": "tier2_ontology_sql",
                    "llm_calls": llm_calls,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "answer": (
                        f"[Tier 2 本体映射查询] 基于已发布本体类 **{top_entity['name']}** "
                        f"（映射物理表 `{table_name}`），查询返回 {exec_res['row_count']} 行结果：`{exec_res['rows']}`"
                    ),
                    "sql": exec_res["sanitized_sql"],
                    "data": exec_res["rows"],
                    "citations": [
                        {
                            "type": "ontology_class",
                            "ref": top_entity["iri"],
                            "summary": f"{top_entity['name']} -> {tbl_grounding['anchor']}",
                        }
                    ],
                }
            if exec_res.get("blocked_by_firewall"):
                return {
                    "tier": "tier2_ontology_sql",
                    "llm_calls": llm_calls,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "blocked_by_firewall": True,
                    "answer": f"SQL 安全防火墙拦截：{exec_res['error']}",
                    "citations": [{"type": "sql_firewall", "ref": table_name, "summary": exec_res["error"]}],
                }

    # =========================================================================
    # TIER 3: Multi-Modal GraphRAG (Ontology + ACL-filtered Docs + Code Symbols)
    # =========================================================================
    citations: list[dict[str, Any]] = []
    context_lines: list[str] = []

    for ent in search_res["entities"][:4]:
        context_lines.append(
            f"- 本体类 `{ent['name']}` ({ent['display_name']} | 域:{ent['domain_tag']} | is_mapped={ent['is_mapped']}): {ent['description']}"
        )
        for g in ent["groundings"]:
            citations.append({"type": g["link_type"], "ref": g["anchor"], "summary": f"类 {ent['name']} 物理接地"})

    # Traverse 1 hop from top entity if available
    if search_res["entities"]:
        trav = await traverse_ontology(session, namespace_id, search_res["entities"][0]["name"], max_hops=1)
        for edge in trav.get("edges", [])[:5]:
            context_lines.append(
                f"- 关系 `{edge['source']} --[{edge['name']}]--> {edge['target']}` (JOIN: `{edge['join_hint']}`)"
            )

    # Search DocumentChunks with ACL filtering
    all_chunks = list(
        (
            await session.scalars(
                select(DocumentChunk).where(DocumentChunk.namespace_id == namespace_id).limit(200)
            )
        ).all()
    )
    allowed_acl = set(grant.doc_acl_tags) if (grant and grant.doc_acl_tags) else None
    matched_chunks: list[tuple[int, DocumentChunk]] = []
    for ch in all_chunks:
        if allowed_acl is not None and ch.acl_tags and not (set(ch.acl_tags) & allowed_acl):
            continue
        score = len(q_tokens & _tokenize(f"{ch.heading_path} {ch.content}"))
        if score > 0:
            matched_chunks.append((score, ch))
    matched_chunks.sort(key=lambda x: -x[0])

    for _s, ch in matched_chunks[:3]:
        context_lines.append(f"- 文档/代码片段 `{ch.source_anchor}` ({ch.heading_path}): {ch.content[:260]}")
        citations.append(
            {"type": "doc_or_code_chunk", "ref": ch.source_anchor, "summary": ch.heading_path}
        )

    # Published business rules
    pub_rules = list(
        (
            await session.scalars(
                select(BusinessRule).where(
                    BusinessRule.namespace_id == namespace_id,
                    BusinessRule.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    for r in pub_rules[:4]:
        context_lines.append(f"- 业务规则 `{r.name}`: {r.description} (`{r.expression}`)")

    llm = get_llm_client()
    llm_calls = 0
    answer_text = ""
    if llm.is_configured and context_lines:
        llm_calls = 1
        synth = await llm.chat_text(
            messages=[
                {
                    "role": "system",
                    "content": "Answer the user question strictly grounded in the retrieved enterprise ontology graph, documents, and code snippets. Always cite source anchors.",
                },
                {"role": "user", "content": f"Question: {question}\n\nRetrieved Context:\n" + "\n".join(context_lines)},
            ]
        )
        if synth:
            answer_text = synth

    if not answer_text:
        if context_lines:
            answer_text = "[Tier 3 本体图谱与多模态证据综合]\n" + "\n".join(context_lines)
        else:
            answer_text = "未在当前已发布本体图谱与文档/代码索引中找到直接匹配的上下文。"

    return {
        "tier": "tier3_agentic_graphrag",
        "llm_calls": llm_calls,
        "latency_ms": int((time.monotonic() - t0) * 1000),
        "answer": answer_text,
        "entities": search_res["entities"][:4],
        "citations": citations,
    }
