"""Self-Learning Feedback Loop: ingests Agent Traces and proposes Rules & Playbooks into CDLC."""

from __future__ import annotations

import re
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
    DocOrigin,
    RuleType,
    TriageBucket,
)
from ontopulse.models.orm import (
    AgentTrace,
    Changeset,
    ChangesetItem,
    CurationMessage,
    KnowledgeDoc,
    Ontology,
)
from ontopulse.retrieval.playbooks import slugify_doc_name

_ISO_TS_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
_ID_VAL_RE = re.compile(r"\b[A-Z]{2,6}-\d{4,}(?:-[A-Z0-9]+)*\b")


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


_LOWER_ID_RE = re.compile(r"\b(?:case|user|usr|order|ord|alert|al|tx|req|app|tbl|doc|u)[-_]?\d{2,}\b", re.IGNORECASE)


def _generalize_text(text: str) -> str:
    """Replace concrete incident IDs / timestamps with reusable placeholders."""
    out = _ISO_TS_RE.sub("<timestamp>", text or "")
    out = _ID_VAL_RE.sub("<id>", out)
    out = _LOWER_ID_RE.sub("<id>", out)
    return out.strip()


def _generalize_arg_val(key: str, val: Any) -> str:
    k_low = key.lower()
    if k_low in ("id", "source_id", "source_ids", "case_id", "user_id", "order_id", "alert_id", "trace_id"):
        return f"<{k_low}>"
    s = _generalize_text(str(val))
    return s if s else f"<{key}>"


