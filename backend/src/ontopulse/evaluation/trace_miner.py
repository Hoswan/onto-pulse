"""Self-Learning Feedback Loop: ingests Agent Traces and proposes Changesets into CDLC."""

from __future__ import annotations

import uuid
from typing import Any

import sqlglot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp as sql_exp

from ontopulse.models.enums import (
    ChangesetOrigin,
    ChangesetStatus,
    DecisionStatus,
    RuleType,
    TriageBucket,
)
from ontopulse.models.orm import (
    AgentTrace,
    Changeset,
    ChangesetItem,
    CurationMessage,
    Ontology,
)


async def record_agent_trace(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    question: str,
    answer: str = "",
    tier_used: str = "",
    sql_executed: str | None = None,
    tools_called: list[dict[str, Any]] | None = None,
    retrieved_entities: list[str] | None = None,
    feedback_signal: str = "neutral",
    correction_note: str = "",
    agent_name: str = "external-agent",
    session_id: str = "",
) -> AgentTrace:
    """Persist an internal or external agent execution trace."""
    trace = AgentTrace(
        namespace_id=namespace_id,
        session_id=session_id,
        agent_name=agent_name,
        question=question,
        tier_used=tier_used,
        sql_executed=sql_executed,
        tools_called=tools_called or [],
        retrieved_entities=retrieved_entities or [],
        answer=answer,
        feedback_signal=feedback_signal,
        correction_note=correction_note,
        analyzed=False,
    )
    session.add(trace)
    await session.flush()
    return trace


async def mine_traces_to_changeset(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    ontology_slug: str | None = None,
) -> dict[str, Any]:
    """Analyze unanalyzed traces for SQL join/filter learnings & corrections, proposing a CDLC Changeset."""
    traces = list(
        (
            await session.scalars(
                select(AgentTrace)
                .where(
                    AgentTrace.namespace_id == namespace_id,
                    AgentTrace.analyzed.is_(False),
                )
                .order_by(AgentTrace.created_at.asc())
                .limit(200)
            )
        ).all()
    )
    if not traces:
        return {"analyzed_traces": 0, "proposals_created": 0, "changeset_id": None}

    onto_stmt = select(Ontology).where(Ontology.namespace_id == namespace_id)
    if ontology_slug:
        onto_stmt = onto_stmt.where(Ontology.slug == ontology_slug)
    else:
        onto_stmt = onto_stmt.order_by(Ontology.created_at.desc())
    target_onto = await session.scalar(onto_stmt)

    proposals: list[dict[str, Any]] = []

    for tr in traces:
        # 1. Extract human/specialist correction notes as high-priority BusinessRule proposals
        if tr.correction_note.strip():
            proposals.append(
                {
                    "entity_kind": "rule",
                    "domain_tag": "feedback",
                    "triage_bucket": TriageBucket.P0_CONFLICT,
                    "payload": {
                        "name": f"trace_learning_{tr.id.hex[:8]}",
                        "rule_type": RuleType.CONSTRAINT.value,
                        "description": tr.correction_note.strip(),
                        "expression": tr.correction_note.strip(),
                    },
                    "dossier": {
                        "rationale": f"从 Agent `{tr.agent_name}` 会话纠偏中提取的新业务规则（原问题：{tr.question[:120]}）。",
                        "confidence": 0.90,
                        "evidences": [
                            {
                                "type": "query_log",
                                "ref": f"trace:{tr.id}",
                                "summary": f"专家纠偏反馈: {tr.correction_note.strip()}",
                            }
                        ],
                        "alternatives_rejected": [],
                        "open_questions": [
                            "是否将此条 Agent 运行时学习到的规则固化至所有企业 Agent 共享的本体中？"
                        ],
                        "human_pinned": False,
                    },
                }
            )

        # 2. Extract reusable WHERE / JOIN patterns from positively-rated executed SQL
        if tr.sql_executed and tr.feedback_signal in ("positive", "correction"):
            try:
                parsed = sqlglot.parse_one(tr.sql_executed)
                for w in parsed.find_all(sql_exp.Where):
                    cond_sql = w.this.sql() if w.this else ""
                    if cond_sql:
                        proposals.append(
                            {
                                "entity_kind": "rule",
                                "domain_tag": "feedback",
                                "triage_bucket": TriageBucket.P1_CORE,
                                "payload": {
                                    "name": f"trace_sql_filter_{tr.id.hex[:8]}",
                                    "rule_type": RuleType.FILTER.value,
                                    "description": f"从成功 Agent 查询沉淀的常用过滤条件（问题：{tr.question[:80]}）",
                                    "expression": cond_sql,
                                },
                                "dossier": {
                                    "rationale": f"Agent `{tr.agent_name}` 在成功回答问题时使用了过滤条件 `WHERE {cond_sql}`。",
                                    "confidence": 0.84,
                                    "evidences": [
                                        {
                                            "type": "query_log",
                                            "ref": f"trace:{tr.id}",
                                            "summary": f"已验证 SQL: {tr.sql_executed[:220]}",
                                        }
                                    ],
                                    "alternatives_rejected": [],
                                    "open_questions": [],
                                    "human_pinned": False,
                                },
                            }
                        )
            except Exception:
                pass

        tr.analyzed = True

    if not proposals:
        await session.flush()
        return {"analyzed_traces": len(traces), "proposals_created": 0, "changeset_id": None}

    from ontopulse.curation.revisions import basis

    cs = Changeset(
        namespace_id=namespace_id,
        ontology_id=target_onto.id if target_onto else None,
        title=f"Trace 反馈自学习提案 ({len(proposals)} 项新知识)",
        origin=ChangesetOrigin.TRACE_FEEDBACK,
        status=ChangesetStatus.IN_REVIEW,
        summary_json={
            **(await basis(session, target_onto) if target_onto else {}),
            "generated_by": "Trace analysis",
            "traces_analyzed": len(traces),
            "proposals_total": len(proposals),
        },
    )
    session.add(cs)
    await session.flush()

    for prop in proposals:
        session.add(
            ChangesetItem(
                changeset_id=cs.id,
                operation="create",
                entity_kind=prop["entity_kind"],
                domain_tag=prop["domain_tag"],
                triage_bucket=prop["triage_bucket"],
                decision_status=DecisionStatus.PENDING,
                payload_json=prop["payload"],
                decision_dossier=prop["dossier"],
            )
        )

    session.add(
        CurationMessage(
            namespace_id=namespace_id,
            changeset_id=cs.id,
            role="assistant",
            content=(
                f"反馈闭环引擎已分析 **{len(traces)} 条** Agent 运行轨迹，提炼出 **{len(proposals)} 项** 可复用业务知识提案。"
                "审核通过并发布后，企业内所有接入的 Agent 将立即共享这些经验。"
            ),
        )
    )
    await session.flush()

    return {
        "analyzed_traces": len(traces),
        "proposals_created": len(proposals),
        "changeset_id": str(cs.id),
    }
