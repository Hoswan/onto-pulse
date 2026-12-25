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

import sqlglot
from sqlglot import exp as sql_exp

from ontopulse.core.llm import get_llm_client
from ontopulse.core.privacy import sensitive
from ontopulse.mining.joins import join_pairs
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
from ontopulse.retrieval.sql_firewall import validate_sql_firewall

_TABLE_PREFIXES = ("t_", "tb_", "tbl_", "dim_", "fact_", "ods_", "dwd_", "dws_")
_BACKTICK_RE = re.compile(r"`([a-zA-Z_][a-zA-Z0-9_]*)`")
_BACKTICK_EXPR_RE = re.compile(r"`([^`\n]{2,120})`")
_PAREN_EN_RE = re.compile(r"\(([A-Za-z][A-Za-z0-9_ ]+)\)")
_PAREN_ANY_RE = re.compile(r"[（(]([^()（）]{2,40})[)）]")
_MD_TABLE_ROW_RE = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|")
_NOTE_RULE_RE = re.compile(r"(?:注[：:]|Note[:：]|规则[：:])\s*(.+)")
_METRIC_HEADING_KW = (
    "mrr",
    "arr",
    "gmv",
    "dau",
    "mau",
    "kpi",
    "revenue",
    "rate",
    "指标",
    "口径",
    "收入",
    "总额",
    "营收",
)
_FILTER_EXPR_RE = re.compile(
    r"^([a-zA-Z_][a-zA-Z0-9_.]*)\s*(=|!=|<>|>=|<=|>|<|IN\b)\s*(.+)$", re.IGNORECASE
)
_EXCLUDED_LINE_RE = re.compile(r"(?:不计入|排除|剔除|exclude|not\s+included)", re.IGNORECASE)
_UPPER_TOKEN_RE = re.compile(r"\b([A-Z][A-Z0-9_]{2,24})\b")
_DBT_JINJA_REF_RE = re.compile(r"\{\{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}")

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


_NON_ENTITY_HEADING_RE = re.compile(
    r"(?:排障|排查|口径|指标|告警数|公式|规则|流程|步骤|手册|说明|规范|SOP|"
    r"\brunbook\b|\bplaybook\b|\btroubleshooting\b|\bmetric\b|\bkpi\b|\balert\s*count\b)",
    re.IGNORECASE,
)


def _is_entity_heading(heading_leaf: str, has_english_hint: bool) -> bool:
    """True iff a Markdown heading describes an entity definition rather than a runbook/KPI section."""
    leaf = heading_leaf.strip()
    if not leaf or len(leaf) > 40:
        return False
    if _NON_ENTITY_HEADING_RE.search(leaf):
        return False
    return not (re.match(r"^\d+[\.\s、]", leaf) and not has_english_hint)


def _camel_class_name(raw_name: str) -> str:
    cleaned = raw_name.strip()
    # Preserve already-clean PascalCase identifiers (e.g. AppLog, AlertEvent, OrderItem)
    if (
        cleaned
        and cleaned[0].isupper()
        and any(ch.islower() for ch in cleaned)
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", cleaned)
    ):
        return cleaned
    stem = cleaned.lower()
    for p in _TABLE_PREFIXES:
        if stem.startswith(p) and len(stem) > len(p):
            stem = stem[len(p) :]
            break
    if stem.endswith("ies") and len(stem) > 3:
        stem = stem[:-3] + "y"
    elif stem.endswith("s") and not stem.endswith("ss") and len(stem) > 2:
        stem = stem[:-1]
    parts = [p for p in re.split(r"[_\-\s]+", stem) if p]
    return "".join(p.capitalize() for p in parts) or cleaned.capitalize()


def _identifier_words(text: str) -> set[str]:
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return set(re.findall(r"[a-z]+", separated.lower()))


def _infer_domain(name: str, extra_text: str = "") -> str:
    # Match identifiers, not substrings such as "ord" in "record" or "ship" in "membership".
    hay = f"{name} {extra_text}"
    words = _identifier_words(hay)
    if words & {"order", "orders", "ord", "cart", "checkout"} or "订单" in hay:
        return "order"
    if words & {
        "fulfill",
        "fulfillment",
        "ship",
        "shipment",
        "shipments",
        "shipping",
        "warehouse",
        "tracking",
        "delivery",
    } or any(k in hay for k in ("履约", "发货")):
        return "fulfillment"
    if words & {
        "settle",
        "settlement",
        "pay",
        "payment",
        "payments",
        "invoice",
        "invoices",
        "gmv",
        "billing",
        "finance",
    } or any(k in hay for k in ("结算", "财务", "支付")):
        return "finance"
    if words & {
        "customer",
        "customers",
        "user",
        "users",
        "member",
        "members",
        "account",
        "accounts",
    } or any(k in hay for k in ("客户", "用户")):
        return "customer"
    if words & {"product", "products", "sku", "item", "items", "catalog"} or "商品" in hay:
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
    metric_sections: list[dict[str, Any]] = field(default_factory=list)


def _infer_unit(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("usd", "美元", "$", "dollar")):
        return "USD"
    if any(k in low for k in ("cny", "rmb", "人民币", "元")):
        return "CNY"
    if any(k in low for k in ("rate", "ratio", "率", "%", "percent")):
        return "%"
    if any(k in low for k in ("count", "cnt", "数", "笔")):
        return "count"
    return ""


def _infer_time_grain(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("mrr", "monthly", "月", "month")):
        return "monthly"
    if any(k in low for k in ("daily", "dau", "日", "day")):
        return "daily"
    if any(k in low for k in ("arr", "annual", "yearly", "年")):
        return "yearly"
    return ""