def _extract_step_and_binding(
    step_idx: int, call: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Turn a raw trace tool call into a reusable Playbook step + KnowledgeBinding list."""
    tool = str(call.get("tool") or call.get("name") or call.get("command") or "step").strip()
    args = call.get("args") or call.get("params") or call.get("input") or {}
    if not isinstance(args, dict):
        args = {}
    bindings: list[dict[str, str]] = []
    cmd_hint = ""
    title = f"步骤 {step_idx}：调用 {tool}"
    guidance = ""

    # Normalize prefixes like "ontopulse query relation" or "op query instance"
    low_tool = re.sub(r"^(?:ontopulse|op)\s+", "", tool.lower()).strip()
    low_tool_norm = low_tool.replace("-", "_")

    if low_tool_norm in (
        "onto_query_object",
        "onto_query_instance",
        "query_object",
        "query_instance",
        "query object",
        "query instance",
    ):
        cls = str(args.get("class_name") or args.get("object") or args.get("entity") or "").strip()
        if cls:
            bindings.append({"target_kind": "object", "target_name": cls, "binding_role": "playbook_uses"})
            title = f"步骤 {step_idx}：查询对象 {cls}"
            raw_filters = args.get("filters")
            filters = raw_filters if isinstance(raw_filters, dict) else {
                k: v for k, v in args.items() if k not in ("class_name", "object", "entity", "fields", "limit")
            }
            filter_flags = " ".join(
                f"--{k} {_generalize_arg_val(k, v)}" for k, v in list(filters.items())[:5]
            )
            cmd_hint = f"ontopulse query object {cls} {filter_flags}".strip()
            guidance = f"按关键标识或过滤条件定位 `{cls}` 实体实例，确认业务上下文与时间锚点。"
    elif low_tool_norm in ("onto_query_relation", "query_relation", "query relation"):
        src = str(
            args.get("source_class")
            or args.get("object")
            or args.get("class_name")
            or args.get("entity")
            or args.get("source")
            or ""
        ).strip()
        rel = str(args.get("relation_name") or args.get("relation") or "").strip()
        direction = str(args.get("direction") or "auto").strip()
        if src:
            bindings.append({"target_kind": "object", "target_name": src, "binding_role": "playbook_uses"})
        if rel:
            bindings.append({"target_kind": "relation", "target_name": rel, "binding_role": "playbook_uses"})
        title = f"步骤 {step_idx}：沿关系 {rel or '关联边'} 遍历"
        dir_flag = f" --direction {direction}" if direction and direction != "auto" else ""
        tf = args.get("target_filter") or args.get("target_filters")
        tf_flag = ""
        if isinstance(tf, dict) and tf:
            tf_flag = " " + " ".join(f"--target-filter {k}={_generalize_arg_val(k, v)}" for k, v in list(tf.items())[:3])
        cmd_hint = f"ontopulse query relation {src or '<Object>'} {rel or '<Relation>'} --id <id>{dir_flag}{tf_flag}"
        guidance = f"从 `{src or '起点对象'}` 沿 `{rel or '关系'}` 展开上下游实例（方向：{direction}），用于定位依赖或影响面。"
    elif low_tool_norm in ("onto_query_operator", "query_operator", "query operator"):
        op_ref = str(args.get("operator") or args.get("operator_ref") or args.get("name") or "").strip()
        if op_ref:
            bindings.append({"target_kind": "operator", "target_name": op_ref, "binding_role": "playbook_uses"})
            if "." in op_ref:
                bindings.append(
                    {"target_kind": "object", "target_name": op_ref.split(".", 1)[0], "binding_role": "playbook_uses"}
                )
        title = f"步骤 {step_idx}：调用只读算子 {op_ref or 'query_operator'}"
        raw_params = args.get("params")
        op_params = raw_params if isinstance(raw_params, dict) else {
            k: v for k, v in args.items() if k not in ("operator", "operator_ref", "name", "limit")
        }
        pflags = " ".join(f"--{k} {_generalize_arg_val(k, v)}" for k, v in list(op_params.items())[:5])
        cmd_hint = f"ontopulse query operator {op_ref or '<Object.op>'} {pflags}".strip()
        guidance = f"通过只读查询算子 `{op_ref or '算子'}` 拉取实时运行态观测（如日志、时序、发布记录），核对窗口内外差异。"
    elif low_tool_norm in ("onto_query_metric", "query_metric", "query metric"):
        metric = str(args.get("metric") or args.get("name") or "").strip()
        if metric:
            bindings.append({"target_kind": "metric", "target_name": metric, "binding_role": "playbook_uses"})
        title = f"步骤 {step_idx}：核对治理指标 {metric or 'metric'}"
        cmd_hint = f"ontopulse query metric {metric or '<Metric>'}"
        guidance = f"直接复算权威治理指标 `{metric or '指标'}`，确认量级与口径基线。"
    elif low_tool_norm in ("onto_exec_action", "exec_action", "exec plan", "exec run", "action exec"):
        act = str(args.get("action_name") or args.get("action") or "").strip()
        if act:
            bindings.append({"target_kind": "action", "target_name": act, "binding_role": "playbook_uses"})
        title = f"步骤 {step_idx}：受控执行动作 {act or 'action'}"
        pflags = " ".join(
            f"--{k} {_generalize_arg_val(k, v)}"
            for k, v in list(args.items())[:5]
            if k not in ("action_name", "action")
        )
        cmd_hint = f"ontopulse action exec {act or '<Action>'} --dry-run {pflags}".strip()
        guidance = f"在完成根因与影响面确认后，先对 `{act or '动作'}` 做 `--dry-run` 护栏预检，再发起审批执行。"
    else:
        arg_flags = " ".join(f"--{k} {_generalize_arg_val(k, v)}" for k, v in list(args.items())[:6])
        cmd_hint = f"ontopulse {low_tool} {arg_flags}".strip() if arg_flags else f"ontopulse {low_tool}"
        guidance = f"执行工具 `{tool}` 获取辅助上下文。"

    step = {
        "step": step_idx,
        "title": title,
        "tool": tool,
        "command_hint": cmd_hint,
        "guidance": guidance,
    }
    return step, bindings


def _build_playbook_proposal_from_traces(
    cluster_traces: list[AgentTrace],
) -> dict[str, Any] | None:
    """Synthesize a reusable, whole-document Playbook proposal from one or more verified multi-step traces."""
    # Pick the richest trace as canonical template
    best = max(cluster_traces, key=lambda t: (t.feedback_signal == "positive", len(t.tools_called or []), len(t.answer or "")))
    tools = [c for c in (best.tools_called or []) if isinstance(c, dict)]
    if len(tools) < 2:
        return None

    steps: list[dict[str, Any]] = []
    bindings: list[dict[str, str]] = []
    seen_b: set[tuple[str, str]] = set()

    for idx, call in enumerate(tools, start=1):
        step, step_bindings = _extract_step_and_binding(idx, call)
        steps.append(step)
        for b in step_bindings:
            key = (b["target_kind"], b["target_name"])
            if key not in seen_b:
                seen_b.add(key)
                bindings.append(b)

    for ent in best.retrieved_entities or []:
        name = str(ent).strip()
        if name and ("object", name) not in seen_b and not any(bn == name for _, bn in seen_b):
            seen_b.add(("object", name))
            bindings.append({"target_kind": "object", "target_name": name, "binding_role": "playbook_uses"})

    gen_q = _generalize_text(best.question)
    short_title = gen_q[:42].rstrip("？?。.")
    title = f"场景手册：{short_title}"
    # Build concise, URL-safe ASCII slug from bound primitives + short trace hash
    ascii_tokens = [
        re.sub(r"[^a-z0-9]+", "-", b["target_name"].lower()).strip("-")
        for b in bindings
        if b["target_kind"] in ("object", "operator", "metric", "action")
    ]
    ascii_tokens = [t for t in dict.fromkeys(ascii_tokens) if t][:4]
    if not ascii_tokens:
        ascii_words = re.findall(r"[a-zA-Z0-9]+", short_title.lower())[:4]
        ascii_tokens = ascii_words or ["workflow"]
    slug = slugify_doc_name(f"pb-{'-'.join(ascii_tokens)}-{best.id.hex[:6]}", prefix="pb")
    triggers = list(dict.fromkeys(_generalize_text(t.question) for t in cluster_traces if t.question.strip()))[:5]

    lines = [
        f"# {title}",
        "",
        "> 来源：由系统从已验证的多步 Agent 运行轨迹自动提炼（`trace_mined`），发布后可供所有消费侧 Agent 与业务人员复用。",
        "",
        "## 1. 适用场景与触发条件",
        f"- 适用问题：{gen_q}",
    ]
    if triggers:
        lines.append("- 典型问法：" + "；".join(f"「{t}」" for t in triggers))
    if (best.correction_note or "").strip():
        lines.append(f"- 专家特别提醒：{(best.correction_note or '').strip()}")

    lines.extend(["", "## 2. 标准执行步骤"])
    for st in steps:
        lines.append(f"### {st['title']}")
        lines.append(st["guidance"])
        if st["command_hint"]:
            lines.append("```bash")
            lines.append(st["command_hint"])
            lines.append("```")

    if bindings:
        lines.extend(["", "## 3. 涉及的本体资产"])
        for b in bindings:
            lines.append(f"- `{b['target_kind']}`: `{b['target_name']}`")

    if best.answer.strip():
        lines.extend(
            [
                "",
                "## 4. 预期结论形态（参考历史成功案例）",
                _generalize_text(best.answer[:600]),
            ]
        )

    source_anchors = [f"trace:{t.id}" for t in cluster_traces[:5]]
    lines.extend(["", "## 5. 证据来源", *[f"- `{a}`" for a in source_anchors]])

    return {
        "entity_kind": "playbook",
        "domain_tag": "playbook",
        "triage_bucket": TriageBucket.P1_CORE,
        "payload": {
            "name": title,
            "slug": slug,
            "title": title,
            "summary": f"从 {len(cluster_traces)} 条已验证轨迹沉淀的 {len(steps)} 步场景手册：{short_title}",
            "origin": DocOrigin.TRACE_MINED.value,
            "when_to_use": f"当用户提问或告警涉及「{gen_q}」时，按本手册步骤依次排查与核验。",
            "triggers": triggers,
            "steps": steps,
            "bindings": bindings,
            "source_anchors": source_anchors,
            "content_markdown": "\n".join(lines),
        },
        "dossier": {
            "rationale": (
                f"从 {len(cluster_traces)} 条已验证的多步 Agent 轨迹（涉及 {len(steps)} 个工具调用步骤、"
                f"{len(bindings)} 个本体元素）自动提炼为可复用场景手册（Playbook）。"
            ),
            "confidence": 0.88 if best.feedback_signal == "positive" else 0.78,
            "evidences": [
                {
                    "type": "agent_trace",
                    "ref": f"trace:{t.id}",
                    "summary": f"问题：{t.question[:120]}（{len(t.tools_called or [])} 步，反馈：{t.feedback_signal}）",
                }
                for t in cluster_traces[:5]
            ],
            "alternatives_rejected": [],
            "open_questions": [
                "请确认提炼的步骤顺序、分支判断与动作护栏是否完整，审核发布后将自动对所有消费 Agent 生效。"
            ],
            "human_pinned": False,
        },
    }


async def distill_playbooks_from_traces(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    *,
    ontology_slug: str | None = None,
    min_steps: int = 2,
    include_analyzed: bool = True,
) -> dict[str, Any]:
    """Living Graph distillation: cluster verified multi-step AgentTraces into reviewable Playbook proposals."""
    stmt = (
        select(AgentTrace)
        .where(AgentTrace.namespace_id == namespace_id)
        .order_by(AgentTrace.created_at.desc())
        .limit(200)
    )
    if not include_analyzed:
        stmt = stmt.where(AgentTrace.analyzed.is_(False))
    traces = list((await session.scalars(stmt)).all())

    eligible = [
        tr
        for tr in traces
        if len(tr.tools_called or []) >= min_steps
        and tr.feedback_signal != "negative"
        and (tr.feedback_signal in ("positive", "correction") or bool((tr.answer or "").strip()))
    ]
    if not eligible:
        return {
            "traces_scanned": len(traces),
            "eligible_traces": 0,
            "playbooks_proposed": 0,
            "changeset_id": None,
        }

    # Skip traces already captured by existing published trace_mined Playbooks
    existing_docs = list(
        (
            await session.scalars(
                select(KnowledgeDoc).where(
                    KnowledgeDoc.namespace_id == namespace_id,
                    KnowledgeDoc.kind == "playbook",
                )
            )
        ).all()
    )
    existing_trace_anchors: set[str] = set()
    for d in existing_docs:
        for a in d.source_anchors or []:
            if str(a).startswith("trace:"):
                existing_trace_anchors.add(str(a))

    fresh = [tr for tr in eligible if f"trace:{tr.id}" not in existing_trace_anchors]
    if not fresh:
        return {
            "traces_scanned": len(traces),
            "eligible_traces": len(eligible),
            "playbooks_proposed": 0,
            "changeset_id": None,
            "message": "所有符合条件的成功轨迹均已沉淀为场景手册。",
        }

    # Cluster by canonical tool-sequence signature so repeated workflows merge into one clean Playbook
    clusters: dict[tuple[str, ...], list[AgentTrace]] = {}
    for tr in fresh:
        sig = tuple(
            str(c.get("tool") or c.get("name") or "")
            + ":"
            + str(
                (c.get("args") or {}).get("class_name")
                or (c.get("args") or {}).get("object")
                or (c.get("args") or {}).get("relation_name")
                or (c.get("args") or {}).get("relation")
                or (c.get("args") or {}).get("operator")
                or (c.get("args") or {}).get("action_name")
                or ""
            )
            for c in (tr.tools_called or [])
            if isinstance(c, dict)
        )
        clusters.setdefault(sig, []).append(tr)

    proposals: list[dict[str, Any]] = []
    for cluster in clusters.values():
        prop = _build_playbook_proposal_from_traces(cluster)
        if prop is not None:
            proposals.append(prop)
        for tr in cluster:
            tr.analyzed = True

    if not proposals:
        await session.flush()
        return {
            "traces_scanned": len(traces),
            "eligible_traces": len(fresh),
            "playbooks_proposed": 0,
            "changeset_id": None,
        }

    onto_stmt = select(Ontology).where(Ontology.namespace_id == namespace_id)
    if ontology_slug:
        onto_stmt = onto_stmt.where(Ontology.slug == ontology_slug)
    else:
        onto_stmt = onto_stmt.order_by(
            (Ontology.kind != "builtin").desc(),
            (Ontology.status == "published").desc(),
            Ontology.updated_at.desc(),
        )
    target_onto = await session.scalar(onto_stmt)

    from ontopulse.curation.revisions import basis

    cs = Changeset(
        namespace_id=namespace_id,
        ontology_id=target_onto.id if target_onto else None,
        title=f"从运行轨迹自动提炼场景手册（{len(proposals)} 份 Playbook 草案）",
        origin=ChangesetOrigin.TRACE_FEEDBACK,
        status=ChangesetStatus.IN_REVIEW,
        summary_json={
            **(await basis(session, target_onto) if target_onto else {}),
            "generated_by": "Playbook trace distillation",
            "traces_analyzed": len(fresh),
            "playbooks_proposed": len(proposals),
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
                f"轨迹沉淀引擎已从 **{len(fresh)} 条** 已验证多步运行轨迹中提炼出 **{len(proposals)} 份** 场景手册（Playbook）草案。"
                "审核发布后，消费侧 Agent 遇到同类场景时将自动匹配并整篇读取该手册。"
            ),
        )
    )
    await session.flush()

    return {
        "traces_scanned": len(traces),
        "eligible_traces": len(fresh),
        "playbooks_proposed": len(proposals),
        "changeset_id": str(cs.id),
        "playbooks": [
            {"slug": p["payload"]["slug"], "title": p["payload"]["title"]} for p in proposals
        ],
    }


async def mine_traces_to_changeset(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    ontology_slug: str | None = None,
) -> dict[str, Any]:
    """Analyze unanalyzed traces for SQL join/filter learnings, corrections, AND reusable Playbooks."""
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
        onto_stmt = onto_stmt.order_by(
            (Ontology.kind != "builtin").desc(),
            (Ontology.status == "published").desc(),
            Ontology.created_at.desc(),
        )
    target_onto = await session.scalar(onto_stmt)

    proposals: list[dict[str, Any]] = []
    multi_step_candidates: list[AgentTrace] = []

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

        # 3. Collect successful multi-step traces for Playbook distillation
        if (
            len(tr.tools_called or []) >= 2
            and tr.feedback_signal in ("positive", "correction")
        ):
            multi_step_candidates.append(tr)

        tr.analyzed = True

    if multi_step_candidates:
        by_sig: dict[tuple[str, ...], list[AgentTrace]] = {}
        for tr in multi_step_candidates:
            sig = tuple(
                str(c.get("tool") or c.get("name") or "")
                for c in (tr.tools_called or [])
                if isinstance(c, dict)
            )
            by_sig.setdefault(sig, []).append(tr)
        for cluster in by_sig.values():
            pb_prop = _build_playbook_proposal_from_traces(cluster)
            if pb_prop is not None:
                proposals.append(pb_prop)

    if not proposals:
        await session.flush()
        return {"analyzed_traces": len(traces), "proposals_created": 0, "changeset_id": None}

    from ontopulse.curation.revisions import basis

    cs = Changeset(
        namespace_id=namespace_id,
        ontology_id=target_onto.id if target_onto else None,
        title=f"Trace 反馈自学习提案 ({len(proposals)} 项规则与场景手册)",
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
                f"反馈闭环引擎已分析 **{len(traces)} 条** Agent 运行轨迹，提炼出 **{len(proposals)} 项** 规则与场景手册（Playbook）提案。"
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
