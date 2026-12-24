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
  kind:"hive"|"clickhouse"|"starrocks"|"snowflake"|"sap_odata"| "postgres" | "mysql" | "sqlite" | "duckdb" | "documents" | "codebase" | "rest_api" | "mcp_server";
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
  ontology_id?:string;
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
  entity_kind:
    | "class"
    | "relation"
    | "rule"
    | "metric"
    | "conflict"
    | "recipe"
    | "action"
    | "retire_action"
    | "import"
    | "playbook"
    | "wiki"
    | "operator"
    | string;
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

export interface RetrievalTraceStep {
  step: string;
  label: string;
  status: "ok" | "skipped" | "blocked";
  detail: string;
  duration_ms: number;
}

export type EvalKind = "qa_assertion" | "release_gate" | "trace_rubric";

export interface EvalRubric {
  expected_root_causes?: string[];
  expected_scope?: string[];
  forbidden_leaks?: string[];
  max_steps?: number;
  expect_honest_incomplete?: boolean;
  notes?: string;
}

export interface EvalScenario {
  id: string;
  name: string;
  suite?: string;
  eval_kind?: EvalKind;
  tags?: string[];
  question: string;
  expected_tier: string | null;
  assertions: Array<{
    type: string;
    value?: string | number | (string | number)[];
    field?: string;
    other?: string;
    question?: string;
    reference_field?: string;
    tolerance?: number;
  }>;
  rubric?: EvalRubric;
  scope?: Record<string, unknown>;
  is_active?: boolean;
  created_at?: string | null;
}

export interface EvalRunResultItem {
  scenario_id?: string;
  suite?: string;
  eval_kind?: EvalKind;
  name: string;
  question: string;
  expected_tier?: string | null;
  passed: boolean;
  skipped?: boolean;
  tier_used: string;
  execution_mode?: string | null;
  data_source_name?: string | null;
  sql?: string | null;
  row_count?: number;
  complete?: boolean;
  llm_calls?: number;
  latency_ms: number;
  citations_count?: number;
  answer_preview?: string;
  assertions: Array<{ type: string; passed: boolean; detail: string }>;
}

export interface EvalRun {
  is_preview?: boolean;
  suite?: string | null;
  id: string;
  total_scenarios: number;
  passed_scenarios: number;
  score: number;
  delta_score: number | null;
  results: EvalRunResultItem[];
  created_at: string;
}

export interface LivingClassNode {
  id: string;
  class_id: string;
  ontology_slug: string;
  ontology_version: number;
  name: string;
  display_name: string;
  description: string;
  domain_tag: string;
  synonyms: string[];
  is_mapped: boolean;
  human_pinned: boolean;
  properties: Array<{
    name: string;
    xsd_type: string;
    description: string;
    enum_values: Record<string, unknown>;
    is_required: boolean;
    is_pii: boolean;
  }>;
  rules: Array<{
    name: string;
    rule_type: string;
    description: string;
    expression: string;
  }>;
  groundings: Array<{
    link_type: string;
    asset_name: string;
    source_anchor: string;
    source_kind: string;
    source_name: string;
  }>;
  source_kinds: string[];
  primary_table: string | null;
  row_count: number | null;
  live_count_latency_ms: number | null;
  last_synced_at: string | null;
  auto_sync_interval_minutes: number | null;
  drift_status: "healthy" | "pending_review" | "drifted";
  usage_hits: number;
  correction_count: number;
  last_used_at: string | null;
  dependent_metrics: Array<{
    metric_id: string;
    node_id: string;
    name: string;
    unit: string;
    live_value: unknown;
  }>;
  operators?: Array<{
    id: string;
    name: string;
    qualified_name: string;
    display_name: string;
    description: string;
    binding_kind: string;
    required_inputs: string[];
    capability_status: string | null;
  }>;
  wiki?: WikiPointer[];
}

export interface LivingMetricNode {
  id: string;
  metric_id: string;
  name: string;
  display_name: string;
  synonyms: string[];
  description: string;
  sql_dialect: string;
  sql_expression: string;
  unit: string;
  time_grain: string;
  dependent_classes: string[];
  dependent_class_ids: string[];
  groundings: Array<{
    link_type: string;
    asset_name: string;
    source_anchor: string;
    source_kind: string;
  }>;
  source_kinds: string[];
  drift_status: "healthy" | "pending_review" | "drifted";
  usage_hits: number;
  last_used_at: string | null;
  mined_by: "agent" | "manual";
  live_value: unknown;
  live_rows: Array<Record<string, unknown>>;
  latency_ms: number | null;
  execution_mode: string | null;
  live_error: string | null;
  pulsed_at: string | null;
  wiki?: WikiPointer[];
}

export interface LivingEdge {
  id: string;
  relation_id?: string;
  ontology_slug?: string;
  kind: "relation" | "measures";
  source: string;
  target: string;
  source_class_name?: string;
  source_display_name?: string;
  target_class_name?: string;
  target_display_name?: string;
  label: string;
  display_name?: string;
  display_name_en?: string;
  inverse_name?: string | null;
  cardinality: string;
  join_hint: string;
  resolution_spec?: Record<string, unknown>;
  aliases?: string[];
  human_pinned?: boolean;
  description?: string;
  wiki?: WikiPointer[];
}