def run_document_miner_agent(chunks: list[DocumentChunk]) -> DocExtraction:
    """Extract business concept descriptions, markdown status tables, metric definitions, and explicit rules from docs."""
    extraction = DocExtraction()

    for ch in chunks:
        # Skip raw code/SQL chunks when mining prose document rules & metric specs
        is_code_chunk = " > sql " in ch.heading_path or ch.source_anchor.startswith("repo:")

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
            if (
                col1.startswith(":---")
                or col1.startswith("---")
                or col1 in ("状态码", "代码", "Code", "Value")
            ):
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

        # 4. Extract business KPI / Metric definitions from PRD / spec documents
        if not is_code_chunk:
            heading_low = ch.heading_path.lower()
            content_low = ch.content.lower()
            if any(k in heading_low for k in _METRIC_HEADING_KW) and (
                "口径" in ch.content
                or "公式" in ch.content
                or "/" in ch.content
                or "=" in ch.content
                or any(k in content_low for k in ("mrr", "arr", "gmv", "revenue", "sum(", "count("))
            ):
                leaf_heading = ch.heading_path.split(">")[-1].strip()
                clean_title = re.sub(r"^\d+(?:\.\d+)*\s*", "", leaf_heading).strip()
                synonyms: list[str] = []
                if clean_title:
                    synonyms.append(clean_title)
                for pm in _PAREN_ANY_RE.findall(clean_title):
                    val = pm.strip()
                    if val and val not in synonyms:
                        synonyms.append(val)
                base_title = _PAREN_ANY_RE.sub("", clean_title).strip()
                if base_title and base_title not in synonyms:
                    synonyms.append(base_title)

                # Extract explicit filter expressions and arithmetic formulas from backticks
                filters: list[dict[str, str]] = []
                formulas: list[str] = []
                for expr_str in _BACKTICK_EXPR_RE.findall(ch.content):
                    expr_clean = expr_str.strip()
                    fm = _FILTER_EXPR_RE.match(expr_clean)
                    if fm:
                        filters.append(
                            {
                                "column": fm.group(1).split(".")[-1].lower(),
                                "operator": fm.group(2).upper(),
                                "rhs": fm.group(3).strip(),
                                "raw": expr_clean,
                            }
                        )
                    elif any(op in expr_clean for op in ("/", "*", "+", "-")):
                        formulas.append(expr_clean)

                # Extract explicitly excluded enum/status values
                excluded_statuses: list[str] = []
                for line in re.split(r"[。；;\n]|(?<=\.)\s+", ch.content):
                    if _EXCLUDED_LINE_RE.search(line):
                        for tok in _UPPER_TOKEN_RE.findall(line):
                            if (
                                tok
                                not in {
                                    "MRR",
                                    "ARR",
                                    "GMV",
                                    "PRD",
                                    "USD",
                                    "CNY",
                                    "SQL",
                                    "PII",
                                    "VIP",
                                    "SLA",
                                }
                                and tok not in excluded_statuses
                            ):
                                excluded_statuses.append(tok)

                # Collect key semantic tokens for cross-matching SQL models & code services
                key_tokens = {
                    t.lower()
                    for t in re.findall(
                        r"[A-Za-z][A-Za-z0-9_]{1,24}", f"{clean_title} {ch.heading_path}"
                    )
                    if t.lower() not in {"the", "and", "for", "with", "prd", "v2", "section"}
                }

                extraction.metric_sections.append(
                    {
                        "title": clean_title or leaf_heading,
                        "heading": ch.heading_path,
                        "anchor": ch.source_anchor,
                        "content": ch.content.strip(),
                        "synonyms": synonyms,
                        "filters": filters,
                        "formulas": formulas,
                        "excluded_statuses": excluded_statuses,
                        "unit": _infer_unit(f"{clean_title} {ch.content}"),
                        "time_grain": _infer_time_grain(f"{clean_title} {ch.content}"),
                        "key_tokens": key_tokens,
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
            cls_name = (
                re.sub(r"(Model|Entity|DAO|Record|Schema)$", "", matched_orm.name)
                or matched_orm.name
            )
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
            cand_heading = top_doc["heading"].split(">")[-1].strip()
            if _is_entity_heading(cand_heading, bool(top_doc.get("english_hint"))):
                display_name = cand_heading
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
            if matched_orm and matched_orm.name.lower() in (
                svc.description.lower() + str(svc.metadata_json).lower()
            ):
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

            # Check if column is an enum-like column (status/state/priority/stage/type/level/...) or matches a code enum by name
            col_low = col.name.lower()
            col_norm = re.sub(r"[^a-z0-9]", "", col_low)
            enum_name_hit = any(
                re.sub(r"[^a-z0-9]", "", ce.name.lower()) in (col_norm, f"{re.sub(r'[^a-z0-9]', '', cls_name.lower())}{col_norm}")
                or re.sub(r"[^a-z0-9]", "", ce.name.lower()).endswith(col_norm)
                for ce in code_enums
                if len(col_norm) >= 4
            )
            is_enum_candidate_col = enum_name_hit or any(
                k in col_low
                for k in (
                    "status",
                    "state",
                    "type",
                    "tier",
                    "priority",
                    "level",
                    "stage",
                    "phase",
                    "category",
                    "kind",
                    "mode",
                    "role",
                    "result",
                    "decision",
                    "grade",
                    "severity",
                    "risk",
                )
            )
            if is_enum_candidate_col and (top_vals or enum_name_hit):
                if top_vals:
                    evidences.append(
                        EvidenceAnchor(
                            type="db_stats",
                            ref=col.source_anchor,
                            summary=(
                                f"字段 `{tbl.name}.{col.name}` 实测值分布: "
                                + ", ".join(
                                    f"{v['value']}({int(v['ratio'] * 100)}%)" for v in top_vals[:6]
                                )
                            ),
                        )
                    )

                # Match against Codebase Enums using combined name affinity + value overlap scoring
                matched_enum: PhysicalAsset | None = None
                best_enum_score = 0.0
                cls_norm = re.sub(r"[^a-z0-9]", "", cls_name.lower())
                for ce in code_enums:
                    members = ce.metadata_json.get("members") or {}
                    code_vals = {str(m.get("value")) for m in members.values() if m.get("value") is not None}
                    ce_norm = re.sub(r"[^a-z0-9]", "", ce.name.lower())
                    name_score = 0.0
                    if ce_norm in (col_norm, f"{cls_norm}{col_norm}"):
                        name_score = 3.0
                    elif len(col_norm) >= 4 and (ce_norm.endswith(col_norm) or col_norm.endswith(ce_norm)):
                        name_score = 2.0
                    elif col_low.endswith("_status") and ce_norm.startswith(col_low.split("_")[0]):
                        name_score = 2.5

                    overlap_cnt = len(code_vals & db_val_set) if (code_vals and db_val_set) else 0
                    val_score = (overlap_cnt / max(1, len(db_val_set))) * 2.0 if overlap_cnt else 0.0

                    # Require either strong name match OR value overlap
                    total_score = name_score + val_score
                    if (name_score >= 2.0 or overlap_cnt >= 1) and total_score > best_enum_score:
                        best_enum_score = total_score
                        matched_enum = ce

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
                    if doc_vals and (
                        len(doc_vals & db_val_set) >= 1
                        or len(doc_vals & set(code_val_map.keys())) >= 2
                    ):
                        matched_doc_enum = de
                        break

                # Conflict Check A: Undocumented DB values not in Code or Doc
                known_vals = set(code_val_map.keys()) | (
                    set(matched_doc_enum["entries"].keys()) if matched_doc_enum else set()
                )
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
                                    {
                                        "kind": "column",
                                        "anchor": col.source_anchor,
                                        "values": unknown_db_vals,
                                    },
                                    *(
                                        [
                                            {
                                                "kind": "code_enum",
                                                "anchor": matched_enum.source_anchor,
                                            }
                                        ]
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
                    for shared_val in sorted(
                        set(code_val_map.keys()) & set(matched_doc_enum["entries"].keys())
                    ):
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
                                        {
                                            "kind": "code_enum",
                                            "anchor": matched_enum.source_anchor,
                                            "value": code_val_map[shared_val]["label"],
                                            "class_name": cls_name,
                                            "field": col.name,
                                            "code": shared_val,
                                        },
                                        {
                                            "kind": "doc_table",
                                            "anchor": matched_doc_enum["anchor"],
                                            "value": doc_label,
                                        },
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

            is_pii = sensitive(col.name)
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
            else (
                TriageBucket.P2_BATCH
                if confidence >= 0.92 and not alternatives
                else TriageBucket.P1_CORE
            )
        )

        pk_candidates = list(tbl.metadata_json.get("primary_key") or [])
        if not pk_candidates:
            pk_candidates = [
                c.name for c in tbl_cols if c.metadata_json.get("is_primary_key")
            ]
        if not pk_candidates and tbl_cols:
            tbl_tail = tbl.name.lower().split("_")[-1]
            tbl_sing = tbl_tail[:-1] if tbl_tail.endswith("s") and len(tbl_tail) > 2 else tbl_tail
            inferred_id = next(
                (
                    c.name
                    for c in tbl_cols
                    if c.name.lower() in ("id", f"{tbl_sing}_id", f"{tbl.name.lower()}_id")
                ),
                None,
            )
            if not inferred_id:
                inferred_id = next(
                    (c.name for c in tbl_cols if c.name.lower().endswith("_id")),
                    tbl_cols[0].name,
                )
            if inferred_id:
                pk_candidates = [inferred_id]
        primary_key_col = pk_candidates[0] if pk_candidates else ""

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
                    "entity_kind": "entity",
                    "identifier_field": primary_key_col or None,
                    "synonyms": list({tbl.name, *([matched_orm.name] if matched_orm else [])}),
                    "properties": prop_specs,
                    "groundings": [
                        {
                            "asset_id": str(tbl.id),
                            "link_type": "r2rml_table",
                            "mapping_spec": {
                                "table": tbl.name,
                                "qualified_table": tbl.qualified_name,
                                "primary_key": primary_key_col or "id",
                            },
                        },
                        *(
                            [
                                {
                                    "asset_id": str(matched_orm.id),
                                    "link_type": "code_orm",
                                    "mapping_spec": {
                                        "model": matched_orm.name,
                                        "anchor": matched_orm.source_anchor,
                                    },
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

    # --- Mine Semantic Relations from Explicit FKs, ORM FKs, Implicit FKs, and SQL JOINs ---
    seen_relations: dict[tuple[str, str, str, str], MinedProposal] = {}
    seen_rel_names: set[str] = set()

    def _role_relation_name(
        src_cls: str,
        dst_cls: str,
        src_col: str,
        dst_col: str,
        verb: str = "References",
        orm_rel_attr: str = "",
    ) -> str:
        """Build a clean, collision-free relation name preserving multi-role FK semantics."""
        if orm_rel_attr:
            return f"{src_cls}_{_camel_class_name(orm_rel_attr)}"
        col_low = src_col.lower()
        dst_low = dst_cls.lower()
        stem = col_low[:-3] if col_low.endswith("_id") else col_low
        # Role-specific column (e.g. analyzer_id -> Case_Analyzer -> User, case_no -> Case_ByCaseNo)
        if stem and stem != dst_low and stem != f"{dst_low}s" and not dst_low.endswith(stem):
            role_part = _camel_class_name(stem)
            if col_low.endswith("_id"):
                return f"{src_cls}{role_part}{dst_cls}"
            return f"{src_cls}{verb}{dst_cls}By{role_part}"
        return f"{src_cls}{verb}{dst_cls}"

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
        resolution_spec: dict[str, Any] | None = None,
    ) -> None:
        src_cls = table_to_class.get(src_tbl_short.lower())
        dst_cls = table_to_class.get(dst_tbl_short.lower())
        if not src_cls or not dst_cls or src_cls == dst_cls:
            return
        src_field = str((resolution_spec or {}).get("source_field") or "")
        dst_field = str((resolution_spec or {}).get("target_field") or "")
        # Deduplicate by actual join columns so multi-role FKs (e.g. 13 Case->User roles) all survive!
        key = (src_cls, dst_cls, src_field.lower() or rel_name, dst_field.lower())
        if key in seen_relations:
            prior = seen_relations[key].dossier.evidences
            prior.extend(e for e in evidences if e not in prior)
            return
        # Ensure unique IRI/name across the ontology
        final_rel_name = rel_name
        if final_rel_name in seen_rel_names:
            suffix = _camel_class_name(src_field) if src_field else src_cls
            final_rel_name = (
                f"{src_cls}_{rel_name}_{suffix}"
                if not rel_name.startswith(src_cls)
                else f"{rel_name}By{suffix}"
            )
        seen_rel_names.add(final_rel_name)
        bucket = TriageBucket.P1_CORE if (open_q or confidence < 0.9) else TriageBucket.P2_BATCH
        rel_payload: dict[str, Any] = {
            "iri": f"{base_iri}{final_rel_name}",
            "name": final_rel_name,
            "source_class_name": src_cls,
            "target_class_name": dst_cls,
            "cardinality": cardinality.value,
            "description": rationale,
            "join_hint": join_hint,
        }
        if resolution_spec:
            rel_payload["resolution_spec_json"] = resolution_spec
        bundle.proposals.append(
            MinedProposal(
                operation="create",
                entity_kind="relation",
                domain_tag=_infer_domain(f"{src_cls} {dst_cls}"),
                triage_bucket=bucket,
                payload=rel_payload,
                dossier=DecisionDossier(
                    rationale=rationale,
                    confidence=round(confidence, 2),
                    evidences=evidences,
                    open_questions=open_q or [],
                ),
            )
        )

        seen_relations[key] = bundle.proposals[-1]

    # Build lookup of ORM relationship attribute names per (table, fk_col)
    orm_rel_attr_map: dict[tuple[str, str], str] = {}
    model_to_table: dict[str, str] = {}
    for orm_a in orm_models:
        mt = str(orm_a.metadata_json.get("mapped_table") or "").split(".")[-1].lower()
        if mt:
            model_to_table[orm_a.name.lower()] = mt
            for rinfo in orm_a.metadata_json.get("relationships") or []:
                fk_c = str(rinfo.get("foreign_key") or "").lower()
                attr = str(rinfo.get("attr") or "").strip()
                if fk_c and attr:
                    orm_rel_attr_map[(mt, fk_c)] = attr

    # 1. Explicit Database Foreign Keys
    for tbl in tables:
        src_cls_name = table_to_class.get(tbl.name.lower()) or _camel_class_name(tbl.name)
        for col_name, fk in (tbl.metadata_json.get("foreign_keys") or {}).items():
            ref_tbl = str(fk.get("referred_table", "")).split(".")[-1]
            ref_col = str(fk.get("referred_column", "id"))
            dst_cls = table_to_class.get(ref_tbl.lower())
            if dst_cls:
                orm_attr = orm_rel_attr_map.get((tbl.name.lower(), col_name.lower()), "")
                rel_name = _role_relation_name(
                    src_cls_name, dst_cls, col_name, ref_col, verb="BelongsTo", orm_rel_attr=orm_attr
                )
                _add_relation(
                    tbl.name,
                    ref_tbl,
                    rel_name,
                    f"{tbl.name}.{col_name} = {ref_tbl}.{ref_col}",
                    0.96,
                    [
                        EvidenceAnchor(
                            type="db_schema",
                            ref=f"{tbl.source_anchor}.{col_name}",
                            summary=f"物理外键约束 `{tbl.name}.{col_name} -> {ref_tbl}.{ref_col}`",
                        )
                    ],
                    f"基于数据库显式外键约束建立 `{src_cls_name}` 通过 `{col_name}` 指向 `{dst_cls}` 的关联关系。",
                    resolution_spec={
                        "strategy": "foreign_key",
                        "source_field": col_name,
                        "target_field": ref_col,
                    },
                )

    # 1b. Code ORM Foreign Keys (SQLAlchemy ForeignKey / SQLModel / Django)
    table_col_sets: dict[str, set[str]] = {
        tbl.name.lower(): {c.name.lower() for c in columns_by_parent.get(tbl.id, [])}
        for tbl in tables
    }
    for orm_a in orm_models:
        src_tbl = str(orm_a.metadata_json.get("mapped_table") or "").split(".")[-1]
        if not src_tbl or src_tbl.lower() not in table_to_class:
            continue
        src_cls_name = table_to_class[src_tbl.lower()]
        phys_cols = table_col_sets.get(src_tbl.lower(), set())
        for fk in orm_a.metadata_json.get("foreign_keys") or []:
            col_name = str(fk.get("column") or "").strip()
            if not col_name or (phys_cols and col_name.lower() not in phys_cols):
                continue  # Ignore stale/zombie ORM columns that do not exist in physical DB
            ref_tbl = str(fk.get("target_table") or "").split(".")[-1]
            if not ref_tbl and fk.get("target_model"):
                ref_tbl = model_to_table.get(str(fk["target_model"]).lower(), "")
            ref_col = str(fk.get("target_column") or "id")
            dst_cls = table_to_class.get(ref_tbl.lower())
            if not dst_cls:
                continue
            orm_attr = orm_rel_attr_map.get((src_tbl.lower(), col_name.lower()), "")
            rel_name = _role_relation_name(
                src_cls_name, dst_cls, col_name, ref_col, verb="References", orm_rel_attr=orm_attr
            )
            _add_relation(
                src_tbl,
                ref_tbl,
                rel_name,
                f"{src_tbl}.{col_name} = {ref_tbl}.{ref_col}",
                0.93,
                [
                    EvidenceAnchor(
                        type="code_ast",
                        ref=orm_a.source_anchor,
                        summary=f"ORM 模型 `{orm_a.name}.{col_name}` 声明外键指向 `{ref_tbl}.{ref_col}`",
                    )
                ],
                f"基于代码 ORM 模型 `{orm_a.name}` 外键声明建立 `{src_cls_name}` 通过 `{col_name}` 指向 `{dst_cls}` 的关联关系。",
                resolution_spec={
                    "strategy": "foreign_key",
                    "source_field": col_name,
                    "target_field": ref_col,
                },
            )

    # 2. Implicit Foreign Keys (naming, business keys, value inclusion, actor roles)
    for ifk in implicit_fks:
        src_tbl = str(ifk.metadata_json.get("source_table", "")).split(".")[-1]
        src_col = str(ifk.metadata_json.get("source_column", ""))
        dst_tbl = str(ifk.metadata_json.get("target_table", "")).split(".")[-1]
        dst_col = str(ifk.metadata_json.get("target_column", "id"))
        heuristic = str(ifk.metadata_json.get("heuristic") or "naming_and_pk_match")
        src_cls_name = table_to_class.get(src_tbl.lower()) or _camel_class_name(src_tbl)
        dst_cls = table_to_class.get(dst_tbl.lower())
        if dst_cls:
            orm_attr = orm_rel_attr_map.get((src_tbl.lower(), src_col.lower()), "")
            rel_name = _role_relation_name(
                src_cls_name, dst_cls, src_col, dst_col, verb="References", orm_rel_attr=orm_attr
            )
            _add_relation(
                src_tbl,
                dst_tbl,
                rel_name,
                f"{src_tbl}.{src_col} = {dst_tbl}.{dst_col}",
                float(ifk.stats_json.get("confidence", 0.82)),
                [
                    EvidenceAnchor(
                        type="implicit_fk",
                        ref=ifk.source_anchor,
                        summary=f"推断隐式关联 `{src_tbl}.{src_col} -> {dst_tbl}.{dst_col}`（{heuristic}）",
                    )
                ],
                f"通过 {heuristic} 发现 `{src_tbl}.{src_col}` 逻辑关联 `{dst_tbl}.{dst_col}`。",
                open_q=[
                    f"请确认 `{src_tbl}.{src_col} = {dst_tbl}.{dst_col}` 是否为正式业务关联且无孤儿脏数据？"
                ],
                resolution_spec={
                    "strategy": "foreign_key",
                    "source_field": src_col,
                    "target_field": dst_col,
                },
            )

    # 3. SQL / dbt Model JOINs & WHERE Filter Business Rules
    for sql_a in sql_models:
        ref_tables = [
            t.split(".")[-1].lower() for t in sql_a.metadata_json.get("referenced_tables", [])
        ]
        for source, source_field, target, key_col in join_pairs(
            sql_a.metadata_json.get("sql_text") or ""
        ):
            if source not in table_to_class or target not in table_to_class:
                continue
            normalized = f"{source}.{source_field} = {target}.{key_col}"
            _add_relation(
                source,
                target,
                _role_relation_name(
                    table_to_class[source], table_to_class[target], source_field, key_col
                ),
                normalized,
                0.91,
                [
                    EvidenceAnchor(
                        type="code_sql",
                        ref=sql_a.source_anchor,
                        summary=f"{sql_a.name} · {normalized}",
                    )
                ],
                f"从 {sql_a.name} 的连接条件解析两端字段",
                resolution_spec={
                    "strategy": "foreign_key",
                    "source_field": source_field,
                    "target_field": key_col,
                },
            )

        for w_clause in sql_a.metadata_json.get("where_filters") or []:
            if w_clause.strip():
                bundle.proposals.append(
                    MinedProposal(
                        operation="create",
                        entity_kind="rule",
                        domain_tag=_infer_domain(sql_a.name, " ".join(ref_tables)),
                        triage_bucket=TriageBucket.P1_CORE,
                        payload={
                            "name": f"default_filter_{sql_a.name}",
                            "rule_type": RuleType.FILTER.value,
                            "description": f"来自 SQL 模型 `{sql_a.name}` 的默认有效数据过滤规则",
                            "expression": w_clause,
                            "target_class_name": table_to_class.get(ref_tables[0])
                            if ref_tables
                            else None,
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
        meta = dict(ep.metadata_json or {})
        method = str(meta.get("method", "GET")).upper()
        path_str = str(meta.get("path", ""))
        # Declarative endpoints explicitly modeled as read-only query operators (e.g. search_logs,
        # query_metrics, search_code) attach to a core Object rather than creating an artificial class.
        is_query_operator = (
            str(meta.get("kind") or "").lower() == "operator"
            or bool(meta.get("bound_class"))
            or str(meta.get("entity_kind") or "").lower() == "operator"
        )
        if is_query_operator:
            op_name = str(ep.name or f"{method.lower()}_{path_str.strip('/').replace('/', '_')}")
            bound_raw = str(meta.get("bound_class") or "").strip()
            bound_cls_name = (
                table_to_class.get(bound_raw.lower()) or _camel_class_name(bound_raw)
                if bound_raw
                else None
            )
            op_binding_spec: dict[str, Any] = {
                "method": method,
                "path": path_str,
                "base_url": meta.get("base_url", ""),
                "parameters": meta.get("parameters") or [],
            }
            if meta.get("param_map"):
                op_binding_spec["param_map"] = dict(meta["param_map"])
            if meta.get("body_template") is not None:
                op_binding_spec["body_template"] = meta["body_template"]
            if meta.get("items_path"):
                op_binding_spec["items_path"] = str(meta["items_path"])
            if meta.get("response_fields"):
                op_binding_spec["response_fields"] = list(meta["response_fields"])
            op_input_schema = dict(meta.get("input_schema") or {})
            if not op_input_schema and meta.get("parameters"):
                op_input_schema = {
                    "type": "object",
                    "properties": {
                        str(prm["name"]): {"type": str(prm.get("type") or "string")}
                        for prm in (meta.get("parameters") or [])
                        if isinstance(prm, dict) and prm.get("name")
                    },
                }
            op_domain = _infer_domain(op_name, f"{bound_cls_name or ''} {path_str} {ep.description}")
            bundle.proposals.append(
                MinedProposal(
                    operation="create",
                    entity_kind="operator",
                    domain_tag=op_domain,
                    triage_bucket=TriageBucket.P1_CORE,
                    payload={
                        "iri": f"{base_iri}op/{op_name}",
                        "name": op_name,
                        "display_name": f"{bound_cls_name}.{op_name}" if bound_cls_name else op_name,
                        "bound_class_name": bound_cls_name,
                        "data_source_id": str(ep.data_source_id),
                        "description": ep.description or f"只读查询算子：{method} {path_str}",
                        "domain_tag": op_domain,
                        "binding_kind": "rest_api",
                        "binding_spec_json": op_binding_spec,
                        "input_schema_json": op_input_schema,
                        "query_contract_json": dict(meta.get("query_contract") or {}),
                    },
                    dossier=DecisionDossier(
                        rationale=(
                            f"从只读 REST 接口 `{method} {path_str}` 归纳出只读查询算子 `{op_name}`"
                            + (f"（挂载于对象 `{bound_cls_name}`）" if bound_cls_name else "（领域级算子）")
                            + "，运行时通过 `query operator` 免审批直连执行。"
                        ),
                        confidence=0.9,
                        evidences=[
                            EvidenceAnchor(
                                type="code_ast",
                                ref=ep.source_anchor,
                                summary=f"只读查询算子端点 `{method} {path_str}`",
                            )
                        ],
                    ),
                )
            )
            continue

        # Derive clean entity name from response_schema_ref, declarative name, or last static path segment
        schema_ref = str(meta.get("response_schema_ref", ""))
        raw_ent = schema_ref.rsplit("/", 1)[-1] if "/" in schema_ref else ""
        if not raw_ent and meta.get("declarative") and ep.name:
            raw_ent = ep.name
        if not raw_ent:
            segs = [s for s in path_str.split("/") if s and not s.startswith("{")]
            raw_ent = segs[-1] if segs else ep.name
        cls_name = _camel_class_name(raw_ent)
        if cls_name in pinned_class_names or any(
            p.entity_kind == "class" and p.payload.get("name") == cls_name for p in bundle.proposals
        ):
            continue

        contract = api_contracts.get(raw_ent.lower())
        prop_specs: list[dict[str, Any]] = []
        seen_props: set[str] = set()
        if contract is not None:
            for p_def in contract.metadata_json.get("properties") or []:
                pname = str(p_def["name"])
                seen_props.add(pname)
                prop_specs.append(
                    {
                        "name": pname,
                        "xsd_type": sql_type_to_xsd(str(p_def.get("type", "string"))),
                        "description": str(
                            p_def.get("description") or f"API field `{pname}`"
                        ),
                        "enum_values": {
                            str(v): {"label": str(v)} for v in (p_def.get("enum") or [])
                        },
                        "is_required": bool(p_def.get("required", False)),
                        "is_pii": False,
                    }
                )
        for rf in meta.get("response_fields") or []:
            if isinstance(rf, dict) and rf.get("name"):
                pname = str(rf["name"])
                if pname not in seen_props:
                    seen_props.add(pname)
                    prop_specs.append(
                        {
                            "name": pname,
                            "xsd_type": sql_type_to_xsd(str(rf.get("type", "string"))),
                            "description": str(rf.get("description") or f"API field `{pname}`"),
                            "enum_values": {},
                            "is_required": bool(rf.get("required", False)),
                            "is_pii": False,
                        }
                    )
            elif isinstance(rf, str) and rf not in seen_props:
                seen_props.add(rf)
                prop_specs.append(
                    {
                        "name": rf,
                        "xsd_type": "xsd:string",
                        "description": f"API field `{rf}`",
                        "enum_values": {},
                        "is_required": False,
                        "is_pii": False,
                    }
                )

        entity_kind_val = (
            "observation" if str(meta.get("entity_kind", "entity")).lower() == "observation" else "entity"
        )
        identifier_field = str(meta.get("identifier_field") or "")
        query_contract = dict(meta.get("query_contract") or {})

        mapping_spec: dict[str, Any] = {
            "method": method,
            "path": path_str,
            "base_url": meta.get("base_url", ""),
            "parameters": meta.get("parameters") or [],
        }
        if meta.get("param_map"):
            mapping_spec["param_map"] = dict(meta["param_map"])
        if meta.get("body_template") is not None:
            mapping_spec["body_template"] = meta["body_template"]
        if meta.get("items_path"):
            mapping_spec["items_path"] = str(meta["items_path"])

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
                    "description": ep.description
                    or f"Federated REST API {entity_kind_val} served by {method} {path_str}",
                    "domain_tag": domain_tag,
                    "entity_kind": entity_kind_val,
                    "identifier_field": identifier_field,
                    "query_contract_json": query_contract,
                    "synonyms": [ep.name, path_str],
                    "properties": prop_specs,
                    "groundings": [
                        {
                            "asset_id": str(ep.id),
                            "link_type": "api_endpoint",
                            "mapping_spec": mapping_spec,
                        }
                    ],
                },
                dossier=DecisionDossier(
                    rationale=f"从只读 REST 端点 `{method} {path_str}` 归纳出联邦本体对象 `{cls_name}`（{entity_kind_val}），运行时采用 Keep-Data-In-Place 直连查询。",
                    confidence=0.86,
                    evidences=[
                        EvidenceAnchor(
                            type="code_ast",
                            ref=ep.source_anchor,
                            summary=f"REST API 端点 `{method} {path_str}`: {ep.description}",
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
                "xsd_type": sql_type_to_xsd(str(v.get("type", "string")))
                if isinstance(v, dict)
                else "xsd:string",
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

    # 4c. Agent Automatic Metric Mining (SQLGlot AST + PRD Docs) & Cross-Source Metric Conflict Detection
    sql_chunks_by_anchor: dict[str, str] = {}
    sql_chunks_by_parent: dict[uuid.UUID, list[DocumentChunk]] = {}
    code_chunks: list[DocumentChunk] = []
    for ch in chunks:
        if " > sql " in ch.heading_path:
            sql_chunks_by_anchor[ch.source_anchor] = ch.content
            sql_chunks_by_parent.setdefault(ch.asset_id, []).append(ch)
        elif ch.source_anchor.startswith("repo:"):
            code_chunks.append(ch)

    col_names_by_table: dict[str, set[str]] = {}
    for tbl_short, tbl_asset in table_by_short.items():
        col_names_by_table[tbl_short] = {
            c.name.lower() for c in columns_by_parent.get(tbl_asset.id, [])
        }

    # Detect Code vs. PRD Metric Definition Conflicts first so mined metrics can reference them
    metric_conflict_notes: dict[str, list[str]] = {}
    seen_metric_conflicts: set[str] = set()
    for sec in doc_ext.metric_sections:
        excluded_vals = [v.upper() for v in sec.get("excluded_statuses") or []]
        key_tokens: set[str] = set(sec.get("key_tokens") or set())
        if not excluded_vals or not key_tokens:
            continue
        # Search SERVICE_RULE assets and code chunks for references to the metric + excluded status
        for svc in services:
            svc_hay = f"{svc.name} {svc.description} {svc.metadata_json}".lower()
            if not any(tok in svc_hay for tok in key_tokens if len(tok) >= 3):
                continue
            # Inspect all matching code chunks in the same file / parent (order-independent)
            matched_chunks = [
                c
                for c in code_chunks
                if c.asset_id == svc.parent_id or svc.name.split(".")[-1] in c.content
            ]
            code_body = "\n".join(c.content for c in matched_chunks) if matched_chunks else svc_hay
            offending = [ev for ev in excluded_vals if ev in code_body.upper()]
            if offending:
                ckey = f"{sec['title']}::{svc.name}"
                if ckey in seen_metric_conflicts:
                    continue
                seen_metric_conflicts.add(ckey)
                off_str = ", ".join(offending)
                conflict_title = f"指标口径冲突: {sec['title']}（代码 `{svc.name}` vs 文档）"
                conflict_desc = (
                    f"PRD 文档《{sec['heading']}》明确规定 `{sec['title']}` 不计入 `{off_str}`，"
                    f"但后端代码 `{svc.name}` 实际将该状态纳入统计口径。发布指标前需业务与研发确认以哪一方为准。"
                )
                open_q = (
                    f"指标 `{sec['title']}` 的官方计算口径是否应严格遵循 PRD 排除 `{off_str}`，"
                    f"还是与后端服务 `{svc.name}` 保持一致？"
                )
                bundle.conflicts.append(
                    MinedConflict(
                        title=conflict_title,
                        conflict_type=ConflictType.DEFINITION_CONFLICT,
                        severity=ConflictSeverity.HIGH,
                        description=conflict_desc,
                        involved_refs=[
                            {
                                "source": "docs",
                                "ref": sec["anchor"],
                                "excluded_statuses": offending,
                            },
                            {"source": "code", "ref": svc.source_anchor, "service": svc.name},
                        ],
                        domain_tag=_infer_domain(sec["title"], sec["content"]),
                        open_question=open_q,
                        evidences=[
                            EvidenceAnchor(
                                type="doc_quote",
                                ref=sec["anchor"],
                                summary=f"PRD 文档口径定义: {sec['content'][:220]}",
                            ),
                            EvidenceAnchor(
                                type="code_ast",
                                ref=svc.source_anchor,
                                summary=f"代码服务 `{svc.name}` 包含被 PRD 排除的状态 `{off_str}`",
                            ),
                        ],
                    )
                )
                metric_conflict_notes.setdefault(sec["anchor"], []).append(open_q)

    # Extract First-Class Governed Metrics from SQL Models (aligned with PRD definitions)
    seen_metric_names: set[str] = set()
    matched_prd_anchors: set[str] = set()
    metrics_mined = 0

    def _find_matching_prd_metric(metric_alias: str, expr_sql: str) -> dict[str, Any] | None:
        alias_tokens = {
            t.lower()
            for t in re.split(r"[_\-\s]+", metric_alias)
            if len(t) >= 3
            and t.lower() not in {"usd", "cny", "cnt", "count", "sum", "avg", "total", "net"}
        }
        best: dict[str, Any] | None = None
        best_score = 0
        for sec in doc_ext.metric_sections:
            sec_tokens = {t for t in sec.get("key_tokens") or set() if len(t) >= 3}
            overlap = len(alias_tokens & sec_tokens)
            # Also check if PRD formula columns appear in expression
            for formula in sec.get("formulas") or []:
                col_tok = formula.split("/")[0].strip().lower()
                if col_tok and col_tok in expr_sql.lower():
                    overlap += 2
            if overlap > best_score:
                best_score = overlap
                best = sec
        return best if best_score > 0 else None

    for sql_a in sql_models:
        raw_sql = str(sql_a.metadata_json.get("sql_text") or "").strip()
        if not raw_sql:
            raw_sql = sql_chunks_by_anchor.get(sql_a.source_anchor, "")
        if not raw_sql and sql_a.parent_id is not None:
            for ch in sql_chunks_by_parent.get(sql_a.parent_id, []):
                if sql_a.name in ch.heading_path:
                    raw_sql = ch.content
                    break
        if not raw_sql:
            continue

        cleaned_sql = _DBT_JINJA_REF_RE.sub(r"\1", raw_sql).strip().rstrip(";")
        try:
            parsed = sqlglot.parse_one(cleaned_sql)
        except Exception:
            continue
        if not isinstance(parsed, sql_exp.Select):
            continue

        # Collect table aliases in this SELECT
        table_aliases: dict[str, str] = {}
        ref_tables_in_sql: list[str] = []
        for tbl_node in parsed.find_all(sql_exp.Table):
            t_short = tbl_node.name.lower()
            if not t_short:
                continue
            if t_short not in ref_tables_in_sql:
                ref_tables_in_sql.append(t_short)
            table_aliases[t_short] = tbl_node.alias or tbl_node.name

        # Collect candidate metric expressions: explicit aggregates first, then derived monetary expressions
        metric_candidates: list[tuple[str, Any, bool]] = []
        for proj in parsed.expressions:
            has_agg = any(True for _ in proj.find_all(sql_exp.AggFunc))
            if has_agg:
                alias_name = proj.alias or ""
                if not alias_name:
                    alias_name = f"{sql_a.name}_metric"
                metric_candidates.append((alias_name.lower(), proj.copy(), True))

        # A detail join can repeat the parent amount. Never infer an additive metric from a joined projection.
        if not metric_candidates and not parsed.args.get("joins") and not parsed.args.get("group"):
            for proj in parsed.expressions:
                alias_name = (proj.alias or "").lower()
                if _identifier_words(alias_name) & {
                    "gmv",
                    "mrr",
                    "arr",
                    "revenue",
                    "amount",
                    "sales",
                }:
                    inner = proj.this.copy() if isinstance(proj, sql_exp.Alias) else proj.copy()
                    target_alias = f"total_{alias_name}"
                    wrapped = sql_exp.alias_(
                        sql_exp.func("ROUND", sql_exp.Sum(this=inner), sql_exp.Literal.number(2)),
                        target_alias,
                    )
                    metric_candidates.append((target_alias.lower(), wrapped, False))

        for raw_alias, proj_expr, was_agg in metric_candidates:
            prd_sec = _find_matching_prd_metric(raw_alias, proj_expr.sql())
            metric_name = raw_alias
            if prd_sec is not None:
                matched_prd_anchors.add(prd_sec["anchor"])
                if "active" in prd_sec["title"].lower() and not metric_name.startswith("active_"):
                    metric_name = f"active_{metric_name}"
            metric_name = re.sub(r"[^a-z0-9_]+", "_", metric_name.lower()).strip("_")
            if not metric_name or metric_name in seen_metric_names:
                continue

            # Build scalar Tier-1 SELECT preserving FROM / JOIN / WHERE, dropping GROUP BY / ORDER / LIMIT
            scalar_select = parsed.copy()
            if isinstance(proj_expr, sql_exp.Alias):
                proj_expr.set("alias", sql_exp.to_identifier(metric_name))
            else:
                proj_expr = sql_exp.alias_(proj_expr, metric_name)
            scalar_select.set("expressions", [proj_expr])
            scalar_select.set("group", None)
            scalar_select.set("having", None)
            scalar_select.set("order", None)
            scalar_select.set("limit", None)
            raw_scalar_sql = scalar_select.sql()

            # Align official PRD WHERE filters if missing from SQL model
            applied_prd_filters: list[str] = []
            if prd_sec is not None:
                for flt in prd_sec.get("filters") or []:
                    col_name = flt["column"]

                    # Find which referenced table owns this column so we qualify cleanly
                    owner_alias: str | None = None
                    for t_short in ref_tables_in_sql:
                        if col_name in col_names_by_table.get(t_short, set()):
                            owner_alias = table_aliases.get(t_short, t_short)
                            break
                    if owner_alias is None:
                        continue
                    qualified_filter = (
                        f"{owner_alias}.{flt['raw']}"
                        if len(ref_tables_in_sql) > 1 or owner_alias != ref_tables_in_sql[0]
                        else flt["raw"]
                    )
                    try:
                        # A wider IN or OR predicate is not proof that the approved restriction applies.
                        where = scalar_select.args.get("where")
                        predicate = sqlglot.parse_one(qualified_filter)
                        if where and predicate in list(
                            where.this.flatten()
                            if isinstance(where.this, sql_exp.And)
                            else [where.this]
                        ):
                            continue
                        scalar_select = scalar_select.where(predicate)
                        applied_prd_filters.append(qualified_filter)
                    except Exception as exc:
                        raise ValueError("文档筛选条件无法验证，请核对口径") from exc

            final_sql = scalar_select.sql()
            verdict = validate_sql_firewall(final_sql, max_rows=50)
            if not verdict.allowed:
                continue

            # Map referenced physical tables -> Ontology Classes for Metric-to-Class Lineage
            dependent_classes: list[str] = []
            metric_groundings: list[dict[str, Any]] = [
                {
                    "asset_id": str(sql_a.id),
                    "link_type": "code_sql",
                    "mapping_spec": {"sql_model": sql_a.name, "projection": metric_name},
                }
            ]
            for t_short in ref_tables_in_sql:
                cls_nm = table_to_class.get(t_short)
                if cls_nm and cls_nm not in dependent_classes:
                    dependent_classes.append(cls_nm)
                t_asset = table_by_short.get(t_short)
                if t_asset is not None:
                    metric_groundings.append(
                        {
                            "asset_id": str(t_asset.id),
                            "link_type": "r2rml_table",
                            "mapping_spec": {"table": t_asset.name},
                        }
                    )

            synonyms: list[str] = [metric_name]
            if raw_alias != metric_name:
                synonyms.append(raw_alias)
            if prd_sec is not None:
                for syn in prd_sec.get("synonyms") or []:
                    if syn and syn not in synonyms:
                        synonyms.append(syn)
                if "mrr" in _identifier_words(metric_name):
                    for word in ("有效", "官方"):
                        if word in prd_sec["content"] or word in prd_sec["title"]:
                            synonyms.append(f"{word}MRR")
                    if "月经常性收入" in prd_sec["title"]:
                        synonyms.append("月经常性收入")
            elif "count" in metric_name:
                synonyms.extend([f"{dependent_classes[0]}数量" if dependent_classes else "记录数"])

            unit = (prd_sec["unit"] if prd_sec and prd_sec.get("unit") else "") or _infer_unit(
                f"{metric_name} {sql_a.name}"
            )
            time_grain = (
                prd_sec["time_grain"] if prd_sec and prd_sec.get("time_grain") else ""
            ) or _infer_time_grain(f"{metric_name} {sql_a.name}")
            display_name = prd_sec["title"] if prd_sec else metric_name
            desc = (
                f"Agent 自动挖掘自 SQL 模型 `{sql_a.name}`"
                + (f" 并对齐 PRD《{prd_sec['title']}》官方口径" if prd_sec else "")
                + (
                    f"（已补全过滤条件 `{' AND '.join(applied_prd_filters)}`）"
                    if applied_prd_filters
                    else ""
                )
                + f"；依赖本体类：{', '.join(dependent_classes) or '物理表'}。"
            )

            evidences = [
                EvidenceAnchor(
                    type="code_sql",
                    ref=sql_a.source_anchor,
                    summary=f"从 SQL 模型 `{sql_a.name}` 提取{'聚合' if was_agg else '派生金额'}指标 `{raw_alias}`",
                )
            ]
            if prd_sec is not None:
                evidences.append(
                    EvidenceAnchor(
                        type="doc_quote",
                        ref=prd_sec["anchor"],
                        summary=f"PRD《{prd_sec['heading']}》口径规范: {prd_sec['content'][:200]}",
                    )
                )

            rejected_alts: list[RejectedAlternative] = []
            if applied_prd_filters:
                rejected_alts.append(
                    RejectedAlternative(
                        option=f"直接沿用原始分组 SQL（未过滤 `{' AND '.join(applied_prd_filters)}`）",
                        reason=(
                            f"原始 SQL 模型 `{sql_a.name}` 按状态分组统计，未默认过滤官方口径条件；"
                            f"若作为 Tier-1 标量指标直接给 Agent 复用会导致口径虚高，因此自动补全 PRD 官方过滤条件。"
                            f" 原始标量 SQL: `{raw_scalar_sql}`"
                        ),
                    )
                )

            open_qs: list[str] = (
                list(metric_conflict_notes.get(prd_sec["anchor"], [])) if prd_sec else []
            )
            has_conflict = bool(open_qs)
            conf = 0.78 if has_conflict else (0.91 if prd_sec else 0.85)
            bucket = TriageBucket.P1_CORE

            seen_metric_names.add(metric_name)
            metrics_mined += 1
            bundle.proposals.append(
                MinedProposal(
                    operation="create",
                    entity_kind="metric",
                    domain_tag=_infer_domain(f"{metric_name} {display_name}", desc),
                    triage_bucket=bucket,
                    payload={
                        "name": metric_name,
                        "display_name": display_name,
                        "synonyms": synonyms,
                        "description": desc,
                        "sql_dialect": "postgres",
                        "sql_expression": final_sql,
                        **(
                            {
                                "alternatives": {"policy": final_sql, "model": raw_scalar_sql},
                                "policy_ref": prd_sec["anchor"],
                            }
                            if applied_prd_filters and prd_sec and raw_scalar_sql != final_sql
                            else {}
                        ),
                        "unit": unit,
                        "time_grain": time_grain,
                        "bound_class_name": dependent_classes[0] if dependent_classes else None,
                        "dependent_classes": dependent_classes,
                        "groundings": metric_groundings,
                        "mined_by": "agent",
                    },
                    dossier=DecisionDossier(
                        rationale=desc,
                        confidence=conf,
                        evidences=evidences,
                        alternatives_rejected=rejected_alts,
                        open_questions=open_qs,
                    ),
                )
            )

    # 5. Optional LLM Semantic Polish (when API key or local Ollama/vLLM is configured)
    llm = get_llm_client()
    if llm.is_configured and bundle.proposals:
        class_summaries = [
            {
                "name": p.payload["name"],
                "table": p.payload.get("synonyms"),
                "desc": p.payload.get("description", "")[:120],
            }
            for p in bundle.proposals
            if p.entity_kind == "class"
        ]
        enriched = await llm.chat_json(
            system_prompt=(
                "You are an enterprise ontology architect. Given candidate mined classes, "
                'return JSON {"classes": {"<Name>": {"display_name": "...", "description": "...", "domain_tag": "..."}}} '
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
        "metrics_mined": metrics_mined,
        "proposals_total": len(bundle.proposals),
        "conflicts_total": len(bundle.conflicts),
        "llm_enhanced": llm.is_configured,
    }
    return bundle
