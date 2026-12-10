export interface Namespace {
  id: string;
  slug: string;
  name: string;
  description: string;
  language: string;
  created_at: string;
}

export interface DataSource {
  id: string;
  namespace_id: string;
  name: string;
  kind: "postgres" | "mysql" | "sqlite" | "duckdb" | "documents" | "codebase" | "rest_api" | "mcp_server";
  description: string;
  config_redacted: Record<string, unknown>;
  sync_status: string;
  last_sync_error: string | null;
  last_synced_at: string | null;
  auto_sync_enabled: boolean;
  sync_interval_minutes: number;
  auto_mine_on_drift: boolean;
  next_sync_at: string | null;
  last_change_summary: Record<string, unknown>;
}

export interface EvidenceAnchor {
  type: string;
  ref: string;
  summary: string;
  snippet?: string | null;
}

export interface RejectedAlternative {
  option: string;
  reason: string;
}

export interface DecisionDossier {
  rationale: string;
  confidence: number;
  evidences: EvidenceAnchor[];
  alternatives_rejected: RejectedAlternative[];
  open_questions: string[];
  human_rationale?: string | null;
  human_pinned?: boolean;
}

export interface ChangesetSummary {
  id: string;
  namespace_id: string;
  title: string;
  origin: string;
  status: string;
  summary_json: Record<string, unknown>;
  published_version: number | null;
  created_at: string;
  published_at: string | null;
}

export interface ChangesetItem {
  id: string;
  operation: string;
  entity_kind: "class" | "relation" | "rule" | "conflict";
  domain_tag: string;
  triage_bucket: "p0_conflict" | "p1_core" | "p2_batch";
  decision_status: "pending" | "approved" | "amended" | "rejected";
  payload_json: Record<string, unknown>;
  decision_dossier: DecisionDossier;
}

export interface CrossSourceConflict {
  id: string;
  title: string;
  conflict_type: string;
  severity: "high" | "medium" | "low";
  description: string;
  involved_refs: Array<Record<string, unknown>>;
  resolution_status: "open" | "resolved" | "dismissed";
  resolution_note: string;
}

export interface ProbeResult {
  source: string;
  action: string;
  summary: string;
  source_anchor: string;
  data: unknown;
}

export interface CurationMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  focus_item_id: string | null;
  evidences: EvidenceAnchor[];
  probe_results: ProbeResult[];
  applied_patches: Array<Record<string, unknown>>;
  created_at: string;
}

export interface ReviewAgenda {
  changeset_id: string;
  title: string;
  status: string;
  total_items: number;
  pending_items: number;
  approved_or_amended: number;
  buckets: Record<string, { total: number; pending: number; resolved: number }>;
  next_recommended_item: {
    id: string;
    entity_kind: string;
    triage_bucket: string;
    domain_tag: string;
    title: string;
    decision_dossier: DecisionDossier;
  } | null;
}

export interface ChangesetDetail {
  changeset: ChangesetSummary;
  agenda: ReviewAgenda;
  items: ChangesetItem[];
  conflicts: CrossSourceConflict[];
  messages: CurationMessage[];
}

export interface OntologyInfo {
  id: string;
  slug: string;
  name: string;
  base_iri: string;
  description: string;
  kind: string;
  status: string;
  version: number;
}

export interface W3CExport {
  ontology_slug: string;
  owl_turtle: string;
  r2rml_turtle: string;
  shacl_turtle: string;
  validation: {
    valid: boolean;
    issues: Array<{ code: string; severity: string; subject: string; message: string }>;
  };
}

export interface EvalRun {
  id: string;
  total_scenarios: number;
  passed_scenarios: number;
  score: number;
  delta_score: number | null;
  results: Array<{
    name: string;
    question: string;
    passed: boolean;
    tier_used: string;
    latency_ms: number;
    assertions: Array<{ type: string; passed: boolean; detail: string }>;
  }>;
  created_at: string;
}
