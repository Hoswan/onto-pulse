"""Mining enrichment for whole-document Playbooks and per-concept Wikis.

Covers:
1. Whole-document Playbook extraction from procedural Runbook / Playbook / SOP documents (never chunked for consumption).
2. Concept Wiki extraction from business documents (including splitting multi-concept master docs with exact section anchors).
3. Auto-synthesizing human- & Agent-readable Concept Wikis when no business document exists yet (for Objects, Relations,
   Query Operators, Governed Metrics, and Actions).
4. Reverse-association & incremental upgrade on re-mining: when new docs arrive later, automatically upgrades
   non-pinned `synthesized` Wikis to `extracted` (or raises a P0 conflict if `human_pinned=True`).
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import (
    AssetKind,
    ConflictSeverity,
    ConflictType,
    DocBindingRole,
    DocKind,
    DocOrigin,
    LifecycleStatus,
    TriageBucket,
)
from ontopulse.models.orm import (
    DocumentChunk,
    GovernedMetric,
    KnowledgeDoc,
    OntologyAction,
    OntologyClass,
    OntologyQueryOperator,
    OntologyRelation,
    PhysicalAsset,
)
from ontopulse.retrieval.playbooks import doc_content_hash, slugify_doc_name

_PLAYBOOK_KEYWORDS = (
    "playbook",
    "runbook",
    "sop",
    "troubleshooting",
    "incident",
    "排障",
    "排查",
    "处置",
    "应急",
    "手册",
    "预案",
    "操作流程",
    "核查流程",
)
_STEP_LINE_RE = re.compile(r"^(?:(?:#{1,4}\s*)?(?:步骤|step)\s*\d+|\d+[.)、]\s+)(.+)$", re.IGNORECASE)


def _is_playbook_document(doc_name: str, full_text: str, headings: list[str]) -> bool:
    hay = f"{doc_name} {' '.join(headings)} {full_text[:600]}".lower()
    if any(kw in hay for kw in _PLAYBOOK_KEYWORDS):
        return True
    step_hits = sum(1 for ln in full_text.splitlines() if _STEP_LINE_RE.match(ln.strip()))
    return step_hits >= 3


def _extract_steps_from_markdown(full_text: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    for ln in full_text.splitlines():
        s = ln.strip()
        m = _STEP_LINE_RE.match(s)
        if m:
            steps.append(
                {
                    "step": len(steps) + 1,
                    "title": m.group(1).strip()[:160],
                    "guidance": s,
                    "command_hint": "",
                }
            )
    return steps[:12]


def _extract_triggers_from_doc(title: str, headings: list[str], full_text: str) -> list[str]:
    triggers: list[str] = []
    if title.strip():
        triggers.append(title.strip())
    for h in headings:
        leaf = h.split(">")[-1].strip()
        if leaf and leaf.lower() != "root" and leaf not in triggers:
            triggers.append(leaf)
    for ln in full_text.splitlines():
        s = ln.strip().lstrip("-* ")
        if any(k in s for k in ("适用场景", "触发条件", "当出现", "告警", "超时", "故障", "赔付", "核查")):
            cleaned = re.sub(r"^[^：:]{1,12}[：:]\s*", "", s).strip()
            if 4 <= len(cleaned) <= 120 and cleaned not in triggers:
                triggers.append(cleaned)
    return triggers[:6]


def _chunk_matches_concept(
    chunk: DocumentChunk,
    *,
    names: list[str],
    prop_names: list[str] | None = None,
) -> bool:
    text_low = f"{chunk.heading_path}\n{chunk.content}".lower()
    for n in names:
        clean = str(n or "").strip().lower()
        if len(clean) >= 2 and clean in text_low:
            return True
    # Also match snake_case version of CamelCase class names (e.g. ServiceApp -> service_app)
    for n in names:
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", str(n or "")).lower()
        if len(snake) >= 4 and snake in text_low:
            return True
    if prop_names:
        hits = sum(1 for p in prop_names if len(p) >= 4 and p.lower() in text_low)
        if hits >= 2:
            return True
    return False


def _render_wiki_markdown(
    *,
    target_kind: str,
    name: str,
    display_name: str,
    description: str,
    origin: str,
    details_lines: list[str],
    doc_excerpts: list[tuple[str, str, str]],
    usage_commands: list[str],
    anchors: list[str],
    lang: str = "zh",
) -> str:
    is_en = lang == "en"
    kind_label = (
        {
            "object": "Business Object",
            "relation": "Relation",
            "operator": "Read-Only Query Operator",
            "metric": "Governed Metric",
            "action": "Controlled Write Action",
        }
        if is_en
        else {
            "object": "业务对象",
            "relation": "对象关系",
            "operator": "只读查询算子",
            "metric": "治理指标",
            "action": "受控写动作",
        }
    ).get(target_kind, target_kind)
    heading = (
        f"{display_name} ({name})"
        if is_en and display_name and display_name != name
        else f"{display_name}（{name}）"
        if display_name and display_name != name
        else name
    )
    if is_en:
        lines = [
            f"# {heading} · {kind_label} Wiki",
            "",
            (
                "> Source: Grounded in business documentation (`extracted`) for both human review and on-demand Agent consumption."
                if origin == DocOrigin.EXTRACTED
                else "> Source: Auto-synthesized from schema, observed samples, and code (`synthesized`). Adding business documents and re-mining will automatically reverse-associate and upgrade this Wiki."
            ),
            "",
            "## 1. Definition & Purpose",
            description.strip() or f"`{name}` is a published {kind_label.lower()} in this workspace.",
        ]
        if details_lines:
            lines.extend(["", "## 2. Structure, Semantics & Constraints", *details_lines])
        if doc_excerpts:
            lines.extend(["", "## 3. Authoritative Documentation Excerpts"])
            for h_path, anchor, body in doc_excerpts[:4]:
                sec_title = h_path.split(">")[-1].strip() if h_path and h_path != "root" else "Document Excerpt"
                lines.append(f"### {sec_title} (`{anchor}`)")
                lines.append(body.strip())
                lines.append("")
        if usage_commands:
            lines.extend(["", "## 4. Common Agent Queries & Operations", "```bash", *usage_commands, "```"])
        if anchors:
            lines.extend(["", "## 5. Evidence & Provenance", *[f"- `{a}`" for a in anchors[:8]]])
        return "\n".join(lines).strip()

    lines = [
        f"# {heading} · {kind_label}说明",
        "",
        (
            "> 来源：已关联业务文档权威口径（`extracted`），供业务人员阅读与 Agent 按需查阅。"
            if origin == DocOrigin.EXTRACTED
            else "> 来源：当前缺少业务文档，由挖掘流程综合底层结构、样本与代码自动生成（`synthesized`）。后续接入业务文档重新挖掘将自动反向关联升级。"
        ),
        "",
        "## 1. 业务定位与定义",
        description.strip() or f"`{name}` 是当前业务域中的{kind_label}。",
    ]
    if details_lines:
        lines.extend(["", "## 2. 结构、口径与约束", *details_lines])
    if doc_excerpts:
        lines.extend(["", "## 3. 业务文档权威说明"])
        for h_path, anchor, body in doc_excerpts[:4]:
            sec_title = h_path.split(">")[-1].strip() if h_path and h_path != "root" else "文档正文"
            lines.append(f"### {sec_title} (`{anchor}`)")
            lines.append(body.strip())
            lines.append("")
    if usage_commands:
        lines.extend(["", "## 4. Agent 常用查法与操作", "```bash", *usage_commands, "```"])
    if anchors:
        lines.extend(["", "## 5. 证据与参考来源", *[f"- `{a}`" for a in anchors[:8]]])
    return "\n".join(lines).strip()


async def enrich_mining_with_playbooks_and_wikis(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    assets: list[PhysicalAsset],
    chunks: list[DocumentChunk],
    bundle: Any,
) -> dict[str, int]:
    """Enrich a MinedBundle with whole-doc Playbooks and per-concept Wikis (with reverse-association upgrades)."""
    from ontopulse.core.i18n import normalize_lang
    from ontopulse.mining.agents import (
        DecisionDossier,
        EvidenceAnchor,
        MinedConflict,
        MinedProposal,
    )
    from ontopulse.models.orm import Namespace

    ns_row = await session.get(Namespace, namespace_id)
    ws_lang = normalize_lang(ns_row.language if ns_row else None, default="zh")

    # Load existing published KnowledgeDocs so we can detect upgrades vs human-pinned conflicts
    existing_docs = list(
        (
            await session.scalars(
                select(KnowledgeDoc)
                .where(KnowledgeDoc.namespace_id == namespace_id)
                .options(selectinload(KnowledgeDoc.bindings))
            )
        ).all()
    )
    existing_by_slug: dict[str, KnowledgeDoc] = {d.slug: d for d in existing_docs}
    existing_wiki_by_target: dict[tuple[str, str], KnowledgeDoc] = {}
    for d in existing_docs:
        if d.kind != DocKind.WIKI:
            continue
        for b in d.bindings or []:
            key = (b.target_kind.lower(), b.target_name.lower())
            if key not in existing_wiki_by_target or b.binding_role == DocBindingRole.PRIMARY_WIKI:
                existing_wiki_by_target[key] = d

    # Collect all concepts (newly mined in bundle + already published in NON-BUILTIN domain ontologies)
    concepts: dict[tuple[str, str], dict[str, Any]] = {}

    from ontopulse.models.orm import Ontology

    domain_onto_ids = list(
        (
            await session.scalars(
                select(Ontology.id).where(
                    Ontology.namespace_id == namespace_id,
                    Ontology.kind != "builtin",
                )
            )
        ).all()
    )

    # 1) Already published concepts in non-builtin domain ontologies
    pub_classes = (
        list(
            (
                await session.scalars(
                    select(OntologyClass)
                    .where(
                        OntologyClass.namespace_id == namespace_id,
                        OntologyClass.ontology_id.in_(domain_onto_ids),
                        OntologyClass.status == LifecycleStatus.PUBLISHED,
                    )
                    .options(selectinload(OntologyClass.properties))
                )
            ).all()
        )
        if domain_onto_ids
        else []
    )
    cls_id_to_name = {c.id: c.name for c in pub_classes}
    for c in pub_classes:
        if c.iri.startswith("https://ontopulse.dev/builtin/"):
            continue
        prop_lines = [
            f"- `{pr.name}` ({pr.xsd_type})"
            + (
                f"：枚举 `{', '.join(str(v) for v in (list(pr.enum_values.keys()) if isinstance(pr.enum_values, dict) else pr.enum_values)[:8])}`"
                if pr.enum_values
                else ""
            )
            for pr in (c.properties or [])[:12]
        ]
        concepts[("object", c.name)] = {
            "target_kind": "object",
            "name": c.name,
            "display_name": c.display_name or c.name,
            "description": c.description or "",
            "domain_tag": c.domain_tag or "general",
            "match_names": [c.name, c.display_name or "", *(c.aliases or [])],
            "prop_names": [pr.name for pr in (c.properties or [])],
            "details_lines": [
                *(
                    [f"- 主标识字段：`{c.identifier_field}`"]
                    if c.identifier_field
                    else []
                ),
                *prop_lines,
            ],
            "usage_commands": [
                f"ontopulse schema show {c.name}",
                f"ontopulse query instance {c.name} --limit 10",
            ],
            "anchors": [],
        }

    pub_rels = (
        list(
            (
                await session.scalars(
                    select(OntologyRelation).where(
                        OntologyRelation.namespace_id == namespace_id,
                        OntologyRelation.ontology_id.in_(domain_onto_ids),
                        OntologyRelation.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        if domain_onto_ids
        else []
    )
    for r in pub_rels:
        src_n = cls_id_to_name.get(r.source_class_id, "")
        dst_n = cls_id_to_name.get(r.target_class_id, "")
        if not src_n or not dst_n:
            continue
        concepts[("relation", r.name)] = {
            "target_kind": "relation",
            "name": r.name,
            "display_name": r.name,
            "description": r.description or f"连接 `{src_n}` 与 `{dst_n}` 的关联关系。",
            "domain_tag": "general",
            "match_names": [r.name, *(r.aliases or [])],
            "prop_names": [src_n, dst_n],
            "details_lines": [
                f"- 方向与基数：`{src_n}` -> `{dst_n}`（`{r.cardinality}`）",
                *(
                    [f"- 关联提示：`{r.join_hint}`"]
                    if r.join_hint
                    else []
                ),
            ],
            "usage_commands": [
                f"ontopulse query relation {src_n} {r.name} --id <{src_n}_id>",
            ],
            "anchors": [],
        }

    pub_ops = (
        list(
            (
                await session.scalars(
                    select(OntologyQueryOperator).where(
                        OntologyQueryOperator.namespace_id == namespace_id,
                        OntologyQueryOperator.ontology_id.in_(domain_onto_ids),
                        OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        if domain_onto_ids
        else []
    )
    for op in pub_ops:
        bound_n = cls_id_to_name.get(op.bound_class_id) if op.bound_class_id else None
        qname = f"{bound_n}.{op.name}" if bound_n else op.name
        qc = dict(op.query_contract_json or {})
        req_in = qc.get("required_inputs") or []
        concepts[("operator", qname)] = {
            "target_kind": "operator",
            "name": qname,
            "display_name": op.display_name or qname,
            "description": op.description or f"只读查询算子 `{qname}`。",
            "domain_tag": op.domain_tag or "general",
            "match_names": [qname, op.name, op.display_name or "", *(op.aliases or [])],
            "prop_names": list((op.input_schema_json or {}).get("properties", {}).keys()),
            "details_lines": [
                f"- 绑定协议：`{op.binding_kind}`" + (f" · 挂载对象：`{bound_n}`" if bound_n else ""),
                *(
                    [f"- 必填入参：{', '.join(f'`{x}`' for x in req_in)}"]
                    if req_in
                    else []
                ),
            ],
            "usage_commands": [
                f"ontopulse schema operator {qname}",
                f"ontopulse query operator {qname} " + " ".join(f"--{x} <{x}>" for x in req_in[:3]),
            ],
            "anchors": [],
        }

    pub_metrics = (
        list(
            (
                await session.scalars(
                    select(GovernedMetric).where(
                        GovernedMetric.namespace_id == namespace_id,
                        GovernedMetric.ontology_id.in_(domain_onto_ids),
                        GovernedMetric.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        if domain_onto_ids
        else []
    )
    for m in pub_metrics:
        concepts[("metric", m.name)] = {
            "target_kind": "metric",
            "name": m.name,
            "display_name": m.name,
            "description": m.description or f"治理指标 `{m.name}`。",
            "domain_tag": "finance",
            "match_names": [m.name, *(str(s) for s in (m.synonyms or []))],
            "prop_names": [],
            "details_lines": [
                f"- 计量单位：`{m.unit or '默认'}` · 时间粒度：`{m.time_grain or '无'}`",
                f"- 权威 SQL 口径：`{m.sql_expression[:260]}`",
            ],
            "usage_commands": [
                f"ontopulse query metric {m.name}",
            ],
            "anchors": [],
        }

    pub_actions = (
        list(
            (
                await session.scalars(
                    select(OntologyAction).where(
                        OntologyAction.namespace_id == namespace_id,
                        OntologyAction.ontology_id.in_(domain_onto_ids),
                        OntologyAction.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        if domain_onto_ids
        else []
    )
    for a in pub_actions:
        risk_lv = (a.policy_json or {}).get("risk_level", 1)
        concepts[("action", a.name)] = {
            "target_kind": "action",
            "name": a.name,
            "display_name": a.display_name or a.name,
            "description": a.description or f"受控写动作 `{a.name}`。",
            "domain_tag": "operations",
            "match_names": [a.name, a.display_name or ""],
            "prop_names": list((a.input_schema_json or {}).get("properties", {}).keys()),
            "details_lines": [
                f"- 风险等级：Level {risk_lv}（提交前必须先执行 `exec plan` 护栏预检）",
            ],
            "usage_commands": [
                f"ontopulse schema action {a.name}",
                f"ontopulse exec plan {a.name} ...",
            ],
            "anchors": [],
        }

    # Index physical column sample / top values so auto-synthesized Wikis surface real observed values
    col_samples_by_asset_id: dict[str, list[str]] = {}
    for a in assets:
        if a.kind != AssetKind.COLUMN or not a.is_active:
            continue
        st = dict(a.stats_json or {})
        raw_vals = st.get("top_values") or st.get("distinct_values") or st.get("sample_values") or []
        vals: list[str] = []
        if isinstance(raw_vals, dict):
            vals = [str(k) for k in list(raw_vals.keys())[:8]]
        elif isinstance(raw_vals, list):
            for rv in raw_vals[:8]:
                if isinstance(rv, dict) and "value" in rv:
                    vals.append(str(rv["value"]))
                elif isinstance(rv, (list, tuple)) and rv:
                    vals.append(str(rv[0]))
                elif rv is not None:
                    vals.append(str(rv))
        if vals:
            col_samples_by_asset_id[str(a.id)] = vals

    # 2) Overlay newly mined proposals in current bundle
    for prop in list(bundle.proposals):
        p = dict(prop.payload or {})
        ev_anchors = [e.ref for e in (prop.dossier.evidences or []) if getattr(e, "ref", None)]
        if prop.entity_kind == "class":
            cname = str(p.get("name") or "")
            if not cname:
                continue
            props_list = [pr for pr in (p.get("properties") or []) if isinstance(pr, dict)]
            prop_lines: list[str] = []
            for pr in props_list[:12]:
                ev_map = pr.get("enum_values")
                enum_list = (
                    list(ev_map.keys())
                    if isinstance(ev_map, dict)
                    else list(ev_map)
                    if isinstance(ev_map, list)
                    else []
                )
                sample_list = col_samples_by_asset_id.get(str(pr.get("asset_id") or ""), [])
                vals_note = ""
                if enum_list:
                    vals_note = f"：枚举 `{', '.join(str(v) for v in enum_list[:8])}`"
                elif sample_list:
                    vals_note = f"：实测值 `{', '.join(sample_list[:6])}`"
                prop_lines.append(
                    f"- `{pr.get('name')}` ({pr.get('xsd_type') or pr.get('data_type', 'xsd:string')}){vals_note}"
                )
            concepts[("object", cname)] = {
                "target_kind": "object",
                "name": cname,
                "display_name": str(p.get("display_name") or cname),
                "description": str(p.get("description") or ""),
                "domain_tag": prop.domain_tag or "general",
                "match_names": [
                    cname,
                    str(p.get("display_name") or ""),
                    *(str(s) for s in (p.get("synonyms") or [])),
                    *(str(a) for a in (p.get("aliases") or [])),
                ],
                "prop_names": [str(pr.get("name") or "") for pr in props_list],
                "details_lines": [
                    *(
                        [f"- 主标识字段：`{p['identifier_field']}`"]
                        if p.get("identifier_field")
                        else []
                    ),
                    *prop_lines,
                ],
                "usage_commands": [
                    f"ontopulse schema show {cname}",
                    f"ontopulse query object {cname} --limit 10",
                ],
                "anchors": ev_anchors,
            }
        elif prop.entity_kind == "relation":
            rname = str(p.get("name") or "")
            src_n = str(p.get("source_class_name") or "")
            dst_n = str(p.get("target_class_name") or "")
            if not rname:
                continue
            concepts[("relation", rname)] = {
                "target_kind": "relation",
                "name": rname,
                "display_name": rname,
                "description": str(p.get("description") or f"连接 `{src_n}` 与 `{dst_n}` 的关系。"),
                "domain_tag": prop.domain_tag or "general",
                "match_names": [rname, *(str(a) for a in (p.get("aliases") or []))],
                "prop_names": [src_n, dst_n],
                "details_lines": [
                    f"- 方向与基数：`{src_n}` -> `{dst_n}`（`{p.get('cardinality', 'N:1')}`）",
                    *(
                        [f"- 关联提示：`{p['join_hint']}`"]
                        if p.get("join_hint")
                        else []
                    ),
                ],
                "usage_commands": [
                    f"ontopulse query relation {src_n or '<Object>'} {rname} --id <id>",
                ],
                "anchors": ev_anchors,
            }
        elif prop.entity_kind == "operator":
            op_name = str(p.get("name") or "")
            bound_n = str(p.get("bound_class_name") or "").strip()
            qname = f"{bound_n}.{op_name}" if bound_n else op_name
            qc = dict(p.get("query_contract_json") or p.get("query_contract") or {})
            req_in = qc.get("required_inputs") or []
            concepts[("operator", qname)] = {
                "target_kind": "operator",
                "name": qname,
                "display_name": str(p.get("display_name") or qname),
                "description": str(p.get("description") or f"只读查询算子 `{qname}`。"),
                "domain_tag": prop.domain_tag or "general",
                "match_names": [qname, op_name, str(p.get("display_name") or "")],
                "prop_names": list((p.get("input_schema_json") or {}).get("properties", {}).keys()),
                "details_lines": [
                    f"- 绑定协议：`{p.get('binding_kind', 'rest_api')}`"
                    + (f" · 挂载对象：`{bound_n}`" if bound_n else ""),
                    *(
                        [f"- 必填入参：{', '.join(f'`{x}`' for x in req_in)}"]
                        if req_in
                        else []
                    ),
                ],
                "usage_commands": [
                    f"ontopulse schema operator {qname}",
                    f"ontopulse query operator {qname} " + " ".join(f"--{x} <{x}>" for x in req_in[:3]),
                ],
                "anchors": ev_anchors,
            }
        elif prop.entity_kind == "metric":
            mname = str(p.get("name") or "")
            if not mname:
                continue
            concepts[("metric", mname)] = {
                "target_kind": "metric",
                "name": mname,
                "display_name": str(p.get("display_name") or mname),
                "description": str(p.get("description") or f"治理指标 `{mname}`。"),
                "domain_tag": prop.domain_tag or "finance",
                "match_names": [mname, str(p.get("display_name") or ""), *(str(s) for s in (p.get("synonyms") or []))],
                "prop_names": [],
                "details_lines": [
                    f"- 计量单位：`{p.get('unit') or '默认'}` · 时间粒度：`{p.get('time_grain') or '无'}`",
                    f"- 权威 SQL 口径：`{str(p.get('sql_expression') or '')[:260]}`",
                ],
                "usage_commands": [f"ontopulse query metric {mname}"],
                "anchors": ev_anchors,
            }

    # Group DocumentChunks by document PhysicalAsset to reconstruct full documents
    doc_assets = {
        a.id: a
        for a in assets
        if a.kind == AssetKind.DOCUMENT and a.is_active
    }
    chunks_by_asset: dict[uuid.UUID, list[DocumentChunk]] = {}
    for ch in sorted(chunks, key=lambda c: (str(c.asset_id), c.chunk_index)):
        chunks_by_asset.setdefault(ch.asset_id, []).append(ch)

    playbooks_proposed = 0
    wikis_proposed = 0
    wikis_upgraded = 0

    # A) Extract whole-document Playbooks from procedural Runbook / Playbook documents
    for aid, asset in doc_assets.items():
        asset_chunks = chunks_by_asset.get(aid) or []
        if not asset_chunks:
            continue
        full_parts: list[str] = []
        headings: list[str] = []
        for ch in asset_chunks:
            if ch.heading_path and ch.heading_path != "root":
                headings.append(ch.heading_path)
                leaf = ch.heading_path.split(">")[-1].strip()
                if not ch.content.lstrip().startswith("#"):
                    full_parts.append(f"## {leaf}\n\n{ch.content}")
                else:
                    full_parts.append(ch.content)
            else:
                full_parts.append(ch.content)
        full_md = "\n\n".join(full_parts).strip()
        if not _is_playbook_document(asset.name, full_md, headings):
            continue

        title = (
            headings[0].split(">")[0].strip()
            if headings
            else asset.name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
        )
        pb_slug = slugify_doc_name(f"pb-{asset.name.rsplit('.', 1)[0]}", prefix="playbook")
        steps = _extract_steps_from_markdown(full_md)
        triggers = _extract_triggers_from_doc(title, headings, full_md)
        summary = f"从文档 `{asset.name}` 整篇提取的场景手册（共 {len(steps)} 个操作步骤，保留完整上下文）。"
        pb_hash = doc_content_hash(full_md, title=title, summary=summary)

        # Infer concept bindings mentioned inside the Playbook
        pb_bindings: list[dict[str, str]] = []
        full_low = full_md.lower()
        for (tk, cname), info in concepts.items():
            if any(
                len(str(n).strip()) >= 3 and str(n).strip().lower() in full_low
                for n in info["match_names"]
            ):
                pb_bindings.append(
                    {
                        "target_kind": tk,
                        "target_name": cname,
                        "binding_role": DocBindingRole.PLAYBOOK_USES.value,
                    }
                )

        prior_pb = existing_by_slug.get(pb_slug)
        if prior_pb is not None and prior_pb.content_hash == pb_hash:
            continue
        if prior_pb is not None and prior_pb.human_pinned:
            bundle.conflicts.append(
                MinedConflict(
                    title=f"场景手册冲突：{title}",
                    conflict_type=ConflictType.DEFINITION_CONFLICT,
                    severity=ConflictSeverity.HIGH,
                    description=(
                        f"源文档 `{asset.name}` 内容已更新，但场景手册 `{pb_slug}` 已被人工锁定（human_pinned），"
                        "请人工确认是否将最新文档合入场景手册。"
                    ),
                    involved_refs=[
                        {"source": "doc", "ref": asset.source_anchor},
                        {"source": "playbook", "ref": pb_slug},
                    ],
                    domain_tag="playbook",
                    open_question=f"源文档 `{asset.name}` 已更新，是否覆盖已人工锁定的场景手册 `{pb_slug}`？",
                    evidences=[
                        EvidenceAnchor(
                            type="doc_quote",
                            ref=asset.source_anchor,
                            summary=f"更新后的源文档 `{asset.name}` 与人工锁定的 `{pb_slug}` 存在差异",
                        )
                    ],
                )
            )
            continue

        op_type = "update" if prior_pb is not None else "create"
        bundle.proposals.append(
            MinedProposal(
                operation=op_type,
                entity_kind="playbook",
                domain_tag="playbook",
                triage_bucket=TriageBucket.P1_CORE,
                payload={
                    "name": title,
                    "slug": pb_slug,
                    "title": title,
                    "summary": summary,
                    "origin": DocOrigin.EXTRACTED.value,
                    "when_to_use": f"当场景涉及「{title}」或匹配触发词（{'、'.join(triggers[:3])}）时，请完整阅读本手册后再执行操作。",
                    "triggers": triggers,
                    "steps": steps,
                    "bindings": pb_bindings,
                    "source_asset_id": str(asset.id),
                    "source_anchors": [asset.source_anchor],
                    "content_markdown": full_md,
                },
                dossier=DecisionDossier(
                    rationale=(
                        f"识别到流程/排障类文档 `{asset.name}`，已整篇提取为场景手册（Playbook，绝不切块截断），"
                        f"并自动关联 {len(pb_bindings)} 个本体元素。"
                    ),
                    confidence=0.9,
                    evidences=[
                        EvidenceAnchor(
                            type="doc_quote",
                            ref=asset.source_anchor,
                            summary=f"整篇流程手册《{title}》（{len(full_md)} 字符，{len(steps)} 步）",
                        )
                    ],
                ),
            )
        )
        playbooks_proposed += 1

    # B) Per-concept Wiki extraction, auto-synthesis, and reverse-association upgrade
    for (tk, cname), info in concepts.items():
        matched_chunks = [
            ch
            for ch in chunks
            if _chunk_matches_concept(
                ch, names=info["match_names"], prop_names=info.get("prop_names")
            )
        ]
        doc_excerpts = [
            (ch.heading_path, ch.source_anchor, ch.content) for ch in matched_chunks[:4]
        ]
        doc_anchors = list(dict.fromkeys([*info["anchors"], *(ch.source_anchor for ch in matched_chunks[:4])]))
        origin = DocOrigin.EXTRACTED.value if matched_chunks else DocOrigin.SYNTHESIZED.value

        prior_wiki = existing_wiki_by_target.get((tk.lower(), cname.lower()))
        wiki_slug = (
            prior_wiki.slug
            if prior_wiki is not None
            else slugify_doc_name(f"wiki-{tk}-{cname}", prefix="wiki")
        )
        display_name = info["display_name"]
        title = (
            f"{display_name}（{cname}）概念说明"
            if display_name and display_name != cname
            else f"{cname} 概念说明"
        )
        summary = (
            f"{info['description'][:140]}（已关联 {len(matched_chunks)} 处业务文档口径）"
            if matched_chunks
            else f"{(info['description'] or f'{cname} 概念说明')[:140]}（自动合成，可补充文档更新）"
        )
        content_md = _render_wiki_markdown(
            target_kind=tk,
            name=cname,
            display_name=display_name,
            description=info["description"],
            origin=origin,
            details_lines=info["details_lines"],
            doc_excerpts=doc_excerpts,
            usage_commands=info["usage_commands"],
            anchors=doc_anchors,
            lang=ws_lang,
        )
        new_hash = doc_content_hash(content_md, title=title, summary=summary)

        # Reverse-association & incremental update rules
        if prior_wiki is not None:
            if prior_wiki.content_hash == new_hash:
                continue
            if origin == DocOrigin.SYNTHESIZED and prior_wiki.origin in (
                DocOrigin.EXTRACTED,
                DocOrigin.MANUAL,
            ):
                # Never downgrade an extracted/manual Wiki back to synthesized
                continue
            if prior_wiki.human_pinned and origin == DocOrigin.EXTRACTED:
                bundle.conflicts.append(
                    MinedConflict(
                        title=f"概念 Wiki 口径冲突：{cname}",
                        conflict_type=ConflictType.DEFINITION_CONFLICT,
                        severity=ConflictSeverity.HIGH,
                        description=(
                            f"新接入的业务文档包含与 `{cname}` 相关的口径说明（{', '.join(doc_anchors[:2])}），"
                            f"但当前概念 Wiki `{prior_wiki.slug}` 已被人工锁定（human_pinned），请人工裁决是否更新。"
                        ),
                        involved_refs=[
                            *[{"source": "doc", "ref": a} for a in doc_anchors[:3]],
                            {"source": "wiki", "ref": prior_wiki.slug},
                        ],
                        domain_tag=info["domain_tag"],
                        open_question=f"新文档包含 `{cname}` 权威说明，是否更新已人工锁定的概念 Wiki `{prior_wiki.slug}`？",
                        evidences=[
                            EvidenceAnchor(
                                type="doc_quote",
                                ref=doc_anchors[0] if doc_anchors else f"wiki:{prior_wiki.slug}",
                                summary=f"新文档与已人工锁定的概念 Wiki `{prior_wiki.slug}` 存在差异",
                            )
                        ],
                    )
                )
                continue
            if prior_wiki.human_pinned:
                continue

        is_upgrade = (
            prior_wiki is not None
            and prior_wiki.origin == DocOrigin.SYNTHESIZED
            and origin == DocOrigin.EXTRACTED
        )
        op_type = "update" if prior_wiki is not None else "create"
        # Auto-synthesized wikis go to P2_BATCH (auto-approved on publish so zero friction);
        # extracted / upgraded wikis go to P1_CORE for clear visibility in ReviewWorkbench.
        bucket = TriageBucket.P1_CORE if (origin == DocOrigin.EXTRACTED or is_upgrade) else TriageBucket.P2_BATCH

        rationale = (
            f"检测到新接入业务文档与 `{cname}` 匹配，已自动反向关联并将原有自动合成 Wiki 升级为文档权威口径（extracted）。"
            if is_upgrade
            else (
                f"从业务文档中按概念提炼出 `{cname}` 的独立 Wiki 说明（保留原文档章节锚点），供人读与 Agent 按需查阅。"
                if origin == DocOrigin.EXTRACTED
                else f"当前未检测到 `{cname}` 的专项业务文档，已结合物理元数据、枚举与代码自动生成人机可读 Wiki（后续接入文档将自动反向关联更新）。"
            )
        )
        bundle.proposals.append(
            MinedProposal(
                operation=op_type,
                entity_kind="wiki",
                domain_tag=info["domain_tag"],
                triage_bucket=bucket,
                payload={
                    "name": title,
                    "slug": wiki_slug,
                    "title": title,
                    "summary": summary,
                    "origin": origin,
                    "bindings": [
                        {
                            "target_kind": tk,
                            "target_name": cname,
                            "binding_role": DocBindingRole.PRIMARY_WIKI.value,
                        }
                    ],
                    "source_asset_id": str(matched_chunks[0].asset_id) if matched_chunks else None,
                    "source_anchors": doc_anchors,
                    "content_markdown": content_md,
                },
                dossier=DecisionDossier(
                    rationale=rationale,
                    confidence=0.9 if origin == DocOrigin.EXTRACTED else 0.78,
                    evidences=[
                        EvidenceAnchor(
                            type="doc_quote" if matched_chunks else "db_schema",
                            ref=doc_anchors[0] if doc_anchors else f"{tk}:{cname}",
                            summary=summary[:200],
                        )
                    ],
                ),
            )
        )
        wikis_proposed += 1
        if is_upgrade:
            wikis_upgraded += 1

    return {
        "playbooks_mined": playbooks_proposed,
        "wikis_mined": wikis_proposed,
        "wikis_upgraded": wikis_upgraded,
    }
