import type {
  ChangesetDetail,
  ChangesetSummary,
  DataSource,
  EvalRun,
  Namespace,
  OntologyInfo,
  W3CExport,
} from "./types";

const BASE = "/api/v1";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`HTTP ${res.status}: ${errText}`);
  }
  return (await res.json()) as T;
}

export const api = {
  listNamespaces: () => req<Namespace[]>("/namespaces"),
  createNamespace: (slug: string, name: string) =>
    req<Namespace>("/namespaces", {
      method: "POST",
      body: JSON.stringify({ slug, name, language: "zh" }),
    }),
  bootstrapDemo: (slug: string) =>
    req<{ ok: boolean; changeset_id: string; mining_summary: Record<string, unknown> }>(
      `/namespaces/${slug}/demo/bootstrap`,
      { method: "POST" }
    ),

  listSources: (slug: string) => req<DataSource[]>(`/namespaces/${slug}/sources`),
  createSource: (
    slug: string,
    body: { name: string; kind: DataSource["kind"]; description: string; config: Record<string, unknown> }
  ) =>
    req<DataSource>(`/namespaces/${slug}/sources`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  scanSource: (slug: string, sourceId: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/sources/${sourceId}/scan`, {
      method: "POST",
    }),

  runMining: (slug: string, ontology_slug = "enterprise-domain", ontology_name = "Enterprise Domain Ontology") =>
    req<ChangesetSummary>(`/namespaces/${slug}/mining/run`, {
      method: "POST",
      body: JSON.stringify({ ontology_slug, ontology_name }),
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
    human_rationale = ""
  ) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/changesets/${csId}/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify({ decision_status, human_rationale }),
    }),
  batchApproveP2: (slug: string, csId: string) =>
    req<{ approved_count: number }>(`/namespaces/${slug}/changesets/${csId}/batch-approve-p2`, {
      method: "POST",
    }),
  publishChangeset: (slug: string, csId: string, approve_all_pending = false) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/changesets/${csId}/publish`, {
      method: "POST",
      body: JSON.stringify({ auto_approve_p2: true, approve_all_pending }),
    }),

  listOntologies: (slug: string) => req<OntologyInfo[]>(`/namespaces/${slug}/ontologies`),
  exportW3C: (slug: string, ontoSlug: string) =>
    req<W3CExport>(`/namespaces/${slug}/ontologies/${ontoSlug}/export/w3c`),

  askRetrieve: (slug: string, question: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/retrieve/ask`, {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  executeSql: (slug: string, sql: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/retrieve/sql`, {
      method: "POST",
      body: JSON.stringify({ sql }),
    }),

  listMetrics: (slug: string) => req<Array<Record<string, unknown>>>(`/namespaces/${slug}/metrics`),
  listEvalRuns: (slug: string) => req<EvalRun[]>(`/namespaces/${slug}/evaluations/runs`),
  runEvaluation: (slug: string) =>
    req<EvalRun>(`/namespaces/${slug}/evaluations/runs`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
  mineTraces: (slug: string) =>
    req<Record<string, unknown>>(`/namespaces/${slug}/traces/mine`, { method: "POST" }),
};
