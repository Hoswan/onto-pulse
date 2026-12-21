"""Strongly-typed enumerations for onto-pulse 4-layer ontology model."""

from enum import StrEnum


class DataSourceKind(StrEnum):
    POSTGRES = "postgres"
    MYSQL = "mysql"
    HIVE = "hive"
    CLICKHOUSE = "clickhouse"
    STARROCKS = "starrocks"
    SNOWFLAKE = "snowflake"
    SAP_ODATA = "sap_odata"
    SQLITE = "sqlite"
    DUCKDB = "duckdb"
    DOCUMENTS = "documents"
    CODEBASE = "codebase"
    REST_API = "rest_api"
    MCP_SERVER = "mcp_server"


class SyncStatus(StrEnum):
    IDLE = "idle"
    SYNCING = "syncing"
    READY = "ready"
    ERROR = "error"


class AssetKind(StrEnum):
    # Structured DB / DuckDB
    DATABASE = "database"
    SCHEMA = "schema"
    TABLE = "table"
    VIEW = "view"
    COLUMN = "column"
    IMPLICIT_FK = "implicit_fk"
    # Documents
    DOCUMENT = "document"
    DOC_SECTION = "doc_section"
    # Codebase
    CODE_REPO = "code_repo"
    CODE_FILE = "code_file"
    ORM_MODEL = "orm_model"
    CODE_ENUM = "code_enum"
    SQL_MODEL = "sql_model"
    SERVICE_RULE = "service_rule"
    API_CONTRACT = "api_contract"
    # Federated Non-Storage Sources (Keep Data In Place)
    API_ENDPOINT = "api_endpoint"
    MCP_TOOL = "mcp_tool"


class OntologyKind(StrEnum):
    BUILTIN = "builtin"
    INDUCED = "induced"
    BYOO = "byoo"


class LifecycleStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    SUPPRESSED = "suppressed"
    ARCHIVED = "archived"


class RelationCardinality(StrEnum):
    ONE_TO_ONE = "1:1"
    ONE_TO_MANY = "1:N"
    MANY_TO_ONE = "N:1"
    MANY_TO_MANY = "N:M"


_CARDINALITY_ALIASES: dict[str, RelationCardinality] = {
    "1:1": RelationCardinality.ONE_TO_ONE,
    "one_to_one": RelationCardinality.ONE_TO_ONE,
    "one-to-one": RelationCardinality.ONE_TO_ONE,
    "1:n": RelationCardinality.ONE_TO_MANY,
    "1:m": RelationCardinality.ONE_TO_MANY,
    "one_to_many": RelationCardinality.ONE_TO_MANY,
    "one-to-many": RelationCardinality.ONE_TO_MANY,
    "n:1": RelationCardinality.MANY_TO_ONE,
    "m:1": RelationCardinality.MANY_TO_ONE,
    "many_to_one": RelationCardinality.MANY_TO_ONE,
    "many-to-one": RelationCardinality.MANY_TO_ONE,
    "n:m": RelationCardinality.MANY_TO_MANY,
    "m:n": RelationCardinality.MANY_TO_MANY,
    "many_to_many": RelationCardinality.MANY_TO_MANY,
    "many-to-many": RelationCardinality.MANY_TO_MANY,
}


def normalize_cardinality(
    raw: object, default: RelationCardinality = RelationCardinality.MANY_TO_ONE
) -> RelationCardinality:
    """Normalize relation cardinality strings (e.g. 'M:N' -> 'N:M') to canonical RelationCardinality."""
    if isinstance(raw, RelationCardinality):
        return raw
    key = str(raw or "").strip().lower()
    return _CARDINALITY_ALIASES.get(key, default)


class RuleType(StrEnum):
    CONSTRAINT = "constraint"
    STATE_TRANSITION = "state_transition"
    FILTER = "filter"
    CALCULATION = "calculation"


