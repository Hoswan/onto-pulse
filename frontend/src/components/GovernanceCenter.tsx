import { useCallback, useEffect, useState } from "react";
import { Activity, CheckCircle2, ChevronDown, Cpu, Database, Play, XCircle } from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type {
  AgentRuntimeInfo,
  AgentTaskInfo,
  EvalRun,
  EvalScenario,
  ExecutionRecipe,
  OntologyInfo,
  OntologyViewInfo,
} from "../types";
import { Disclosure } from "./Disclosure";
import { EvalDatasetsView } from "./EvalDatasetsView";
import { SlideOverDrawer } from "./SlideOverDrawer";
import { MetricsSection } from "./governance/MetricsSection";
import { OntologiesSection } from "./governance/OntologiesSection";
import { RuntimesSettingsSection } from "./governance/RuntimesSettingsSection";

export type GovernanceSection = "ontologies" | "metrics" | "serving" | "eval" | "scenarios" | "settings";

const EVAL_ROUTE_LABEL: Record<string, [string, string]> = {
  tier1_governed_metric: ["治理指标直算", "Governed Metric"],
  tier2_recipe: ["跨源计算方案", "Cross-Source Recipe"],
  tier2_ontology_sql: ["本体联邦 SQL", "Ontology Federated SQL"],
  tier2_federated_api: ["联邦 API 直连", "Federated API"],
  tier2_federated_mcp: ["外部 MCP 直连", "External MCP"],
  tier3_agentic_graphrag: ["图谱与文档检索", "Graph & Doc Retrieval"],
};

const EVAL_ENGINE_LABEL: Record<string, [string, string]> = {
  direct_readonly_postgres: ["PostgreSQL 只读直连", "PostgreSQL Read-only Direct"],
  direct_readonly_mysql: ["MySQL 只读直连", "MySQL Read-only Direct"],
  duckdb_federated: ["DuckDB 联邦引擎", "DuckDB Federated Engine"],
  federated_recipe: ["联邦计算引擎", "Federated Recipe Engine"],
  sqlite_direct: ["SQLite 直连", "SQLite Direct"],
};

const ASSERTION_TYPE_LABEL: Record<string, [string, string]> = {
  expected_tier: ["预期路由", "Expected route"],
  relation_exists: ["关系端点","Relation endpoints"],
  cites_anchor: ["证据来源","Evidence"],
  tier_equals: ["路由层级", "Route Tier"],
  has_data: ["返回数据", "Has Data"],
  row_count_gte: ["行数下限", "Min Rows"],
  row_count_equals: ["精确行数", "Exact Rows"],
  contains_text: ["文本包含", "Contains Text"],
  sql_contains: ["SQL 包含", "SQL Contains"],
  nonnegative: ["非负校验", "Non-Negative"],
  unique: ["唯一性校验", "Uniqueness"],
  lte: ["上限校验", "Upper Bound"],
  value_equals: ["历史对账", "Historical Match"],
  reconcile: ["跨源对账", "Cross-Source Reconcile"],
};

