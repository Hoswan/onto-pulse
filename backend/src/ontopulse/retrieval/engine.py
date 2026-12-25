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
_CAMEL_SPLIT_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+")
_CJK_SPAN_RE = re.compile(r"[\u4e00-\u9fff]+")

_GENERIC_QUERY_STOPWORDS = frozenset(
    {
        "统计",
        "查询",
        "分布",
        "多少",
        "数量",
        "总数",
        "列出",
        "明细",
        "当前",
        "所有",
        "全部",
        "业务",
        "关系",
        "什么",
        "哪些",
        "数据",
        "状态",
        "status",
        "count",
        "sum",
        "total",
        "list",
        "get",
        "select",
        "from",
        "where",
        "active",
        "is_deleted",
        "deleted",
    }
)


def _tokenize(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in _ASCII_TOKEN_RE.findall(text):
        low = raw.lower()
        tokens.add(low)
        # Split snake_case and CamelCase parts so "Subscription" matches "SubscriptionContract" / "t_sub_contract"
        for seg in raw.split("_"):
            if not seg:
                continue
            seg_low = seg.lower()
            if len(seg_low) >= 2:
                tokens.add(seg_low)
            for part in _CAMEL_SPLIT_RE.findall(seg):
                p_low = part.lower()
                if len(p_low) >= 2:
                    tokens.add(p_low)
    for span in _CJK_SPAN_RE.findall(text):
        if len(span) == 1:
            tokens.add(span)
        else:
            for i in range(len(span) - 1):
                tokens.add(span[i : i + 2])
    return tokens


def _format_scalar(val: Any) -> str:
    if val is None:
        return "NULL"
    return str(val)


def _format_rows_summary(rows: list[dict[str, Any]], max_items: int = 5) -> str:
    if not rows:
        return "（0 行结果）"
    if len(rows) == 1 and len(rows[0]) == 1:
        col, val = next(iter(rows[0].items()))
        return f"{col} = {_format_scalar(val)}"
    parts: list[str] = []
    for row in rows[:max_items]:
        kv = ", ".join(f"{k}={_format_scalar(v)}" for k, v in row.items())
        parts.append(f"({kv})")
    suffix = f" 等共 {len(rows)} 行" if len(rows) > max_items else ""
    return "；".join(parts) + suffix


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
    view_slug: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Hybrid search (lexical CamelCase/CJK bigrams + pgvector cosine when configured) over active PUBLISHED classes."""
    from datetime import UTC, datetime

    from ontopulse.models.orm import OntologyView

    q_tokens = _tokenize(query)
    q_specific = q_tokens - _GENERIC_QUERY_STOPWORDS
    q_low = query.lower().strip()

    query_vec: list[float] | None = None
    if q_low:
        llm = get_llm_client()
        if llm.is_configured:
            vecs = await llm.embed_texts([query])
            if vecs:
                query_vec = vecs[0]

    view_classes: list[str] | None = None
    if view_slug:
        view = await session.scalar(
            select(OntologyView).where(
                OntologyView.namespace_id == namespace_id,
                OntologyView.slug == view_slug,
            )
        )
        if view is not None and view.class_names:
            view_classes = list(view.class_names)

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
    if view_classes is not None:
        stmt = stmt.where(OntologyClass.name.in_(view_classes))
    classes = list((await session.scalars(stmt)).all())

    now = datetime.now(UTC)
    scored: list[tuple[float, OntologyClass]] = []
    for cls in classes:
        if cls.retire_at and cls.retire_at <= now:
            continue
        identity_text = " ".join(
            [cls.name, cls.display_name, *(cls.synonyms or []), *(cls.aliases or [])]
        )
        body_text = " ".join(
            [cls.description, cls.domain_tag, " ".join(p.name for p in cls.properties)]
        )
        hay = f"{identity_text} {body_text}".lower()
        score = 0.0
        if q_low and (q_low in hay or (cls.name.lower() and cls.name.lower() in q_low)):
            score += 4.0
        if q_tokens:
            id_tokens = _tokenize(identity_text)
            body_tokens = _tokenize(body_text)
            # Strong boost for matching entity name / display_name / synonyms
            id_specific_hits = (
                len(q_specific & id_tokens) if q_specific else len(q_tokens & id_tokens)
            )
            id_generic_hits = len((q_tokens - q_specific) & id_tokens)
            body_specific_hits = len(q_specific & body_tokens) if q_specific else 0
            body_generic_hits = len((q_tokens - q_specific) & body_tokens)
            score += (
                id_specific_hits * 2.5
                + id_generic_hits * 0.4
                + body_specific_hits * 1.0
                + body_generic_hits * 0.2
            )
        if query_vec is not None and cls.embedding is not None:
            sim = _cosine_sim(query_vec, cls.embedding)
            if sim > 0.35:
                score += sim * 4.0
        if score > 0 and cls.is_mapped:
            score += 1.0
        if score > 0 or not q_low:
            scored.append((score, cls))

    scored.sort(key=lambda pair: (-pair[0], not pair[1].is_mapped, pair[1].name))

    # Deduplicate same-name template bridge classes (e.g., repeated BusinessConcept across core templates)
    deduped: list[tuple[float, OntologyClass]] = []
    seen_unmapped_names: set[str] = set()
    for sc, cls in scored:
        key = cls.name.lower()
        if not cls.is_mapped and key in seen_unmapped_names:
            continue
        if not cls.is_mapped:
            seen_unmapped_names.add(key)
        deduped.append((sc, cls))

    top_classes = deduped[:limit]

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
                for a in (
                    await session.scalars(
                        select(PhysicalAsset).where(PhysicalAsset.id.in_(asset_ids))
                    )
                ).all()
            }
            if asset_ids
            else {}
        )
        for g in g_rows:
            a = assets_map.get(g.asset_id)
            if not a or not a.is_active or a.namespace_id != namespace_id:
                continue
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
                "is_mapped": c.is_mapped and bool(groundings_by_cls.get(c.id)),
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
    params: dict[str, Any] | None = None,
    domain: str | None = None,
) -> dict[str, Any]:
    """Resolve a natural-language question through Governed Metrics -> Federated Query -> GraphRAG with execution trace."""
    import asyncio

    from ontopulse.connectors.registry import build_connector
    from ontopulse.core.security import decrypt_config
    from ontopulse.models.orm import DataSource

    t0 = time.monotonic()
    from ontopulse.retrieval.intent import clarify, domain_id, metric_match, scope_labels
    from ontopulse.retrieval.plans import answer_plan

    oid = await domain_id(session, namespace_id, domain)
    if domain and not oid:
        return clarify("该业务域尚未发布")
    plan = await answer_plan(session, namespace_id, question, grant, params, oid)
    if plan is not None:
        return plan
    q_low = question.lower().strip()
    q_tokens = _tokenize(question)
    llm = get_llm_client()
    llm_configured = llm.is_configured
    trace: list[dict[str, Any]] = []

    # =========================================================================
    # TIER 1: Deterministic Governed Metrics (0 LLM calls, ms latency)
    # =========================================================================
    t_step = time.monotonic()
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
    metrics = [m for m in metrics if not oid or m.ontology_id == oid]
    hit = metric_match(metrics, question, params)
    if isinstance(hit, dict):
        return hit
    if isinstance(hit, tuple):
        matched_metric, scoped_sql, scope = hit
    else:
        matched_metric, scoped_sql, scope = None, "", {}
    if not matched_metric and params:
        return clarify("当前没有能处理这些条件的已发布口径")
    matched_reason = "匹配已发布指标，已核对查询范围"
    if matched_metric is not None:
        trace.append(
            {
                "step": "metric_routing",
                "label": "治理指标匹配",
                "status": "ok",
                "detail": f"检查 {len(metrics)} 项已发布指标 → {matched_reason}",
                "duration_ms": int((time.monotonic() - t_step) * 1000),
            }
        )
        t_exec = time.monotonic()
        exec_res = await execute_federated_sql(
            session, namespace_id, scoped_sql, grant=grant, max_rows=201
        )
        exec_ms = int((time.monotonic() - t_exec) * 1000)
        if exec_res.get("ok") and len(exec_res["rows"]) > 200:
            return clarify("结果超过 200 行，请增加筛选条件或使用分组计算")
        if exec_res.get("ok"):
            src_label = str(exec_res.get("data_source_name") or "目标数据源")
            tables_str = ", ".join(exec_res.get("tables_referenced") or []) or "-"
            trace.append(
                {
                    "step": "sql_firewall",
                    "label": "只读 SQL 防火墙校验",
                    "status": "ok",
                    "detail": f"AST 只读校验通过 · 引用表 {tables_str}",
                    "duration_ms": 0,
                }
            )
            trace.append(
                {
                    "step": "federated_exec",
                    "label": "物理库实时计算",
                    "status": "ok",
                    "detail": (
                        f"通过 {exec_res.get('execution_mode')} 直连「{src_label}」执行预编译指标 SQL，"
                        f"返回 {exec_res['row_count']} 行"
                    ),
                    "duration_ms": exec_res.get("latency_ms", exec_ms),
                }
            )
            trace.append(
                {
                    "step": "synthesis",
                    "label": "确定性直算返回",
                    "status": "ok",
                    "detail": "命中已治理标准指标，直接返回实时计算结果（无需调用大模型）",
                    "duration_ms": 0,
                }
            )
            summary_val = _format_rows_summary(exec_res["rows"])
            unit_suffix = f"（单位：{matched_metric.unit}）" if matched_metric.unit else ""
            return {
                "tier": "tier1_governed_metric",
                "llm_calls": 0,
                "llm_configured": llm_configured,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "execution_mode": exec_res.get("execution_mode"),
                "data_source_name": src_label,
                "tables_referenced": exec_res.get("tables_referenced") or [],
                "row_count": exec_res["row_count"],
                "metric_name": matched_metric.name,
                "source_ids": exec_res.get("source_ids", []),
                "scope": scope,
                "scope_labels": scope_labels(matched_metric.parameters, scope),
                "unit": matched_metric.unit,
                "answer": f"指标 **{matched_metric.name}**{unit_suffix} 实时计算结果：{summary_val}",
                "sql": exec_res["sanitized_sql"],
                "data": exec_res["rows"],
                "trace": trace,
                "citations": [
                    {
                        "type": "governed_metric",
                        "ref": f"metric:{matched_metric.name}",
                        "summary": matched_metric.description or matched_metric.sql_expression,
                    }
                ],
            }
        if exec_res.get("blocked_by_firewall"):
            trace.append(
                {
                    "step": "sql_firewall",
                    "label": "只读 SQL 防火墙拦截",
                    "status": "blocked",
                    "detail": str(exec_res.get("error") or "权限拦截"),
                    "duration_ms": exec_ms,
                }
            )
            return {
                "tier": "tier1_governed_metric",
                "llm_calls": 0,
                "llm_configured": llm_configured,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "blocked_by_firewall": True,
                "incomplete": True,
                "ok": False,
                "trace": trace,
                "answer": f"权限拦截：无法执行治理指标 `{matched_metric.name}` — {exec_res['error']}",
                "citations": [
                    {
                        "type": "governed_metric",
                        "ref": f"metric:{matched_metric.name}",
                        "summary": exec_res["error"],
                    }
                ],
            }
        return {
            "tier": "tier1_governed_metric",
            "ok": False,
            "incomplete": True,
            "data": [],
            "answer": "指标来源不可用，请检查连接或重新扫描。",
            "citations": [],
            "trace": trace,
        }
    else:
        trace.append(
            {
                "step": "metric_routing",
                "label": "治理指标匹配",
                "status": "skipped",
                "detail": f"检查 {len(metrics)} 项已发布指标，未命中预设口径，转入本体检索",
                "duration_ms": int((time.monotonic() - t_step) * 1000),
            }
        )

    # =========================================================================
    # TIER 2: Keep-Data-In-Place Ontology Federation (SQL / REST API / External MCP)
    # =========================================================================
    if grant and grant.row_filters:
        return clarify("请使用已授权的指标、对象或计算方案")
    q_ascii_words = {w.lower() for w in _ASCII_TOKEN_RE.findall(question)}
    wants_structured_agg = any(
        k in q_low
        for k in ("多少", "总数", "数量", "统计", "分布", "列出", "明细", "哪些", "查询", "获取")
    ) or bool(q_ascii_words & {"count", "sum", "total", "list", "get"})
    t_search = time.monotonic()
    search_res = await search_ontology(session, namespace_id, question, limit=5)
    mapped_entities = [e for e in search_res["entities"] if e["is_mapped"]]
    search_ms = int((time.monotonic() - t_search) * 1000)

    matched_names = ", ".join(e["name"] for e in search_res["entities"][:3]) or "无直接命中"
    trace.append(
        {
            "step": "ontology_search",
            "label": "已发布本体检索",
            "status": "ok" if search_res["entities"] else "skipped",
            "detail": (
                f"命中 {len(search_res['entities'])} 个本体类（{len(mapped_entities)} 个已映射物理数据源）：{matched_names}"
            ),
            "duration_ms": search_ms,
        }
    )

    if wants_structured_agg and mapped_entities:
        top_entity = mapped_entities[0]

        # 2A. Federated REST API Dispatch (Keep Data In Place)
        api_grounding = next(
            (
                g
                for g in top_entity["groundings"]
                if g["link_type"] == GroundingLinkType.API_ENDPOINT
            ),
            None,
        )
        if api_grounding and api_grounding.get("data_source_id"):
            src = await session.get(DataSource, uuid.UUID(str(api_grounding["data_source_id"])))
            if src is not None:
                connector = build_connector(
                    src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
                )
                path_str = str(api_grounding["mapping_spec"].get("path", ""))
                if path_str and "{" not in path_str:
                    t_api = time.monotonic()
                    probe_res = await asyncio.to_thread(
                        connector.probe, "call_get", {"path": path_str}
                    )
                    if not probe_res.ok:
                        return {
                            "ok": False,
                            "tier": "tier2_unavailable",
                            "incomplete": True,
                            "answer": "外部来源未能返回完整结果，请检查连接和分页。",
                            "data": [],
                            "trace": trace,
                        }
                    if probe_res.ok:
                        from ontopulse.core.privacy import clean_record

                        safe_data = clean_record(
                            probe_res.data,
                            {
                                key.lower().split(".")[-1]
                                for key in (grant.column_denylist if grant else [])
                            },
                        )
                        trace.append(
                            {
                                "step": "federated_exec",
                                "label": "联邦 REST API 直连",
                                "status": "ok",
                                "detail": f"实时调用「{src.name}」GET {path_str}",
                                "duration_ms": int((time.monotonic() - t_api) * 1000),
                            }
                        )
                        return {
                            "tier": "tier2_federated_api",
                            "llm_calls": 0,
                            "llm_configured": llm_configured,
                            "latency_ms": int((time.monotonic() - t0) * 1000),
                            "execution_mode": "federated_api",
                            "data_source_name": src.name,
                            "answer": f"基于本体类 **{top_entity['name']}** 实时调用接口 `{path_str}`：`{str(safe_data)[:500]}`",
                            "data": safe_data,
                            "trace": trace,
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
                connector = build_connector(
                    src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json
                )
                t_name = str(mcp_grounding["mapping_spec"].get("tool_name", ""))
                if t_name:
                    t_mcp = time.monotonic()
                    probe_res = await asyncio.to_thread(
                        connector.probe, "call_tool", {"tool_name": t_name, "arguments": {}}
                    )
                    if not probe_res.ok:
                        return {
                            "ok": False,
                            "tier": "tier2_unavailable",
                            "incomplete": True,
                            "answer": "外部来源未能返回完整结果，请检查连接和分页。",
                            "data": [],
                            "trace": trace,
                        }
                    if probe_res.ok:
                        from ontopulse.core.privacy import clean_record

                        safe_data = clean_record(
                            probe_res.data,
                            {
                                key.lower().split(".")[-1]
                                for key in (grant.column_denylist if grant else [])
                            },
                        )
                        trace.append(
                            {
                                "step": "federated_exec",
                                "label": "外部 MCP 工具直连",
                                "status": "ok",
                                "detail": f"实时调用「{src.name}」MCP 工具 {t_name}",
                                "duration_ms": int((time.monotonic() - t_mcp) * 1000),
                            }
                        )
                        return {
                            "tier": "tier2_federated_mcp",
                            "llm_calls": 0,
                            "llm_configured": llm_configured,
                            "latency_ms": int((time.monotonic() - t0) * 1000),
                            "execution_mode": "federated_mcp",
                            "data_source_name": src.name,
                            "answer": f"基于本体类 **{top_entity['name']}** 实时调用上游 MCP 工具 `{t_name}`：`{str(safe_data)[:500]}`",
                            "data": safe_data,
                            "trace": trace,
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
            (
                g
                for g in top_entity["groundings"]
                if g["link_type"] == GroundingLinkType.R2RML_TABLE
            ),
            None,
        )
        if tbl_grounding and tbl_grounding["mapping_spec"].get("table"):
            table_name = str(tbl_grounding["mapping_spec"]["table"])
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
            t_gen = time.monotonic()

            if llm_configured:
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

            sql_gen_source = (
                "大模型结合本体映射生成"
                if generated_sql
                else "基于本体映射与属性确定性生成（离线模式）"
            )

            # Deterministic ontology-backed SQL fallback when offline/unconfigured
            if not generated_sql:
                prop_names = [p["name"] for p in top_entity["properties"]]
                if (
                    "分布" in q_low or "distribution" in q_low or "status" in q_low
                ) and "status" in prop_names:
                    generated_sql = f"SELECT status, COUNT(*) AS cnt FROM {table_name} GROUP BY status ORDER BY cnt DESC"
                elif any(k in q_low for k in ("多少", "总数", "数量", "count", "total")):
                    generated_sql = f"SELECT COUNT(*) AS total_count FROM {table_name}"
                else:
                    safe_cols = [
                        c
                        for c in prop_names
                        if not any(p["name"] == c and p["is_pii"] for p in top_entity["properties"])
                    ]
                    proj = ", ".join(safe_cols[:8]) if safe_cols else "*"
                    generated_sql = f"SELECT {proj} FROM {table_name} LIMIT 20"

            trace.append(
                {
                    "step": "sql_generation",
                    "label": "查询语句生成",
                    "status": "ok",
                    "detail": f"绑定本体类「{top_entity['name']}」→ 物理表 {table_name}（{sql_gen_source}）",
                    "duration_ms": int((time.monotonic() - t_gen) * 1000),
                }
            )

            t_exec = time.monotonic()
            exec_res = await execute_federated_sql(
                session, namespace_id, generated_sql, grant=grant
            )
            exec_ms = int((time.monotonic() - t_exec) * 1000)
            if exec_res.get("ok"):
                src_label = str(exec_res.get("data_source_name") or "目标数据源")
                trace.append(
                    {
                        "step": "sql_firewall",
                        "label": "只读 SQL 防火墙校验",
                        "status": "ok",
                        "detail": f"AST 只读校验通过 · 目标表 {table_name}",
                        "duration_ms": 0,
                    }
                )
                trace.append(
                    {
                        "step": "federated_exec",
                        "label": "物理库直连查询",
                        "status": "ok",
                        "detail": (
                            f"通过 {exec_res.get('execution_mode')} 查询「{src_label}」，返回 {exec_res['row_count']} 行"
                        ),
                        "duration_ms": exec_res.get("latency_ms", exec_ms),
                    }
                )
                summary_val = _format_rows_summary(exec_res["rows"])
                return {
                    "tier": "tier2_ontology_sql",
                    "llm_calls": llm_calls,
                    "llm_configured": llm_configured,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "execution_mode": exec_res.get("execution_mode"),
                    "data_source_name": src_label,
                    "tables_referenced": exec_res.get("tables_referenced") or [table_name],
                    "row_count": exec_res["row_count"],
                    "answer": (
                        f"基于已发布本体类 **{top_entity['name']}**（物理表 `{table_name}`）实时查询，"
                        f"共返回 {exec_res['row_count']} 行：{summary_val}"
                    ),
                    "sql": exec_res["sanitized_sql"],
                    "data": exec_res["rows"],
                    "trace": trace,
                    "citations": [
                        {
                            "type": "ontology_class",
                            "ref": top_entity["iri"],
                            "summary": f"{top_entity['name']} -> {tbl_grounding['anchor']}",
                        }
                    ],
                }
            if exec_res.get("blocked_by_firewall"):
                trace.append(
                    {
                        "step": "sql_firewall",
                        "label": "只读 SQL 防火墙拦截",
                        "status": "blocked",
                        "detail": str(exec_res.get("error") or "权限拦截"),
                        "duration_ms": exec_ms,
                    }
                )
                return {
                    "tier": "tier2_ontology_sql",
                    "llm_calls": llm_calls,
                    "llm_configured": llm_configured,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                    "blocked_by_firewall": True,
                    "trace": trace,
                    "answer": f"SQL 安全防火墙拦截：{exec_res['error']}",
                    "citations": [
                        {"type": "sql_firewall", "ref": table_name, "summary": exec_res["error"]}
                    ],
                }

    # =========================================================================
    # TIER 3: Multi-Modal GraphRAG (Ontology + ACL-filtered Docs + Code Symbols)
    # =========================================================================
    citations: list[dict[str, Any]] = []
    context_lines: list[str] = []

    for ent in search_res["entities"][:4]:
        mapped_lbl = "已映射物理表" if ent["is_mapped"] else "概念类"
        context_lines.append(
            f"- 本体类 `{ent['name']}`（{ent['display_name']} · {mapped_lbl}）：{ent['description']}"
        )
        for g in ent["groundings"]:
            citations.append(
                {
                    "type": g["link_type"],
                    "ref": g["anchor"],
                    "summary": f"类 {ent['name']} 物理接地",
                }
            )

    # Traverse 1 hop from top matched mapped entity (or top entity)
    t_trav = time.monotonic()
    trav_edges: list[dict[str, Any]] = []
    trav_start = (
        mapped_entities[0]
        if mapped_entities
        else (search_res["entities"][0] if search_res["entities"] else None)
    )
    if trav_start is not None:
        trav = await traverse_ontology(session, namespace_id, trav_start["name"], max_hops=1)
        trav_edges = trav.get("edges", [])[:5]
        for edge in trav_edges:
            join_part = f"（关联条件：`{edge['join_hint']}`）" if edge.get("join_hint") else ""
            context_lines.append(
                f"- 关系 `{edge['source']} --[{edge['name']}]--> {edge['target']}`{join_part}"
            )
    trace.append(
        {
            "step": "graph_traverse",
            "label": "本体关系图谱遍历",
            "status": "ok" if trav_edges else "skipped",
            "detail": (
                f"从「{trav_start['name']}」展开 1 跳邻域，召回 {len(trav_edges)} 条业务关系"
                if trav_start
                else "未匹配起始本体类，跳过图谱遍历"
            ),
            "duration_ms": int((time.monotonic() - t_trav) * 1000),
        }
    )

    # Search DocumentChunks with ACL filtering
    t_doc = time.monotonic()
    all_chunks = list(
        (
            await session.scalars(
                select(DocumentChunk).where(DocumentChunk.namespace_id == namespace_id).limit(200)
            )
        ).all()
    )
    allowed_acl = set(grant.doc_acl_tags) if grant else None
    matched_chunks: list[tuple[int, DocumentChunk]] = []
    for ch in all_chunks:
        if allowed_acl is not None and ch.acl_tags and not (set(ch.acl_tags) & allowed_acl):
            continue
        score = len(q_tokens & _tokenize(f"{ch.heading_path} {ch.content}"))
        if score > 0:
            matched_chunks.append((score, ch))
    matched_chunks.sort(key=lambda x: -x[0])

    for _s, ch in matched_chunks[:3]:
        context_lines.append(
            f"- 文档/代码片段 `{ch.source_anchor}`（{ch.heading_path}）：{ch.content[:260]}"
        )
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
        context_lines.append(f"- 业务规则 `{r.name}`：{r.description}（`{r.expression}`）")

    trace.append(
        {
            "step": "doc_retrieval",
            "label": "文档与业务规则检索",
            "status": "ok" if (matched_chunks or pub_rules) else "skipped",
            "detail": (
                f"扫描 {len(all_chunks)} 个文档/代码切片，召回 {min(len(matched_chunks), 3)} 条相关片段及 {min(len(pub_rules), 4)} 条已发布规则"
            ),
            "duration_ms": int((time.monotonic() - t_doc) * 1000),
        }
    )

    t_syn = time.monotonic()
    llm_calls = 0
    answer_text = ""
    if llm_configured and context_lines:
        llm_calls = 1
        synth = await llm.chat_text(
            messages=[
                {
                    "role": "system",
                    "content": "Answer the user question strictly grounded in the retrieved enterprise ontology graph, documents, and code snippets. Always cite source anchors.",
                },
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nRetrieved Context:\n"
                    + "\n".join(context_lines),
                },
            ]
        )
        if synth:
            answer_text = synth

    if not answer_text:
        if context_lines:
            answer_text = "检索到以下已发布本体、关系与文档证据：\n" + "\n".join(context_lines)
        else:
            answer_text = "未在当前已发布本体图谱与文档/代码索引中找到直接匹配的上下文。"

    trace.append(
        {
            "step": "synthesis",
            "label": "结果综合输出",
            "status": "ok",
            "detail": (
                "已由大模型结合召回证据生成自然语言回答"
                if llm_calls > 0
                else "当前未配置大模型，直接输出本地召回的结构化证据（配置模型后可自动生成自然语言总结）"
            ),
            "duration_ms": int((time.monotonic() - t_syn) * 1000),
        }
    )

    return {
        "tier": "tier3_agentic_graphrag",
        "llm_calls": llm_calls,
        "llm_configured": llm_configured,
        "latency_ms": int((time.monotonic() - t0) * 1000),
        "execution_mode": "graph_and_docs",
        "answer": answer_text,
        "entities": search_res["entities"][:4],
        "trace": trace,
        "citations": citations,
    }
