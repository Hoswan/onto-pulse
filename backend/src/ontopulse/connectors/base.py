"""Base interfaces, DTOs, and deterministic implicit-FK heuristics for all connectors."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ontopulse.models.enums import AssetKind, DataSourceKind


@dataclass(slots=True)
class DiscoveredAsset:
    """Deterministic physical asset emitted by a connector scan."""

    kind: AssetKind
    name: str
    qualified_name: str
    source_anchor: str
    parent_qualified_name: str | None = None
    description: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DiscoveredChunk:
    """Structure-aware text chunk linked to a discovered document or code asset."""

    asset_qualified_name: str
    chunk_index: int
    heading_path: str
    source_anchor: str
    content: str
    page_number: int | None = None
    acl_tags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ScanResult:
    """Complete output of a connector scan run."""

    assets: list[DiscoveredAsset] = field(default_factory=list)
    chunks: list[DiscoveredChunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    implicit_fks_found: int = 0


@dataclass(slots=True)
class ProbeResult:
    """Result of an on-demand read-only probe (used by Co-Curation Co-pilot & retrieval)."""

    ok: bool
    summary: str
    data: Any = None
    source_anchor: str = ""
    error_info: dict[str, Any] | None = None


class BaseConnector(ABC):
    """Abstract base class for all zero-copy data source connectors."""

    kind: DataSourceKind

    def __init__(self, config: dict[str, Any], scope_filter: dict[str, Any] | None = None) -> None:
        self.config = config
        self.scope_filter = scope_filter or {}

    @abstractmethod
    def test_connection(self) -> tuple[bool, str, dict[str, Any]]:
        """Verify read-only connectivity without mutating source state."""

    @abstractmethod
    def scan(self) -> ScanResult:
        """Perform deterministic metadata/profile/AST/document scan."""

    @abstractmethod
    def probe(self, action: str, params: dict[str, Any]) -> ProbeResult:
        """Execute a bounded read-only probe for interactive Co-Curation verification."""


_IRREGULAR_SINGULARS: dict[str, str] = {
    "statuses": "status",
    "aliases": "alias",
    "buses": "bus",
    "campuses": "campus",
    "viruses": "virus",
    "indexes": "index",
    "indices": "index",
    "vertices": "vertex",
    "matrices": "matrix",
    "people": "person",
    "children": "child",
}

_ACTOR_ROLE_TOKENS: set[str] = {
    "user",
    "operator",
    "uploader",
    "creator",
    "updater",
    "owner",
    "author",
    "approver",
    "assignee",
    "assigner",
    "reviewer",
    "analyzer",
    "analyst",
    "registrar",
    "miner",
    "evaluator",
    "submitter",
    "liaison",
    "officer",
    "handler",
    "auditor",
    "baseline",
    "editor",
    "manager",
    "leader",
    "initiator",
    "requester",
    "applicant",
    "executor",
    "checker",
}

_USER_TABLE_STEMS: set[str] = {"user", "account", "employee", "member", "staff", "operator"}
_BIZ_KEY_SUFFIXES: tuple[str, ...] = ("_no", "_code", "_key", "_uuid", "_number", "_num")


def _singularize(name: str) -> str:
    lower = name.lower()
    if lower in _IRREGULAR_SINGULARS:
        return _IRREGULAR_SINGULARS[lower]
    if lower.endswith("ies") and len(lower) > 3:
        return lower[:-3] + "y"
    # Strip 'es' only for true sibilant plurals (-sses, -shes, -ches, -xes, -zes);
    # keep the trailing 'e' for words like cases, databases, releases, purchases, warehouses.
    if lower.endswith(("sses", "shes", "ches", "xes", "zes")) and len(lower) > 4:
        return lower[:-2]
    if lower.endswith("s") and not lower.endswith(("ss", "us", "is")) and len(lower) > 2:
        return lower[:-1]
    return lower


def _strip_table_prefix(table_name: str) -> str:
    lower = table_name.lower()
    for prefix in ("t_", "tb_", "tbl_", "dim_", "fact_", "ods_", "dwd_", "dws_"):
        if lower.startswith(prefix) and len(lower) > len(prefix):
            return lower[len(prefix) :]
    return lower


def _col_sample_values(col: dict[str, Any]) -> set[str]:
    stats = col.get("stats") or {}
    top = stats.get("top_values") or []
    return {str(v.get("value")).strip() for v in top if v.get("value") not in (None, "")}


def infer_implicit_fks(
    table_columns: dict[str, list[dict[str, Any]]],
    explicit_fks: set[tuple[str, str, str, str]],
    source_prefix: str,
) -> list[DiscoveredAsset]:
    """Deterministically detect candidate implicit FKs where physical constraints are absent.

    Combines 3 signals:
    1. Naming + PK stem match (`*_id -> <table>.<pk>`), with proper English singularization.
    2. Value-inclusion profiling & actor-role fallback for multi-role FKs (e.g. `analyzer_id`, `reviewer_id` -> `users.id`).
    3. Non-PK business-key matching (`*_no`, `*_code`, `*_key`, `*_uuid`, e.g. `ai_report.case_no -> cases.case_no`).
    """
    # Build lookup from normalized table stem -> (qualified_table, pk_col_name, pk_col_dict)
    stem_to_table: dict[str, list[tuple[str, str]]] = {}
    table_pk_info: dict[str, tuple[str, set[str], str]] = {}
    user_target_tables: list[tuple[str, str]] = []
    # Business-key owner lookup: col_name_lower -> list[(owner_table, col_name)]
    biz_key_owners: dict[str, list[tuple[str, str]]] = {}

    for tbl_qname, cols in table_columns.items():
        short_name = tbl_qname.split(".")[-1]
        short_stripped = _strip_table_prefix(short_name)
        tail_token = short_stripped.split("_")[-1] if "_" in short_stripped else short_stripped
        pk_cols = [c for c in cols if c.get("is_pk")]
        target_pk_col = pk_cols[0] if pk_cols else next(
            (
                c
                for c in cols
                if c["name"].lower()
                in (
                    "id",
                    f"{_singularize(short_name)}_id",
                    f"{_singularize(short_stripped)}_id",
                    f"{_singularize(tail_token)}_id",
                )
            ),
            None,
        )
        stems = {
            short_name.lower(),
            _singularize(short_name),
            short_stripped,
            _singularize(short_stripped),
            tail_token.lower(),
            _singularize(tail_token),
        }
        if target_pk_col is not None:
            target_pk = str(target_pk_col["name"])
            pk_low = target_pk.lower()
            if pk_low.endswith("_id") and pk_low != "id":
                pk_stem = pk_low[:-3]
                stems.add(pk_stem)
                stems.add(_singularize(pk_stem))
            table_pk_info[tbl_qname] = (
                target_pk,
                _col_sample_values(target_pk_col),
                str(target_pk_col.get("data_type") or "").lower(),
            )
            for stem in stems:
                if stem:
                    stem_to_table.setdefault(stem, []).append((tbl_qname, target_pk))
            if stems & _USER_TABLE_STEMS:
                user_target_tables.append((tbl_qname, target_pk))

        # Register natural business-key columns owned by this table (e.g. cases.case_no -> owner=cases)
        for c in cols:
            c_low = str(c["name"]).lower()
            if any(c_low.endswith(suf) for suf in _BIZ_KEY_SUFFIXES):
                for suf in _BIZ_KEY_SUFFIXES:
                    if c_low.endswith(suf):
                        prefix = c_low[: -len(suf)]
                        if prefix and (prefix in stems or _singularize(prefix) in stems):
                            biz_key_owners.setdefault(c_low, []).append((tbl_qname, str(c["name"])))
                        break

    discovered: list[DiscoveredAsset] = []
    seen_pairs: set[tuple[str, str, str, str]] = set()

    def _emit(
        src_tbl: str,
        col_name: str,
        dst_tbl: str,
        dst_col: str,
        score: float,
        heuristic: str,
    ) -> None:
        key = (src_tbl, col_name, dst_tbl, dst_col)
        if dst_tbl == src_tbl or key in explicit_fks or key in seen_pairs:
            return
        seen_pairs.add(key)
        qname = f"implicit_fk:{src_tbl}.{col_name}->{dst_tbl}.{dst_col}"
        discovered.append(
            DiscoveredAsset(
                kind=AssetKind.IMPLICIT_FK,
                name=f"{src_tbl.split('.')[-1]}.{col_name} -> {dst_tbl.split('.')[-1]}.{dst_col}",
                qualified_name=qname,
                parent_qualified_name=src_tbl,
                source_anchor=f"{source_prefix}:{src_tbl}.{col_name}",
                description=(
                    f"Inferred implicit foreign key from {src_tbl}.{col_name} "
                    f"to {dst_tbl}.{dst_col} ({heuristic})."
                ),
                metadata={
                    "source_table": src_tbl,
                    "source_column": col_name,
                    "target_table": dst_tbl,
                    "target_column": dst_col,
                    "heuristic": heuristic,
                },
                stats={"confidence": score},
            )
        )

    for src_tbl, cols in table_columns.items():
        src_pk_names = {c["name"].lower() for c in cols if c.get("is_pk")}
        for col in cols:
            col_name: str = col["name"]
            col_lower = col_name.lower()

            # Pattern A: Business-key cross-table reference (*_no, *_code, *_key, *_uuid)
            if col_lower in biz_key_owners:
                for dst_tbl, dst_col in biz_key_owners[col_lower]:
                    if dst_tbl != src_tbl:
                        _emit(src_tbl, col_name, dst_tbl, dst_col, 0.84, "business_key_match")
                continue

            if not col_lower.endswith("_id") or col_lower == "id":
                continue
            # Do not treat a table's own primary key as an outgoing FK
            if col_lower in src_pk_names and len(src_pk_names) == 1:
                continue

            stem = col_lower[:-3]
            candidate_stems = [stem, _singularize(stem)]
            if "_" in stem:
                tail = stem.split("_")[-1]
                candidate_stems.extend([tail, _singularize(tail)])

            matched_targets: list[tuple[str, str, float, str]] = []
            for idx, cand in enumerate(candidate_stems):
                for dst_tbl, dst_pk in stem_to_table.get(cand, []):
                    if dst_tbl == src_tbl:
                        continue
                    score = 0.85 if idx < 2 else 0.76
                    matched_targets.append((dst_tbl, dst_pk, score, "naming_and_pk_match"))

            # A complete stem beats a shared tail (sales_order_id vs purchase_order).
            # Ambiguous suffixes alone cannot establish a foreign key.
            if matched_targets:
                best = max(t[2] for t in matched_targets)
                matched_targets = list(dict.fromkeys(t for t in matched_targets if t[2] == best))
                if len(matched_targets) > 1:
                    continue

            # Pattern B: Value-inclusion profiling for role-named FKs (e.g. analyzer_id -> users.id)
            if not matched_targets:
                src_vals = _col_sample_values(col)
                if src_vals:
                    best_inc: tuple[str, str, float] | None = None
                    for dst_tbl, (dst_pk, dst_vals, _dst_type) in table_pk_info.items():
                        if dst_tbl == src_tbl or not dst_vals:
                            continue
                        overlap = src_vals & dst_vals
                        ratio = len(overlap) / len(src_vals)
                        if overlap and ratio >= 0.8:
                            # Prefer user/account tables on ties when multiple PKs share integer IDs
                            bonus = 0.05 if any(u == dst_tbl for u, _ in user_target_tables) else 0.0
                            cand_score = round(min(0.88, 0.78 + bonus), 2)
                            if best_inc is None or cand_score > best_inc[2]:
                                best_inc = (dst_tbl, dst_pk, cand_score)
                    if best_inc is not None:
                        matched_targets.append(
                            (best_inc[0], best_inc[1], best_inc[2], "value_inclusion_match")
                        )

            # Pattern C: Known actor-role FK column pointing to users/accounts table (even when column is currently NULL)
            if not matched_targets and user_target_tables:
                stem_tokens = set(stem.split("_"))
                if stem_tokens & _ACTOR_ROLE_TOKENS:
                    dst_tbl, dst_pk = user_target_tables[0]
                    if dst_tbl != src_tbl:
                        matched_targets.append((dst_tbl, dst_pk, 0.78, "actor_role_fk_match"))

            for dst_tbl, dst_pk, score, heuristic in matched_targets:
                _emit(src_tbl, col_name, dst_tbl, dst_pk, score, heuristic)

    return discovered