function renderInlineText(text: string) {
  return text.split(/(`[^`]+`)/g).map((part, i) =>
    part.startsWith("`") && part.endsWith("`") ? (
      <code key={i} className="chat-inline-code">
        {part.slice(1, -1)}
      </code>
    ) : (
      <span key={i}>{part}</span>
    ),
  );
}

interface Props {
  section: GovernanceSection;
  embedded?: boolean;
  admin: boolean;
  builder: boolean;
  pendingCount: number;
  onMining: () => void;
  onDesk: () => void;
  onOpenDatasets?: () => void;
  onOpenEvalResults?: () => void;
  openView?: (slug:string)=>void;
  showMetric?: (name:string)=>void;
  onOpenReview?: (changesetId: string) => void;
  namespaceSlug: string;
  ontologies: OntologyInfo[];
  evalRuns: EvalRun[];
  onRefresh: () => Promise<void>;
  onBanner: (msg: string) => void;
}

export function GovernanceCenter({
  section,
  embedded = false,
  admin,
  builder,
  onMining,
  onDesk,
  onOpenReview,openView,showMetric,
  pendingCount,
  namespaceSlug,
  ontologies,
  evalRuns,
  onRefresh,
  onBanner,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const pairLabel = (map: Record<string, [string, string]>, key: string) =>
    map[key] ? tr(map[key][0], map[key][1]) : key;

  const [busy, setBusy] = useState(false);
  const [evalMode, setEvalMode] = useState<"results" | "datasets">(section === "scenarios" ? "datasets" : "results");
  const [healthDrawerOpen, setHealthDrawerOpen] = useState(false);
  const [metrics, setMetrics] = useState<Array<Record<string, unknown>>>([]);
  const [experiences, setExperiences] = useState<ExecutionRecipe[]>([]);
  const [views, setViews] = useState<OntologyViewInfo[]>();
  const [publishedClasses, setPublishedClasses] = useState<
    Array<{ name: string; display_name: string; domain_tag: string }>
  >([]);
  const [runtimes, setRuntimes] = useState<AgentRuntimeInfo[]>([]);
  const [agentTasks, setAgentTasks] = useState<AgentTaskInfo[]>([]);
  const [evalScenarios, setEvalScenarios] = useState<EvalScenario[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [evalSuiteFilter, setEvalSuiteFilter] = useState<string>("");
  const [opsAnalytics, setOpsAnalytics] = useState<Awaited<ReturnType<typeof api.getOperationalAnalytics>> | null>(
    null,
  );
  const [llmConfig, setLlmConfig] = useState({
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o",
    embModel: "text-embedding-3-small",
    configured: false,
  });

  useEffect(() => {
    if (section === "scenarios") setEvalMode("datasets");
    if (section === "eval") setEvalMode("results");
  }, [section]);

  const published = ontologies.some((o) => o.kind !== "builtin" && o.status === "published");
  const latest = evalRuns.find((r) => !r.is_preview) || evalRuns[0] || null;
  const evaluation = section === "eval" || section === "scenarios";

  const loadGovernance = useCallback(async () => {
    if (!namespaceSlug) return;
    const [mList, expList, viewList, lgRes, rtList, taskList, scenList, llmRes, opsRes] = await Promise.all([
      section === "metrics" ? api.listMetrics(namespaceSlug).catch(() => []) : Promise.resolve([]),
      section === "metrics" && builder ? api.listExperiences(namespaceSlug).catch(() => []) : Promise.resolve([]),
      section === "ontologies" ? api.listViews(namespaceSlug).catch(() => []) : Promise.resolve([]),
      section === "ontologies" ? api.getLivingGraph(namespaceSlug).catch(() => null) : Promise.resolve(null),
      section === "settings" || (evaluation && admin)
        ? api.listRuntimes(namespaceSlug).catch(() => [])
        : Promise.resolve([]),
      section === "settings" ? api.listAgentTasks(namespaceSlug).catch(() => []) : Promise.resolve([]),
      evaluation ? api.listEvalScenarios(namespaceSlug).catch(() => []) : Promise.resolve([]),
      section === "settings" && admin ? api.getLlmSettings().catch(() => null) : Promise.resolve(null),
      evaluation && admin ? api.getOperationalAnalytics(namespaceSlug).catch(() => null) : Promise.resolve(null),
    ]);

    if (section === "metrics") {
      setMetrics(mList);
      setExperiences(expList);
    }
    if (section === "ontologies") {
      setViews(viewList);
      setPublishedClasses(
        (lgRes?.classes || []).map((c) => ({
          name: c.name,
          display_name: c.display_name || c.name,
          domain_tag: c.domain_tag || "general",
        })),
      );
    }
    if (section === "settings" || (evaluation && admin)) {
      setRuntimes(rtList);
    }
    if (section === "settings") {
      setAgentTasks(taskList);
      if (llmRes) {
        setLlmConfig({
          baseUrl: String(llmRes.llm_base_url || "https://api.openai.com/v1"),
          model: String(llmRes.llm_model || "gpt-4o"),
          embModel: String(llmRes.embedding_model || "text-embedding-3-small"),
          configured: Boolean(llmRes.configured),
        });
      }
    }
    if (evaluation) {
      setEvalScenarios(scenList);
      setOpsAnalytics(opsRes);
    }
  }, [namespaceSlug, section, evaluation, admin,builder]);

  useEffect(() => {
    void loadGovernance().catch((e) => onBanner(String(e)));
  }, [loadGovernance, onBanner]);

  // Auto-poll active agent tasks every 8s when viewing settings
  useEffect(() => {
    if (section !== "settings") return;
    const hasActive = agentTasks.some((t) => ["queued", "claimed", "running"].includes(t.status));
    if (!hasActive) return;
    const timer = window.setInterval(() => {
      void loadGovernance().catch(() => {});
    }, 8000);
    return () => window.clearInterval(timer);
  }, [section, agentTasks, loadGovernance]);

  useEffect(() => {
    if (evalRuns.length === 0) {
      setSelectedRunId(null);
      return;
    }
    if (!selectedRunId || !evalRuns.some((r) => r.id === selectedRunId)) {
      setSelectedRunId(latest?.id ?? null);
    }
  }, [evalRuns, selectedRunId, latest]);

  const inner = (
    <>
        {section === "ontologies" && !views && (
          <p role="status">{tr("正在加载视图…", "Loading views…")}</p>
        )}
        {section === "ontologies" && views && (
          <OntologiesSection openView={openView}
            namespaceSlug={namespaceSlug}
            admin={admin}
            ontologies={ontologies}
            views={views}
            publishedClasses={publishedClasses}
            onReload={loadGovernance}
            onRefreshWorkspace={onRefresh}
            onBanner={onBanner}
          />
        )}

        {section === "metrics" && (
          <MetricsSection showMetric={showMetric}
            namespaceSlug={namespaceSlug}
            builder={builder}
            metrics={metrics}
            experiences={experiences}
            onReload={loadGovernance}
            onBanner={onBanner}
          />
        )}

        {evaluation && (() => {
          const selectedRun = evalRuns.find((r) => r.id === selectedRunId) || latest;
          const links=selectedRun?.results.flatMap(r=>r.assertions||[]).filter(a=>a.type==="relation_exists")||[];
          const verified=links.filter(a=>a.passed).length;
          const runtime = admin && runtimes.find((r) => r.status === "online");
          const suiteNames = Array.from(new Set(evalScenarios.map((s) => s.suite || "default"))).sort();
          return (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">{tr("本体评测", "Ontology Evaluation")}</h1>
                  <p className="page-subtitle">
                    {published
                      ? evalScenarios.length
                        ? tr(
                            `已配置 ${evalScenarios.length} 条评测用例（${suiteNames.length} 个评测集），优先查看未通过项。`,
                            `${evalScenarios.length} cases across ${suiteNames.length} dataset(s) ready for regression validation.`,
                          )
                        : tr(
                            "首次评测会根据已发布对象和指标自动生成基准用例，也可切换「用例库」批量导入。",
                            "First run auto-generates baseline cases from published ontology, or switch to Datasets to import.",
                          )
                      : tr(
                          "发布首个本体后，就能在这里验证业务问题能否得到预期答案。",
                          "Publish your first ontology to verify that business questions return expected answers.",
                        )}
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", flexShrink: 0 }}>
                  <div className="segmented-control" role="tablist" aria-label={tr("评测视图", "Eval view")}>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={evalMode === "results"}
                      className={`seg-btn ${evalMode === "results" ? "active" : ""}`}
                      onClick={() => setEvalMode("results")}
                    >
                      {tr("评测结果", "Results")}
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={evalMode === "datasets"}
                      className={`seg-btn ${evalMode === "datasets" ? "active" : ""}`}
                      onClick={() => setEvalMode("datasets")}
                    >
                      {tr(`用例库 (${evalScenarios.length})`, `Datasets (${evalScenarios.length})`)}
                    </button>
                  </div>
                  {opsAnalytics && (
                    <button type="button" className="btn btn-sm" onClick={() => setHealthDrawerOpen(true)}>
                      <Activity size={13} /> {tr("运行健康度", "Health")}
                    </button>
                  )}
                  {evalMode === "results" && published && suiteNames.length > 1 && (
                    <select
                      className="input"
                      style={{ width: "auto", height: 32, fontSize: 12.5 }}
                      value={evalSuiteFilter}
                      onChange={(e) => setEvalSuiteFilter(e.target.value)}
                    >
                      <option value="">{tr("全部评测集", "All Datasets")}</option>
                      {suiteNames.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  )}
                  {evalMode === "results" && published && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const run = await api.runEvaluation(namespaceSlug, {
                            suite: evalSuiteFilter || null,
                          });
                          await Promise.all([onRefresh(), loadGovernance()]);
                          setSelectedRunId(run.id);
                          onBanner(
                            run.total_scenarios
                              ? tr(
                                  `本体评测完成${evalSuiteFilter ? `（${evalSuiteFilter}）` : ""}，${run.passed_scenarios} / ${run.total_scenarios} 项通过。`,
                                  `Evaluation complete${evalSuiteFilter ? ` (${evalSuiteFilter})` : ""}: ${run.passed_scenarios} / ${run.total_scenarios} passed.`,
                                )
                              : tr(
                                  "本次没有可执行的单轮断言用例，请切换「用例库」导入。",
                                  "No executable scenarios found. Switch to Datasets to import.",
                                ),
                          );
                        } catch (e) {
                          onBanner(String(e));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Play size={14} /> {busy ? tr("处理中…", "Running…") : tr("开始评测", "Run Evaluation")}
                    </button>
                  )}
                </div>
              </div>

              {evalMode === "datasets" ? (
                <EvalDatasetsView
                  namespaceSlug={namespaceSlug}
                  admin={admin}
                  onRefresh={onRefresh}
                  onBanner={onBanner}
                  onOpenResults={() => setEvalMode("results")}
                />
              ) : (
                <>
                  {(!published || pendingCount > 0) && (
                    <div className="eval-guidance">
                      <span>
                        {pendingCount
                          ? tr(
                              `还有 ${pendingCount} 份待确认变更。要验证未发布的内容，请先试算。`,
                              `${pendingCount} pending changesets awaiting confirmation. Simulate them to validate unpublished changes.`,
                            )
                          : tr(
                              "还没有已发布的本体。请先完成数据接入、挖掘和发布。",
                              "No published ontology yet. Connect sources, mine the ontology, and publish first.",
                            )}
                      </span>
                      <button type="button" className="btn" onClick={onMining}>
                        {pendingCount
                          ? tr("核对变更并试算", "Review & Simulate")
                          : builder
                            ? tr("前往数据源挖掘", "Mine from Sources")
                            : tr("查看当前进度", "View Progress")}
                      </button>
                    </div>
                  )}

                  {published && !selectedRun && (
                    <div className="panel" style={{ padding: "40px 24px", textAlign: "center" }}>
                      <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 6 }}>
                        {tr("尚未运行过本体评测", "No Evaluation Runs Yet")}
                      </div>
                      <p style={{ margin: "0 auto 16px", maxWidth: 420, fontSize: 13, color: "var(--ink-muted)" }}>
                        {tr(
                          "点击右上角「开始评测」即可验证当前已发布本体对业务问题的回答准确率，或先在「用例库」中导入回归集。",
                          'Click "Run Evaluation" to verify answer accuracy against the published ontology, or import test cases under Datasets.',
                        )}
                      </p>
                      <button type="button" className="btn btn-sm" onClick={() => setEvalMode("datasets")}>
                        {tr(`查看用例库 (${evalScenarios.length})`, `View Datasets (${evalScenarios.length})`)}
                      </button>
                    </div>
                  )}

              {selectedRun && (
                <>
                  <div className="eval-guidance">
                    <label>
                      {tr("评测记录", "Evaluation Run")}
                      <span className="workspace-picker">
                        <select className="ns-select" value={selectedRun.id} onChange={(e) => setSelectedRunId(e.target.value)}>
                          {evalRuns.map((r) => (
                            <option key={r.id} value={r.id}>
                              {r.is_preview ? tr("候选试算", "Trial Simulation") : tr("线上评测", "Live Eval")} ·{" "}
                              {new Date(r.created_at).toLocaleString(locale)} · {r.passed_scenarios}/{r.total_scenarios}
                            </option>
                          ))}
                        </select>
                        <ChevronDown size={16} aria-hidden="true" />
                      </span>
                    </label>
                    {selectedRun.passed_scenarios < selectedRun.total_scenarios && runtime ? (
                      <button
                        type="button"
                        className="btn"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            const task = await api.createAgentTask(namespaceSlug, {
                              task_type: "eval_diagnose",
                              runtime_id: runtime.id,
                              title: tr("评测诊断与修复", "Eval Diagnosis & Fix"),
                              prompt: tr(
                                `诊断评测记录 ${selectedRun.id} 中未通过的场景，并提交修复提案。`,
                                `Diagnose failing scenarios in evaluation run ${selectedRun.id} and submit a minimal fix proposal.`,
                              ),
                              context: { eval_run_id: selectedRun.id },
                            });
                            onBanner(
                              tr(
                                `已派发诊断任务 ${task.id.slice(0, 8)}，可在「平台设置 → 助手与运行端」查看进度。`,
                                `Dispatched diagnosis task ${task.id.slice(0, 8)}. Track under Platform Settings → Runtimes & LLM.`,
                              ),
                            );
                          } catch (e) {
                            onBanner(String(e));
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        <Cpu size={14} /> {tr("请助手诊断", "Ask Assistant to Diagnose")}
                      </button>
                    ) : (
                      published && (
                        <button type="button" className="btn" onClick={onDesk}>
                          {tr("去问答台提问", "Query in Query Desk")}
                        </button>
                      )
                    )}
                  </div>

                  <div className="card">
                    <div className="card-header">
                      <div>
                        <h2 className="card-title">
                          {selectedRun.is_preview ? tr("候选试算", "Trial Simulation") : tr("线上评测", "Live Eval")} ·{" "}
                          {tr(`${selectedRun.results.length} 个问答场景`,`${selectedRun.results.length} questions`)} · {links.length?tr(`关系检查 ${verified}/${links.length} 通过`,`${verified}/${links.length} relation checks passed`):tr("尚未检查关系端点","No relation checks")}
                        </h2>
                        <p className="card-desc">
                          {tr(
                            `共耗时 ${selectedRun.results.reduce((total, r) => total + (r.latency_ms || 0), 0)} ms`,
                            `Total latency ${selectedRun.results.reduce((total, r) => total + (r.latency_ms || 0), 0)} ms`,
                          )}
                        </p>
                      </div>
                      <span
                        className={`tag mono tabular ${
                          selectedRun.total_scenarios === 0
                            ? "tag-warning"
                            : selectedRun.passed_scenarios === selectedRun.total_scenarios
                            ? "tag-positive"
                            : selectedRun.score >= 0.5
                            ? "tag-warning"
                            : "tag-negative"
                        }`}
                      >
                        {tr(
                          `${selectedRun.passed_scenarios} / ${selectedRun.total_scenarios} 通过`,
                          `${selectedRun.passed_scenarios} / ${selectedRun.total_scenarios} passed`,
                        )}
                      </span>
                    </div>

                    <div className="eval-detail-list">
                      {[...selectedRun.results]
                        .sort((a, b) => Number(a.passed) - Number(b.passed))
                        .map((item, idx) => (
                          <div key={`${item.name}-${idx}`} className={`eval-detail-card ${item.passed ? "passed" : "failed"}`}>
                            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                              {item.passed ? (
                                <CheckCircle2 size={16} strokeWidth={1.75} style={{ color: "var(--sem-positive)", flexShrink: 0 }} />
                              ) : (
                                <XCircle size={16} strokeWidth={1.75} style={{ color: "var(--sem-negative)", flexShrink: 0 }} />
                              )}
                              <span style={{ fontWeight: 500, color: "var(--ink-primary)" }}>{item.question}</span>
                              <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                                {item.name}
                              </span>
                            </div>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
                              <span className="tag tag-accent">{pairLabel(EVAL_ROUTE_LABEL, item.tier_used)}</span>
                              {item.execution_mode && (
                                <span className="tag">
                                  <Database size={11} strokeWidth={1.5} />
                                  {pairLabel(EVAL_ENGINE_LABEL, item.execution_mode)}
                                </span>
                              )}
                              <span className="tag mono tabular">{item.latency_ms ?? 0} ms</span>
                            </div>

                            {item.sql && (
                              <div style={{ marginTop: 8 }}>
                                <Disclosure title={tr("查看执行 SQL", "View Executed SQL")}>
                                  <pre className="code-block" style={{ margin: 0 }}>
                                    {item.sql}
                                  </pre>
                                </Disclosure>
                              </div>
                            )}

                            {item.answer_preview && (
                              <div className="eval-answer-preview">
                                {item.answer_preview.split("\n").map((ln, li) => (
                                  <div key={li}>{renderInlineText(ln.replaceAll("**",""))}</div>
                                ))}
                              </div>
                            )}

                            <details open={!item.passed}><summary>{tr("查看检查结果与依据","Review checks and evidence")}</summary><div className="eval-assertions">
                              {(item.assertions || []).map((a, ai) => (
                                <div key={ai} className={`eval-assertion-row ${a.passed ? "ok" : "fail"}`}>
                                  {a.passed ? <CheckCircle2 size={13} strokeWidth={1.75} /> : <XCircle size={13} strokeWidth={1.75} />}
                                  <span className="mono" style={{ fontSize: 11.5, opacity: 0.78 }}>
                                    [{pairLabel(ASSERTION_TYPE_LABEL, a.type)}]
                                  </span>
                                  <span>{a.detail}</span>
                                </div>
                              ))}
                            </div></details>
                          </div>
                        ))}
                      </div>
                    </div>
                  </>
                )}
              </>
              )}

              {opsAnalytics && (
                <SlideOverDrawer
                  open={healthDrawerOpen}
                  title={tr("运行健康度与治理指标", "Operational Health & Telemetry")}
                  subtitle={tr("Wiki 覆盖、消费轨迹、受控动作与运行时限流状态", "Wiki coverage, trace telemetry, governed actions, and runtime resilience")}
                  size="md"
                  onClose={() => setHealthDrawerOpen(false)}
                >
                  <div className="living-stat-grid" style={{ gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    <div className="living-stat-card">
                      <div className="living-stat-label">{tr("Wiki 覆盖率", "Wiki Coverage")}</div>
                      <div className="living-stat-val tabular">
                        {opsAnalytics.coverage.wiki_coverage_pct}%
                        <span className="living-stat-meta">
                          {opsAnalytics.coverage.published_wikis} Wiki · {opsAnalytics.coverage.published_playbooks} Playbook
                        </span>
                      </div>
                    </div>
                    <div className="living-stat-card">
                      <div className="living-stat-label">{tr("消费轨迹统计", "Trace Telemetry")}</div>
                      <div className="living-stat-val tabular">
                        {opsAnalytics.traces.total}
                        <span className="living-stat-meta">
                          {opsAnalytics.traces.avg_latency_ms} ms ·{" "}
                          {tr(
                            `${opsAnalytics.traces.top_error_codes.reduce((s, e) => s + e.count, 0)} 异常`,
                            `${opsAnalytics.traces.top_error_codes.reduce((s, e) => s + e.count, 0)} errors`,
                          )}
                        </span>
                      </div>
                    </div>
                    <div className="living-stat-card">
                      <div className="living-stat-label">{tr("受控写动作", "Action Requests")}</div>
                      <div className="living-stat-val tabular">
                        {opsAnalytics.actions.total_requests}
                        <span className="living-stat-meta">
                          {tr(
                            `成功 ${opsAnalytics.actions.by_state.succeeded || 0} · 待核实 ${opsAnalytics.actions.by_state.uncertain || 0}`,
                            `OK ${opsAnalytics.actions.by_state.succeeded || 0} · Pending ${opsAnalytics.actions.by_state.uncertain || 0}`,
                          )}
                        </span>
                      </div>
                    </div>
                    <div className="living-stat-card">
                      <div className="living-stat-label">{tr("运行时韧性", "Runtime Resilience")}</div>
                      <div className="living-stat-val tabular">
                        {opsAnalytics.resilience.backend.toUpperCase()}
                        <span className="living-stat-meta">
                          RPM {opsAnalytics.resilience.rate_limits_rpm.global}/
                          {opsAnalytics.resilience.rate_limits_rpm.source}/
                          {opsAnalytics.resilience.rate_limits_rpm.actor}
                        </span>
                      </div>
                    </div>
                  </div>
                </SlideOverDrawer>
              )}
            </>
          );
        })()}

        {section === "settings" && (
          <RuntimesSettingsSection
            namespaceSlug={namespaceSlug}
            ontologies={ontologies}
            runtimes={runtimes}
            agentTasks={agentTasks}
            llmInitial={llmConfig}
            onReload={loadGovernance}
            onOpenReview={onOpenReview}
            onBanner={onBanner}
          />
        )}
    </>
  );

  return embedded ? (
    inner
  ) : (
    <div className="page-scroll">
      <div className="page-container">{inner}</div>
    </div>
  );
}
