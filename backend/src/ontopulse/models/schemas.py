"""Pydantic v2 schemas for API requests, responses, and DecisionDossiers."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ontopulse.models.enums import (
    AssetKind,
    ChangesetOrigin,
    ChangesetStatus,
    DataSourceKind,
    DecisionStatus,
    JobStatus,
    JobType,
    LifecycleStatus,
    OntologyKind,
    RelationCardinality,
    SyncStatus,
    TriageBucket,
    normalize_cardinality,
)

# ---------------------------------------------------------------------------
# Decision Dossier (Core Co-Curation Provenance Schema)
# ---------------------------------------------------------------------------


class EvidenceAnchor(BaseModel):
    """Concrete, verifiable evidence backing an ontology hypothesis."""

    type: Literal[
        "db_schema",
        "db_stats",
        "implicit_fk",
        "code_ast",
        "code_enum",
        "code_sql",
        "doc_quote",
        "query_log",
        "human_note",
    ]
    ref: str = Field(
        ..., description="Exact anchor e.g. pg:erp.orders.status or repo@sha:path#L10-L20"
    )
    summary: str
    snippet: str | None = None


class RejectedAlternative(BaseModel):
    """Alternative modeling choice considered and rejected during mining."""

    option: str
    reason: str


class DecisionDossier(BaseModel):
    """Structured reasoning record attached to every proposed ChangesetItem."""

    rationale: str
    confidence: float = Field(ge=0.0, le=1.0, default=0.8)
    evidences: list[EvidenceAnchor] = Field(default_factory=list)
    alternatives_rejected: list[RejectedAlternative] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    human_rationale: str | None = None
    human_pinned: bool = False


# ---------------------------------------------------------------------------
# Namespace Schemas
# ---------------------------------------------------------------------------


class NamespaceCreate(BaseModel):
    slug: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    language: str = "zh"


class NamespaceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    description: str
    language: str
    created_at: datetime


# ---------------------------------------------------------------------------
# DataSource & PhysicalAsset Schemas
# ---------------------------------------------------------------------------


class DataSourceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    kind: DataSourceKind
    description: str = ""
    config: dict[str, Any] = Field(..., description="Connector-specific configuration")
    scope_filter: dict[str, Any] = Field(default_factory=dict)
    auto_sync_enabled: bool | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=0, le=10080)
    auto_mine_on_drift: bool | None = None


class DataSourceScheduleUpdate(BaseModel):
    auto_sync_enabled: bool | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=0, le=10080)
    auto_mine_on_drift: bool | None = None


class DataSourceRead(BaseModel):
    id: uuid.UUID
    namespace_id: uuid.UUID
    name: str
    kind: DataSourceKind
    description: str
    config_redacted: dict[str, Any]
    scope_filter: dict[str, Any]
    sync_status: SyncStatus
    last_sync_error: str | None
    last_synced_at: datetime | None
    auto_sync_enabled: bool = True
    sync_interval_minutes: int = 30
    auto_mine_on_drift: bool = True
    next_sync_at: datetime | None = None
    last_change_summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ConnectionTestResponse(BaseModel):
    ok: bool
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class PhysicalAssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    data_source_id: uuid.UUID
    parent_id: uuid.UUID | None
    kind: AssetKind
    name: str
    qualified_name: str
    source_anchor: str
    description: str
    metadata_json: dict[str, Any]
    stats_json: dict[str, Any]
    is_active: bool


class ScanSummaryResponse(BaseModel):
    data_source_id: uuid.UUID
    sync_status: SyncStatus
    assets_upserted: int
    chunks_upserted: int
    implicit_fks_found: int
    duration_ms: int
    assets_added: int = 0
    assets_modified: int = 0
    assets_removed: int = 0
    chunks_added: int = 0
    chunks_modified: int = 0
    has_meaningful_changes: bool = False
    skipped_unchanged: bool = False
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Ontology & W3C Schemas
# ---------------------------------------------------------------------------


class OntologyPropertyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    iri: str
    name: str
    xsd_type: str
    description: str
    enum_values: dict[str, Any]
    is_required: bool
    is_pii: bool
    human_pinned: bool


class OntologyClassRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_class_id: uuid.UUID | None
    iri: str
    name: str
    display_name: str
    description: str
    domain_tag: str
    synonyms: list[str]
    is_mapped: bool
    human_pinned: bool
    status: LifecycleStatus
    properties: list[OntologyPropertyRead] = Field(default_factory=list)


class OntologyRelationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    iri: str
    name: str
    source_class_id: uuid.UUID
    target_class_id: uuid.UUID
    cardinality: RelationCardinality
    inverse_name: str | None
    description: str
    join_hint: str
    human_pinned: bool
    status: LifecycleStatus

    @field_validator("cardinality", mode="before")
    @classmethod
    def _coerce_cardinality(cls, value: Any) -> RelationCardinality:
        return normalize_cardinality(value)


class OntologyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    namespace_id: uuid.UUID
    slug: str
    name: str
    base_iri: str
    description: str
    kind: OntologyKind
    status: LifecycleStatus
    version: int
    created_at: datetime


class OntologyGraphRead(BaseModel):
    ontology: OntologyRead
    classes: list[OntologyClassRead]
    relations: list[OntologyRelationRead]


class W3CValidationIssue(BaseModel):
    code: str
    severity: Literal["error", "warning"]
    subject: str
    message: str
    suggested_fix: str | None = None


class W3CValidationReport(BaseModel):
    valid: bool
    issues: list[W3CValidationIssue] = Field(default_factory=list)


class W3CExportResponse(BaseModel):
    ontology_slug: str
    owl_turtle: str
    r2rml_turtle: str
    shacl_turtle: str
    validation: W3CValidationReport


# ---------------------------------------------------------------------------
# Job & Changeset Schemas
# ---------------------------------------------------------------------------


class BackgroundJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    namespace_id: uuid.UUID
    job_type: JobType
    status: JobStatus
    progress_stage: str
    progress_pct: int
    result_json: dict[str, Any]
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class ChangesetSummaryRead(BaseModel):
    ontology_id: uuid.UUID | None = None
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    namespace_id: uuid.UUID
    title: str
    origin: ChangesetOrigin
    status: ChangesetStatus
    summary_json: dict[str, Any]
    published_version: int | None
    created_at: datetime
    published_at: datetime | None


class ChangesetItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation: str
    entity_kind: str
    domain_tag: str
    triage_bucket: TriageBucket
    decision_status: DecisionStatus
    payload_json: dict[str, Any]
    decision_dossier: dict[str, Any]
