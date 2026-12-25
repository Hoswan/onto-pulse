import type {
  AgentRuntimeInfo,
  AgentTaskInfo,
  AlertChannelConfig,
  AlertRecord,
  AuditEntryRecord,
  ChangesetDetail,
  ChangesetSummary,
  DataSource,
  EvalRun,
  EvalScenario,
  ExecutionRecipe,
  KnowledgeDocDetail,
  LivingGraphResponse,
  Namespace,
  OidcGroupMappingRule,
  OntologyInfo,
  OntologyViewInfo,
  TargetWikiResponse,
  W3CExport,
} from "./types";

import { getCurrentLang } from "./i18n";

const BASE = "/api/v1";
export type Identity = { role: string; actor: string; workspace: string | null };
function authHeaders() {
  return { "X-Onto-Client": "studio", "Accept-Language": getCurrentLang() };
}
export function workspace<T>(slug: string, path: string, body?: unknown) {
  return req<T>(
    `/namespaces/${slug}/${path}`,
    body === undefined ? {} : { method: "POST", body: JSON.stringify(body) },
  );
}
export interface Trial {
  digest: string;
  samples: { name: string; answer: string }[];
  ready: boolean;
  passed: number;
  checks: number;
  failures: string[];
  unresolved: number;
  business: { question: string; answer: string; passed: boolean }[];
  before: Record<string, { value: number | null; unit: string }>;
  after: Record<string, { value: number | null; unit: string; field?: string; label?: string }>;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const { headers, ...rest } = init || {};
  const res = await fetch(`${BASE}${path}`, {
    ...rest,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...(headers || {}) },
  });
  if (!res.ok) {
    const errText = await res.text();
    if (res.status === 401) window.dispatchEvent(new Event("need-admin"));
    let message = errText;
    try {
      const detail = JSON.parse(errText).detail;
      if (typeof detail === "string") message = detail;
    } catch {
      /* upstream returned plain text */
    }
    throw new Error(message || "请求失败，请稍后重试");
  }
  return (await res.json()) as T;
}

export interface ActionCandidate {
  asset_id: string;
  data_source_id: string;
  data_source_name: string;
  source_kind: string;
  suggested_name: string;
  suggested_display_name: string;
  description: string;
  binding_kind: "api_endpoint" | "mcp_tool";
  binding_spec: { method?: string; path?: string; tool_name?: string };
  input_schema: { type?: string; required?: string[]; properties?: Record<string, unknown> };
  required_params: string[];
  all_params: string[];
  suggested_receipt_path: string;
  suggested_receipt_field: string;
  already_published: boolean;
}

