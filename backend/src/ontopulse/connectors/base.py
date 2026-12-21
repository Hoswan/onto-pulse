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


def _singularize(name: str) -> str:
    lower = name.lower()
    if lower.endswith("ies") and len(lower) > 3:
        return lower[:-3] + "y"
    if lower.endswith("ses") and len(lower) > 3:
        return lower[:-2]
    if lower.endswith("s") and not lower.endswith("ss") and len(lower) > 2:
        return lower[:-1]
    return lower


def _strip_table_prefix(table_name: str) -> str:
    lower = table_name.lower()
    for prefix in ("t_", "tb_", "tbl_", "dim_", "fact_", "ods_", "dwd_", "dws_"):
        if lower.startswith(prefix) and len(lower) > len(prefix):
            return lower[len(prefix) :]
    return lower


def infer_implicit_fks(
    table_columns: dict[str, list[dict[str, Any]]],
    explicit_fks: set[tuple[str, str, str, str]],
    source_prefix: str,
) -> list[DiscoveredAsset]:
    """Deterministically detect candidate implicit FKs where physical constraints are absent.

    Args:
        table_columns: Mapping from qualified table name -> list of column info dicts
            containing keys `name`, `data_type`, `is_pk`, `stats` (optional).
        explicit_fks: Set of `(src_table, src_col, dst_table, dst_col)` already declared.
        source_prefix: Prefix for constructing source_anchor strings.
    """
    # Build lookup from normalized table stem -> (qualified_table, pk_col_name)
    stem_to_table: dict[str, list[tuple[str, str]]] = {}
    for tbl_qname, cols in table_columns.items():
        short_name = tbl_qname.split(".")[-1]
        short_stripped = _strip_table_prefix(short_name)
        tail_token = short_stripped.split("_")[-1] if "_" in short_stripped else short_stripped
        pk_cols = [c["name"] for c in cols if c.get("is_pk")]
        target_pk = pk_cols[0] if pk_cols else next(
            (
                c["name"]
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
        if not target_pk:
            continue

        stems = {
            short_name.lower(),
            _singularize(short_name),
            short_stripped,
            _singularize(short_stripped),
            tail_token.lower(),
            _singularize(tail_token),
        }
        # If the PK itself is `<stem>_id` (e.g. service_apps.app_id -> "app"), register that stem
        pk_low = target_pk.lower()
        if pk_low.endswith("_id") and pk_low != "id":
            pk_stem = pk_low[:-3]
            stems.add(pk_stem)
            stems.add(_singularize(pk_stem))
        for stem in stems:
            if stem:
                stem_to_table.setdefault(stem, []).append((tbl_qname, target_pk))

    discovered: list[DiscoveredAsset] = []
    seen_pairs: set[tuple[str, str, str, str]] = set()

    for src_tbl, cols in table_columns.items():
        src_pk_names = {c["name"].lower() for c in cols if c.get("is_pk")}
        for col in cols:
            col_name: str = col["name"]
            col_lower = col_name.lower()
            if not col_lower.endswith("_id") or col_lower == "id":
                continue
            # Do not treat a table's own primary key as an outgoing FK to another table with the same PK stem
            if col_lower in src_pk_names and len(src_pk_names) == 1:
                continue

            stem = col_lower[:-3]
            # Handle patterns like `parent_order_id` -> try full stem and trailing token `order`
            candidate_stems = [stem, _singularize(stem)]
            if "_" in stem:
                tail = stem.split("_")[-1]
                candidate_stems.extend([tail, _singularize(tail)])

            matched_targets: list[tuple[str, str, float]] = []
            for idx, cand in enumerate(candidate_stems):
                for dst_tbl, dst_pk in stem_to_table.get(cand, []):
                    if dst_tbl == src_tbl:
                        continue
                    # Exact stem match gets higher score than suffix-token match
                    score = 0.85 if idx < 2 else 0.72
                    matched_targets.append((dst_tbl, dst_pk, score))

            for dst_tbl, dst_pk, score in matched_targets:
                key = (src_tbl, col_name, dst_tbl, dst_pk)
                if key in explicit_fks or key in seen_pairs:
                    continue
                seen_pairs.add(key)

                qname = f"implicit_fk:{src_tbl}.{col_name}->{dst_tbl}.{dst_pk}"
                discovered.append(
                    DiscoveredAsset(
                        kind=AssetKind.IMPLICIT_FK,
                        name=f"{src_tbl.split('.')[-1]}.{col_name} -> {dst_tbl.split('.')[-1]}.{dst_pk}",
                        qualified_name=qname,
                        parent_qualified_name=src_tbl,
                        source_anchor=f"{source_prefix}:{src_tbl}.{col_name}",
                        description=(
                            f"Inferred implicit foreign key from {src_tbl}.{col_name} "
                            f"to {dst_tbl}.{dst_pk} (no physical FK constraint declared)."
                        ),
                        metadata={
                            "source_table": src_tbl,
                            "source_column": col_name,
                            "target_table": dst_tbl,
                            "target_column": dst_pk,
                            "heuristic": "naming_and_pk_match",
                        },
                        stats={"confidence": score},
                    )
                )

    return discovered
