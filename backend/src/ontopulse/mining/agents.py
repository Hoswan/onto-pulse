"""Multi-Agent Ontology Mining Pipeline: Schema/Code Alignment, Doc Mining, and Conflict Detection.

Every mined class, relation, rule, and conflict carries an immutable, verifiable
DecisionDossier (rationale, calibrated confidence, hard evidences[], rejected
alternatives, and open questions) so the Curation Co-pilot can conduct grounded Q&A.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from ontopulse.core.llm import get_llm_client
from ontopulse.models.enums import (
    AssetKind,
    ConflictSeverity,
    ConflictType,
    RelationCardinality,
    RuleType,
    TriageBucket,
)
from ontopulse.models.orm import DocumentChunk, PhysicalAsset
from ontopulse.models.schemas import DecisionDossier, EvidenceAnchor, RejectedAlternative

_TABLE_PREFIXES = ("t_", "tb_", "tbl_", "dim_", "fact_", "ods_", "dwd_", "dws_")
_BACKTICK_RE = re.compile(r"`([a-zA-Z_][a-zA-Z0-9_]*)`")
_PAREN_EN_RE = re.compile(r"\(([A-Za-z][A-Za-z0-9_ ]+)\)")
_MD_TABLE_ROW_RE = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|")
_NOTE_RULE_RE = re.compile(r"(?:注[：:]|Note[:：]|规则[：:])\s*(.+)")

SQL_TYPE_TO_XSD: list[tuple[tuple[str, ...], str]] = [
    (("int", "serial", "bigint", "smallint", "tinyint"), "xsd:integer"),
    (("decimal", "numeric", "money"), "xsd:decimal"),
    (("float", "double", "real"), "xsd:double"),
    (("bool",), "xsd:boolean"),
    (("timestamp", "datetime"), "xsd:dateTime"),
    (("date",), "xsd:date"),
    (("time",), "xsd:time"),
]


def sql_type_to_xsd(sql_type: str) -> str:
    low = sql_type.lower()
    for keys, xsd in SQL_TYPE_TO_XSD:
        if any(k in low for k in keys):
            return xsd
    return "xsd:string"


def _camel_class_name(raw_name: str) -> str:
    stem = raw_name.lower()
    for p in _TABLE_PREFIXES:
        if stem.startswith(p) and len(stem) > len(p):
            stem = stem[len(p) :]
            break
    if stem.endswith("ies") and len(stem) > 3:
        stem = stem[:-3] + "y"
    elif stem.endswith("s") and not stem.endswith("ss") and len(stem) > 2:
        stem = stem[:-1]
    parts = [p for p in re.split(r"[_\-\s]+", stem) if p]
    return "".join(p.capitalize() for p in parts) or raw_name.capitalize()


def _infer_domain(name: str, extra_text: str = "") -> str:
    hay = f"{name} {extra_text}".lower()
    if any(k in hay for k in ("order", "ord", "cart", "checkout", "订单")):
        return "order"
    if any(k in hay for k in ("fulfill", "ship", "warehouse", "track", "delivery", "履约", "发货")):
        return "fulfillment"
    if any(k in hay for k in ("settle", "pay", "invoice", "gmv", "billing", "结算", "财务", "支付")):
        return "finance"
    if any(k in hay for k in ("customer", "user", "member", "account", "客户", "用户")):
        return "customer"
    if any(k in hay for k in ("product", "sku", "item", "catalog", "商品")):
        return "catalog"
    return "core"


@dataclass(slots=True)
class MinedProposal:
    """In-memory proposed mutation ready to be persisted as a ChangesetItem."""

    operation: str
    entity_kind: str  # "class" | "relation" | "rule" | "conflict"
    domain_tag: str
    triage_bucket: TriageBucket
    payload: dict[str, Any]
    dossier: DecisionDossier


@dataclass(slots=True)
class MinedConflict:
    """Cross-source contradiction detected across DB, Code, and Docs."""

    title: str
    conflict_type: ConflictType
    severity: ConflictSeverity
    description: str
    involved_refs: list[dict[str, Any]]
    domain_tag: str
    open_question: str
    evidences: list[EvidenceAnchor]


@dataclass(slots=True)
class MiningBundle:
    """Full output of the multi-agent mining pipeline."""

    proposals: list[MinedProposal] = field(default_factory=list)
    conflicts: list[MinedConflict] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Agent 1: Document & Rule Extraction Agent
# ---------------------------------------------------------------------------


@dataclass
class DocExtraction:
    table_mentions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    enum_tables: list[dict[str, Any]] = field(default_factory=list)
    rules: list[dict[str, Any]] = field(default_factory=list)


def run_document_miner_agent(chunks: list[DocumentChunk]) -> DocExtraction:
    """Extract business concept descriptions, markdown status tables, and explicit rules from docs."""
    extraction = DocExtraction()

    for ch in chunks:
        # 1. Associate backticked table names in prose with section headings
        for tbl_name in set(_BACKTICK_RE.findall(ch.content)):
            if "_" in tbl_name or tbl_name.startswith(_TABLE_PREFIXES):
                en_match = _PAREN_EN_RE.search(ch.heading_path)
                extraction.table_mentions.setdefault(tbl_name.lower(), []).append(
                    {
                        "heading": ch.heading_path,
                        "english_hint": en_match.group(1).strip() if en_match else None,
                        "anchor": ch.source_anchor,
                        "snippet": ch.content[:320],
                    }
                )

        # 2. Extract Markdown enum/code-value tables (e.g. | 3 | 已结算 (Settled) | ... |)
        enum_entries: dict[str, dict[str, str]] = {}
        for line in ch.content.splitlines():
            m = _MD_TABLE_ROW_RE.match(line.strip())
            if not m:
                continue
            col1, col2, col3 = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            if col1.startswith(":---") or col1.startswith("---") or col1 in ("状态码", "代码", "Code", "Value"):
                continue
            if re.match(r"^[0-9A-Za-z_-]{1,24}$", col1):
                enum_entries[col1] = {"label": col2, "description": col3}

        if enum_entries:
            extraction.enum_tables.append(
                {
                    "heading": ch.heading_path,
                    "anchor": ch.source_anchor,
                    "entries": enum_entries,
                    "snippet": ch.content[:400],
                }
            )

        # 3. Extract explicit callout rules (注：... / Note: ...)
        for line in ch.content.splitlines():
            rm = _NOTE_RULE_RE.search(line)
            if rm:
                extraction.rules.append(
                    {
                        "text": rm.group(1).strip(),
                        "heading": ch.heading_path,
                        "anchor": ch.source_anchor,
                    }
                )

    return extraction


# ---------------------------------------------------------------------------
# Agent 2 + 3: Schema/Code Alignment & Cross-Source Synthesis + Conflict Detector
# ---------------------------------------------------------------------------


async def run_multi_agent_synthesis(
    assets: list[PhysicalAsset],
    chunks: list[DocumentChunk],
    base_iri: str,
    pinned_class_names: set[str],
    user_prompt: str = "",
) -> MiningBundle:
    """Coordinate deterministic alignment, conflict detection, dossier creation, and optional LLM enrichment."""
    bundle = MiningBundle()
    doc_ext = run_document_miner_agent(chunks)

    # Index physical assets by kind & parent
    tables = [a for a in assets if a.kind in (AssetKind.TABLE, AssetKind.VIEW) and a.is_active]
    columns_by_parent: dict[uuid.UUID, list[PhysicalAsset]] = {}
    for a in assets:
        if a.kind == AssetKind.COLUMN and a.is_active and a.parent_id is not None:
            columns_by_parent.setdefault(a.parent_id, []).append(a)

    implicit_fks = [a for a in assets if a.kind == AssetKind.IMPLICIT_FK and a.is_active]
    orm_models = [a for a in assets if a.kind == AssetKind.ORM_MODEL and a.is_active]
    code_enums = [a for a in assets if a.kind == AssetKind.CODE_ENUM and a.is_active]
    services = [a for a in assets if a.kind == AssetKind.SERVICE_RULE and a.is_active]
    sql_models = [a for a in assets if a.kind == AssetKind.SQL_MODEL and a.is_active]

    orm_by_table: dict[str, PhysicalAsset] = {}
    for orm in orm_models:
        mt = orm.metadata_json.get("mapped_table")
        if mt:
            orm_by_table[str(mt).lower()] = orm

    # Keep track of table short name -> proposed ontology class name for relations
    table_to_class: dict[str, str] = {}
    table_by_short: dict[str, PhysicalAsset] = {}

    for tbl in tables:
        short_name = tbl.name.lower()
        table_by_short[short_name] = tbl
        tbl_cols = columns_by_parent.get(tbl.id, [])
        matched_orm = orm_by_table.get(short_name)
        doc_hits = doc_ext.table_mentions.get(short_name, [])

        # Determine canonical Class Name with clear priority: ORM Model > Doc English hint > CamelCase table
        evidences: list[EvidenceAnchor] = [
            EvidenceAnchor(
                type="db_schema",
                ref=tbl.source_anchor,
                summary=f"物理表 `{tbl.name}` ({len(tbl_cols)} 列, {tbl.stats_json.get('row_count', '?')} 行)",
            )
        ]
        alternatives: list[RejectedAlternative] = []
        open_questions: list[str] = []
        confidence = 0.78

        if matched_orm is not None:
            cls_name = re.sub(r"(Model|Entity|DAO|Record|Schema)$", "", matched_orm.name) or matched_orm.name
            confidence += 0.14
            evidences.append(
                EvidenceAnchor(
                    type="code_ast",
                    ref=matched_orm.source_anchor,
                    summary=f"ORM 模型 `{matched_orm.name}` 显式映射至 `__tablename__ = '{tbl.name}'`",
                )
            )
            raw_camel = _camel_class_name(tbl.name)
            if raw_camel.lower() != cls_name.lower():
                alternatives.append(
                    RejectedAlternative(
                        option=f"直接按物理表名命名为 `{raw_camel}`",
                        reason=f"代码层 `{matched_orm.name}` ({matched_orm.source_anchor}) 明确将其建模为领域概念 `{cls_name}`，语义更准确。",
                    )
                )
        elif doc_hits and doc_hits[0].get("english_hint"):
            cls_name = _camel_class_name(doc_hits[0]["english_hint"])
            confidence += 0.08
        else:
            cls_name = _camel_class_name(tbl.name)

        display_name = cls_name
        description = tbl.description or ""
        if doc_hits:
            confidence = min(confidence + 0.06, 0.98)
            top_doc = doc_hits[0]
            display_name = top_doc["heading"].split(">")[-1].strip()
            if not description:
                description = top_doc["snippet"][:200]
            evidences.append(
                EvidenceAnchor(
                    type="doc_quote",
                    ref=top_doc["anchor"],
                    summary=f"文档章节《{top_doc['heading']}》明确描述表 `{tbl.name}`",
                    snippet=top_doc["snippet"],
                )
            )

        # Link services referencing this ORM model as supporting architectural evidence
        for svc in services:
            if matched_orm and matched_orm.name.lower() in (svc.description.lower() + str(svc.metadata_json).lower()):
                evidences.append(
                    EvidenceAnchor(
                        type="code_ast",
                        ref=svc.source_anchor,
                        summary=f"业务服务 `{svc.name}` 将 `{matched_orm.name}` 作为独立领域对象处理",
                    )
                )

        # Inspect columns -> properties + enum decoding + cross-source conflict detection
        prop_specs: list[dict[str, Any]] = []
        has_conflict_on_class = False

        for col in tbl_cols:
            c_type = str(col.metadata_json.get("data_type", "VARCHAR"))
            xsd_type = sql_type_to_xsd(c_type)
            enum_map: dict[str, Any] = {}
            top_vals = col.stats_json.get("top_values") or []
            db_val_set = {str(v["value"]) for v in top_vals}

            # Check if column is a status/state/type column matching code enums or doc enum tables
            if any(k in col.name.lower() for k in ("status", "state", "type", "tier")) and top_vals:
                evidences.append(
                    EvidenceAnchor(
                        type="db_stats",
                        ref=col.source_anchor,
                        summary=(
                            f"字段 `{tbl.name}.{col.name}` 实测值分布: "
                            + ", ".join(f"{v['value']}({int(v['ratio']*100)}%)" for v in top_vals[:6])
                        ),
                    )
                )

                # Match against Codebase Enums
                matched_enum: PhysicalAsset | None = None
                for ce in code_enums:
                    members = ce.metadata_json.get("members") or {}
                    code_vals = {str(m.get("value")) for m in members.values()}
                    if code_vals and len(code_vals & db_val_set) >= 1:
                        matched_enum = ce
                        break

                code_val_map: dict[str, dict[str, str]] = {}
                if matched_enum is not None:
                    evidences.append(
                        EvidenceAnchor(
                            type="code_enum",
                            ref=matched_enum.source_anchor,
                            summary=f"代码枚举 `{matched_enum.name}` 定义了状态码映射",
                        )
                    )
                    for m_name, m_info in (matched_enum.metadata_json.get("members") or {}).items():
                        val_str = str(m_info.get("value", ""))
                        code_val_map[val_str] = {
                            "label": m_name,
                            "meaning": str(m_info.get("comment") or m_name),
                            "source": matched_enum.source_anchor,
                        }
                        enum_map[val_str] = code_val_map[val_str]

                # Match against Doc Enum Tables
                matched_doc_enum: dict[str, Any] | None = None
                for de in doc_ext.enum_tables:
                    doc_vals = set(de["entries"].keys())
                    if doc_vals and (len(doc_vals & db_val_set) >= 1 or len(doc_vals & set(code_val_map.keys())) >= 2):
                        matched_doc_enum = de
                        break

                # Conflict Check A: Undocumented DB values not in Code or Doc
                known_vals = set(code_val_map.keys()) | (set(matched_doc_enum["entries"].keys()) if matched_doc_enum else set())
                if known_vals:
                    unknown_db_vals = sorted(db_val_set - known_vals)
                    if unknown_db_vals:
                        has_conflict_on_class = True
                        q_text = (
                            f"`{tbl.name}.{col.name}` 实际数据中存在未在代码枚举和业务文档中定义的值 "
                            f"{unknown_db_vals}，它们是历史迁移脏值、废弃状态还是有效业务枚举？"
                        )
                        open_questions.append(q_text)
                        c_evidences = [
                            EvidenceAnchor(
                                type="db_stats",
                                ref=col.source_anchor,
                                summary=f"数据库实测出现未定义枚举值 {unknown_db_vals}",
                            )
                        ]
                        if matched_enum:
                            c_evidences.append(
                                EvidenceAnchor(
                                    type="code_enum",
                                    ref=matched_enum.source_anchor,
                                    summary=f"代码枚举 `{matched_enum.name}` 仅包含值 {sorted(code_val_map.keys())}",
                                )
                            )
                        if matched_doc_enum:
                            c_evidences.append(
                                EvidenceAnchor(
                                    type="doc_quote",
                                    ref=matched_doc_enum["anchor"],
                                    summary=f"文档《{matched_doc_enum['heading']}》仅定义值 {sorted(matched_doc_enum['entries'].keys())}",
                                )
                            )
                        bundle.conflicts.append(
                            MinedConflict(
                                title=f"未文档化的数据库枚举值: {tbl.name}.{col.name} = {','.join(unknown_db_vals)}",
                                conflict_type=ConflictType.ENUM_MISMATCH,
                                severity=ConflictSeverity.HIGH,
                                description=q_text,
                                involved_refs=[
                                    {"kind": "column", "anchor": col.source_anchor, "values": unknown_db_vals},
                                    *(
                                        [{"kind": "code_enum", "anchor": matched_enum.source_anchor}]
                                        if matched_enum
                                        else []
                                    ),
                                ],
                                domain_tag=_infer_domain(cls_name, description),
                                open_question=q_text,
                                evidences=c_evidences,
                            )
                        )

                # Conflict Check B: Code Enum vs Doc Enum semantic label contradiction
                if matched_enum is not None and matched_doc_enum is not None:
                    for shared_val in sorted(set(code_val_map.keys()) & set(matched_doc_enum["entries"].keys())):
                        code_label = code_val_map[shared_val]["label"].lower()
                        code_meaning = code_val_map[shared_val]["meaning"]
                        doc_label = matched_doc_enum["entries"][shared_val]["label"]
                        doc_en_match = _PAREN_EN_RE.search(doc_label)
                        doc_en = doc_en_match.group(1).strip().lower() if doc_en_match else ""
                        # Detect clear divergence (e.g. code ARCHIVED vs doc Settled)
                        if doc_en and code_label.replace("_", "") != doc_en.replace(" ", ""):
                            has_conflict_on_class = True
                            c_desc = (
                                f"状态码 `{shared_val}` 存在跨源语义冲突：代码 `{matched_enum.name}` 定义为 "
                                f"`{code_val_map[shared_val]['label']}`（{code_meaning}），而业务文档定义为 `{doc_label}`。"
                            )
                            q_text = f"针对 `{tbl.name}.{col.name} = {shared_val}`，应以代码（{code_val_map[shared_val]['label']}）还是文档（{doc_label}）作为权威语义？"
                            open_questions.append(q_text)
                            bundle.conflicts.append(
                                MinedConflict(
                                    title=f"代码与文档语义冲突: {tbl.name}.{col.name} = {shared_val}",
                                    conflict_type=ConflictType.DEFINITION_CONFLICT,
                                    severity=ConflictSeverity.HIGH,
                                    description=c_desc,
                                    involved_refs=[
                                        {"kind": "code_enum", "anchor": matched_enum.source_anchor, "value": code_val_map[shared_val]["label"]},
                                        {"kind": "doc_table", "anchor": matched_doc_enum["anchor"], "value": doc_label},
                                    ],
                                    domain_tag=_infer_domain(cls_name, description),
                                    open_question=q_text,
                                    evidences=[
                                        EvidenceAnchor(
                                            type="code_enum",
                                            ref=matched_enum.source_anchor,
                                            summary=f"代码定义 {shared_val} = {code_val_map[shared_val]['label']} ({code_meaning})",
                                        ),
                                        EvidenceAnchor(
                                            type="doc_quote",
                                            ref=matched_doc_enum["anchor"],
                                            summary=f"文档定义 {shared_val} = {doc_label}",
                                            snippet=matched_doc_enum["snippet"],
                                        ),
                                    ],
                                )
                            )

            is_pii = any(p in col.name.lower() for p in ("phone", "mobile", "email", "id_card", "ssn", "address"))
            prop_specs.append(
                {
                    "name": col.name,
                    "xsd_type": xsd_type,
                    "description": col.description or f"源自列 `{tbl.name}.{col.name}` ({c_type})",
                    "enum_values": enum_map,
                    "is_required": not bool(col.metadata_json.get("nullable", True)),
                    "is_pii": is_pii,
                    "asset_id": str(col.id),
                    "source_anchor": col.source_anchor,
                }
            )

        domain_tag = _infer_domain(cls_name, f"{tbl.name} {description}")
        table_to_class[short_name] = cls_name

        # Skip overwriting classes explicitly pinned by human stewards in prior versions
        if cls_name in pinned_class_names:
            continue

        rationale_parts = [f"从物理表 `{tbl.name}` 归纳出核心业务本体类 `{cls_name}`"]
        if matched_orm:
            rationale_parts.append(f"与代码 ORM 模型 `{matched_orm.name}` 精确对齐")
        if doc_hits:
            rationale_parts.append(f"并在业务文档《{doc_hits[0]['heading']}》中有显式业务定义")
        rationale = "，".join(rationale_parts) + "。"

        bucket = (
            TriageBucket.P0_CONFLICT
            if has_conflict_on_class or open_questions
            else (TriageBucket.P2_BATCH if confidence >= 0.92 and not alternatives else TriageBucket.P1_CORE)
        )

        bundle.proposals.append(
            MinedProposal(
                operation="create",
                entity_kind="class",
                domain_tag=domain_tag,
                triage_bucket=bucket,
                payload={
                    "iri": f"{base_iri}{cls_name}",
                    "name": cls_name,
                    "display_name": display_name,
                    "description": description or rationale,
                    "domain_tag": domain_tag,
                    "synonyms": list({tbl.name, *( [matched_orm.name] if matched_orm else [] )}),
                    "properties": prop_specs,
                    "groundings": [
                        {
                            "asset_id": str(tbl.id),
                            "link_type": "r2rml_table",
                            "mapping_spec": {
                                "table": tbl.name,
                                "qualified_table": tbl.qualified_name,
                                "primary_key": (tbl.metadata_json.get("primary_key") or ["id"])[0],
                            },
                        },
                        *(
                            [
                                {
                                    "asset_id": str(matched_orm.id),
                                    "link_type": "code_orm",
                                    "mapping_spec": {"model": matched_orm.name, "anchor": matched_orm.source_anchor},
                                }
                            ]
                            if matched_orm
                            else []
                        ),
                    ],
                },
                dossier=DecisionDossier(
                    rationale=rationale,
                    confidence=round(min(confidence, 0.99), 2),
                    evidences=evidences,
                    alternatives_rejected=alternatives,
                    open_questions=open_questions,
                ),
            )
        )

    # --- Mine Semantic Relations from Explicit FKs, Implicit FKs, and SQL JOINs ---
    seen_relations: set[tuple[str, str, str]] = set()

    def _add_relation(
        src_tbl_short: str,
        dst_tbl_short: str,
        rel_name: str,
        join_hint: str,
        confidence: float,
        evidences: list[EvidenceAnchor],
        rationale: str,
        open_q: list[str] | None = None,
        cardinality: RelationCardinality = RelationCardinality.MANY_TO_ONE,
    ) -> None:
        src_cls = table_to_class.get(src_tbl_short.lower())
        dst_cls = table_to_class.get(dst_tbl_short.lower())
        if not src_cls or not dst_cls or src_cls == dst_cls:
            return
        key = (src_cls, dst_cls, rel_name)
        if key in seen_relations:
            return
        seen_relations.add(key)
        bucket = TriageBucket.P1_CORE if (open_q or confidence < 0.9) else TriageBucket.P2_BATCH
        bundle.proposals.append(
            MinedProposal(
                operation="create",
                entity_kind="relation",
                domain_tag=_infer_domain(f"{src_cls} {dst_cls}"),
                triage_bucket=bucket,
                payload={
                    "iri": f"{base_iri}{rel_name}",
                    "name": rel_name,
                    "source_class_name": src_cls,
                    "target_class_name": dst_cls,
                    "cardinality": cardinality.value,
                    "description": rationale,
                    "join_hint": join_hint,
                },
                dossier=DecisionDossier(
                    rationale=rationale,
                    confidence=round(confidence, 2),
                    evidences=evidences,
                    open_questions=open_q or [],
                ),
            )
        )

    # 1. Explicit Foreign Keys
    for tbl in tables:
        for col_name, fk in (tbl.metadata_json.get("foreign_keys") or {}).items():
            ref_tbl = str(fk.get("referred_table", "")).split(".")[-1]
            ref_col = str(fk.get("referred_column", "id"))
            dst_cls = table_to_class.get(ref_tbl.lower())
            if dst_cls:
                _add_relation(
                    tbl.name,
                    ref_tbl,
                    f"belongsTo{dst_cls}",
                    f"{tbl.name}.{col_name} = {ref_tbl}.{ref_col}",
                    0.96,
                    [
                        EvidenceAnchor(
                            type="db_schema",
                            ref=f"{tbl.source_anchor}.{col_name}",
                            summary=f"物理外键约束 `{tbl.name}.{col_name} -> {ref_tbl}.{ref_col}`",
                        )
                    ],
                    f"基于数据库显式外键约束建立 `{table_to_class.get(tbl.name.lower())}` 指向 `{dst_cls}` 的关联关系。",
                )

    # 2. Implicit Foreign Keys
    for ifk in implicit_fks:
        src_tbl = str(ifk.metadata_json.get("source_table", "")).split(".")[-1]
        src_col = str(ifk.metadata_json.get("source_column", ""))
        dst_tbl = str(ifk.metadata_json.get("target_table", "")).split(".")[-1]
        dst_col = str(ifk.metadata_json.get("target_column", "id"))
        dst_cls = table_to_class.get(dst_tbl.lower())
        if dst_cls:
            _add_relation(
                src_tbl,
                dst_tbl,
                f"references{dst_cls}",
                f"{src_tbl}.{src_col} = {dst_tbl}.{dst_col}",
                float(ifk.stats_json.get("confidence", 0.82)),
                [
                    EvidenceAnchor(
                        type="implicit_fk",
                        ref=ifk.source_anchor,
                        summary=f"推断隐式外键 `{src_tbl}.{src_col} -> {dst_tbl}.{dst_col}`（数据库未声明物理约束）",
                    )
                ],
                f"通过字段命名与主键匹配发现 `{src_tbl}.{src_col}` 逻辑关联 `{dst_tbl}.{dst_col}`。",
                open_q=[f"请确认 `{src_tbl}.{src_col} = {dst_tbl}.{dst_col}` 是否为正式业务关联且无孤儿脏数据？"],
            )

    # 3. SQL / dbt Model JOINs & WHERE Filter Business Rules
    for sql_a in sql_models:
        ref_tables = [t.split(".")[-1].lower() for t in (sql_a.metadata_json.get("referenced_tables") or [])]
        for join in sql_a.metadata_json.get("joins") or []:
            on_expr = str(join.get("on", ""))
            # Extract table pairs from referenced_tables + join target
            target_raw = str(join.get("target", "")).split()[0].split(".")[-1].lower()
            for candidate_src in ref_tables:
                if candidate_src != target_raw and candidate_src in table_to_class and target_raw in table_to_class:
                    dst_cls = table_to_class[target_raw]
                    _add_relation(
                        candidate_src,
                        target_raw,
                        f"linkedTo{dst_cls}",
                        on_expr or f"{candidate_src} JOIN {target_raw}",
                        0.91,
                        [
                            EvidenceAnchor(
                                type="code_sql",
                                ref=sql_a.source_anchor,
                                summary=f"SQL 模型 `{sql_a.name}` 存在生产 JOIN 条件: `{on_expr}`",
                            )
                        ],
                        f"从代码库 SQL 模型 `{sql_a.name}` 的真实 JOIN 语句中提取跨表语义关联。",
                    )
                    break

        for w_clause in sql_a.metadata_json.get("where_filters") or []:
            if w_clause.strip():
                bundle.proposals.append(
                    MinedProposal(
                        operation="create",
                        entity_kind="rule",
                        domain_tag="finance",
                        triage_bucket=TriageBucket.P1_CORE,
                        payload={
                            "name": f"default_filter_{sql_a.name}",
                            "rule_type": RuleType.FILTER.value,
                            "description": f"来自 SQL 模型 `{sql_a.name}` 的默认有效数据过滤规则",
                            "expression": w_clause,
                            "target_class_name": table_to_class.get(ref_tables[0]) if ref_tables else None,
                        },
                        dossier=DecisionDossier(
                            rationale=f"生产数仓模型 `{sql_a.name}` 在 WHERE 子句中强制过滤 `{w_clause}`，建议沉淀为默认查询业务规则避免统计脏数据。",
                            confidence=0.88,
                            evidences=[
                                EvidenceAnchor(
                                    type="code_sql",
                                    ref=sql_a.source_anchor,
                                    summary=f"SQL 过滤条件: `WHERE {w_clause}`",
                                )
                            ],
                        ),
                    )
                )

    # 4. Document Callout Rules
    for idx, doc_rule in enumerate(doc_ext.rules):
        bundle.proposals.append(
            MinedProposal(
                operation="create",
                entity_kind="rule",
                domain_tag=_infer_domain(doc_rule["text"]),
                triage_bucket=TriageBucket.P1_CORE,
                payload={
                    "name": f"doc_rule_{idx + 1}",
                    "rule_type": RuleType.CONSTRAINT.value,
                    "description": doc_rule["text"],
                    "expression": doc_rule["text"],
                },
                dossier=DecisionDossier(
                    rationale=f"从业务文档《{doc_rule['heading']}》的显式业务规则说明中抽取。",
                    confidence=0.86,
                    evidences=[
                        EvidenceAnchor(
                            type="doc_quote",
                            ref=doc_rule["anchor"],
                            summary=doc_rule["text"],
                        )
                    ],
                ),
            )
        )

    # 4b. Mine Federated REST/OpenAPI Endpoints & External MCP Server Tools (Keep Data In Place)
    api_endpoints = [a for a in assets if a.kind == AssetKind.API_ENDPOINT and a.is_active]
    api_contracts = {
        a.name.lower(): a for a in assets if a.kind == AssetKind.API_CONTRACT and a.is_active
    }
    for ep in api_endpoints:
        if not ep.metadata_json.get("read_only", True):
            continue
        path_str = str(ep.metadata_json.get("path", ""))
        # Derive clean entity name from response_schema_ref or last static path segment
        schema_ref = str(ep.metadata_json.get("response_schema_ref", ""))
        raw_ent = schema_ref.rsplit("/", 1)[-1] if "/" in schema_ref else ""
        if not raw_ent:
            segs = [s for s in path_str.split("/") if s and not s.startswith("{")]
            raw_ent = segs[-1] if segs else ep.name
        cls_name = _camel_class_name(raw_ent)
        if cls_name in pinned_class_names or any(
            p.entity_kind == "class" and p.payload.get("name") == cls_name for p in bundle.proposals
        ):
            continue

        contract = api_contracts.get(raw_ent.lower())
        prop_specs = []
        if contract is not None:
            for p_def in contract.metadata_json.get("properties") or []:
                prop_specs.append(
                    {
                        "name": str(p_def["name"]),
                        "xsd_type": sql_type_to_xsd(str(p_def.get("type", "string"))),
                        "description": str(p_def.get("description") or f"API field `{p_def['name']}`"),
                        "enum_values": {str(v): {"label": str(v)} for v in (p_def.get("enum") or [])},
                        "is_required": bool(p_def.get("required", False)),
                        "is_pii": False,
                    }
                )

        domain_tag = _infer_domain(cls_name, f"{path_str} {ep.description}")
        bundle.proposals.append(
            MinedProposal(
                operation="create",
                entity_kind="class",
                domain_tag=domain_tag,
                triage_bucket=TriageBucket.P1_CORE,
                payload={
                    "iri": f"{base_iri}{cls_name}",
                    "name": cls_name,
                    "display_name": f"{cls_name} (REST API)",
                    "description": ep.description or f"Federated REST API entity served by GET {path_str}",
                    "domain_tag": domain_tag,
                    "synonyms": [ep.name, path_str],
                    "properties": prop_specs,
                    "groundings": [
                        {
                            "asset_id": str(ep.id),
                            "link_type": "api_endpoint",
                            "mapping_spec": {
                                "method": "GET",
                                "path": path_str,
                                "base_url": ep.metadata_json.get("base_url", ""),
                                "parameters": ep.metadata_json.get("parameters") or [],
                            },
                        }
                    ],
                },
                dossier=DecisionDossier(
                    rationale=f"从 OpenAPI 契约只读端点 `GET {path_str}` 归纳出联邦本体类 `{cls_name}`，运行时采用 Keep-Data-In-Place 直连查询，不搬运实例数据。",
                    confidence=0.86,
                    evidences=[
                        EvidenceAnchor(
                            type="code_ast",
                            ref=ep.source_anchor,
                            summary=f"REST API 端点 `GET {path_str}`: {ep.description}",
                        )
                    ],
                ),
            )
        )

    mcp_tools = [a for a in assets if a.kind == AssetKind.MCP_TOOL and a.is_active]
    for mt in mcp_tools:
        if not mt.metadata_json.get("read_only", True):
            continue
        cls_name = _camel_class_name(mt.name)
        if cls_name in pinned_class_names or any(
            p.entity_kind == "class" and p.payload.get("name") == cls_name for p in bundle.proposals
        ):
            continue
        schema_props = (mt.metadata_json.get("input_schema") or {}).get("properties") or {}
        prop_specs = [
            {
                "name": str(k),
                "xsd_type": sql_type_to_xsd(str(v.get("type", "string"))) if isinstance(v, dict) else "xsd:string",
                "description": str(v.get("description", "")) if isinstance(v, dict) else "",
                "enum_values": {},
                "is_required": False,
                "is_pii": False,
            }
            for k, v in schema_props.items()
        ]
        domain_tag = _infer_domain(cls_name, mt.description)
        bundle.proposals.append(
            MinedProposal(
                operation="create",
                entity_kind="class",
                domain_tag=domain_tag,
                triage_bucket=TriageBucket.P1_CORE,
                payload={
                    "iri": f"{base_iri}{cls_name}",
                    "name": cls_name,
                    "display_name": f"{cls_name} (MCP Tool)",
                    "description": mt.description or f"Federated MCP capability `{mt.name}`",
                    "domain_tag": domain_tag,
                    "synonyms": [mt.name],
                    "properties": prop_specs,
                    "groundings": [
                        {
                            "asset_id": str(mt.id),
                            "link_type": "mcp_tool",
                            "mapping_spec": {
                                "tool_name": mt.name,
                                "endpoint_url": mt.metadata_json.get("endpoint_url", ""),
                                "input_schema": mt.metadata_json.get("input_schema") or {},
                            },
                        }
                    ],
                },
                dossier=DecisionDossier(
                    rationale=f"从外部 MCP Server 只读工具 `{mt.name}` 归纳出联邦能力本体类 `{cls_name}`，运行时动态转发查询至上游 MCP 服务。",
                    confidence=0.85,
                    evidences=[
                        EvidenceAnchor(
                            type="code_ast",
                            ref=mt.source_anchor,
                            summary=f"外部 MCP 工具 `{mt.name}`: {mt.description}",
                        )
                    ],
                ),
            )
        )

    # 5. Optional LLM Semantic Polish (when API key or local Ollama/vLLM is configured)
    llm = get_llm_client()
    if llm.is_configured and bundle.proposals:
        class_summaries = [
            {"name": p.payload["name"], "table": p.payload.get("synonyms"), "desc": p.payload.get("description", "")[:120]}
            for p in bundle.proposals
            if p.entity_kind == "class"
        ]
        enriched = await llm.chat_json(
            system_prompt=(
                "You are an enterprise ontology architect. Given candidate mined classes, "
                "return JSON {\"classes\": {\"<Name>\": {\"display_name\": \"...\", \"description\": \"...\", \"domain_tag\": \"...\"}}} "
                "keeping exact class keys. Respond concisely in the user's domain language."
            ),
            user_prompt=f"User prompt: {user_prompt or 'Build clean B2B domain ontology'}\nCandidates: {class_summaries}",
        )
        if enriched and isinstance(enriched.get("classes"), dict):
            for prop in bundle.proposals:
                if prop.entity_kind == "class":
                    patch = enriched["classes"].get(prop.payload["name"])
                    if isinstance(patch, dict):
                        if patch.get("display_name"):
                            prop.payload["display_name"] = str(patch["display_name"])
                        if patch.get("description"):
                            prop.payload["description"] = str(patch["description"])
                        if patch.get("domain_tag"):
                            prop.payload["domain_tag"] = str(patch["domain_tag"])
                            prop.domain_tag = str(patch["domain_tag"])

    bundle.stats = {
        "tables_analyzed": len(tables),
        "orm_models_analyzed": len(orm_models),
        "code_enums_analyzed": len(code_enums),
        "sql_models_analyzed": len(sql_models),
        "doc_chunks_analyzed": len(chunks),
        "proposals_total": len(bundle.proposals),
        "conflicts_total": len(bundle.conflicts),
        "llm_enhanced": llm.is_configured,
    }
    return bundle