export const api = {
  retireAction: (slug: string, id: string) =>
    req(`/namespaces/${slug}/actions/${id}`, { method: "DELETE" }),
  listActionCandidates: (slug: string) =>
    req<ActionCandidate[]>(`/namespaces/${slug}/actions/candidates`),
  proposeActionCandidate: (
    slug: string,
    body: {
      asset_id: string;
      preset: "standard_approval" | "admin_only" | "strict_review";
      display_name?: string;
      description?: string;
    },
  ) =>
    req<{ id: string; changeset_id: string; name: string; status: string; ontology_slug: string }>(
      `/namespaces/${slug}/actions/propose-candidate`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  options: () => req<{ oidc: boolean }>("/session/options"),
  identity: () => req<Identity>("/session"),
  login: (key: string) =>
    req<Identity>("/session", { method: "POST", headers: { Authorization: "Bearer " + key } }),
  logout: () => req("/session", { method: "DELETE" }),
  preview: (ns: string, id: string) =>
    req<Trial>(`/namespaces/${ns}/changesets/${id}/preview`, { method: "POST" }),
  versions: (ns: string, slug: string) =>
    req<{ version: number; title: string }[]>(`/namespaces/${ns}/ontologies/${slug}/versions`),
  restore: (ns: string, slug: string, v: number, expected: number) =>
    req<{ published_version: number }>(
      `/namespaces/${ns}/ontologies/${slug}/versions/${v}/restore?expected_version=${expected}`,
      { method: "POST" },
    ),
  listNamespaces: () => req<Namespace[]>("/namespaces"),
  createNamespace: (slug: string, name: string, language?: string) =>
    req<Namespace>("/namespaces", {
      method: "POST",
      body: JSON.stringify({ slug, name, language: language || getCurrentLang() }),
    }),
  updateNamespace: (slug: string, body: { name?: string; description?: string; language?: string }) =>
    req<Namespace>(`/namespaces/${slug}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteNamespace: (slug: string) =>
    req<{ deleted: boolean; slug: string }>(`/namespaces/${slug}`, { method: "DELETE" }),
  exportWorkspace: (slug: string) => req<Record<string, unknown>>(`/namespaces/${slug}/export`),
  importWorkspace: (slug: string, bundle: Record<string, unknown>, overwriteKnowledge = false) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/import`, {
      method: "POST",
      body: JSON.stringify({ bundle, overwrite_knowledge: overwriteKnowledge }),
    }),
  scanSampleSources: (slug: string) =>
    req<{ ok: boolean; status: "scanned" }>(
      `/namespaces/${slug}/demo/bootstrap?sources_only=true`,
      { method: "POST" },
    ),
  bootstrapDemo: (slug: string) =>
    req<{ ok: boolean; changeset_id: string; status: string; mining_summary?: Record<string, unknown> }>(
      `/namespaces/${slug}/demo/bootstrap`,
      { method: "POST" },
    ),

  listSources: (slug: string) => req<DataSource[]>(`/namespaces/${slug}/sources`),
  testSourceConfig: (slug: string, body: { kind: DataSource["kind"]; config: Record<string, unknown> }) =>
    req<{ ok: boolean; message: string; details: Record<string, unknown> }>(
      `/namespaces/${slug}/sources/test-config`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  createSource: (
    slug: string,
    body: {
      name: string;
      kind: DataSource["kind"];
      description: string;
      scope_filter?: Record<string, unknown>;
      config: Record<string, unknown>;
    },
  ) =>
    req<DataSource>(`/namespaces/${slug}/sources`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateSource: (
    slug: string,
    sourceId: string,
    body: {
      name?: string;
      description?: string;
      config?: Record<string, unknown>;
      auto_sync_enabled?: boolean;
      sync_interval_minutes?: number;
      auto_mine_on_drift?: boolean;
    },
  ) =>
    req<DataSource>(`/namespaces/${slug}/sources/${sourceId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteSource: (slug: string, sourceId: string) =>
    req<{ deleted: boolean; id: string }>(`/namespaces/${slug}/sources/${sourceId}`, {
      method: "DELETE",
    }),
  uploadDocs: async (slug: string, name: string, description: string, files: FileList) => {
    const form = new FormData();
    form.append("name", name);
    form.append("description", description);
    Array.from(files).forEach((f) => form.append("files", f));
    const res = await fetch(`${BASE}/namespaces/${slug}/sources/upload-docs`, {
      method: "POST",
      headers: authHeaders(),
      body: form,
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
    return (await res.json()) as Record<string, unknown>;
  },
  scanSource: (slug: string, sourceId: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/sources/${sourceId}/scan`, {
      method: "POST",
    }),
  updateSourceSchedule: (
    slug: string,
    sourceId: string,
    body: {
      auto_sync_enabled?: boolean;
      sync_interval_minutes?: number;
      auto_mine_on_drift?: boolean;
    },
  ) =>
    req<DataSource>(`/namespaces/${slug}/sources/${sourceId}/schedule`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  runMining: (
    slug: string,
    ontology_slug = "enterprise-domain",
    ontology_name = "Enterprise Domain Ontology",
    source_ids?: string[],
  ) =>
    req<ChangesetSummary>(`/namespaces/${slug}/mining/run`, {
      method: "POST",
      body: JSON.stringify({ ontology_slug, ontology_name, source_ids }),
    }),
  getDrift: (slug: string) => req<Record<string, unknown>>(`/namespaces/${slug}/mining/drift`),

  listChangesets: (slug: string) => req<ChangesetSummary[]>(`/namespaces/${slug}/changesets`),
  getChangesetDetail: (slug: string, csId: string) =>
    req<ChangesetDetail>(`/namespaces/${slug}/changesets/${csId}`),
  chatCopilot: (slug: string, csId: string, message: string, focus_item_id: string | null) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/changesets/${csId}/chat`, {
      method: "POST",
      body: JSON.stringify({ message, focus_item_id }),
    }),
  updateItemDecision: (
    slug: string,
    csId: string,
    itemId: string,
    decision_status: string,
    human_rationale = "",
    choice?: string,
    payload_patch?: Record<string, unknown>,
  ) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/changesets/${csId}/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify({
        decision_status,
        human_rationale,
        ...(choice ? { choice } : {}),
        ...(payload_patch ? { payload_patch } : {}),
      }),
    }),
  batchApproveP2: (slug: string, csId: string) =>
    req<{ approved_count: number }>(`/namespaces/${slug}/changesets/${csId}/batch-approve-p2`, {
      method: "POST",
    }),
  publishChangeset: (slug: string, csId: string, approve_all_pending = false, digest?: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/changesets/${csId}/publish`, {
      method: "POST",
      body: JSON.stringify({ auto_approve_p2: true, approve_all_pending, digest }),
    }),

  listOntologies: (slug: string) => req<OntologyInfo[]>(`/namespaces/${slug}/ontologies`),
  getGraphOverview: (slug: string, signal?: AbortSignal) =>
    req<LivingGraphResponse>(`/namespaces/${slug}/live-graph/overview`, { signal }),
  getLivingGraph: (slug: string, signal?: AbortSignal) =>
    req<LivingGraphResponse>(`/namespaces/${slug}/live-graph`, { signal }),
  pulseLivingGraph: (slug: string) =>
    req<LivingGraphResponse>(`/namespaces/${slug}/live-graph/pulse`, { method: "POST" }),
  exportW3C: (slug: string, ontoSlug: string) =>
    req<W3CExport>(`/namespaces/${slug}/ontologies/${ontoSlug}/export/w3c`),
  importW3C: (
    slug: string,
    body: { slug: string; name: string; turtle_content: string; publish_immediately: boolean },
  ) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/ontologies/import/w3c`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  askRetrieve: (slug: string, question: string, domain?: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/retrieve/ask`, {
      method: "POST",
      body: JSON.stringify({ question, domain }),
    }),
  executeSql: (slug: string, sql: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/retrieve/sql`, {
      method: "POST",
      body: JSON.stringify({ sql }),
    }),

  listMetrics: (slug: string) => req<Array<Record<string, unknown>>>(`/namespaces/${slug}/metrics`),
  createMetric: (
    slug: string,
    body: {
      name: string;
      synonyms: string[];
      description: string;
      sql_expression: string;
      unit: string;
    },
  ) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/metrics`, {
      method: "POST",
      body: JSON.stringify({ ...body, sql_dialect: "duckdb", publish: true }),
    }),

  listGrants: (slug: string) => req<Array<Record<string, unknown>>>(`/namespaces/${slug}/grants`),
  createGrant: (
    slug: string,
    body: {
      name: string;
      role: string;
      table_allowlist: string[];
      column_denylist: string[];
      doc_acl_tags: string[];
      row_filters?: Record<string, Record<string, string[]>>;
      auto_deny_pii?: boolean;
      mcp_actions?:boolean;
    },
  ) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/grants`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteGrant: (slug: string, grantId: string) =>
    req<{ deleted: boolean; id: string }>(`/namespaces/${slug}/grants/${grantId}`, {
      method: "DELETE",
    }),
  testScopedMcp: (slug: string, grantKey?: string) =>
    req<{
      jsonrpc: string;
      result?: { tools: Array<{ name: string; description: string }> };
      error?: { message: string };
    }>(`/namespaces/${slug}/mcp`, {
      method: "POST",
      headers: grantKey ? { "X-Grant-Key": grantKey } : undefined,
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list", params: {} }),
    }),

  listEvalScenarios: (
    slug: string,
    opts?: { include_inactive?: boolean; suite?: string; eval_kind?: string; q?: string },
  ) => {
    const qs = new URLSearchParams();
    if (opts?.include_inactive) qs.set("include_inactive", "true");
    if (opts?.suite) qs.set("suite", opts.suite);
    if (opts?.eval_kind) qs.set("eval_kind", opts.eval_kind);
    if (opts?.q) qs.set("q", opts.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<EvalScenario[]>(`/namespaces/${slug}/evaluations/scenarios${suffix}`);
  },
  createEvalScenario: (
    slug: string,
    body: {
      name?: string;
      suite?: string;
      eval_kind?: "qa_assertion" | "release_gate" | "trace_rubric";
      tags?: string[];
      question: string;
      expected_tier?: string | null;
      scope?: Record<string, unknown>;
      rubric?: Record<string, unknown>;
      is_active?: boolean;
      assertions?: Array<{
        type: string;
        value?: unknown;
        field?: string;
        other?: string;
        question?: string;
        reference_field?: string;
        tolerance?: number;
      }>;
    },
  ) =>
    req<EvalScenario>(`/namespaces/${slug}/evaluations/scenarios`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateEvalScenario: (
    slug: string,
    scenarioId: string,
    body: {
      name?: string;
      suite?: string;
      eval_kind?: "qa_assertion" | "release_gate" | "trace_rubric";
      tags?: string[];
      question?: string;
      expected_tier?: string | null;
      scope?: Record<string, unknown>;
      rubric?: Record<string, unknown>;
      is_active?: boolean;
      assertions?: Array<Record<string, unknown>>;
    },
  ) =>
    req<EvalScenario>(`/namespaces/${slug}/evaluations/scenarios/${scenarioId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  batchImportEvalScenarios: (
    slug: string,
    body: {
      format?: "csv" | "json" | "jsonl";
      content?: string;
      items?: Array<Record<string, unknown>>;
      default_suite?: string;
      on_conflict?: "skip" | "overwrite";
    },
  ) =>
    req<{
      created_count: number;
      updated_count: number;
      skipped_count: number;
      error_count: number;
      errors: Array<{ row: number; error: string }>;
      scenarios: EvalScenario[];
    }>(`/namespaces/${slug}/evaluations/scenarios/batch-import`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  batchActionEvalScenarios: (
    slug: string,
    body: {
      scenario_ids: string[];
      action: "enable" | "disable" | "delete" | "move_suite";
      suite?: string;
    },
  ) =>
    req<{ affected: number; action: string }>(
      `/namespaces/${slug}/evaluations/scenarios/batch-action`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  runSingleEvalScenario: (slug: string, scenarioId: string) =>
    req<import("./types").EvalRunResultItem>(
      `/namespaces/${slug}/evaluations/scenarios/${scenarioId}/run`,
      { method: "POST" },
    ),
  autoGenerateEvalScenarios: (slug: string) =>
    req<{ created_count: number; scenarios: EvalScenario[] }>(
      `/namespaces/${slug}/evaluations/scenarios/auto-generate`,
      { method: "POST" },
    ),
  deleteEvalScenario: (slug: string, scenarioId: string) =>
    req<{ deleted: boolean; id: string }>(`/namespaces/${slug}/evaluations/scenarios/${scenarioId}`, {
      method: "DELETE",
    }),
  listEvalRuns: (slug: string) => req<EvalRun[]>(`/namespaces/${slug}/evaluations/runs`),
  runEvaluation: (slug: string, opts?: { suite?: string | null; changeset_id?: string | null }) =>
    req<EvalRun>(`/namespaces/${slug}/evaluations/runs`, {
      method: "POST",
      body: JSON.stringify({
        ...(opts?.suite ? { suite: opts.suite } : {}),
        ...(opts?.changeset_id ? { changeset_id: opts.changeset_id } : {}),
      }),
    }),
  mineTraces: (slug: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/traces/mine`, { method: "POST" }),

  getLlmSettings: () => req<Record<string, unknown>>("/system/llm"),
  updateLlmSettings: (body: {
    llm_base_url?: string;
    llm_api_key?: string;
    llm_model?: string;
    embedding_model?: string;
  }) =>
    req<Record<string, unknown>>("/system/llm", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  testLlmSettings: () => req<{ ok: boolean; message: string }>("/system/llm/test", { method: "POST" }),

  listExperiences: (slug: string) => req<ExecutionRecipe[]>(`/namespaces/${slug}/experiences`),
  verifyExperience: (slug: string, recipeId: string) =>
    req<{changeset_id:string}>(`/namespaces/${slug}/experiences/${recipeId}/verify`, { method: "POST" }),
  deleteExperience: (slug: string, recipeId: string) =>
    req<{ deleted: boolean; id: string }>(`/namespaces/${slug}/experiences/${recipeId}`, {
      method: "DELETE",
    }),

  listRuntimes: (slug: string) => req<AgentRuntimeInfo[]>(`/namespaces/${slug}/runtimes`),
  deleteRuntime: (slug: string, runtimeId: string) =>
    req<{ deleted: boolean; id: string }>(`/namespaces/${slug}/runtimes/${runtimeId}`, {
      method: "DELETE",
    }),
  cancelTask: (ns: string, id: string) =>
    req<AgentTaskInfo>(`/namespaces/${ns}/tasks/${id}/cancel`, { method: "POST" }),
  listAgentTasks: (slug: string) => req<AgentTaskInfo[]>(`/namespaces/${slug}/tasks`),
  createAgentTask: (
    slug: string,
    body: {
      task_type: AgentTaskInfo["task_type"];
      runtime_id?: string | null;
      title?: string;
      prompt?: string;
      context?: Record<string, unknown>;
    },
  ) =>
    req<AgentTaskInfo>(`/namespaces/${slug}/tasks`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listViews: (slug: string) => req<OntologyViewInfo[]>(`/namespaces/${slug}/views`),
  createView: (
    slug: string,
    body: { slug: string; name: string; description: string; class_names: string[] },
  ) =>
    req<OntologyViewInfo>(`/namespaces/${slug}/views?create_only=true`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteView: (slug: string, viewSlug: string) =>
    req<{ deleted: boolean; slug: string }>(`/namespaces/${slug}/views/${viewSlug}`, {
      method: "DELETE",
    }),
  probeSourceCapabilities: (slug: string, sourceId: string, className?: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/sources/${sourceId}/probe-capabilities`, {
      method: "POST",
      body: JSON.stringify({ class_name: className || null, persist: true }),
    }),

  listPlaybooks: (slug: string, params?: { view?: string; about?: string; include_drafts?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.view) qs.set("view", params.view);
    if (params?.about) qs.set("about", params.about);
    if (params?.include_drafts) qs.set("include_drafts", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<{ playbooks: KnowledgeDocDetail[]; count: number }>(`/namespaces/${slug}/playbooks${suffix}`);
  },
  searchPlaybooks: (slug: string, query: string, view?: string) =>
    req<{ playbooks: KnowledgeDocDetail[]; count: number; hint: string }>(
      `/namespaces/${slug}/playbooks/search`,
      { method: "POST", body: JSON.stringify({ query, view: view || null, limit: 10 }) },
    ),
  getPlaybook: (slug: string, docSlug: string) =>
    req<{ found: boolean; playbook: KnowledgeDocDetail | null }>(`/namespaces/${slug}/playbooks/${encodeURIComponent(docSlug)}`),
  saveKnowledgeDoc: (
    slug: string,
    body: {
      kind: "playbook" | "wiki";
      slug?: string;
      title: string;
      summary?: string;
      content_markdown: string;
      when_to_use?: string;
      triggers?: string[];
      bindings?: Array<{ target_kind: string; target_name: string; binding_role?: string }>;
      source_url?: string | null;
      human_pinned?: boolean;
    },
  ) =>
    req<{ ok: boolean; doc: KnowledgeDocDetail }>(`/namespaces/${slug}/playbooks`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  patchKnowledgeDoc: (
    slug: string,
    docSlug: string,
    body: {
      title?: string;
      summary?: string;
      content_markdown?: string;
      when_to_use?: string;
      triggers?: string[];
      human_pinned?: boolean;
      clear_stale?: boolean;
    },
  ) =>
    req<{ ok: boolean; doc: KnowledgeDocDetail }>(
      `/namespaces/${slug}/playbooks/${encodeURIComponent(docSlug)}`,
      { method: "PATCH", body: JSON.stringify(body) },
    ),
  distillPlaybooks: (slug: string, minSteps = 2) =>
    req<{
      traces_scanned: number;
      eligible_traces: number;
      playbooks_proposed: number;
      changeset_id: string | null;
      message?: string;
    }>(`/namespaces/${slug}/playbooks/distill`, {
      method: "POST",
      body: JSON.stringify({ min_steps: minSteps, include_analyzed: true }),
    }),
  listWikis: (
    slug: string,
    params?: { target_kind?: string; origin?: string; stale_only?: boolean; search?: string },
  ) => {
    const qs = new URLSearchParams();
    if (params?.target_kind) qs.set("target_kind", params.target_kind);
    if (params?.origin) qs.set("origin", params.origin);
    if (params?.stale_only) qs.set("stale_only", "true");
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<{ wikis: KnowledgeDocDetail[]; count: number }>(`/namespaces/${slug}/wikis${suffix}`);
  },
  getTargetWiki: (slug: string, targetRef: string, kind = "auto") =>
    req<TargetWikiResponse>(
      `/namespaces/${slug}/schema/wiki/${encodeURIComponent(targetRef)}?kind=${encodeURIComponent(kind)}`,
    ),
  getOperationalAnalytics: (slug: string) =>
    req<{
      namespace: string;
      coverage: {
        published_objects: number;
        published_relations: number;
        published_operators: number;
        published_metrics: number;
        published_actions: number;
        published_wikis: number;
        published_playbooks: number;
        wiki_coverage_pct: number;
        unused_objects: string[];
      };
      traces: {
        total: number;
        avg_latency_ms: number;
        positive_feedback: number;
        negative_feedback: number;
        routes: Record<string, number>;
        top_error_codes: Array<{ error_code: string; count: number }>;
        top_entities: Array<{ name: string; hits: number }>;
      };
      actions: {
        total_requests: number;
        by_state: Record<string, number>;
      };
      sources: { total: number; active: number };
      resilience: {
        backend: string;
        rate_limits_rpm: { global: number; source: number; actor: number };
        open_circuits: Array<{ source_key: string; remaining_seconds: number; last_error_code: string }>;
        max_concurrent_per_source: number;
      };
    }>(`/namespaces/${slug}/operations/analytics`),

  updateMetric: (
    slug: string,
    metricId: string,
    body: {
      name?: string;
      synonyms?: string[];
      description?: string;
      sql_expression?: string;
      unit?: string;
    },
  ) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/metrics/${metricId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteMetric: (slug: string, metricId: string) =>
    req<{ deleted: boolean; id: string }>(`/namespaces/${slug}/metrics/${metricId}`, {
      method: "DELETE",
    }),
  deleteKnowledgeDoc: (slug: string, docSlug: string) =>
    req<{ deleted: boolean; slug: string }>(
      `/namespaces/${slug}/playbooks/${encodeURIComponent(docSlug)}`,
      { method: "DELETE" },
    ),

  listAlerts: (slug: string, status?: string) => {
    const qs = status && status !== "all" ? `?status=${encodeURIComponent(status)}` : "";
    return req<AlertRecord[]>(`/namespaces/${slug}/alerts${qs}`);
  },
  updateAlertStatus: (slug: string, alertId: string, status: "open" | "acknowledged" | "resolved") =>
    req<AlertRecord>(`/namespaces/${slug}/alerts/${alertId}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  getAlertChannels: () => req<{ channels: AlertChannelConfig[] }>("/system/alert-channels"),
  saveAlertChannels: (channels: AlertChannelConfig[]) =>
    req<{ channels: AlertChannelConfig[] }>("/system/alert-channels", {
      method: "PUT",
      body: JSON.stringify({ channels }),
    }),
  testAlertChannel: (body: {
    kind: AlertChannelConfig["kind"];
    webhook_url: string;
    secret?: string;
    name?: string;
  }) =>
    req<{ ok: boolean; status_code: number; message: string }>("/system/alert-channels/test", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getOidcMappings: () => req<{ mappings: OidcGroupMappingRule[] }>("/system/oidc-mappings"),
  saveOidcMappings: (mappings: OidcGroupMappingRule[]) =>
    req<{ mappings: OidcGroupMappingRule[] }>("/system/oidc-mappings", {
      method: "PUT",
      body: JSON.stringify({ mappings }),
    }),

  listAudit: (
    slug: string,
    opts?: { q?: string; actor?: string; status_min?: number; status_max?: number; limit?: number; offset?: number },
  ) => {
    const qs = new URLSearchParams();
    if (opts?.q) qs.set("q", opts.q);
    if (opts?.actor) qs.set("actor", opts.actor);
    if (opts?.status_min !== undefined) qs.set("status_min", String(opts.status_min));
    if (opts?.status_max !== undefined) qs.set("status_max", String(opts.status_max));
    if (opts?.limit !== undefined) qs.set("limit", String(opts.limit));
    if (opts?.offset !== undefined) qs.set("offset", String(opts.offset));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<AuditEntryRecord[]>(`/namespaces/${slug}/audit${suffix}`);
  },
};
