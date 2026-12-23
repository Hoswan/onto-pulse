"""SQLAlchemy 2.0 ORM models for onto-pulse 4-layer transactional backbone."""

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ontopulse.core.config import get_settings
from ontopulse.core.database import Base
from ontopulse.models.enums import (
    AssetKind,
    ChangesetOrigin,
    ChangesetStatus,
    ConflictResolutionStatus,
    ConflictSeverity,
    ConflictType,
    DataSourceKind,
    DecisionStatus,
    GroundingLinkType,
    GroundingTargetKind,
    JobStatus,
    JobType,
    LifecycleStatus,
    OntologyKind,
    RelationCardinality,
    RuleType,
    SyncStatus,
    TriageBucket,
)

EMBEDDING_DIM = get_settings().embedding_dim


def _utcnow() -> datetime:
    return datetime.utcnow()


# ---------------------------------------------------------------------------
# Tenant / Namespace
# ---------------------------------------------------------------------------


class Namespace(Base):
    """Logical isolation boundary for data sources, ontologies, and governance."""

    __tablename__ = "namespaces"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="zh", nullable=False)
    settings_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    data_sources: Mapped[list["DataSource"]] = relationship(
        back_populates="namespace", cascade="all, delete-orphan"
    )
    ontologies: Mapped[list["Ontology"]] = relationship(
        back_populates="namespace", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# Layer 1: Physical Asset Layer (Deterministic Facts)
# ---------------------------------------------------------------------------


class DataSource(Base):
    """Zero-copy registered external data source connection."""

    __tablename__ = "data_sources"
    __table_args__ = (UniqueConstraint("namespace_id", "name", name="uq_datasource_ns_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default=DataSourceKind.POSTGRES, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Fernet-encrypted JSON config (host, credentials, path, etc.)
    encrypted_config: Mapped[str] = mapped_column(Text, nullable=False)
    # Safe non-secret scope filter (include/exclude schemas, tables, globs, dirs)
    scope_filter_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    sync_status: Mapped[str] = mapped_column(String(32), default=SyncStatus.IDLE, nullable=False)
    last_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    auto_sync_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    sync_interval_minutes: Mapped[int] = mapped_column(
        Integer, default=30, server_default="30", nullable=False
    )
    auto_mine_on_drift: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    next_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    last_change_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    namespace: Mapped["Namespace"] = relationship(back_populates="data_sources")
    assets: Mapped[list["PhysicalAsset"]] = relationship(
        back_populates="data_source", cascade="all, delete-orphan"
    )


class PhysicalAsset(Base):
    """Deterministic physical asset node (table, column, doc, ORM model, enum, SQL)."""

    __tablename__ = "physical_assets"
    __table_args__ = (
        UniqueConstraint("data_source_id", "qualified_name", name="uq_asset_source_qname"),
        Index("ix_assets_ns_kind", "namespace_id", "kind"),
        Index("ix_assets_parent", "parent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    data_source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("physical_assets.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), default=AssetKind.TABLE, nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    qualified_name: Mapped[str] = mapped_column(String(512), nullable=False)
    # Exact human-verifiable evidence pointer (e.g. pg:erp.orders.status, repo@sha:path#L10-L20)
    source_anchor: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    stats_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    data_source: Mapped["DataSource"] = relationship(back_populates="assets")
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="asset", cascade="all, delete-orphan"
    )


class DocumentChunk(Base):
    """Structure-aware text chunk for hybrid vector + BM25/FTS retrieval."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_chunks_ns_asset", "namespace_id", "asset_id"),
        Index("ix_chunks_tsv_gin", "tsv", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("physical_assets.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    heading_path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_anchor: Mapped[str] = mapped_column(String(512), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(heading_path, '') || ' ' || content)", persisted=True
        ),
        nullable=True,
    )
    acl_tags: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    asset: Mapped["PhysicalAsset"] = relationship(back_populates="chunks")


# ---------------------------------------------------------------------------
# Layer 2: Semantic Ontology Layer
# ---------------------------------------------------------------------------


class Ontology(Base):
    """Named ontology container (built-in, AI-induced, or BYOO)."""

    __tablename__ = "ontologies"
    __table_args__ = (UniqueConstraint("namespace_id", "slug", name="uq_ontology_ns_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    base_iri: Mapped[str] = mapped_column(
        String(512), default="https://ontopulse.dev/ontology/", nullable=False
    )
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default=OntologyKind.INDUCED, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=LifecycleStatus.DRAFT, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    namespace: Mapped["Namespace"] = relationship(back_populates="ontologies")
    classes: Mapped[list["OntologyClass"]] = relationship(
        back_populates="ontology", cascade="all, delete-orphan"
    )
    relations: Mapped[list["OntologyRelation"]] = relationship(
        back_populates="ontology", cascade="all, delete-orphan"
    )
    rules: Mapped[list["BusinessRule"]] = relationship(
        back_populates="ontology", cascade="all, delete-orphan"
    )
    query_operators: Mapped[list["OntologyQueryOperator"]] = relationship(
        back_populates="ontology", cascade="all, delete-orphan"
    )
    knowledge_docs: Mapped[list["KnowledgeDoc"]] = relationship(
        back_populates="ontology", cascade="all, delete-orphan"
    )


class OntologyClass(Base):
    """Conceptual business class in an ontology (maps to owl:Class)."""

    __tablename__ = "ontology_classes"
    __table_args__ = (
        UniqueConstraint("ontology_id", "iri", name="uq_class_ontology_iri"),
        Index("ix_classes_ns_status", "namespace_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    ontology_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontologies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_class_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontology_classes.id", ondelete="SET NULL"), nullable=True
    )
    iri: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    domain_tag: Mapped[str] = mapped_column(String(128), default="general", nullable=False)
    # Dual-mode metamodel: persistent business "entity" vs runtime/time-windowed "observation"
    entity_kind: Mapped[str] = mapped_column(
        String(32), default="entity", server_default="entity", nullable=False
    )
    # Business identifier field (decoupled from required query inputs)
    identifier_field: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Query contract: required_inputs, required_input_groups, default_time_window, supported_operators, capabilities
    query_contract_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    synonyms: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    retire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Server-derived trust boundary: true iff backed by at least one published R2RML table mapping
    is_mapped: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    human_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=LifecycleStatus.DRAFT, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    ontology: Mapped["Ontology"] = relationship(back_populates="classes")
    properties: Mapped[list["OntologyProperty"]] = relationship(
        back_populates="ontology_class", cascade="all, delete-orphan"
    )


class OntologyProperty(Base):
    """Data property on an ontology class (maps to owl:DatatypeProperty)."""

    __tablename__ = "ontology_properties"
    __table_args__ = (UniqueConstraint("class_id", "name", name="uq_prop_class_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    class_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontology_classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    iri: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    xsd_type: Mapped[str] = mapped_column(String(64), default="xsd:string", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Optional enum map: {"0": {"label": "PENDING", "meaning": "待支付"}, ...}
    enum_values: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_pii: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    human_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    ontology_class: Mapped["OntologyClass"] = relationship(back_populates="properties")


class OntologyRelation(Base):
    """Directed semantic relationship between two ontology classes (maps to owl:ObjectProperty)."""

    __tablename__ = "ontology_relations"
    __table_args__ = (
        Index("ix_rel_ns_src", "namespace_id", "source_class_id", "name"),
        Index("ix_rel_ns_dst", "namespace_id", "target_class_id", "name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    ontology_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontologies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    iri: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_class_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontology_classes.id", ondelete="CASCADE"), nullable=False
    )
    target_class_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontology_classes.id", ondelete="CASCADE"), nullable=False
    )
    cardinality: Mapped[str] = mapped_column(
        String(16), default=RelationCardinality.ONE_TO_MANY, nullable=False
    )
    inverse_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    join_hint: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Executable edge resolution spec: {"strategy": "foreign_key"|"resolver"|"api_resolver", ...}
    resolution_spec_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    retire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    human_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=LifecycleStatus.DRAFT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    ontology: Mapped["Ontology"] = relationship(back_populates="relations")


class OntologyView(Base):
    """Curated semantic subspace grouping classes, relations, metrics & actions for scalable discovery."""

    __tablename__ = "ontology_views"
    __table_args__ = (UniqueConstraint("namespace_id", "slug", name="uq_view_ns_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    class_names: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    relation_names: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    metric_names: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    action_names: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class BusinessRule(Base):
    """Explicit business constraint, state transition rule, or default filter."""

    __tablename__ = "business_rules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ontology_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontologies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_class_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontology_classes.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(32), default=RuleType.CONSTRAINT, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    expression: Mapped[str] = mapped_column(Text, default="", nullable=False)
    shacl_turtle: Mapped[str | None] = mapped_column(Text, nullable=True)
    human_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=LifecycleStatus.DRAFT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    ontology: Mapped["Ontology"] = relationship(back_populates="rules")


class GovernedMetric(Base):
    """Pre-compiled deterministic KPI definition for Tier-1 zero-LLM query resolution."""

    __tablename__ = "governed_metrics"
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    human_pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    __table_args__ = (UniqueConstraint("namespace_id", "name", name="uq_metric_ns_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ontology_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontologies.id", ondelete="SET NULL"), nullable=True
    )
    bound_class_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontology_classes.id", ondelete="SET NULL"), nullable=True
    )
    data_source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    synonyms: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sql_dialect: Mapped[str] = mapped_column(String(32), default="duckdb", nullable=False)
    sql_expression: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    time_grain: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=LifecycleStatus.DRAFT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OntologyQueryOperator(Base):
    """Read-only query operator attached to an OntologyClass (or global domain level).

    Models operational & analytical read capabilities (log search, code search,
    time-series metrics, read-only MCP/HTTP endpoints) without polluting the core
    business object graph with artificial "Observation" classes.
    """

    __tablename__ = "ontology_query_operators"
    __table_args__ = (
        UniqueConstraint("ontology_id", "name", name="uq_query_op_onto_name"),
        Index("ix_query_ops_ns_status", "namespace_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ontology_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontologies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bound_class_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontology_classes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    data_source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("data_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    iri: Mapped[str] = mapped_column(String(512), default="", server_default="", nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(256), default="", server_default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    domain_tag: Mapped[str] = mapped_column(String(64), default="general", server_default="general", nullable=False)
    # Binding protocol: rest_api | mcp_tool | sql
    binding_kind: Mapped[str] = mapped_column(String(32), default="rest_api", server_default="rest_api", nullable=False)
    # e.g. {"method":"POST","path":"/logs/search","param_map":{},"body_template":{},"items_path":"items"}
    binding_spec_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    # Typed JSON Schema of operator input parameters
    input_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    # Query contract & probe telemetry: required_inputs, required_input_groups, probe_sample_filters, capabilities
    query_contract_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    retire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    human_pinned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), default=LifecycleStatus.PUBLISHED, server_default="published", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    ontology: Mapped["Ontology"] = relationship(back_populates="query_operators")


class KnowledgeDoc(Base):
    """Whole-document governed Playbook (procedural scenario guide) or Concept Wiki (semantic reference)."""

    __tablename__ = "knowledge_docs"
    __table_args__ = (
        UniqueConstraint("namespace_id", "slug", name="uq_kdoc_ns_slug"),
        Index("ix_kdoc_ns_kind_status", "namespace_id", "kind", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    ontology_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontologies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(128), nullable=False)
    # "playbook" (procedural scenario guide) | "wiki" (concept reference attached to ontology elements)
    kind: Mapped[str] = mapped_column(String(32), default="wiki", server_default="wiki", nullable=False)
    # "manual" | "extracted" | "synthesized" | "trace_mined"
    origin: Mapped[str] = mapped_column(
        String(32), default="manual", server_default="manual", nullable=False
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    content_markdown: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    # Playbook-specific intent routing & semi-structured steps
    when_to_use: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    triggers: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    steps_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    view_slugs: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    # Source provenance & drift tracking
    source_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("physical_assets.id", ondelete="SET NULL"), nullable=True
    )
    source_anchors: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    content_hash: Mapped[str] = mapped_column(
        String(64), default="", server_default="", nullable=False
    )
    is_stale: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    stale_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    human_pinned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), default=LifecycleStatus.PUBLISHED, server_default="published", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    ontology: Mapped["Ontology"] = relationship(back_populates="knowledge_docs")
    bindings: Mapped[list["KnowledgeBinding"]] = relationship(
        back_populates="doc", cascade="all, delete-orphan"
    )


class KnowledgeBinding(Base):
    """Links a Playbook or Concept Wiki to Objects, Relations, Query Operators, Metrics, or Actions."""

    __tablename__ = "knowledge_bindings"
    __table_args__ = (
        UniqueConstraint(
            "namespace_id",
            "doc_id",
            "target_kind",
            "target_name",
            "binding_role",
            name="uq_kbinding_doc_target",
        ),
        Index("ix_kbinding_ns_target", "namespace_id", "target_kind", "target_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_docs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # "object" | "relation" | "operator" | "metric" | "action"
    target_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_name: Mapped[str] = mapped_column(String(256), nullable=False)
    # "primary_wiki" | "reference_wiki" | "playbook_uses"
    binding_role: Mapped[str] = mapped_column(
        String(32), default="primary_wiki", server_default="primary_wiki", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    doc: Mapped["KnowledgeDoc"] = relationship(back_populates="bindings")


# ---------------------------------------------------------------------------
# Layer 3: Grounding & Cross-Source Conflicts
# ---------------------------------------------------------------------------


class GroundingLink(Base):
    """Links semantic ontology elements to concrete physical assets (DB/Code/Doc)."""

    __tablename__ = "grounding_links"
    __table_args__ = (
        Index("ix_grounding_target", "namespace_id", "target_kind", "target_id"),
        Index("ix_grounding_asset", "namespace_id", "asset_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    target_kind: Mapped[str] = mapped_column(
        String(32), default=GroundingTargetKind.CLASS, nullable=False
    )
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("physical_assets.id", ondelete="CASCADE"), nullable=False
    )
    link_type: Mapped[str] = mapped_column(
        String(32), default=GroundingLinkType.R2RML_TABLE, nullable=False
    )
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    # e.g. {"table": "orders", "primary_key": "id", "column": "status", "filter": "is_deleted = 0"}
    mapping_spec: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    human_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=LifecycleStatus.DRAFT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CrossSourceConflict(Base):
    """First-class record of contradictions discovered across DB, Code, and Docs."""

    __tablename__ = "cross_source_conflicts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    changeset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("changesets.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    conflict_type: Mapped[str] = mapped_column(
        String(64), default=ConflictType.DEFINITION_CONFLICT, nullable=False
    )
    severity: Mapped[str] = mapped_column(String(16), default=ConflictSeverity.HIGH, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    involved_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    resolution_status: Mapped[str] = mapped_column(
        String(32), default=ConflictResolutionStatus.OPEN, nullable=False
    )
    resolution_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# Layer 4: CDLC Changesets, Decision Dossiers & Durable Jobs
# ---------------------------------------------------------------------------


class Changeset(Base):
    """Atomic governed unit of change evaluated and published through CDLC."""

    __tablename__ = "changesets"
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    __table_args__ = (Index("ix_changesets_ns_status", "namespace_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    ontology_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontologies.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    origin: Mapped[str] = mapped_column(String(32), default=ChangesetOrigin.MINING, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=ChangesetStatus.DRAFT, nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(160), default="", server_default="", nullable=False
    )
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list["ChangesetItem"]] = relationship(
        back_populates="changeset", cascade="all, delete-orphan"
    )


class ChangesetItem(Base):
    """Single proposed ontology/grounding mutation backed by a structured DecisionDossier."""

    __tablename__ = "changeset_items"
    __table_args__ = (
        Index("ix_cs_items_bucket", "changeset_id", "triage_bucket", "decision_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    changeset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("changesets.id", ondelete="CASCADE"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(16), default="create", nullable=False)
    entity_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    domain_tag: Mapped[str] = mapped_column(String(128), default="general", nullable=False)
    triage_bucket: Mapped[str] = mapped_column(
        String(32), default=TriageBucket.P1_CORE, nullable=False
    )
    decision_status: Mapped[str] = mapped_column(
        String(32), default=DecisionStatus.PENDING, nullable=False
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    diff_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    # Full structured rationale, evidences[], alternatives_rejected[], open_questions[], human_rationale
    decision_dossier: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    changeset: Mapped["Changeset"] = relationship(back_populates="items")


# ---------------------------------------------------------------------------
# Co-Curation Sessions, Security Grant Profiles, Traces & Evaluations
# ---------------------------------------------------------------------------


class CurationMessage(Base):
    """Persisted Human-Agent Co-Curation Q&A turn linked to a Changeset."""

    __tablename__ = "curation_messages"
    __table_args__ = (Index("ix_curation_msg_cs_created", "changeset_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    changeset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("changesets.id", ondelete="CASCADE"), nullable=False
    )
    focus_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("changeset_items.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # "user" | "assistant" | "system"
    content: Mapped[str] = mapped_column(Text, nullable=False)
    evidences_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    probe_results_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    applied_patches_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class GrantProfile(Base):
    """Namespace-scoped RBAC & SQL Firewall / Document ACL security grant profile."""

    __tablename__ = "grant_profiles"
    mcp_actions: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    row_filters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    __table_args__ = (UniqueConstraint("namespace_id", "name", name="uq_grant_ns_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="consumer", nullable=False)
    # SHA-256 hash of optional scoped API key (plaintext returned once on creation)
    api_key_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    # Empty list means unrestricted tables; non-empty list enforces strict table allowlist
    table_allowlist: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    # Column denylist e.g. ["dim_customers.phone", "email"] blocks projection & SELECT *
    column_denylist: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    doc_acl_tags: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentTrace(Base):
    """Captured agent interaction trace feeding the self-learning feedback loop."""

    __tablename__ = "agent_traces"
    __table_args__ = (Index("ix_traces_ns_analyzed", "namespace_id", "analyzed", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    agent_name: Mapped[str] = mapped_column(String(128), default="external-agent", nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    tier_used: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    sql_executed: Mapped[str | None] = mapped_column(Text, nullable=True)
    tools_called: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    retrieved_entities: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    answer: Mapped[str] = mapped_column(Text, default="", nullable=False)
    feedback_signal: Mapped[str] = mapped_column(String(32), default="neutral", nullable=False)
    correction_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    analyzed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EvalScenario(Base):
    """Assertion-based or multi-turn rubric evaluation case organized into named datasets (suites)."""

    __tablename__ = "eval_scenarios"
    scope_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    __table_args__ = (UniqueConstraint("namespace_id", "name", name="uq_eval_scenario_ns_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    suite: Mapped[str] = mapped_column(
        String(96), default="default", server_default="default", nullable=False, index=True
    )
    # "qa_assertion" | "release_gate" | "trace_rubric"
    eval_kind: Mapped[str] = mapped_column(
        String(32), default="qa_assertion", server_default="qa_assertion", nullable=False
    )
    tags_json: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]", nullable=False
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    expected_tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # e.g. [{"type": "contains", "value": "Fulfillment"}, {"type": "cites_anchor", "value": "t_ord_sub"}]
    assertions_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, nullable=False
    )
    # Multi-turn trace rubric metadata when eval_kind == "trace_rubric"
    rubric_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EvalRun(Base):
    """Recorded evaluation run comparing ontology retrieval quality against a baseline."""

    __tablename__ = "eval_runs"
    suite_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    is_preview: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    changeset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("changesets.id", ondelete="SET NULL"), nullable=True
    )
    baseline_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("eval_runs.id", ondelete="SET NULL"), nullable=True
    )
    total_scenarios: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed_scenarios: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    delta_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    results_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class BackgroundJob(Base):
    """PostgreSQL SKIP LOCKED durable asynchronous job queue (zero Redis/broker required)."""

    __tablename__ = "background_jobs"
    __table_args__ = (Index("ix_jobs_status_created", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(String(32), default=JobType.SOURCE_SCAN, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=JobStatus.QUEUED, nullable=False)
    progress_stage: Mapped[str] = mapped_column(String(64), default="queued", nullable=False)
    progress_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ExecutionRecipe(Base):
    """Multi-protocol reusable execution experience (SQL / REST API / External MCP / Composite) with drift invalidation."""

    __tablename__ = "execution_recipes"
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    ontology_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ontologies.id", ondelete="CASCADE")
    )
    __table_args__ = (
        UniqueConstraint("namespace_id", "name", name="uq_recipe_ns_name"),
        Index("ix_recipes_ns_trust", "namespace_id", "trust_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Canonical & synonym question patterns used for fast semantic/lexical matching
    question_patterns: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    # e.g. ["sql"], ["api"], ["mcp"], ["sql", "api"]
    protocol_kinds: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    # Ordered list of steps:
    # [{"id": "s1", "kind": "object_query"|"metric"|"sql"|"api_call"|"mcp_call", ...}]
    steps_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    involved_class_names: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    # PhysicalAsset UUID strings referenced by this recipe -> used for automatic stale invalidation on drift
    involved_asset_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    # candidate | verified | stale
    trust_status: Mapped[str] = mapped_column(String(32), default="candidate", nullable=False)
    stale_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    success_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedding: Mapped[Any | None] = mapped_column(Vector(1536), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class OntologyAction(Base):
    """Governed operational action bound to a REST API mutation or External MCP tool (transparent to consumers)."""

    __tablename__ = "ontology_actions"
    ontology_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ontologies.id", ondelete="CASCADE")
    )
    __table_args__ = (UniqueConstraint("namespace_id", "name", name="uq_action_ns_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("namespaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_class_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ontology_classes.id", ondelete="SET NULL"), nullable=True
    )
    data_source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # JSON Schema describing business-level parameters accepted by `op exec <action_name>`
    input_schema_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    policy_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # "api_endpoint" | "mcp_tool"
    binding_kind: Mapped[str] = mapped_column(String(32), default="api_endpoint", nullable=False)
    # e.g. {"method": "POST", "path": "/v1/contracts/{contract_id}/pause"} or {"tool_name": "pause_contract"}
    binding_spec_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    requires_confirmation: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default=LifecycleStatus.PUBLISHED, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentRuntime(Base):
    """User-owned local or remote coding agent runtime registered via `ontopulse daemon start` (Multica-style)."""

    __tablename__ = "agent_runtimes"
    __table_args__ = (
        UniqueConstraint(
            "namespace_id", "machine_id", "provider", name="uq_runtime_ns_machine_provider"
        ),
        Index("ix_runtimes_ns_status", "namespace_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    machine_id: Mapped[str] = mapped_column(String(128), nullable=False)
    hostname: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    display_name: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    provider: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # claude | codex | antigravity | cursor | opencode
    cli_command: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cli_version: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="online", nullable=False)
    capabilities_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AgentTask(Base):
    """Task dispatched by onto-pulse to a user's AgentRuntime (mining, drift reconciliation, eval diagnosis)."""

    __tablename__ = "agent_tasks"
    __table_args__ = (Index("ix_agent_tasks_ns_status", "namespace_id", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False
    )
    runtime_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runtimes.id", ondelete="SET NULL"), nullable=True
    )
    task_type: Mapped[str] = mapped_column(String(32), default="mine_ontology", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    title: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    # Ephemeral task-scoped bearer token hash (short-lived, bound strictly to this task & namespace)
    task_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    log_tail: Mapped[str] = mapped_column(Text, default="", nullable=False)
    result_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    result_changeset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("changesets.id", ondelete="SET NULL"), nullable=True
    )
    result_eval_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("eval_runs.id", ondelete="SET NULL"), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class OntologyRevision(Base):
    """Immutable, scoped snapshot of one published ontology."""

    __tablename__ = "ontology_revisions"
    __table_args__ = (UniqueConstraint("ontology_id", "version", name="uq_ontology_revision"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ontology_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontologies.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SessionTicket(Base):
    __tablename__ = "session_tickets"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject: Mapped[str] = mapped_column(Text)
    grant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("grant_profiles.id", ondelete="CASCADE")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuditEntry(Base):
    __tablename__ = "audit_entries"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace: Mapped[str] = mapped_column(Text, index=True)
    actor: Mapped[str] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ActionRequest(Base):
    __tablename__ = "action_requests"
    __table_args__ = (
        Index(
            "ix_action_resume", "created_at", postgresql_where=text("resume AND state = 'approved'")
        ),
    )
    resume: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("namespaces.id", ondelete="CASCADE"), index=True
    )
    action_name: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    digest: Mapped[str] = mapped_column(Text, unique=True)
    payload: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(Text)
    reviewer: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActionClaim(Base):
    """A once-only business key survives new requests and ontology restores."""

    __tablename__ = "action_claims"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("action_requests.id", ondelete="CASCADE")
    )


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    namespace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("namespaces.id", ondelete="CASCADE"), index=True
    )
    topic: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(
        String(24), default="open", server_default="open", nullable=False
    )
    acknowledged_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SystemSetting(Base):
    """Encrypted key-value store for persistent platform settings shared across API & Worker replicas."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    encrypted_value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by: Mapped[str] = mapped_column(
        String(128), default="system", server_default="system", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