class GroundingTargetKind(StrEnum):
    CLASS = "class"
    PROPERTY = "property"
    RELATION = "relation"
    RULE = "rule"
    METRIC = "metric"


class GroundingLinkType(StrEnum):
    R2RML_TABLE = "r2rml_table"
    R2RML_COLUMN = "r2rml_column"
    CODE_ORM = "code_orm"
    CODE_ENUM = "code_enum"
    CODE_SQL = "code_sql"
    DOC_DEFINITION = "doc_definition"
    IMPLICIT_FK = "implicit_fk"
    API_ENDPOINT = "api_endpoint"
    MCP_TOOL = "mcp_tool"


class ConflictType(StrEnum):
    ENUM_MISMATCH = "enum_mismatch"
    DEFINITION_CONFLICT = "definition_conflict"
    SCHEMA_CODE_DRIFT = "schema_code_drift"
    IMPLICIT_JOIN_DIRTY_DATA = "implicit_join_dirty_data"
    NAMING_COLLISION = "naming_collision"


class ConflictSeverity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ConflictResolutionStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class ChangesetOrigin(StrEnum):
    MINING = "mining"
    MANUAL = "manual"
    TRACE_FEEDBACK = "trace_feedback"
    BYOO_IMPORT = "byoo_import"
    DRIFT_REINDUCE = "drift_reinduce"
    EXTERNAL_AGENT = "external_agent"


class ChangesetStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    SUPPRESSED = "suppressed"
    FAILED = "failed"


class TriageBucket(StrEnum):
    P0_CONFLICT = "p0_conflict"
    P1_CORE = "p1_core"
    P2_BATCH = "p2_batch"


class DecisionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    AMENDED = "amended"
    REJECTED = "rejected"


class JobType(StrEnum):
    SOURCE_SCAN = "source_scan"
    ONTOLOGY_MINE = "ontology_mine"
    W3C_EXPORT = "w3c_export"
    EVAL_RUN = "eval_run"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PersonaRole(StrEnum):
    RUNTIME = "runtime"
    ADMIN = "admin"
    DATA_ENGINEER = "data_engineer"
    STEWARD = "steward"
    CONSUMER = "consumer"


class FeedbackSignal(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    CORRECTION = "correction"
    NEUTRAL = "neutral"


class RecipeTrustStatus(StrEnum):
    CANDIDATE = "candidate"
    VERIFIED = "verified"
    STALE = "stale"


class RuntimeProvider(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"
    ANTIGRAVITY = "antigravity"
    CURSOR = "cursor"
    OPENCODE = "opencode"
    CUSTOM = "custom"


class RuntimeStatus(StrEnum):
    ONLINE = "online"
    BUSY = "busy"
    OFFLINE = "offline"


class AgentTaskType(StrEnum):
    MINE_ONTOLOGY = "mine_ontology"
    RECONCILE_DRIFT = "reconcile_drift"
    EVAL_DIAGNOSE = "eval_diagnose"
    REVIEW_ASSIST = "review_assist"


class AgentTaskStatus(StrEnum):
    QUEUED = "queued"
    CLAIMED = "claimed"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ClassEntityKind(StrEnum):
    ENTITY = "entity"
    OBSERVATION = "observation"


class DocKind(StrEnum):
    WIKI = "wiki"
    PLAYBOOK = "playbook"


class DocOrigin(StrEnum):
    MANUAL = "manual"
    EXTRACTED = "extracted"
    SYNTHESIZED = "synthesized"
    TRACE_MINED = "trace_mined"


class DocTargetKind(StrEnum):
    OBJECT = "object"
    RELATION = "relation"
    OPERATOR = "operator"
    METRIC = "metric"
    ACTION = "action"


class DocBindingRole(StrEnum):
    PRIMARY_WIKI = "primary_wiki"
    REFERENCE_WIKI = "reference_wiki"
    PLAYBOOK_USES = "playbook_uses"