export interface EvolutionEvent {
  id: string;
  kind: "release" | "evolution_proposal" | "draft_review" | "auto_sync" | "trace_feedback";
  timestamp: string;
  title: string;
  detail: string;
  status: string;
  changeset_id?: string;
  source_id?: string;
}

export interface LivingGraphResponse {
  compact?: boolean;
  delegated?: boolean;
  pulsed: boolean;
  pulsed_at: string | null;
  ontologies: Array<{
    slug: string;
    name: string;
    version: number;
    kind: string;
    updated_at: string;
  }>;
  stats: {
    published_classes: number;
    published_metrics: number;
    published_relations: number;
    lineage_edges: number;
    drifted_nodes: number;
    pending_evolution_changesets: number;
    pending_changesets: number;
    total_agent_hits: number;
    active_auto_sync_sources: number;
  };
  drift_summary: {
    has_drift: boolean;
    broken_groundings_count: number;
    ungrounded_new_assets_count: number;
    changed_sources_count: number;
    recommended_action: string;
    pending_changeset_id: string | null;
  };
  classes: LivingClassNode[];
  metrics: LivingMetricNode[];
  edges: LivingEdge[];
  timeline: EvolutionEvent[];
}

export interface ExecutionRecipe {
 ontology_id?:string
  id: string;
  name: string;
  summary: string;
  question_patterns: string[];
  protocol_kinds: string[];
  steps: Array<Record<string, unknown>>;
  involved_class_names: string[];
  involved_asset_ids: string[];
  trust_status: "candidate" | "verified" | "stale";
  stale_reason: string;
  success_count: number;
  failure_count: number;
  last_used_at: string | null;
  created_at: string;
}

export interface AgentRuntimeInfo {
  id: string;
  machine_id: string;
  hostname: string;
  display_name: string;
  provider: "claude" | "codex" | "antigravity" | "cursor" | "opencode" | "custom";
  cli_command: string;
  cli_version: string;
  status: "online" | "busy" | "offline";
  capabilities: Record<string, unknown>;
  last_heartbeat_at: string;
  created_at: string;
}

export interface AgentTaskInfo {
  id: string;
  runtime_id: string | null;
  runtime_name: string | null;
  runtime_provider: string | null;
  task_type: "mine_ontology" | "reconcile_drift" | "eval_diagnose" | "review_assist";
  status: "queued" | "claimed" | "running" | "completed" | "failed" | "cancelled";
  title: string;
  prompt: string;
  context: Record<string, unknown>;
  log_tail: string;
  result_summary: string;
  result_changeset_id: string | null;
  result_eval_run_id: string | null;
  error_message: string | null;
  claimed_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface OntologyViewInfo {
  id: string;
  slug: string;
  name: string;
  description: string;
  class_names: string[];
  relation_names?: string[];
  metric_names?: string[];
  action_names?: string[];
}

export interface WikiPointer {
  slug: string;
  title: string;
  summary: string;
  origin: "manual" | "extracted" | "synthesized" | "trace_mined";
  binding_role: string;
  is_stale: boolean;
  stale_reason: string;
  human_pinned: boolean;
  source_url: string | null;
}

export interface KnowledgeBindingInfo {
  target_kind: "object" | "relation" | "operator" | "metric" | "action";
  target_name: string;
  binding_role: string;
}

export interface PlaybookStep {
  step: number;
  title: string;
  tool?: string;
  command_hint?: string;
  guidance?: string;
}

export interface KnowledgeDocDetail {
  id: string;
  slug: string;
  kind: "playbook" | "wiki";
  origin: "manual" | "extracted" | "synthesized" | "trace_mined";
  title: string;
  summary: string;
  content_markdown: string;
  when_to_use: string;
  triggers: string[];
  view_slugs: string[];
  step_count: number;
  steps?: PlaybookStep[];
  bindings: KnowledgeBindingInfo[];
  source_url: string | null;
  source_anchors: string[];
  is_stale: boolean;
  stale_reason: string;
  human_pinned: boolean;
  status: string;
  updated_at: string | null;
}

export interface TargetWikiResponse {
  found: boolean;
  target_kind: string;
  target_name: string;
  primary_wiki: KnowledgeDocDetail | null;
  reference_wikis: KnowledgeDocDetail[];
  error?: string;
}

export interface AlertRecord {
  id: string;
  created_at?: string;
  at?: string;
  topic: string;
  subject?: string;
  message?: string;
  attempts?: number;
  delivered: boolean;
  status: "open" | "acknowledged" | "resolved";
  acknowledged_by?: string | null;
  acknowledged_at?: string | null;
}

export interface AlertChannelConfig {
  id: string;
  name: string;
  kind: "dingtalk" | "feishu" | "slack" | "webhook";
  webhook_url: string;
  secret: string;
  has_secret?: boolean;
  enabled: boolean;
  topics: string[];
}

export interface OidcGroupMappingRule {
  group: string;
  workspace_slug: string;
  role: "consumer" | "steward" | "data_engineer" | "admin";
}

export interface AuditEntryRecord {
  id: string;
  at: string;
  actor: string;
  operation: string;
  detail: string;
  status: number;
}


