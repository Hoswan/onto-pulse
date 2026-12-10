"""Evidence-Backed Human-Agent Co-Curation Co-pilot.

Bridges background mining DecisionDossiers with live read-only data/code/doc probes
and conversational Draft Changeset mutations so humans confirm ontologies with full context.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.connectors.registry import build_connector
from ontopulse.core.llm import get_llm_client
from ontopulse.core.security import decrypt_config
from ontopulse.models.enums import (
    ConflictResolutionStatus,
    DataSourceKind,
    DecisionStatus,
    TriageBucket,
)
from ontopulse.models.orm import (
    Changeset,
    ChangesetItem,
    CrossSourceConflict,
    CurationMessage,
    DataSource,
)

_APPROVE_RE = re.compile(r"(确认|通过|同意|采纳|没问题|ok|approve|accept|lgtm)", re.IGNORECASE)
_REJECT_RE = re.compile(r"(拒绝|删除|不要|忽略|驳回|reject|drop|discard)", re.IGNORECASE)
_BATCH_P2_RE = re.compile(r"(批量通过|全选通过|一键通过|batch\s*approve|approve\s*all\s*p2)", re.IGNORECASE)
_RENAME_RE = re.compile(r"(?:重命名为|改名为|rename\s+to)\s*[`'\"]?([A-Za-z0-9_\u4e00-\u9fff]+)[`'\"]?", re.IGNORECASE)
_PROBE_DIST_RE = re.compile(r"(分布|多少条|枚举值|实测|样本|抽样|查一下|distribution|sample|rows)", re.IGNORECASE)
_PROBE_CODE_RE = re.compile(r"(代码里|源码|grep|哪里引用|哪里修改|哪一行|codebase)", re.IGNORECASE)
_PROBE_DOC_RE = re.compile(r"(文档里|prd|sop|规范里|document)", re.IGNORECASE)


def _item_display_title(item: ChangesetItem) -> str:
    p = item.payload_json
    return str(p.get("name") or p.get("title") or item.entity_kind)


async def build_review_agenda(
    session: AsyncSession, changeset_id: uuid.UUID
) -> dict[str, Any]:
    """Return structured uncertainty-first review agenda and progress stats."""
    cs = await session.get(Changeset, changeset_id)
    if cs is None:
        raise ValueError(f"Changeset not found: {changeset_id}")

    items = list(
        (
            await session.scalars(
                select(ChangesetItem)
                .where(ChangesetItem.changeset_id == changeset_id)
                .order_by(ChangesetItem.created_at.asc())
            )
        ).all()
    )

    bucket_order = {
        TriageBucket.P0_CONFLICT: 0,
        TriageBucket.P1_CORE: 1,
        TriageBucket.P2_BATCH: 2,
    }
    items.sort(key=lambda i: (bucket_order.get(TriageBucket(i.triage_bucket), 9), i.domain_tag, _item_display_title(i)))

    by_bucket: dict[str, dict[str, int]] = {
        "p0_conflict": {"total": 0, "pending": 0, "resolved": 0},
        "p1_core": {"total": 0, "pending": 0, "resolved": 0},
        "p2_batch": {"total": 0, "pending": 0, "resolved": 0},
    }
    for it in items:
        b = by_bucket.setdefault(it.triage_bucket, {"total": 0, "pending": 0, "resolved": 0})
        b["total"] += 1
        if it.decision_status == DecisionStatus.PENDING:
            b["pending"] += 1
        else:
            b["resolved"] += 1

    next_item = next((i for i in items if i.decision_status == DecisionStatus.PENDING), None)
    return {
        "changeset_id": str(cs.id),
        "title": cs.title,
        "status": cs.status,
        "total_items": len(items),
        "pending_items": sum(1 for i in items if i.decision_status == DecisionStatus.PENDING),
        "approved_or_amended": sum(
            1 for i in items if i.decision_status in (DecisionStatus.APPROVED, DecisionStatus.AMENDED)
        ),
        "buckets": by_bucket,
        "next_recommended_item": (
            {
                "id": str(next_item.id),
                "entity_kind": next_item.entity_kind,
                "triage_bucket": next_item.triage_bucket,
                "domain_tag": next_item.domain_tag,
                "title": _item_display_title(next_item),
                "decision_dossier": next_item.decision_dossier,
            }
            if next_item
            else None
        ),
    }


async def _run_live_probes(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    user_message: str,
    focus_item: ChangesetItem | None,
) -> list[dict[str, Any]]:
    """Execute safe read-only probes on connected data sources when user asks to verify facts."""
    probes_out: list[dict[str, Any]] = []
    sources = list(
        (
            await session.scalars(
                select(DataSource).where(DataSource.namespace_id == namespace_id)
            )
        ).all()
    )

    # Infer target table / column / keyword from user message or focused item
    table_hint: str | None = None
    col_hint: str | None = None
    if focus_item is not None:
        p = focus_item.payload_json
        for g in p.get("groundings") or []:
            if g.get("link_type") == "r2rml_table":
                table_hint = str(g.get("mapping_spec", {}).get("table") or "")
                break
        if not table_hint and p.get("title"):
            m_tbl = re.search(r"([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)", str(p["title"]))
            if m_tbl:
                table_hint, col_hint = m_tbl.group(1), m_tbl.group(2)

    msg_col_m = re.search(r"\b(status|state|type|tier|is_deleted|[a-z]+_id)\b", user_message, re.IGNORECASE)
    if msg_col_m:
        col_hint = msg_col_m.group(1)
    msg_tbl_m = re.search(r"\b(t_ord_main|t_ord_sub|dim_customers|orders|customers|[a-z]+_[a-z_]+)\b", user_message)
    if msg_tbl_m and not table_hint:
        table_hint = msg_tbl_m.group(1)

    # 1. Structured DB / DuckDB live probe
    if _PROBE_DIST_RE.search(user_message) and table_hint:
        for src in sources:
            if src.kind in (DataSourceKind.DUCKDB, DataSourceKind.POSTGRES, DataSourceKind.MYSQL, DataSourceKind.SQLITE):
                conn = build_connector(src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json)
                action = "value_distribution" if col_hint and ("分布" in user_message or "distribution" in user_message.lower() or "status" in user_message.lower()) else "sample_rows"
                params: dict[str, Any] = {"table": table_hint, "limit": 10}
                if action == "value_distribution" and col_hint:
                    params["column"] = col_hint
                res = await asyncio.to_thread(conn.probe, action, params)
                if res.ok:
                    probes_out.append(
                        {
                            "source": src.name,
                            "action": action,
                            "summary": res.summary,
                            "source_anchor": res.source_anchor,
                            "data": res.data,
                        }
                    )
                    break

    # 2. Codebase live grep probe
    if _PROBE_CODE_RE.search(user_message):
        kw_m = re.search(r"[`'\"]([A-Za-z0-9_]+)[`'\"]", user_message)
        query_kw = kw_m.group(1) if kw_m else (col_hint or table_hint or (_item_display_title(focus_item) if focus_item else "status"))
        for src in sources:
            if src.kind == DataSourceKind.CODEBASE:
                conn = build_connector(src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json)
                res = await asyncio.to_thread(conn.probe, "grep", {"query": query_kw, "limit": 5})
                if res.ok and res.data:
                    probes_out.append(
                        {
                            "source": src.name,
                            "action": "grep",
                            "summary": res.summary,
                            "source_anchor": res.source_anchor,
                            "data": res.data,
                        }
                    )

    # 3. Document live search probe
    if _PROBE_DOC_RE.search(user_message):
        query_kw = table_hint or col_hint or (_item_display_title(focus_item) if focus_item else "状态")
        for src in sources:
            if src.kind == DataSourceKind.DOCUMENTS:
                conn = build_connector(src.kind, decrypt_config(src.encrypted_config), src.scope_filter_json)
                res = await asyncio.to_thread(conn.probe, "search_text", {"query": query_kw, "limit": 3})
                if res.ok and res.data:
                    probes_out.append(
                        {
                            "source": src.name,
                            "action": "search_text",
                            "summary": res.summary,
                            "source_anchor": res.source_anchor,
                            "data": res.data,
                        }
                    )

    return probes_out


async def handle_copilot_turn(
    session: AsyncSession,
    changeset_id: uuid.UUID,
    user_message: str,
    focus_item_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Process one Human-Agent Co-Curation Q&A turn with live probing and Draft patching."""
    cs = await session.get(Changeset, changeset_id)
    if cs is None:
        raise ValueError(f"Changeset not found: {changeset_id}")

    items = list(
        (
            await session.scalars(
                select(ChangesetItem)
                .where(ChangesetItem.changeset_id == changeset_id)
                .order_by(ChangesetItem.created_at.asc())
            )
        ).all()
    )
    items_by_id = {i.id: i for i in items}

    # Resolve focus item: explicit id > entity name mentioned in message > next pending P0/P1 item
    focus_item = items_by_id.get(focus_item_id) if focus_item_id else None
    if focus_item is None:
        low_msg = user_message.lower()
        for it in items:
            title = _item_display_title(it).lower()
            if title and title in low_msg:
                focus_item = it
                break
    if focus_item is None:
        focus_item = next(
            (i for i in items if i.decision_status == DecisionStatus.PENDING and i.triage_bucket == TriageBucket.P0_CONFLICT),
            next((i for i in items if i.decision_status == DecisionStatus.PENDING), items[0] if items else None),
        )

    # Persist user message
    user_msg_row = CurationMessage(
        namespace_id=cs.namespace_id,
        changeset_id=cs.id,
        focus_item_id=focus_item.id if focus_item else None,
        role="user",
        content=user_message,
    )
    session.add(user_msg_row)
    await session.flush()

    applied_patches: list[dict[str, Any]] = []
    probe_results = await _run_live_probes(session, cs.namespace_id, user_message, focus_item)

    # --- Conversational Draft Mutations ---
    if _BATCH_P2_RE.search(user_message):
        batch_count = 0
        for it in items:
            if it.triage_bucket == TriageBucket.P2_BATCH and it.decision_status == DecisionStatus.PENDING:
                it.decision_status = DecisionStatus.APPROVED
                dossier = dict(it.decision_dossier)
                dossier["human_pinned"] = True
                dossier["human_rationale"] = "批量确认高置信度 P2 映射"
                it.decision_dossier = dossier
                batch_count += 1
        applied_patches.append(
            {
                "action": "batch_approve_p2",
                "count": batch_count,
                "summary": f"已批量确认 {batch_count} 项 P2 高置信度映射（已标记 human_pinned）",
            }
        )
    elif focus_item is not None:
        # Check rename / authoritative resolution / approve / reject instructions
        rename_m = _RENAME_RE.search(user_message)
        wants_code_auth = "以代码为准" in user_message or "code wins" in user_message.lower()
        wants_doc_auth = "以文档为准" in user_message or "doc wins" in user_message.lower()
        wants_reject = bool(_REJECT_RE.search(user_message))
        wants_approve = bool(_APPROVE_RE.search(user_message)) or wants_code_auth or wants_doc_auth or bool(rename_m)

        if wants_reject:
            focus_item.decision_status = DecisionStatus.REJECTED
            dossier = dict(focus_item.decision_dossier)
            dossier["human_rationale"] = user_message
            dossier["human_pinned"] = True
            focus_item.decision_dossier = dossier
            applied_patches.append(
                {
                    "item_id": str(focus_item.id),
                    "action": "reject",
                    "entity": _item_display_title(focus_item),
                    "summary": f"已拒绝提案 `{_item_display_title(focus_item)}`",
                }
            )
            if focus_item.entity_kind == "conflict" and focus_item.entity_id:
                conf = await session.get(CrossSourceConflict, focus_item.entity_id)
                if conf:
                    conf.resolution_status = ConflictResolutionStatus.DISMISSED
                    conf.resolution_note = user_message

        elif wants_approve:
            payload = dict(focus_item.payload_json)
            dossier = dict(focus_item.decision_dossier)
            is_amended = False

            if rename_m:
                new_name = rename_m.group(1)
                old_name = payload.get("name", "")
                payload["name"] = new_name
                payload["display_name"] = new_name
                is_amended = True
                applied_patches.append(
                    {
                        "item_id": str(focus_item.id),
                        "action": "rename",
                        "before": old_name,
                        "after": new_name,
                        "summary": f"已将 `{old_name}` 修订为 `{new_name}`",
                    }
                )

            if wants_code_auth or wants_doc_auth:
                authority = "code" if wants_code_auth else "document"
                payload["authoritative_source"] = authority
                payload["resolution_note"] = user_message
                is_amended = True
                if focus_item.entity_kind == "conflict" and focus_item.entity_id:
                    conf = await session.get(CrossSourceConflict, focus_item.entity_id)
                    if conf:
                        conf.resolution_status = ConflictResolutionStatus.RESOLVED
                        conf.resolution_note = f"[{authority}] {user_message}"
                applied_patches.append(
                    {
                        "item_id": str(focus_item.id),
                        "action": "resolve_conflict",
                        "authority": authority,
                        "summary": f"已裁决跨源冲突 `{_item_display_title(focus_item)}`：以{'代码' if authority == 'code' else '业务文档'}为权威口径",
                    }
                )
            elif focus_item.entity_kind == "conflict" and focus_item.entity_id:
                conf = await session.get(CrossSourceConflict, focus_item.entity_id)
                if conf:
                    conf.resolution_status = ConflictResolutionStatus.RESOLVED
                    conf.resolution_note = user_message

            focus_item.payload_json = payload
            focus_item.decision_status = DecisionStatus.AMENDED if is_amended else DecisionStatus.APPROVED
            dossier["human_rationale"] = user_message
            dossier["human_pinned"] = True
            focus_item.decision_dossier = dossier

            if not applied_patches:
                applied_patches.append(
                    {
                        "item_id": str(focus_item.id),
                        "action": "approve",
                        "entity": _item_display_title(focus_item),
                        "summary": f"已确认通过 `{_item_display_title(focus_item)}` 并锁定 human_pinned",
                    }
                )

    # --- Compose Grounded Assistant Reply ---
    evidences_for_reply: list[dict[str, Any]] = []
    if focus_item is not None:
        evidences_for_reply.extend(focus_item.decision_dossier.get("evidences") or [])
    for pr in probe_results:
        evidences_for_reply.append(
            {
                "type": "live_probe",
                "ref": pr.get("source_anchor") or pr.get("source", ""),
                "summary": pr.get("summary", ""),
            }
        )

    reply_parts: list[str] = []
    if applied_patches:
        reply_parts.append("已根据你的决策实时更新 Draft Changeset：")
        for patch in applied_patches:
            reply_parts.append(f"- ✅ {patch['summary']}")
        remaining_p0 = sum(
            1 for i in items if i.triage_bucket == TriageBucket.P0_CONFLICT and i.decision_status == DecisionStatus.PENDING
        )
        remaining_all = sum(1 for i in items if i.decision_status == DecisionStatus.PENDING)
        reply_parts.append(f"\n当前剩余待确认项：{remaining_all} 项（其中 P0 冲突 {remaining_p0} 项）。")
    else:
        # Try LLM grounded synthesis if configured, otherwise crisp deterministic dossier synthesis
        llm = get_llm_client()
        llm_answer: str | None = None
        if llm.is_configured and focus_item is not None:
            llm_answer = await llm.chat_text(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are onto-pulse's Curation Co-pilot helping a domain expert review an ontology proposal. "
                            "Answer strictly based on the provided DecisionDossier and live probe results. Cite source anchors explicitly."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Focused Item: {_item_display_title(focus_item)} ({focus_item.entity_kind})\n"
                            f"DecisionDossier: {focus_item.decision_dossier}\n"
                            f"Live Probe Results: {probe_results}\n"
                            f"User Question: {user_message}"
                        ),
                    },
                ]
            )

        if llm_answer:
            reply_parts.append(llm_answer)
        elif focus_item is not None:
            d = focus_item.decision_dossier
            reply_parts.append(f"### 关于 `{_item_display_title(focus_item)}` 的挖掘依据")
            reply_parts.append(f"**建模 rationale**（置信度 {int(float(d.get('confidence', 0.8)) * 100)}%）：{d.get('rationale', '')}")
            if d.get("evidences"):
                reply_parts.append("\n**跨源硬证据锚点**：")
                for ev in d["evidences"]:
                    reply_parts.append(f"- `[{ev.get('type')}]` `{ev.get('ref')}` — {ev.get('summary')}")
            if d.get("alternatives_rejected"):
                reply_parts.append("\n**曾评估但放弃的备选方案**：")
                for alt in d["alternatives_rejected"]:
                    reply_parts.append(f"- 放弃「{alt.get('option')}」：{alt.get('reason')}")
            if d.get("open_questions"):
                reply_parts.append("\n**需要你拍板的待确认问题**：")
                for oq in d["open_questions"]:
                    reply_parts.append(f"- ❓ {oq}")
        else:
            reply_parts.append("当前 Changeset 下暂无待审阅条目。")

        if probe_results:
            reply_parts.append("\n**现场只读探查实证（Live Probe）**：")
            for pr in probe_results:
                reply_parts.append(f"- 🔍 [{pr['source']} / {pr['action']}] {pr['summary']} -> `{pr['data']}`")

    reply_text = "\n".join(reply_parts)
    assistant_row = CurationMessage(
        namespace_id=cs.namespace_id,
        changeset_id=cs.id,
        focus_item_id=focus_item.id if focus_item else None,
        role="assistant",
        content=reply_text,
        evidences_json=evidences_for_reply,
        probe_results_json=probe_results,
        applied_patches_json=applied_patches,
    )
    session.add(assistant_row)
    await session.flush()

    agenda = await build_review_agenda(session, changeset_id)
    return {
        "message_id": str(assistant_row.id),
        "role": "assistant",
        "content": reply_text,
        "focus_item_id": str(focus_item.id) if focus_item else None,
        "evidences": evidences_for_reply,
        "probe_results": probe_results,
        "applied_patches": applied_patches,
        "agenda": agenda,
    }
