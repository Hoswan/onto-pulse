import { ReleaseChecks } from "./Operations";
import { useCallback, useEffect, useState } from "react";
import {
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  Cpu,
  Database,
  KeyRound,
  Play,
  PlugZap,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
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
  W3CExport,
} from "../types";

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
  federated_api: ["REST API 直连", "REST API Direct"],
  federated_mcp: ["外部 MCP 直连", "External MCP Direct"],
  graph_and_docs: ["本体图谱与文档索引", "Ontology Graph & Doc Index"],
};

const ASSERTION_TYPE_LABEL: Record<string, [string, string]> = {
  expected_tier: ["路由校验", "Route Check"],
  has_data: ["非空数据", "Non-empty Data"],
  contains: ["包含关键词", "Contains"],
  not_contains: ["排除词", "Not Contains"],
  cites_anchor: ["引用锚点", "Cites Anchor"],
  tier_equals: ["路由匹配", "Route Match"],
};

const RECIPE_TRUST_META: Record<string, { labelZh: string; labelEn: string; cls: string }> = {
  verified: { labelZh: "已认证", labelEn: "Verified", cls: "tag-positive" },
  candidate: { labelZh: "待确认", labelEn: "Candidate", cls: "tag-warning" },
  stale: { labelZh: "已漂移失效", labelEn: "Stale / Drifted", cls: "tag-negative" },
};

const RECIPE_PROTOCOL_LABEL: Record<string, [string, string]> = {
  metric: ["治理指标", "Governed Metric"],
  object_query: ["对象查询", "Object Query"],
  sql: ["数据库", "Database"],
  api_call: ["REST API", "REST API"],
  mcp_call: ["外部 MCP", "External MCP"],
  composite: ["多协议编排", "Multi-Protocol"],
};

const RUNTIME_STATUS_META: Record<string, { labelZh: string; labelEn: string; dot: string; cls: string }> = {
  online: { labelZh: "在线空闲", labelEn: "Online Idle", dot: "positive", cls: "tag-positive" },
  busy: { labelZh: "执行中", labelEn: "Busy", dot: "accent", cls: "tag-accent" },
  offline: { labelZh: "离线", labelEn: "Offline", dot: "neutral", cls: "" },
};

const TASK_TYPE_LABEL: Record<string, [string, string]> = {
  mine_ontology: ["本体与指标挖掘", "Ontology & Metric Mining"],
  reconcile_drift: ["漂移修复提案", "Drift Reconciliation"],
  eval_diagnose: ["评测诊断修复", "Eval Diagnosis & Fix"],
  review_assist: ["变更评审辅助", "Review Assistance"],
};

const TASK_STATUS_META: Record<string, { labelZh: string; labelEn: string; cls: string }> = {
  queued: { labelZh: "待认领", labelEn: "Queued", cls: "tag-warning" },
  claimed: { labelZh: "已认领", labelEn: "Claimed", cls: "tag-accent" },
  running: { labelZh: "执行中", labelEn: "Running", cls: "tag-accent" },
  completed: { labelZh: "已完成", labelEn: "Completed", cls: "tag-positive" },
  failed: { labelZh: "失败", labelEn: "Failed", cls: "tag-negative" },
  cancelled: { labelZh: "已取消", labelEn: "Cancelled", cls: "" },
};

function renderInlineText(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={i} style={{ fontWeight: 600, color: "var(--ink-primary)" }}>
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={i}
          className="mono"
          style={{
            fontSize: "0.9em",
            padding: "1px 4px",
            borderRadius: "var(--radius-xs)",
            background: "var(--bg-raised)",
            color: "var(--ink-primary)",
          }}
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={i}>{part}</span>;
  });
}

interface Props {
  section: GovernanceSection;
  admin: boolean;
  builder: boolean;
  pendingCount: number;
  onMining: () => void;
  onDesk: () => void;
  namespaceSlug: string;
  ontologies: OntologyInfo[];
  evalRuns: EvalRun[];
  onRefresh: () => Promise<void>;
  onBanner: (msg: string) => void;
}

export function GovernanceCenter({
  section,
  admin,
  builder,
  onMining,
  onDesk,
  pendingCount,
  namespaceSlug,
  ontologies,
  evalRuns,
  onRefresh,
  onBanner,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const sep = tr("、", ", ");
  const pairLabel = (map: Record<string, [string, string]>, key: string) =>
    map[key] ? tr(map[key][0], map[key][1]) : key;
  const [busy, setBusy] = useState(false);

  // LLM Settings state (fallback / optional)
  const [llmBaseUrl, setLlmBaseUrl] = useState("https://api.openai.com/v1");
  const [llmModel, setLlmModel] = useState("gpt-4o");
  const [embModel, setEmbModel] = useState("text-embedding-3-small");
  const [llmKey, setLlmKey] = useState("");
  const [llmConfigured, setLlmConfigured] = useState(false);
  const [llmTestMsg, setLlmTestMsg] = useState<{ ok: boolean; text: string } | null>(null);

  // Metrics, Experiences & Grants state
  const [metrics, setMetrics] = useState<Array<Record<string, unknown>>>([]);
  const [experiences, setExperiences] = useState<ExecutionRecipe[]>([]);
  const [showManualMetricForm, setShowManualMetricForm] = useState(false);
  const [mName, setMName] = useState("");
  const [mSynonyms, setMSynonyms] = useState("");
  const [mSql, setMSql] = useState("");
  const [mUnit, setMUnit] = useState("USD");

  const [grants, setGrants] = useState<Array<Record<string, unknown>>>([]);
  const [gName, setGName] = useState("");
  const [showCustomGrant, setShowCustomGrant] = useState(false);
  const [selectedTables, setSelectedTables] = useState<string[]>([]);
  const [autoDenyPii, setAutoDenyPii] = useState(true);
  const [gDenyCols, setGDenyCols] = useState("");
  const [latestApiKey, setLatestApiKey] = useState("");
  const [mappedObjects, setMappedObjects] = useState<
    Array<{ name: string; display_name: string; table: string }>
  >([]);
  const [detectedPiiCols, setDetectedPiiCols] = useState<string[]>([]);
  const [clientTab, setClientTab] = useState<"cli" | "claude" | "cursor" | "generic" | "curl">("cli");
  const [mcpTestRes, setMcpTestRes] = useState<{
    ok: boolean;
    tools: Array<{ name: string; description: string }>;
    error?: string;
  } | null>(null);

  // Local Agent Runtime & Tasks state (Multica-style)
  const [daemonKey,setDaemonKey]=useState("");
  useEffect(()=>setDaemonKey(""),[namespaceSlug]);
  const [runtimes, setRuntimes] = useState<AgentRuntimeInfo[]>([]);
  const [agentTasks, setAgentTasks] = useState<AgentTaskInfo[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);

  // Eval Scenarios & Selected Run state
  const [evalScenarios, setEvalScenarios] = useState<EvalScenario[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [showNewScenarioForm, setShowNewScenarioForm] = useState(false);
  const [scName, setScName] = useState("");
  const [scQuestion, setScQuestion] = useState("");
  const [scExpectedTier, setScExpectedTier] = useState("");
  const [scField,setScField]=useState("");
  const [scAssertType, setScAssertType] = useState("has_data");
  const [scAssertVal, setScAssertVal] = useState("");

  // W3C Export, Semantic Views & BYOO Import
  const [w3cExport, setW3CExport] = useState<W3CExport | null>(null);
  const [views, setViews] = useState<OntologyViewInfo[]>([]);
  const [publishedClasses, setPublishedClasses] = useState<
    Array<{ name: string; display_name: string; domain_tag: string }>
  >([]);
  const [vSlug, setVSlug] = useState("");
  const [vName, setVName] = useState("");
  const [vDesc, setVDesc] = useState("");
  const [vSelectedClasses, setVSelectedClasses] = useState<string[]>([]);
  const [showByooImport, setShowByooImport] = useState(false);
  const [byooSlug, setByooSlug] = useState("");
  const [byooName, setByooName] = useState("");
  const [byooTurtle, setByooTurtle] = useState("");
  const [copiedPromptTag, setCopiedPromptTag] = useState<string | null>(null);
  const [opsAnalytics, setOpsAnalytics] = useState<Awaited<ReturnType<typeof api.getOperationalAnalytics>> | null>(null);

  const copyAgentPrompt = (tag: string, text: string) => {
    void navigator.clipboard?.writeText(text);
    setCopiedPromptTag(tag);
    window.setTimeout(() => setCopiedPromptTag((prev) => (prev === tag ? null : prev)), 1800);
  };

  const evaluation = section === "eval" || section === "scenarios";
  const published = ontologies.some((o) => o.kind !== "builtin" && o.status === "published");
  const latest = evalRuns.find((run) => !run.is_preview) ?? evalRuns[0];
  const loadGovernance = useCallback(async () => {
    // Evaluating a published version never requires admin settings or grant details.
    if (evaluation) {
      const [scenarios, available, analytics] = await Promise.all([
        api.listEvalScenarios(namespaceSlug),
        admin ? api.listRuntimes(namespaceSlug) : Promise.resolve([]),
        api.getOperationalAnalytics(namespaceSlug).catch(() => null),
      ]);
      setEvalScenarios(scenarios);
      setRuntimes(available);
      setOpsAnalytics(analytics);
      return;
    }
    const [llmCfg, mList, expList, gList, scList, lgRes, rtList, taskList, viewList] =
      await Promise.all([
        api.getLlmSettings(),
        api.listMetrics(namespaceSlug),
        api.listExperiences(namespaceSlug).catch(() => []),
        api.listGrants(namespaceSlug),
        api.listEvalScenarios(namespaceSlug),
        api.getLivingGraph(namespaceSlug).catch(() => null),
        api.listRuntimes(namespaceSlug).catch(() => []),
        api.listAgentTasks(namespaceSlug).catch(() => []),
        api.listViews(namespaceSlug).catch(() => []),
      ]);
    setLlmBaseUrl(String(llmCfg.llm_base_url || ""));
    setLlmModel(String(llmCfg.llm_model || ""));
    setEmbModel(String(llmCfg.embedding_model || ""));
    setLlmConfigured(Boolean(llmCfg.is_configured));
    setMetrics(mList);
    setExperiences(expList);
    setGrants(gList);
    setEvalScenarios(scList);
    setRuntimes(rtList);
    setAgentTasks(taskList);
    setViews(viewList);
    if (lgRes) {
      const objs: Array<{ name: string; display_name: string; table: string }> = [];
      const seenTbl = new Set<string>();
      const piiSet = new Set<string>();
      const pubCls: Array<{ name: string; display_name: string; domain_tag: string }> = [];
      for (const cls of lgRes.classes || []) {
        pubCls.push({
          name: cls.name,
          display_name: cls.display_name || cls.name,
          domain_tag: cls.domain_tag || "general",
        });
        if (cls.is_mapped && cls.primary_table && !seenTbl.has(cls.primary_table)) {
          seenTbl.add(cls.primary_table);
          objs.push({
            name: cls.name,
            display_name: cls.display_name || cls.name,
            table: cls.primary_table,
          });
        }
        for (const p of cls.properties || []) {
          if (p.is_pii) piiSet.add(p.name);
        }
      }
      setPublishedClasses(pubCls);
      setMappedObjects(objs);
      setDetectedPiiCols(Array.from(piiSet));
    } else {
      setPublishedClasses([]);
      setMappedObjects([]);
      setDetectedPiiCols([]);
    }
  }, [namespaceSlug, evaluation, admin]);

  useEffect(() => {
    setLatestApiKey("");
    setMcpTestRes(null);
    setSelectedTables([]);
    void loadGovernance().catch((e) => onBanner(String(e)));
  }, [loadGovernance, namespaceSlug, onBanner]);

  useEffect(() => {
    if (evalRuns.length === 0) {
      setSelectedRunId(null);
      return;
    }
    if (!selectedRunId || !evalRuns.some((r) => r.id === selectedRunId)) {
      setSelectedRunId(latest?.id ?? null);
    }
  }, [evalRuns, selectedRunId, latest]);

  const scopedMcpUrl = `${window.location.origin}/api/v1/namespaces/${namespaceSlug}/mcp`;
  const effectiveKey =
    latestApiKey || tr("<可选：填入下方生成的 X-Grant-Key>", "<optional: paste generated X-Grant-Key>");
  const hasRealKey = Boolean(latestApiKey);
  const onlineRuntimes = runtimes.filter((r) => r.status === "online" || r.status === "busy");

  const cliSetupCommand = hasRealKey
    ? `ontopulse setup --url "${window.location.origin}" --workspace "${namespaceSlug}" --key-stdin`
    : `ontopulse setup --url "${window.location.origin}" --workspace "${namespaceSlug}"`;

  const clientSnippets: Record<
    "cli" | "claude" | "cursor" | "generic" | "curl",
    { title: string; hint: string; code: string }
  > = {
    cli: {
      title: tr(
        "CLI + Portable Skill 接入（Claude Code / Codex / Antigravity / OpenCode 推荐）",
        "CLI + Portable Skill Setup (Recommended for Claude Code / Codex / Antigravity / OpenCode)",
      ),
      hint: tr(
        "一次安装即赋予本机 Agent 业务指标快路径、动态观测查询与实例级多跳图遍历能力，屏蔽底层存储与接口差异",
        "Single setup grants your local agent fast-path governed metrics, live observation queries, and multi-hop instance graph traversal while abstracting underlying storage.",
      ),
      code: tr(
        `# 1. 绑定当前工作空间与访问凭证（自动探测并同步本机 Agent Skill）\n${cliSetupCommand}\n\n# 2. 消费侧核心命令（统一对象 + 关系 + 只读查询算子 + 受控写动作）\nontopulse resolve "统计当前核心业务指标" --compact\nontopulse schema views && ontopulse schema discover --view <view_slug>\nontopulse schema show <业务对象名>\nontopulse query object <业务对象名> --id <实例ID> --limit 20\nontopulse query relation <源对象> <关系名> --id <实例ID> --limit 50\nontopulse query operator <对象.算子名> --app_name <应用名> --keyword timeout\nontopulse query metric <指标名>\nontopulse exec plan <业务动作名>`,
        `# 1. Bind this workspace and access key (auto-detects & syncs local Agent Skills)\n${cliSetupCommand}\n\n# 2. Core consumer commands (unified objects + relations + read-only operators + governed actions)\nontopulse resolve "Query core business metrics" --compact\nontopulse schema views && ontopulse schema discover --view <view_slug>\nontopulse schema show <ObjectName>\nontopulse query object <ObjectName> --id <instance_id> --limit 20\nontopulse query relation <SourceObject> <RelationName> --id <instance_id> --limit 50\nontopulse query operator <Object.Operator> --app_name <app_name> --keyword timeout\nontopulse query metric <metric_name>\nontopulse exec plan <action_name>`,
      ),
    },
    claude: {
      title: tr("Claude Code MCP 一行命令接入", "Claude Code One-Line MCP Setup"),
      hint: tr(
        "在终端执行即可挂载当前工作空间（已预绑定工作空间，按授权展示可用工具）",
        "Run in your terminal to mount this workspace (pre-bound to workspace; exposes authorized tools only).",
      ),
      code: hasRealKey
        ? `claude mcp add --transport http onto-pulse-${namespaceSlug} \\\n  "${scopedMcpUrl}" \\\n  --header "X-Grant-Key: ${latestApiKey}"`
        : `claude mcp add --transport http onto-pulse-${namespaceSlug} \\\n  "${scopedMcpUrl}"`,
    },
    cursor: {
      title: "Cursor (.cursor/mcp.json)",
      hint: tr(
        "粘贴到项目的 .cursor/mcp.json 即可在 Agent 对话中直接调用企业本体与指标工具",
        "Paste into your project's .cursor/mcp.json to call enterprise ontology and metric tools in Cursor chat.",
      ),
      code: JSON.stringify(
        {
          mcpServers: {
            [`onto-pulse-${namespaceSlug}`]: hasRealKey
              ? { url: scopedMcpUrl, headers: { "X-Grant-Key": latestApiKey } }
              : { url: scopedMcpUrl },
          },
        },
        null,
        2
      ),
    },
    generic: {
      title: tr("Dify / Coze / LangGraph 通用 HTTP MCP 配置", "Generic HTTP MCP Config (Dify / Coze / LangGraph)"),
      hint: tr(
        "支持标准 JSON-RPC 2.0（initialize / tools/list / tools/call），支持 X-Grant-Key 或 Authorization: Bearer",
        "Supports standard JSON-RPC 2.0 (initialize / tools/list / tools/call) with X-Grant-Key or Authorization: Bearer.",
      ),
      code: JSON.stringify(
        {
          endpoint: scopedMcpUrl,
          transport: "http-jsonrpc-2.0",
          headers: {
            "Content-Type": "application/json",
            "X-Grant-Key": effectiveKey,
          },
        },
        null,
        2
      ),
    },
    curl: {
      title: tr("直接通过 REST API 问答（无需 CLI 或 MCP 客户端）", "Direct REST API Query (No CLI or MCP Client Required)"),
      hint: tr(
        "任意业务系统或自研脚本可直接调用快路径 /resolve 或语义检索接口",
        "Any business service or script can call the fast-path /resolve or semantic retrieval endpoints directly.",
      ),
      code: `curl -X POST "${window.location.origin}/api/v1/namespaces/${namespaceSlug}/resolve" \\\n  -H "Content-Type: application/json" \\\n${
        hasRealKey ? `  -H "X-Grant-Key: ${latestApiKey}" \\\n` : ""
      }  -d '{"question": "${tr("查询当前核心业务指标", "Query current core business metrics")}"}'`,
    },
  };

  return (
    <div className={evaluation ? "page-scroll evaluation-page" : "page-scroll"} key={section}>
      <div className="page-container" style={{ maxWidth: 960 }}>
        {/* ============================================================
            1. 本体目录 (Ontologies + W3C OWL 2 / R2RML / BYOO)
            ============================================================ */}
        {section === "ontologies" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">{tr("本体目录", "Ontology Catalog")}</h1>
                <p className="page-subtitle">
                  {tr(
                    "管理已发布与草稿本体资产，支持 pyoxigraph 严格校验、无损 W3C OWL 2 / R2RML 导出与 BYOO Turtle 导入",
                    "Manage published and draft ontology assets with strict pyoxigraph validation, lossless W3C OWL 2 / R2RML export, and BYOO Turtle import.",
                  )}
                </p>
              </div>
              <span className="tabular" style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                {tr(`共 ${ontologies.length} 套本体`, `${ontologies.length} ontologies`)}
              </span>
            </div>

            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              <table className="table-clean">
                <thead>
                  <tr>
                    <th>Slug</th>
                    <th>{tr("名称", "Name")}</th>
                    <th>{tr("来源类型", "Kind")}</th>
                    <th>{tr("状态", "Status")}</th>
                    <th>{tr("版本", "Version")}</th>
                    <th style={{ textAlign: "right" }}>{tr("操作", "Actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {ontologies.map((o) => (
                    <tr key={o.id}>
                      <td className="mono">{o.slug}</td>
                      <td style={{ fontWeight: 500 }}>{o.name}</td>
                      <td>
                        <span className="tag">{o.kind}</span>
                      </td>
                      <td>
                        <span className={`tag ${o.status === "published" ? "tag-positive" : "tag-warning"}`}>
                          <span
                            className={`status-dot ${
                              o.status === "published" ? "positive" : "warning"
                            }`}
                          />
                          {o.status}
                        </span>
                      </td>
                      <td className="mono tabular">v{o.version}</td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          className="btn btn-sm"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              setW3CExport(await api.exportW3C(namespaceSlug, o.slug));
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          {tr("导出 Turtle / R2RML", "Export Turtle / R2RML")}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {w3cExport && (
              <div className="card">
                <div className="card-header">
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      fontSize: 13.5,
                      color: w3cExport.validation.valid ? "var(--sem-positive)" : "var(--sem-negative)",
                    }}
                  >
                    <CheckCircle2 size={16} strokeWidth={1.5} />
                    <span>
                      {tr("W3C 导出结果 · pyoxigraph 严格校验：", "W3C Export · pyoxigraph Validation: ")}
                      {w3cExport.validation.valid ? tr("通过", "Passed") : tr("发现问题", "Issues Found")}
                    </span>
                  </div>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      void navigator.clipboard.writeText(w3cExport.owl_turtle);
                      onBanner(
                        tr("已复制 OWL 2 Turtle 源码到剪贴板。", "OWL 2 Turtle copied to clipboard."),
                      );
                    }}
                  >
                    <Copy size={14} strokeWidth={1.5} /> {tr("复制 OWL", "Copy OWL")}
                  </button>
                </div>
                <pre className="code-block">{w3cExport.owl_turtle}</pre>
                {w3cExport.r2rml_turtle.includes("TriplesMap") && (
                  <pre className="code-block" style={{ marginTop: 12 }}>
                    {w3cExport.r2rml_turtle}
                  </pre>
                )}
              </div>
            )}

            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">{tr("语义视图（View 子空间）", "Semantic Views (Sub-namespaces)")}</h2>
                  <p className="card-desc">
                    {tr("按业务域或排障场景切分大型本体，Agent 可通过 ", "Slice large ontologies by domain or incident scenario so agents progressively narrow context with ")}
                    <span className="mono">ontopulse schema views</span>
                    {tr(" 与 ", " and ")}
                    <span className="mono">--view</span>
                    {tr(" 渐进收敛上下文", "")}
                  </p>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                  <span className="tabular" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                    {tr(`共 ${views.length} 个视图`, `${views.length} views`)}
                  </span>
                  {publishedClasses.length > 0 && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const byDomain = new Map<string, string[]>();
                          for (const c of publishedClasses) {
                            const dom = (c.domain_tag || "general").trim().toLowerCase();
                            const arr = byDomain.get(dom) ?? [];
                            arr.push(c.name);
                            byDomain.set(dom, arr);
                          }
                          let created = 0;
                          for (const [dom, clsNames] of byDomain.entries()) {
                            const slug = dom.replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "") || "domain";
                            await api.upsertView(namespaceSlug, {
                              slug: `domain-${slug}`,
                              name: tr(`${dom} 业务域视角`, `${dom} Domain View`),
                              description: tr(
                                `自动按业务域聚合的 ${clsNames.length} 个对象视角`,
                                `Auto-generated domain view covering ${clsNames.length} objects`,
                              ),
                              class_names: clsNames,
                            });
                            created += 1;
                          }
                          await loadGovernance();
                          onBanner(
                            tr(
                              `已按业务域一键生成 ${created} 个语义视图。`,
                              `Auto-generated ${created} semantic view(s) grouped by domain.`,
                            ),
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Sparkles size={13} strokeWidth={1.6} />{" "}
                      {tr("按业务域一键生成", "Auto-Generate by Domain")}
                    </button>
                  )}
                </div>
              </div>

              {views.length > 0 && (
                <table className="table-clean" style={{ marginBottom: 14 }}>
                  <thead>
                    <tr>
                      <th>Slug</th>
                      <th>{tr("视图名称", "View Name")}</th>
                      <th>{tr("包含对象", "Included Classes")}</th>
                      <th style={{ width: 64, textAlign: "right" }}>{tr("操作", "Actions")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {views.map((v) => (
                      <tr key={v.id}>
                        <td className="mono">{v.slug}</td>
                        <td style={{ fontWeight: 500 }}>
                          {v.name}
                          {v.description && (
                            <div style={{ fontSize: 12, fontWeight: 400, color: "var(--ink-muted)" }}>
                              {v.description}
                            </div>
                          )}
                        </td>
                        <td className="mono" style={{ fontSize: 12 }}>
                          {(v.class_names || []).join(", ") || tr("全部", "All")}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await api.deleteView(namespaceSlug, v.slug);
                                await loadGovernance();
                                onBanner(tr(`已删除视图 ${v.name}`, `Deleted view ${v.name}`));
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            <Trash2 size={13} strokeWidth={1.5} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              <details className="action-v2-advanced">
                <summary>{tr("自定义新建语义视图（勾选对象，无需手敲英文名）", "Create Custom Semantic View (Click Objects to Select)")}</summary>
                <div style={{ display: "grid", gap: 12, marginTop: 12 }}>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto", gap: 8, alignItems: "end" }}>
                    <div className="field">
                      <label className="field-label">{tr("视图名称", "View Name")}</label>
                      <input
                        className="input"
                        placeholder={tr("例如：告警排障视角", "e.g. Alert RCA View")}
                        value={vName}
                        onChange={(e) => {
                          const val = e.target.value;
                          setVName(val);
                          if (!vSlug.trim()) {
                            const auto = val.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
                            if (auto) setVSlug(auto);
                          }
                        }}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">{tr("视图标识 (Slug)", "View Slug")}</label>
                      <input
                        className="input mono"
                        placeholder="alert-rca"
                        value={vSlug}
                        onChange={(e) => setVSlug(e.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={busy || !vSlug.trim() || !vName.trim()}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api.upsertView(namespaceSlug, {
                            slug: vSlug.trim(),
                            name: vName.trim(),
                            description: vDesc.trim(),
                            class_names: vSelectedClasses,
                          });
                          setVSlug("");
                          setVName("");
                          setVDesc("");
                          setVSelectedClasses([]);
                          await loadGovernance();
                          onBanner(tr("语义视图已保存。", "Semantic view saved."));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Plus size={14} strokeWidth={1.5} /> {tr("保存视图", "Save View")}
                    </button>
                  </div>

                  {publishedClasses.length > 0 && (
                    <div className="field">
                      <label className="field-label">
                        {tr(
                          `勾选包含的对象（已选 ${vSelectedClasses.length} / ${publishedClasses.length}，不选则包含全部）`,
                          `Select Included Objects (${vSelectedClasses.length} / ${publishedClasses.length} selected; leave empty for all)`,
                        )}
                      </label>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                        {publishedClasses.map((cls) => {
                          const picked = vSelectedClasses.includes(cls.name);
                          return (
                            <button
                              key={cls.name}
                              type="button"
                              className={`domain-hub-chip ${picked ? "is-selected" : ""}`}
                              onClick={() =>
                                setVSelectedClasses((prev) =>
                                  prev.includes(cls.name)
                                    ? prev.filter((n) => n !== cls.name)
                                    : [...prev, cls.name],
                                )
                              }
                            >
                              <span className="mono">{cls.name}</span>
                              {cls.display_name && cls.display_name !== cls.name && (
                                <span style={{ color: "var(--ink-muted)", fontSize: 11 }}>{cls.display_name}</span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              </details>
            </div>

            <div className="card">
              <div className="card-header" style={{ marginBottom: showByooImport ? 12 : 0 }}>
                <div>
                  <h2 className="card-title">{tr("导入自有本体 (BYOO OWL / Turtle)", "Import Custom Ontology (BYOO OWL / Turtle)")}</h2>
                  <p className="card-desc">
                    {tr(
                      "直接上传行业标准本体（如 FIBO、Schema.org 或企业既有 .ttl / .owl 文件），无需手动复制粘贴源码。",
                      "Upload industry-standard ontologies (FIBO, Schema.org) or existing enterprise .ttl / .owl files.",
                    )}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setShowByooImport((v) => !v)}
                >
                  <Upload size={13} strokeWidth={1.6} />
                  {showByooImport ? tr("收起导入", "Hide Import") : tr("导入 .ttl / .owl 文件", "Import .ttl / .owl")}
                </button>
              </div>
              {showByooImport && (
                <div style={{ display: "grid", gap: 12 }}>
                  <div className="field">
                    <label className="field-label">
                      {tr("上传 Turtle / OWL 文件（自动填充名称与内容）", "Upload Turtle / OWL File (auto-fills slug & content)")}
                    </label>
                    <input
                      type="file"
                      accept=".ttl,.turtle,.owl,.rdf,.n3,.txt"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (!file) return;
                        const stem = file.name.replace(/\.[^.]+$/, "");
                        const cleanSlug = stem.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "") || "byoo-onto";
                        if (!byooSlug.trim()) setByooSlug(cleanSlug);
                        if (!byooName.trim()) setByooName(stem);
                        const reader = new FileReader();
                        reader.onload = () => setByooTurtle(String(reader.result || ""));
                        reader.readAsText(file);
                      }}
                    />
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">{tr("本体 Slug", "Ontology Slug")}</label>
                      <input
                        className="input mono"
                        placeholder="fibo-core"
                        value={byooSlug}
                        onChange={(e) => setByooSlug(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">{tr("显示名称", "Display Name")}</label>
                      <input
                        className="input"
                        placeholder={tr("金融行业核心本体", "Financial Core Ontology")}
                        value={byooName}
                        onChange={(e) => setByooName(e.target.value)}
                      />
                    </div>
                  </div>
                  <details className="action-v2-advanced" open={Boolean(byooTurtle.trim())}>
                    <summary>{tr("预览或粘贴 Turtle 源码（可选）", "Preview or Paste Turtle Source (optional)")}</summary>
                    <textarea
                      className="textarea mono"
                      style={{ marginTop: 8 }}
                      rows={5}
                      placeholder="@prefix owl: <http://www.w3.org/2002/07/owl#> ."
                      value={byooTurtle}
                      onChange={(e) => setByooTurtle(e.target.value)}
                    />
                  </details>
                  <div>
                    <button
                      className="btn btn-primary"
                      disabled={busy || !byooSlug.trim() || !byooTurtle.trim()}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const res = await api.importW3C(namespaceSlug, {
                            slug: byooSlug.trim(),
                            name: byooName.trim() || byooSlug.trim(),
                            turtle_content: byooTurtle,
                            publish_immediately: false,
                          });
                          setByooSlug("");
                          setByooName("");
                          setByooTurtle("");
                          setShowByooImport(false);
                          await onRefresh();
                          onBanner(
                            tr(
                              `已提交导入评审，共 ${String(res.classes_imported)} 个类。`,
                              `Import submitted for review (${String(res.classes_imported)} classes).`,
                            ),
                          );
                        } catch (e) {
                          onBanner(tr(`BYOO 导入失败：${String(e)}`, `BYOO import failed: ${String(e)}`));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Upload size={15} strokeWidth={1.5} /> {tr("导入并提交评审", "Import & Submit for Review")}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </>
        )}

        {/* ============================================================
            2. 指标口径 (Governed Metrics)
            ============================================================ */}
        {section === "metrics" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">{tr("指标口径", "Governed Metrics")}</h1>
                <p className="page-subtitle">
                  {tr(
                    "由 Coding Agent 与系统从 SQL 模型和业务文档自动提取、经「变更评审」发布的标准业务指标，供下游 Agent 与决策台直接复用",
                    "Standard business metrics automatically mined from SQL models and business docs, published via Review Workbench for reuse by agents and Decision Desk.",
                  )}
                </p>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0, flexWrap: "wrap" }}>
                <span
                  className="tabular"
                  style={{ fontSize: 13, color: "var(--ink-muted)", whiteSpace: "nowrap" }}
                >
                  {tr(`已发布 ${metrics.length} 项`, `${metrics.length} published`)}
                </span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  style={{ whiteSpace: "nowrap" }}
                  onClick={() =>
                    copyAgentPrompt(
                      "metrics",
                      lang === "en"
                        ? `Use onto-mine in workspace "${namespaceSlug}": inspect connected SQL models, codebases, and business docs to extract reusable governed KPIs (entity_kind="metric") with validated sql_expression, status exclusions, grain, and unit, then submit via ontopulse proposal submit.`
                        : `请使用 onto-mine 技能针对工作空间 "${namespaceSlug}"，结合已接入的数据库、SQL 模型与业务文档自动挖掘可复用的治理指标（entity_kind="metric"，含经过校验的只读 SQL、状态排除条件与单位），通过 ontopulse proposal submit 提交到变更评审，无需人工手写 SQL。`,
                    )
                  }
                >
                  {copiedPromptTag === "metrics" ? <Check size={13} strokeWidth={1.8} /> : <Bot size={13} strokeWidth={1.6} />}
                  {copiedPromptTag === "metrics"
                    ? tr("已复制 Agent 挖掘提示词", "Copied Agent Prompt")
                    : tr("复制 Agent 挖掘提示词", "Copy Agent Mining Prompt")}
                </button>
                <button
                  className="btn btn-sm"
                  style={{ whiteSpace: "nowrap" }}
                  onClick={() => setShowManualMetricForm((v) => !v)}
                >
                  <Plus size={14} strokeWidth={1.5} />
                  {showManualMetricForm ? tr("收起表单", "Hide Form") : tr("高级：手动补充", "Advanced: Manual")}
                </button>
              </div>
            </div>

            {showManualMetricForm && (
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">{tr("手动补充指标", "Add Metric Manually")}</h2>
                    <p className="card-desc">
                      {tr(
                        "常规指标会随多源扫描自动进入「变更评审」并关联本体血缘；仅在需要临时补充未入库口径时手动录入",
                        "Routine metrics are automatically mined and linked to ontology lineage via Review Workbench. Use manual entry only for ad-hoc definitions.",
                      )}
                    </p>
                  </div>
                </div>
                <div style={{ display: "grid", gap: 12 }}>
                  <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1.6fr 100px", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">{tr("指标标识", "Metric Identifier")}</label>
                      <input
                        className="input mono"
                        placeholder="active_orders"
                        value={mName}
                        onChange={(e) => setMName(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">{tr("业务同义词（逗号分隔）", "Business Synonyms (comma-separated)")}</label>
                      <input
                        className="input"
                        placeholder={tr("有效订单数, 净订单量", "Active Orders, Net Order Count")}
                        value={mSynonyms}
                        onChange={(e) => setMSynonyms(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">{tr("单位", "Unit")}</label>
                      <input
                        className="input"
                        placeholder="USD"
                        value={mUnit}
                        onChange={(e) => setMUnit(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="field">
                    <label className="field-label">
                      {tr("只读 SQL 表达式（自动经过只读校验）", "Read-only SQL Expression (validated automatically)")}
                    </label>
                    <textarea
                      className="textarea mono"
                      rows={2}
                      placeholder="SELECT COUNT(*) AS active_orders FROM t_ord_main WHERE is_deleted = 0"
                      value={mSql}
                      onChange={(e) => setMSql(e.target.value)}
                    />
                  </div>

                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      className="btn btn-primary"
                      disabled={busy || !mName.trim() || !mSql.trim()}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api.createMetric(namespaceSlug, {
                            name: mName.trim(),
                            synonyms: mSynonyms
                              .split(",")
                              .map((s) => s.trim())
                              .filter(Boolean),
                            description: `手动补充指标 ${mName.trim()}`,
                            sql_expression: mSql.trim(),
                            unit: mUnit,
                          });
                          setMName("");
                          setMSynonyms("");
                          setMSql("");
                          setShowManualMetricForm(false);
                          await loadGovernance();
                          onBanner(
                            tr(
                              "已提交指标定义，请在决策台试算和发布。",
                              "Metric definition submitted. Simulate and publish in Decision Desk.",
                            ),
                          );
                        } catch (e) {
                          onBanner(tr(`指标创建失败：${String(e)}`, `Failed to create metric: ${String(e)}`));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Plus size={15} strokeWidth={1.5} /> {tr("提交评审", "Submit for Review")}
                    </button>
                    <button className="btn" onClick={() => setShowManualMetricForm(false)}>
                      {tr("取消", "Cancel")}
                    </button>
                  </div>
                </div>
              </div>
            )}

            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              {metrics.length === 0 ? (
                <div style={{ padding: "36px 24px", textAlign: "center", color: "var(--ink-muted)" }}>
                  {tr(
                    "暂无已发布的治理指标。执行多源挖掘后，系统会自动从 SQL 与文档提取指标，评审发布后将显示在此处与「本体图谱」中。",
                    "No published governed metrics yet. Run multi-source mining to extract metrics from SQL and docs; published metrics appear here and in the Ontology Graph.",
                  )}
                </div>
              ) : (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>{tr("名称与来源", "Name & Origin")}</th>
                      <th>{tr("同义词", "Synonyms")}</th>
                      <th>{tr("只读 SQL", "Read-only SQL")}</th>
                      <th style={{ width: 72 }}>{tr("单位", "Unit")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.map((m) => {
                      const descStr = String(m.description || "");
                      const isAgent = descStr.toLowerCase().includes("agent");
                      return (
                        <tr key={String(m.id)}>
                          <td>
                            <div className="mono" style={{ fontWeight: 500 }}>
                              {String(m.name)}
                            </div>
                            <div style={{ marginTop: 4 }}>
                              <span className={`tag ${isAgent ? "tag-accent" : ""}`}>
                                {isAgent
                                  ? tr("Agent 自动挖掘", "Agent Mined")
                                  : tr("手动补充", "Manual Entry")}
                              </span>
                            </div>
                          </td>
                          <td style={{ color: "var(--ink-secondary)" }}>
                            {((m.synonyms as string[]) || []).join(sep) || "-"}
                          </td>
                          <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                            {String(m.sql_expression)}
                          </td>
                          <td className="mono">{String(m.unit || "-")}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>

            {/* Multi-Protocol Historical Experience Registry */}
            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              <div
                style={{
                  padding: "14px 18px",
                  borderBottom: "1px solid var(--border-hairline)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                }}
              >
                <div>
                  <div style={{ fontWeight: 500, fontSize: 14 }}>
                    {tr(
                      `多协议历史经验库（快路径复用 · ${experiences.length}）`,
                      `Multi-Protocol Recipe Registry (Fast-Path Reuse · ${experiences.length})`,
                    )}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                    {tr(
                      "将数据库、REST API、外部 MCP 或多步编排的已验证查询沉淀为可复用经验；命中后消费侧 Agent 1 步直出结果，上游表或接口漂移时自动标记失效",
                      "Store verified database, REST API, MCP, or multi-step queries as reusable recipes for 1-step agent execution. Automatically invalidated when upstream schemas or APIs drift.",
                    )}
                  </div>
                </div>
                <span className="tag mono tabular">
                  {tr(
                    `已认证 ${experiences.filter((e) => e.trust_status === "verified").length} / ${experiences.length}`,
                    `Verified ${experiences.filter((e) => e.trust_status === "verified").length} / ${experiences.length}`,
                  )}
                </span>
              </div>
              {experiences.length === 0 ? (
                <div style={{ padding: "28px 24px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                  {tr("暂无已沉淀的历史经验。消费侧 Agent 通过 ", "No saved recipes yet. Successful paths reported by consumer agents via ")}
                  <code className="mono">ontopulse exec feedback</code>
                  {tr(" 或 ", " or ")}
                  <code className="mono">onto_report_trace</code>
                  {tr(
                    " 回传成功路径后将自动入库，审核认证即可加速后续同类问答。",
                    " are captured automatically and can be verified to accelerate similar queries.",
                  )}
                </div>
              ) : (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>{tr("经验名称与问法", "Recipe & Question Patterns")}</th>
                      <th style={{ width: 140 }}>{tr("覆盖协议", "Protocols")}</th>
                      <th style={{ width: 100 }}>{tr("状态", "Status")}</th>
                      <th style={{ width: 84 }}>{tr("复用次数", "Hits")}</th>
                      <th style={{ width: 128, textAlign: "right" }}>{tr("操作", "Actions")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {experiences.map((exp) => {
                      const trustMeta = RECIPE_TRUST_META[exp.trust_status];
                      const trust = trustMeta
                        ? { label: tr(trustMeta.labelZh, trustMeta.labelEn), cls: trustMeta.cls }
                        : { label: exp.trust_status, cls: "" };
                      return (
                        <tr key={exp.id}>
                          <td>
                            <div style={{ fontWeight: 500, color: "var(--ink-primary)" }}>
                              {exp.name}
                            </div>
                            <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 2 }}>
                              {(exp.question_patterns || []).slice(0, 3).join(" / ") || exp.summary || "-"}
                            </div>
                          </td>
                          <td>
                            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                              {(exp.protocol_kinds || []).map((pk) => (
                                <span key={pk} className="tag" style={{ fontSize: 11 }}>
                                  {pairLabel(RECIPE_PROTOCOL_LABEL, pk)}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td>
                            <span className={`tag ${trust.cls}`}>{trust.label}</span>
                          </td>
                          <td className="mono tabular" style={{ color: "var(--ink-secondary)" }}>
                            {exp.success_count}
                          </td>
                          <td style={{ textAlign: "right" }}>
                            <div style={{ display: "inline-flex", gap: 6 }}>
                              {exp.trust_status !== "verified" && !exp.ontology_id && (
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      await api.verifyExperience(namespaceSlug, exp.id);
                                      await loadGovernance();
                                      onBanner(
                                        tr(
                                          `经验「${exp.name}」已提交评审，试算并发布后即可复用。`,
                                          `Recipe "${exp.name}" submitted for review. Simulate and publish to enable reuse.`,
                                        ),
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  {tr("提交评审", "Submit Review")}
                                </button>
                              )}
                              <button
                                type="button"
                                className="btn btn-sm"
                                hidden={Boolean(exp.ontology_id)}
                                title={tr("删除经验", "Delete recipe")}
                                disabled={busy}
                                onClick={async () => {
                                  setBusy(true);
                                  try {
                                    await api.deleteExperience(namespaceSlug, exp.id);
                                    await loadGovernance();
                                    onBanner(
                                      tr(`已删除经验「${exp.name}」。`, `Deleted recipe "${exp.name}".`),
                                    );
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                              >
                                <Trash2 size={13} strokeWidth={1.5} />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )}

        {/* ============================================================
            3. CLI / Skill 与 MCP 授权 (Consumer Integration + Grants)
            ============================================================ */}
        {section === "serving" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">{tr("Agent 接入", "Agent Integration")}</h1>
                <p className="page-subtitle">
                  {tr(
                    "支持 CLI + Skill 与工作空间专属 MCP 双协议接入，向消费侧 Agent 仅暴露统一业务语义并自动屏蔽底层存储协议与敏感字段",
                    "Dual-protocol integration via CLI + Skill and workspace-scoped MCP. Exposes unified business semantics while shielding storage protocols and PII fields.",
                  )}
                </p>
              </div>
              <button
                className="btn"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await api.testScopedMcp(namespaceSlug, latestApiKey || undefined);
                    if (res.result?.tools) {
                      setMcpTestRes({ ok: true, tools: res.result.tools });
                      onBanner(
                        tr(
                          `MCP 连通性正常：已就绪 ${res.result.tools.length} 个标准工具。`,
                          `MCP connection healthy: ${res.result.tools.length} standard tools ready.`,
                        ),
                      );
                    } else {
                      setMcpTestRes({
                        ok: false,
                        tools: [],
                        error: res.error?.message || tr("MCP 响应异常", "Unexpected MCP response"),
                      });
                    }
                  } catch (e) {
                    setMcpTestRes({ ok: false, tools: [], error: String(e) });
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <PlugZap size={14} strokeWidth={1.5} /> {tr("验证 MCP 连通性", "Test MCP Connection")}
              </button>
            </div>

            {mcpTestRes && (
              <div
                className="mode-notice"
                style={{
                  borderColor: mcpTestRes.ok ? "rgba(22, 163, 74, 0.25)" : "rgba(220, 38, 38, 0.25)",
                  background: mcpTestRes.ok ? "var(--sem-positive-bg)" : "var(--sem-negative-bg)",
                  color: mcpTestRes.ok ? "var(--sem-positive)" : "var(--sem-negative)",
                }}
              >
                {mcpTestRes.ok ? (
                  <CheckCircle2 size={15} strokeWidth={1.75} style={{ flexShrink: 0 }} />
                ) : (
                  <XCircle size={15} strokeWidth={1.75} style={{ flexShrink: 0 }} />
                )}
                <span>
                  {mcpTestRes.ok
                    ? tr(
                        `MCP 服务已就绪（${scopedMcpUrl}）：暴露 ${mcpTestRes.tools
                          .map((t) => t.name)
                          .join("、")}，已自动绑定当前工作空间，外接 Agent 无需手动传 namespace_slug。`,
                        `MCP endpoint ready (${scopedMcpUrl}): exposing ${mcpTestRes.tools
                          .map((t) => t.name)
                          .join(", ")}. Pre-bound to this workspace — no need to pass namespace_slug.`,
                      )
                    : tr(`MCP 连通性检测失败：${mcpTestRes.error}`, `MCP health check failed: ${mcpTestRes.error}`)}
                </span>
              </div>
            )}

            {/* Step 1: 1-Click Safe Access Key (No manual table/column typing required) */}
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">
                    {tr(
                      "第 1 步 · 一键签发访问凭证（可选，生产推荐）",
                      "Step 1 · Issue Access Key (Optional, Recommended for Production)",
                    )}
                  </h2>
                  <p className="card-desc">
                    {tr(
                      `系统已从当前已发布本体自动识别 ${mappedObjects.length} 个业务对象${
                        detectedPiiCols.length > 0
                          ? ` 与 ${detectedPiiCols.length} 个敏感字段（${detectedPiiCols.join("、")}）`
                          : ""
                      }，无需手写表名或列名`,
                      `Automatically detected ${mappedObjects.length} business objects${
                        detectedPiiCols.length > 0
                          ? ` and ${detectedPiiCols.length} PII fields (${detectedPiiCols.join(", ")})`
                          : ""
                      } from the published ontology — no manual table or column names needed.`,
                    )}
                  </p>
                </div>
                <span className="tag tag-positive">
                  <ShieldCheck size={13} strokeWidth={1.5} /> {tr("默认自动拦截敏感字段", "PII Auto-Blocked by Default")}
                </span>
              </div>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <button
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const autoName = `agent-${new Date().toISOString().slice(11, 19).replace(/:/g, "")}`;
                      const res = await api.createGrant(namespaceSlug, {
                        name: autoName,
                        role: "consumer",
                        table_allowlist: [],
                        column_denylist: [],
                        doc_acl_tags: [],
                        auto_deny_pii: true,
                      });
                      setLatestApiKey(String(res.api_key || ""));
                      await loadGovernance();
                      const blocked = (res.column_denylist as string[]) || [];
                      onBanner(
                        blocked.length > 0
                          ? tr(
                              `已签发安全凭证并自动填入下方配置（已自动拦截敏感列：${blocked.join("、")}）。`,
                              `Access key issued and populated below (auto-blocked PII columns: ${blocked.join(", ")}).`,
                            )
                          : tr(
                              "已签发安全凭证并自动填入下方配置。",
                              "Access key issued and populated in the snippets below.",
                            )
                      );
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <Sparkles size={14} strokeWidth={1.5} />{" "}
                  {tr("一键生成通用分析凭证（自动脱敏 PII）", "Generate Safe Analytics Key (Auto-Mask PII)")}
                </button>

                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => setShowCustomGrant((v) => !v)}
                >
                  <KeyRound size={14} strokeWidth={1.5} />
                  {showCustomGrant
                    ? tr("收起自定义权限", "Hide Custom Scope")
                    : tr("按业务对象自定义范围", "Customize Scope by Object")}
                </button>
              </div>

              {latestApiKey && (
                <div
                  style={{
                    marginTop: 12,
                    padding: "10px 12px",
                    background: "var(--sem-positive-bg)",
                    borderRadius: "var(--radius-md)",
                    fontSize: 12.5,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                  }}
                >
                  <span style={{ color: "var(--sem-positive)", wordBreak: "break-all" }}>
                    {tr("已自动填充到下方接入配置 · 一次性密钥：", "Populated in snippets below · One-time key: ")}
                    <span className="mono">{latestApiKey}</span>
                  </span>
                  <button
                    className="btn btn-sm"
                    style={{ flexShrink: 0 }}
                    onClick={() => {
                      void navigator.clipboard.writeText(latestApiKey);
                      onBanner(tr("已复制访问密钥。", "Access key copied."));
                    }}
                  >
                    <Copy size={12} strokeWidth={1.5} /> {tr("复制密钥", "Copy Key")}
                  </button>
                </div>
              )}

              {showCustomGrant && (
                <div
                  style={{
                    marginTop: 14,
                    padding: 14,
                    borderRadius: "var(--radius-md)",
                    background: "var(--bg-canvas)",
                    border: "1px solid var(--border-hairline)",
                    display: "grid",
                    gap: 12,
                  }}
                >
                  <div className="field" style={{ maxWidth: 320 }}>
                    <label className="field-label">{tr("凭证名称", "Credential Name")}</label>
                    <input
                      className="input"
                      placeholder={tr("例如 finance-agent", "e.g. finance-agent")}
                      value={gName}
                      onChange={(e) => setGName(e.target.value)}
                    />
                  </div>

                  <div className="field">
                    <label className="field-label">
                      {tr(
                        "允许访问的业务对象（不勾选表示允许全部已发布对象）",
                        "Allowed Business Objects (leave unchecked for all published objects)",
                      )}
                    </label>
                    {mappedObjects.length === 0 ? (
                      <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                        {tr(
                          "当前尚无已发布映射对象，默认允许全部。",
                          "No published mapped objects yet; all objects allowed by default.",
                        )}
                      </div>
                    ) : (
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                        {mappedObjects.map((obj) => {
                          const checked = selectedTables.includes(obj.table);
                          return (
                            <label
                              key={obj.table}
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 6,
                                padding: "6px 10px",
                                borderRadius: "var(--radius-md)",
                                border: `1px solid ${checked ? "var(--accent)" : "var(--border-hairline)"}`,
                                background: checked ? "var(--accent-soft)" : "var(--bg-surface)",
                                fontSize: 12.5,
                                cursor: "pointer",
                              }}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) => {
                                  setSelectedTables((prev) =>
                                    e.target.checked
                                      ? [...prev, obj.table]
                                      : prev.filter((t) => t !== obj.table)
                                  );
                                }}
                              />
                              <span style={{ fontWeight: 500 }}>{obj.name}</span>
                              <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                                {obj.table}
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <label
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 8,
                        fontSize: 13,
                        cursor: "pointer",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={autoDenyPii}
                        onChange={(e) => setAutoDenyPii(e.target.checked)}
                      />
                      <span>
                        {tr("自动拦截本体已识别的所有敏感字段", "Automatically block all PII fields detected in the ontology")}
                        {detectedPiiCols.length > 0 && (
                          <span className="mono" style={{ color: "var(--ink-muted)", marginLeft: 6 }}>
                            ({detectedPiiCols.join(", ")})
                          </span>
                        )}
                      </span>
                    </label>

                    <div className="field" style={{ maxWidth: 420 }}>
                      <label className="field-label">
                        {tr("额外禁止读取的字段（可选，逗号分隔）", "Additional Blocked Columns (optional, comma-separated)")}
                      </label>
                      <input
                        className="input mono"
                        placeholder={tr("留空即可，一般无需额外填写", "Optional — leave blank if none")}
                        value={gDenyCols}
                        onChange={(e) => setGDenyCols(e.target.value)}
                      />
                    </div>
                  </div>

                  <div>
                    <button
                      className="btn btn-primary"
                      disabled={busy || !gName.trim()}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const res = await api.createGrant(namespaceSlug, {
                            name: gName.trim(),
                            role: "consumer",
                            table_allowlist: selectedTables,
                            column_denylist: gDenyCols
                              .split(",")
                              .map((s) => s.trim())
                              .filter(Boolean),
                            doc_acl_tags: [],
                            auto_deny_pii: autoDenyPii,
                          });
                          setLatestApiKey(String(res.api_key || ""));
                          setGName("");
                          setSelectedTables([]);
                          setGDenyCols("");
                          setShowCustomGrant(false);
                          await loadGovernance();
                          onBanner(
                            tr(
                              "自定义凭证已生成并自动填入下方接入配置。",
                              "Custom credential generated and populated in the setup snippets below.",
                            ),
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <KeyRound size={14} strokeWidth={1.5} /> {tr("生成凭证并填充配置", "Generate Key & Fill Config")}
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Step 2: Copy & Paste Client Integration */}
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">
                    {tr("第 2 步 · 复制到你的 Agent 客户端", "Step 2 · Copy to Your Agent Client")}
                  </h2>
                  <p className="card-desc">{clientSnippets[clientTab].hint}</p>
                </div>
                <div className="segmented">
                  {(
                    [
                      ["cli", "CLI + Skill"],
                      ["claude", "Claude Code MCP"],
                      ["cursor", "Cursor MCP"],
                      ["generic", tr("通用 MCP", "Generic MCP")],
                      ["curl", "REST API"],
                    ] as const
                  ).map(([k, label]) => (
                    <button
                      key={k}
                      type="button"
                      className={`segmented-btn ${clientTab === k ? "active" : ""}`}
                      onClick={() => setClientTab(k)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  marginBottom: 8,
                }}
              >
                <span style={{ fontSize: 12.5, fontWeight: 500, color: "var(--ink-secondary)" }}>
                  {clientSnippets[clientTab].title}
                </span>
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    void navigator.clipboard.writeText(clientSnippets[clientTab].code);
                    onBanner(tr("已复制接入配置到剪贴板。", "Setup snippet copied to clipboard."));
                  }}
                >
                  <Copy size={13} strokeWidth={1.5} /> {tr("一键复制", "Copy")}
                </button>
              </div>
              <pre className="code-block">{clientSnippets[clientTab].code}</pre>

              <div
                style={{
                  marginTop: 12,
                  display: "flex",
                  gap: 6,
                  flexWrap: "wrap",
                  alignItems: "center",
                  fontSize: 12,
                  color: "var(--ink-muted)",
                }}
              >
                <span>{tr("渐进式 MCP 工具（8）：", "Progressive MCP Tools (8):")}</span>
                {[
                  ["onto_resolve", tr("快路径与 Context Pack", "Fast path & Context Pack")],
                  ["onto_catalog", tr("L0 业务目录与 View 分层", "L0 catalog & views")],
                  ["onto_schema_show", tr("L1 对象契约与关联", "L1 class contract & relations")],
                  ["onto_query_object", tr("对象与动态观测查询", "Object & observation query")],
                  ["onto_query_relation", tr("实例级多跳图遍历", "Multi-hop graph traversal")],
                  ["onto_retrieve", tr("指标与问答检索", "Metric & QA retrieval")],
                  ["onto_exec_action", tr("受控业务与运维动作", "Governed business & ops actions")],
                  ["onto_report_trace", tr("经验沉淀与纠偏", "Recipe capture & feedback")],
                ].map(([tool, desc]) => (
                  <span key={tool} className="tag" style={{ fontSize: 11.5 }}>
                    <span className="mono">{tool}</span>
                    <span style={{ color: "var(--ink-muted)" }}>· {desc}</span>
                  </span>
                ))}
              </div>
            </div>

            {/* Issued Credentials Table */}
            {grants.length > 0 && (
              <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                <div
                  style={{
                    padding: "14px 18px",
                    borderBottom: "1px solid var(--border-hairline)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <span style={{ fontWeight: 500, fontSize: 14 }}>
                    {tr(`已签发凭证（${grants.length}）`, `Issued Credentials (${grants.length})`)}
                  </span>
                  <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    {tr(
                      "吊销后对应 Agent 将立即失去访问权限",
                      "Revoking a key immediately terminates agent access",
                    )}
                  </span>
                </div>
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>{tr("凭证名称", "Name")}</th>
                      <th>{tr("允许表范围", "Allowed Tables")}</th>
                      <th>{tr("自动拦截敏感字段", "Blocked PII Columns")}</th>
                      <th style={{ width: 64, textAlign: "right" }}>{tr("操作", "Actions")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {grants.map((g, i) => (
                      <tr key={String(g.id || i)}>
                        <td style={{ fontWeight: 500 }}>{String(g.name)}</td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {((g.table_allowlist as string[]) || []).join(", ") || tr("全部已发布表", "All published tables")}
                        </td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {((g.column_denylist as string[]) || []).join(", ") || tr("无", "None")}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            title={tr("吊销凭证", "Revoke credential")}
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await api.deleteGrant(namespaceSlug, String(g.id));
                                await loadGovernance();
                                onBanner(
                                  tr(
                                    `已吊销凭证「${String(g.name)}」。`,
                                    `Revoked credential "${String(g.name)}".`,
                                  ),
                                );
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            <Trash2 size={13} strokeWidth={1.5} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Collapsed Advanced Webhook */}
            <details className="card" style={{ padding: "12px 16px" }}>
              <summary
                style={{
                  fontSize: 13,
                  fontWeight: 500,
                  color: "var(--ink-secondary)",
                  cursor: "pointer",
                }}
              >
                {tr(
                  "高级选项：CI / Git Push 秒级增量触发 Webhook（一般无需配置，系统已默认开启定时自动巡检）",
                  "Advanced: CI / Git Push Incremental Sync Webhook (optional; scheduled polling is enabled by default)",
                )}
              </summary>
              <div style={{ marginTop: 12, display: "flex", gap: 8, alignItems: "center" }}>
                <pre className="code-block" style={{ flex: 1, margin: 0 }}>
                  {`POST ${window.location.origin}/api/v1/namespaces/${namespaceSlug}/sources/webhook`}
                </pre>
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    const url = `${window.location.origin}/api/v1/namespaces/${namespaceSlug}/sources/webhook`;
                    void navigator.clipboard.writeText(url);
                    onBanner(tr("已复制 Webhook 地址。", "Webhook URL copied."));
                  }}
                >
                  <Copy size={13} strokeWidth={1.5} /> {tr("复制", "Copy")}
                </button>
              </div>
            </details>
          </>
        )}

        {/* ============================================================
            4. 本体评测
            ============================================================ */}
        {section === "scenarios" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">{tr("评测场景", "Evaluation Scenarios")}</h1>
                <p className="page-subtitle">
                  {tr(
                    "定义哪些问题必须答对。试算时检查候选方案，发布后可反复验证。",
                    "Define questions that must be answered accurately. Checked during trial simulations and re-verified after publishing.",
                  )}
                </p>
              </div>
              {admin && (
                <button
                  className="btn"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const res = await api.mineTraces(namespaceSlug);
                      await onRefresh();
                      onBanner(
                        tr(
                          `已分析 ${res.analyzed_traces ?? 0} 条查询反馈，生成 ${res.proposals_created ?? 0} 条提案。`,
                          `Analyzed ${res.analyzed_traces ?? 0} query feedback traces and created ${res.proposals_created ?? 0} proposals.`,
                        ),
                      );
                    } catch (e) {
                      onBanner(String(e));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {tr("从查询反馈挖掘", "Mine from Query Feedback")}
                </button>
              )}
            </div>
              <ReleaseChecks ns={namespaceSlug} refresh={loadGovernance}/>

              {/* Card 1: Eval Scenario Suite */}
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">
                      {tr(`评测场景集（${evalScenarios.length}）`, `Evaluation Scenario Suite (${evalScenarios.length})`)}
                    </h2>
                    <p className="card-desc">
                      {tr(
                        "每个场景包含一个业务问题和一组检查条件。",
                        "Each scenario defines a business question and a set of assertions.",
                      )}
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexShrink: 0, flexWrap: "wrap" }}>
                    <button
                      className="btn btn-primary btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const res = await api.autoGenerateEvalScenarios(namespaceSlug);
                          await loadGovernance();
                          onBanner(
                            res.created_count > 0
                              ? tr(
                                  `已根据当前已发布本体与指标自动生成 ${res.created_count} 条评测场景。`,
                                  `Auto-generated ${res.created_count} evaluation scenarios from the published ontology and metrics.`,
                                )
                              : tr(
                                  "当前已发布本体对应的标准评测场景均已存在，无需重复生成。",
                                  "Standard evaluation scenarios for the published ontology already exist.",
                                )
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Sparkles size={13} strokeWidth={1.5} /> {tr("自动生成场景", "Auto-Generate")}
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={() =>
                        copyAgentPrompt(
                          "eval",
                          tr(
                            `请使用 onto-eval 技能为工作空间 ${namespaceSlug} 执行全面本体评测：\n1. 运行 ontopulse eval semantic-review --json 检查命名、主键与文档绑定质量；\n2. 针对核心业务场景执行多轮排查并运行 ontopulse eval run --failed-only --json；\n3. 根据失败项补充高价值回归场景或提交修复提案。`,
                            `Use the onto-eval skill to evaluate workspace ${namespaceSlug}:\n1. Run ontopulse eval semantic-review --json to audit naming, identifiers, and doc bindings.\n2. Run ontopulse eval run --failed-only --json and execute multi-turn trace checks.\n3. Add regression scenarios or propose fixes for any gaps found.`,
                          ),
                        )
                      }
                    >
                      {copiedPromptTag === "eval" ? (
                        <Check size={13} strokeWidth={1.6} />
                      ) : (
                        <Bot size={13} strokeWidth={1.5} />
                      )}
                      {copiedPromptTag === "eval"
                        ? tr("已复制 Agent 评测提示词", "Eval Prompt Copied")
                        : tr("复制 Agent 评测提示词", "Copy Agent Eval Prompt")}
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={() => setShowNewScenarioForm((v) => !v)}
                    >
                      <Plus size={13} strokeWidth={1.5} />{" "}
                      {showNewScenarioForm
                        ? tr("收起表单", "Hide Form")
                        : tr("高级：手动新增", "Advanced: Add Manually")}
                    </button>
                  </div>
                </div>

                {showNewScenarioForm && (
                  <div
                    className="action-v2-form"
                    style={{
                      padding: 14,
                      borderRadius: "var(--radius-md)",
                      background: "var(--bg-raised)",
                      border: "1px solid var(--border-hairline)",
                      marginBottom: 14,
                    }}
                  >
                    <label>
                      {tr("评测问题（必填）", "Test Question (required)")}
                      <input
                        placeholder={tr("例如：当前有效MRR是多少？", "e.g. What is the current active MRR?")}
                        value={scQuestion}
                        onChange={(e) => setScQuestion(e.target.value)}
                      />
                    </label>
                    <label>
                      {scAssertType === "ids_equal"
                        ? tr("期望编号列表（逗号分隔）", "Expected IDs (comma-separated)")
                        : ["value_equals", "row_count"].includes(scAssertType)
                          ? tr("期望数值", "Expected Numeric Value")
                          : tr("期望包含的关键词（留空则校验返回非空数据）", "Expected keyword (leave blank to assert non-empty data)")}
                      <input
                        className="mono"
                        placeholder={
                          scAssertType === "ids_equal"
                            ? "ORD-1001, ORD-1002"
                            : ["value_equals", "row_count"].includes(scAssertType)
                              ? "16500"
                              : tr("可选，例如：ACTIVE 或 16500", "Optional, e.g. ACTIVE or 16500")
                        }
                        value={scAssertVal}
                        onChange={(e) => {
                          const next = e.target.value;
                          setScAssertVal(next);
                          if (scAssertType === "has_data" && next.trim()) {
                            setScAssertType("contains");
                          } else if (scAssertType === "contains" && !next.trim()) {
                            setScAssertType("has_data");
                          }
                        }}
                      />
                    </label>

                    <details className="action-v2-advanced full">
                      <summary>
                        {tr(
                          "高级断言配置（可选：自定义场景标识、执行路径、精确数值/字段断言）",
                          "Advanced assertion options (optional: scenario ID, expected route, exact value/field)",
                        )}
                      </summary>
                      <div className="action-v2-form" style={{ marginTop: 10 }}>
                        <label>
                          {tr("场景标识（留空自动生成）", "Scenario ID (auto-generated if blank)")}
                          <input
                            className="mono"
                            placeholder="mrr_check"
                            value={scName}
                            onChange={(e) => setScName(e.target.value)}
                          />
                        </label>
                        <label>
                          {tr("期望执行路径", "Expected Execution Route")}
                          <select
                            value={scExpectedTier}
                            onChange={(e) => setScExpectedTier(e.target.value)}
                          >
                            <option value="">{tr("不限定", "Any")}</option>
                            <option value="tier1_governed_metric">{tr("治理指标直算", "Governed Metric")}</option>
                            <option value="tier2_recipe">{tr("跨源计算方案", "Cross-Source Recipe")}</option>
                            <option value="tier2_ontology_sql">{tr("本体联邦 SQL", "Ontology Federated SQL")}</option>
                            <option value="tier3_agentic_graphrag">{tr("图谱与文档检索", "Graph & Doc Retrieval")}</option>
                          </select>
                        </label>
                        <label>
                          {tr("断言规则", "Assertion Type")}
                          <select
                            value={scAssertType}
                            onChange={(e) => {
                              setScAssertType(e.target.value);
                              if (e.target.value === "has_data") setScAssertVal("");
                            }}
                          >
                            <option value="has_data">{tr("返回非空数据", "Non-empty data")}</option>
                            <option value="contains">{tr("回答包含关键词", "Answer contains keyword")}</option>
                            <option value="value_equals">{tr("数值相等", "Value equals")}</option>
                            <option value="ids_equal">{tr("编号名单一致", "ID list matches")}</option>
                            <option value="row_count">{tr("返回行数", "Row count")}</option>
                            <option value="cites_anchor">{tr("引用指定锚点", "Cites anchor")}</option>
                            <option value="not_contains">{tr("回答不包含词", "Answer excludes keyword")}</option>
                          </select>
                        </label>
                        {["value_equals", "ids_equal"].includes(scAssertType) && (
                          <label>
                            {tr("结果字段", "Result Field")}
                            <input
                              className="mono"
                              placeholder={tr("例如：amount 或 ids", "e.g. amount or ids")}
                              value={scField}
                              onChange={(e) => setScField(e.target.value)}
                            />
                          </label>
                        )}
                      </div>
                    </details>

                    <div className="full" style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                      <button
                        className="btn btn-primary btn-sm"
                        disabled={busy || !scQuestion.trim()}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            const effectiveType =
                              scAssertType === "contains" && !scAssertVal.trim()
                                ? "has_data"
                                : scAssertType;
                            const expected = effectiveType === "has_data" ? "true" : scAssertVal.trim();
                            if (
                              !expected ||
                              (["value_equals", "ids_equal"].includes(effectiveType) && !scField.trim())
                            )
                              throw new Error(
                                tr("请补全结果字段或目标值", "Please fill in both the result field and expected value."),
                              );
                            const numeric = ["value_equals", "row_count"].includes(effectiveType);
                            if (numeric && !Number.isFinite(Number(expected)))
                              throw new Error(tr("请填写有效数值", "Please enter a valid number."));
                            const value =
                              effectiveType === "ids_equal"
                                ? expected
                                    .split(/[,，]/)
                                    .map((x) => x.trim())
                                    .map((x) =>
                                      /^(0|[1-9][0-9]*)$/.test(x) && Number.isSafeInteger(Number(x))
                                        ? Number(x)
                                        : x,
                                    )
                                : numeric
                                  ? Number(expected)
                                  : expected;
                            const autoName =
                              scName.trim() ||
                              `scenario_${Date.now().toString(36).slice(-5)}`;
                            await api.createEvalScenario(namespaceSlug, {
                              name: autoName,
                              question: scQuestion.trim(),
                              expected_tier: scExpectedTier || null,
                              assertions: [{ type: effectiveType, value, field: scField.trim() || undefined }],
                            });
                            setScName("");
                            setScQuestion("");
                            setScExpectedTier("");
                            setScAssertType("has_data");
                            setScAssertVal("");
                            setShowNewScenarioForm(false);
                            await loadGovernance();
                            setScField("");
                            onBanner(tr("评测场景已保存。", "Evaluation scenario saved."));
                          } catch (e) {
                            onBanner(String(e));
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        {tr("保存场景", "Save Scenario")}
                      </button>
                    </div>
                  </div>
                )}

                {evalScenarios.length === 0 ? (
                  <div style={{ padding: "18px 8px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                    {tr(
                      "可从已发布的指标和对象自动生成场景，也可以手动添加业务问题和预期结果。",
                      "Auto-generate scenarios from published metrics and objects, or add business questions and expected assertions manually.",
                    )}
                  </div>
                ) : (
                  <div className="table-wrap">
                    <table className="table-clean" style={{ tableLayout: "fixed", width: "100%" }}>
                      <thead>
                        <tr>
                          <th style={{ width: "42%" }}>{tr("评测问题与场景标识", "Question & Scenario ID")}</th>
                          <th style={{ width: "16%" }}>{tr("期望路径", "Expected Route")}</th>
                          <th style={{ width: "35%" }}>{tr("断言条件", "Assertions")}</th>
                          <th style={{ width: 52, textAlign: "right" }}>{tr("操作", "Actions")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {evalScenarios.map((sc) => (
                          <tr key={sc.id}>
                            <td style={{ wordBreak: "break-word" }}>
                              <div style={{ fontWeight: 500, color: "var(--ink-primary)" }}>
                                {sc.question}
                              </div>
                              <div
                                className="mono"
                                style={{
                                  fontSize: 11.5,
                                  color: "var(--ink-muted)",
                                  marginTop: 2,
                                  wordBreak: "break-all",
                                }}
                              >
                                {sc.name}
                              </div>
                            </td>
                            <td>
                              {sc.expected_tier ? (
                                <span className="tag" style={{ whiteSpace: "nowrap" }}>
                                  {pairLabel(EVAL_ROUTE_LABEL, sc.expected_tier)}
                                </span>
                              ) : (
                                <span style={{ color: "var(--ink-muted)", fontSize: 12 }}>
                                  {tr("自动", "Auto")}
                                </span>
                              )}
                            </td>
                            <td>
                              <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                                {(sc.assertions || []).map((a, idx) => (
                                  <span
                                    key={idx}
                                    className="tag mono"
                                    style={{
                                      fontSize: 11.5,
                                      whiteSpace: "normal",
                                      wordBreak: "break-all",
                                      maxWidth: "100%",
                                    }}
                                  >
                                    {pairLabel(ASSERTION_TYPE_LABEL, a.type)}
                                    {a.type !== "has_data" && a.value != null
                                      ? ` · ${a.field ? a.field + " = " : ""}${String(a.value)}`
                                      : ""}
                                  </span>
                                ))}
                              </div>
                            </td>
                            <td style={{ textAlign: "right" }}>
                              <button
                                type="button"
                                className="btn btn-sm"
                                title={tr("删除场景", "Delete scenario")}
                                disabled={busy}
                                onClick={async () => {
                                  setBusy(true);
                                  try {
                                    await api.deleteEvalScenario(namespaceSlug, sc.id);
                                    await loadGovernance();
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                              >
                                <Trash2 size={13} strokeWidth={1.5} />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

          </>
        )}
        {section === "eval" && (() => {
          const selectedRun = evalRuns.find((r) => r.id === selectedRunId) || latest;
          const runtime = admin && runtimes.find((r) => r.status === "online");
          return (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">{tr("本体评测", "Ontology Evaluation")}</h1>
                  <p className="page-subtitle">
                    {published
                      ? evalScenarios.length
                        ? tr(
                            `用 ${evalScenarios.length} 个场景检查已发布版本，优先查看未通过的问题。`,
                            `Validate the published ontology across ${evalScenarios.length} scenarios, surfacing failures first.`,
                          )
                        : tr(
                            "首次评测会根据已发布的对象和指标自动生成检查场景。",
                            "The first evaluation run automatically generates checks from published objects and metrics.",
                          )
                      : tr(
                          "发布首个本体后，就能在这里验证业务问题能否得到预期答案。",
                          "Publish your first ontology to verify that business questions return expected answers.",
                        )}
                  </p>
                </div>
                {published && (
                  <button className="btn btn-primary" disabled={busy} onClick={async () => {
                    setBusy(true);
                    try {
                      const run = await api.runEvaluation(namespaceSlug);
                      await Promise.all([onRefresh(), loadGovernance()]);
                      setSelectedRunId(run.id);
                      onBanner(run.total_scenarios
                        ? tr(
                            `本体评测完成，${run.passed_scenarios} / ${run.total_scenarios} 项通过。`,
                            `Evaluation complete: ${run.passed_scenarios} / ${run.total_scenarios} scenarios passed.`,
                          )
                        : tr(
                            "本次没有可执行的场景，请检查发布内容和评测场景。",
                            "No executable scenarios found. Check published content and evaluation scenarios.",
                          ));
                    } catch (e) {
                      onBanner(String(e));
                    } finally {
                      setBusy(false);
                    }
                  }}>
                    <Play size={14} /> {busy ? tr("处理中…", "Running…") : tr("开始评测", "Run Evaluation")}
                  </button>
                )}
              </div>
              {opsAnalytics && (
                <div className="living-stat-grid" style={{ marginBottom: 16 }}>
                  <div className="living-stat-card">
                    <div className="living-stat-label">{tr("Wiki 覆盖率", "Wiki Coverage")}</div>
                    <div className="living-stat-val tabular">
                      {opsAnalytics.coverage.wiki_coverage_pct}%
                      <span className="living-stat-meta">
                        {tr(
                          `${opsAnalytics.coverage.published_wikis} Wiki · ${opsAnalytics.coverage.published_playbooks} Playbook`,
                          `${opsAnalytics.coverage.published_wikis} Wikis · ${opsAnalytics.coverage.published_playbooks} Playbooks`,
                        )}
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
                        {opsAnalytics.resilience.open_circuits.length > 0
                          ? tr(
                              ` · ${opsAnalytics.resilience.open_circuits.length} 熔断`,
                              ` · ${opsAnalytics.resilience.open_circuits.length} open`,
                            )
                          : ""}
                      </span>
                    </div>
                  </div>
                </div>
              )}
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
                  <button className="btn" onClick={onMining}>
                    {pendingCount
                      ? tr("核对变更并试算", "Review & Simulate")
                      : builder
                        ? tr("前往本体挖掘", "Go to Ontology Mining")
                        : tr("查看当前进度", "View Progress")}
                  </button>
                </div>
              )}
              {published && !selectedRun && (
                <p className="page-subtitle">
                  {tr(
                    "尚无评测记录。点击「开始评测」查看每个问题的结果和依据。",
                    'No evaluation runs yet. Click "Run Evaluation" to inspect results and evidence for each question.',
                  )}
                </p>
              )}
              {selectedRun && (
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
                    <button className="btn" disabled={busy} onClick={async () => {
                      setBusy(true);
                      try {
                        const task = await api.createAgentTask(namespaceSlug, {
                          task_type: "eval_diagnose",
                          runtime_id: runtime.id,
                          title: tr("评测诊断与修复", "Eval Diagnosis & Fix"),
                          prompt: `诊断评测记录 ${selectedRun.id} 中未通过的场景，并提交修复提案。`,
                          context: { eval_run_id: selectedRun.id },
                        });
                        onBanner(
                          tr(
                            `已派发诊断任务 ${task.id.slice(0, 8)}，可在「平台设置 → 助手与运行端」查看进度。`,
                            `Dispatched diagnosis task ${task.id.slice(0, 8)}. Track progress under "Platform Settings → Agent Runtime".`,
                          ),
                        );
                      } catch (e) {
                        onBanner(String(e));
                      } finally {
                        setBusy(false);
                      }
                    }}>
                      <Cpu size={14} /> {tr("请助手诊断", "Ask Assistant to Diagnose")}
                    </button>
                  ) : (
                    published && (
                      <button className="btn" onClick={onDesk}>
                        {tr("去决策台提问", "Query in Decision Desk")}
                      </button>
                    )
                  )}
                </div>
              )}
              {selectedRun && (
                <div className="card">
                  <div className="card-header">
                    <div>
                      <h2 className="card-title">
                        {selectedRun.is_preview ? tr("候选试算", "Trial Simulation") : tr("线上评测", "Live Eval")} ·{" "}
                        {tr("场景与断言明细", "Scenario & Assertion Details")}
                        <span
                          className="tabular"
                          style={{ fontWeight: 400, fontSize: 12.5, color: "var(--ink-muted)", marginLeft: 8 }}
                        >
                          {new Date(selectedRun.created_at).toLocaleString(locale)}
                        </span>
                      </h2>
                      <p className="card-desc">
                        {tr(
                          `共耗时 ${selectedRun.results.reduce((total, r) => total + (r.latency_ms || 0), 0)} ms`,
                          `Total latency ${selectedRun.results.reduce((total, r) => total + (r.latency_ms || 0), 0)} ms`,
                        )}
                        {selectedRun.delta_score != null &&
                          tr(
                            ` · 较基线变化 ${(selectedRun.delta_score * 100).toFixed(1)} 个百分点`,
                            ` · ${(selectedRun.delta_score * 100).toFixed(1)} pp vs. baseline`,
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
                        `${selectedRun.passed_scenarios} / ${selectedRun.total_scenarios} 通过（${
                          selectedRun.total_scenarios === 0 ? "无场景" : `${Math.round(selectedRun.score * 100)}%`
                        }）`,
                        `${selectedRun.passed_scenarios} / ${selectedRun.total_scenarios} passed (${
                          selectedRun.total_scenarios === 0 ? "No scenarios" : `${Math.round(selectedRun.score * 100)}%`
                        })`,
                      )}
                    </span>
                  </div>

                  {selectedRun.results.length === 0 ? (
                    <div style={{ padding: "20px 8px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                      {tr("这次评测没有可执行的场景。", "No executable scenarios in this evaluation run.")}
                    </div>
                  ) : (
                    <div className="eval-detail-list">
                      {[...selectedRun.results].sort((a, b) => Number(a.passed) - Number(b.passed)).map((item, idx) => (
                        <div
                          key={`${item.name}-${idx}`}
                          className={`eval-detail-card ${item.passed ? "passed" : "failed"}`}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                            {item.passed ? (
                              <CheckCircle2
                                size={16}
                                strokeWidth={1.75}
                                style={{ color: "var(--sem-positive)", flexShrink: 0 }}
                              />
                            ) : (
                              <XCircle
                                size={16}
                                strokeWidth={1.75}
                                style={{ color: "var(--sem-negative)", flexShrink: 0 }}
                              />
                            )}
                            <span style={{ fontWeight: 500, color: "var(--ink-primary)" }}>
                              {item.question}
                            </span>
                            <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                              {item.name}
                            </span>
                          </div>
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: 6,
                              flexWrap: "wrap",
                              marginTop: 8,
                            }}
                          >
                            <span className="tag tag-accent">
                              {pairLabel(EVAL_ROUTE_LABEL, item.tier_used)}
                            </span>
                            {item.execution_mode && (
                              <span className="tag">
                                <Database size={11} strokeWidth={1.5} />
                                {pairLabel(EVAL_ENGINE_LABEL, item.execution_mode)}
                                {item.data_source_name ? ` · ${item.data_source_name}` : ""}
                              </span>
                            )}
                            <span className="tag mono tabular">{item.latency_ms ?? 0} ms</span>
                            {typeof item.row_count === "number" && item.row_count > 0 && (
                              <span className="tag mono tabular">
                                {tr(`${item.row_count} 行`, `${item.row_count} rows`)}
                              </span>
                            )}
                          </div>

                          {item.sql && (
                            <details>
                              <summary>{tr("查看执行 SQL", "View Executed SQL")}</summary>
                              <pre className="code-block">{item.sql}</pre>
                            </details>
                          )}

                          {item.answer_preview && (
                            <div className="eval-answer-preview">
                              {item.answer_preview.split("\n").map((ln, li) => (
                                <div key={li}>{renderInlineText(ln)}</div>
                              ))}
                            </div>
                          )}

                          <div className="eval-assertions">
                            {(item.assertions || []).map((a, ai) => (
                              <div key={ai} className={`eval-assertion-row ${a.passed ? "ok" : "fail"}`}>
                                {a.passed ? (
                                  <CheckCircle2 size={13} strokeWidth={1.75} />
                                ) : (
                                  <XCircle size={13} strokeWidth={1.75} />
                                )}
                                <span className="mono" style={{ fontSize: 11.5, opacity: 0.78 }}>
                                  [{pairLabel(ASSERTION_TYPE_LABEL, a.type)}]
                                </span>
                                <span>{a.detail}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

            </>
          );
        })()}

        {/* ============================================================
            5. Agent Runtime (Multica-style Local Agent Runtime + Optional LLM Fallback)
            ============================================================ */}
        {section === "settings" && (() => {
          const daemonSetupSnippet = `ontopulse --profile agent setup --url "${window.location.origin}" --workspace "${namespaceSlug}" --key-stdin\nontopulse --profile agent daemon start`;
          const selectedTask =
            agentTasks.find((t) => t.id === selectedTaskId) || agentTasks[0] || null;
          return (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">Agent Runtime</h1>
                  <p className="page-subtitle">
                    {tr(
                      "复用你本机已有的 Claude Code、Codex、Antigravity 或 Cursor 执行本体挖掘、漂移修复与评测诊断；请在专用目录启动，模型提供方可能接收任务上下文和查询结果",
                      "Reuse your local Claude Code, Codex, Antigravity, or Cursor CLI for ontology mining, drift repair, and eval diagnosis. Launch in a dedicated directory; model providers may receive task context and query results.",
                    )}
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexShrink: 0 }}>
                  <span className={`tag ${onlineRuntimes.length > 0 ? "tag-positive" : ""}`}>
                    <span
                      className={`status-dot ${onlineRuntimes.length > 0 ? "positive" : "neutral"}`}
                    />
                    {onlineRuntimes.length > 0
                      ? tr(`${onlineRuntimes.length} 个本机 Agent 在线`, `${onlineRuntimes.length} local agents online`)
                      : tr("未挂载本机 Agent", "No local agent attached")}
                  </span>
                  <button
                    className="btn btn-sm"
                    disabled={busy}
                    onClick={() => void loadGovernance()}
                    title={tr("刷新状态", "Refresh status")}
                  >
                    <RefreshCw size={13} strokeWidth={1.5} /> {tr("刷新", "Refresh")}
                  </button>
                </div>
              </div>

              {/* Card 1: Registered Local Agent Runtimes */}
              <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                <div
                  style={{
                    padding: "14px 18px",
                    borderBottom: "1px solid var(--border-hairline)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 500, fontSize: 14 }}>
                      {tr(
                        `已挂载的本机 Agent Runtime（${runtimes.length}）`,
                        `Registered Local Agent Runtimes (${runtimes.length})`,
                      )}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                      {tr("本机运行 ", "Run ")}
                      <code className="mono">ontopulse daemon start</code>
                      {tr(
                        " 后会自动扫描并注册可用 CLI，通过短时效任务令牌安全认领工作空间任务",
                        " locally to auto-discover and register available CLIs, claiming workspace tasks securely via short-lived tokens.",
                      )}
                    </div>
                  </div>
                </div>
                {runtimes.length === 0 ? (
                  <div
                    style={{
                      padding: "28px 24px",
                      textAlign: "center",
                      color: "var(--ink-muted)",
                      fontSize: 13,
                    }}
                  >
                    {tr(
                      "尚未检测到在线的本机 Agent Runtime。请先在下方生成专用密钥并按提示连接。",
                      "No online local Agent Runtime detected. Generate a runtime key below and follow the setup steps to connect.",
                    )}
                  </div>
                ) : (
                  <table className="table-clean">
                    <thead>
                      <tr>
                        <th>Runtime</th>
                        <th>{tr("主机与版本", "Host & Version")}</th>
                        <th style={{ width: 100 }}>{tr("状态", "Status")}</th>
                        <th style={{ width: 156 }}>{tr("最近心跳", "Last Heartbeat")}</th>
                        <th style={{ width: 210, textAlign: "right" }}>{tr("快速派发", "Quick Dispatch")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {runtimes.map((rt) => {
                        const stMeta = RUNTIME_STATUS_META[rt.status];
                        const st = stMeta
                          ? { label: tr(stMeta.labelZh, stMeta.labelEn), dot: stMeta.dot, cls: stMeta.cls }
                          : { label: rt.status, dot: "neutral", cls: "" };
                        return (
                          <tr key={rt.id}>
                            <td>
                              <div style={{ fontWeight: 500, color: "var(--ink-primary)" }}>
                                {rt.display_name}
                              </div>
                              <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                                {rt.provider}
                              </div>
                            </td>
                            <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                              {rt.hostname || "-"}
                              {rt.cli_version ? ` · ${rt.cli_version}` : ""}
                            </td>
                            <td>
                              <span className={`tag ${st.cls}`}>
                                <span className={`status-dot ${st.dot}`} />
                                {st.label}
                              </span>
                            </td>
                            <td className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                              {rt.last_heartbeat_at
                                ? new Date(rt.last_heartbeat_at).toLocaleString(locale)
                                : "-"}
                            </td>
                            <td style={{ textAlign: "right" }}>
                              <div style={{ display: "inline-flex", gap: 6 }}>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      const primaryDomain =
                                        ontologies.find(
                                          (o) => o.kind === "induced" && o.status === "published"
                                        ) || ontologies.find((o) => o.kind === "induced");
                                      const slugHint = primaryDomain
                                        ? `目标 ontology_slug 为 ${primaryDomain.slug}。`
                                        : "";
                                      const task = await api.createAgentTask(namespaceSlug, {
                                        task_type: "mine_ontology",
                                        runtime_id: rt.id,
                                        title: tr("多源本体与指标挖掘", "Multi-Source Ontology & Metric Mining"),
                                        prompt: `${slugHint}扫描当前工作空间已接入数据源，提炼业务对象、关系、敏感字段与指标口径并提交提案至「变更评审」。`,
                                        context: primaryDomain
                                          ? { ontology_slug: primaryDomain.slug }
                                          : {},
                                      });
                                      setSelectedTaskId(task.id);
                                      await loadGovernance();
                                      onBanner(
                                        tr(
                                          `已向 ${rt.display_name} 派发本体挖掘任务。`,
                                          `Dispatched ontology mining task to ${rt.display_name}.`,
                                        ),
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  {tr("派发挖掘", "Run Mining")}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      const primaryDomain =
                                        ontologies.find(
                                          (o) => o.kind === "induced" && o.status === "published"
                                        ) || ontologies.find((o) => o.kind === "induced");
                                      const slugHint = primaryDomain
                                        ? `目标 ontology_slug 为 ${primaryDomain.slug}。`
                                        : "";
                                      const task = await api.createAgentTask(namespaceSlug, {
                                        task_type: "eval_diagnose",
                                        runtime_id: rt.id,
                                        title: tr("回归评测诊断与修复", "Regression Eval Diagnosis & Fix"),
                                        prompt: `${slugHint}执行回归评测并针对失败场景生成最小修复提案。`,
                                        context: primaryDomain
                                          ? { ontology_slug: primaryDomain.slug }
                                          : {},
                                      });
                                      setSelectedTaskId(task.id);
                                      await loadGovernance();
                                      onBanner(
                                        tr(
                                          `已向 ${rt.display_name} 派发评测诊断任务。`,
                                          `Dispatched evaluation diagnosis task to ${rt.display_name}.`,
                                        ),
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  {tr("派发评测", "Run Eval")}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  title={tr("移除 Runtime", "Remove Runtime")}
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      await api.deleteRuntime(namespaceSlug, rt.id);
                                      await loadGovernance();
                                      onBanner(
                                        tr(
                                          `已移除 Runtime「${rt.display_name}」。`,
                                          `Removed runtime "${rt.display_name}".`,
                                        ),
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  <Trash2 size={13} strokeWidth={1.5} />
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>

              {/* Card 2: Local Daemon Onboarding */}
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">{tr("快速挂载本机 Coding Agent", "Attach Local Coding Agent")}</h2>
                    <p className="card-desc">
                      {tr(
                        "在专用工作目录执行第一行，按提示输入运行端密钥，再执行第二行。请勿把密钥写入命令历史。",
                        "Run the first line in a dedicated directory, paste the runtime key when prompted, then run the second line. Do not save keys in shell history.",
                      )}
                    </p>
                  </div>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      void navigator.clipboard.writeText(daemonSetupSnippet);
                      onBanner(tr("已复制本机挂载命令。", "Local daemon setup command copied."));
                    }}
                  >
                    <Copy size={13} strokeWidth={1.5} /> {tr("一键复制", "Copy")}
                  </button>
                </div>
                <button
                  className="btn btn-secondary"
                  disabled={busy || !!daemonKey}
                  onClick={async () => {
                    try {
                      const result = await api.createGrant(namespaceSlug, {
                        role: "runtime",
                        name: tr("运行端-", "runtime-") + Date.now(),
                        table_allowlist: [],
                        column_denylist: [],
                        doc_acl_tags: [],
                      });
                      setDaemonKey(String(result.api_key));
                    } catch (e) {
                      onBanner(String(e));
                    }
                  }}
                >
                  {tr("生成运行端密钥", "Generate Runtime Key")}
                </button>
                {daemonKey && (
                  <button
                    className="btn"
                    onClick={async () => {
                      await navigator.clipboard.writeText(daemonKey);
                      setDaemonKey("");
                      onBanner(
                        tr(
                          "已复制，请在终端密钥提示处粘贴。",
                          "Copied — paste at the terminal key prompt.",
                        ),
                      );
                    }}
                  >
                    {tr("复制一次并隐藏", "Copy Once & Hide")}
                  </button>
                )}
                <pre className="code-block">{daemonSetupSnippet}</pre>
                <div
                  style={{
                    marginTop: 10,
                    display: "flex",
                    gap: 8,
                    flexWrap: "wrap",
                    alignItems: "center",
                    fontSize: 12,
                    color: "var(--ink-muted)",
                  }}
                >
                  <Terminal size={13} strokeWidth={1.5} />
                  <span>{tr("安装便携式 Skill：", "Installs portable skills:")}</span>
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    onto-consume
                  </span>
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    onto-mine
                  </span>
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    onto-eval
                  </span>
                  <span>
                    {tr(
                      "（也可跳过守护进程，直接在本地对话中让 Agent 调用 ontopulse CLI 提交提案）",
                      "(Or skip the daemon and invoke ontopulse CLI directly from local agent chats to submit proposals.)",
                    )}
                  </span>
                </div>
              </div>

              {/* Card 3: Agent Task Queue & Execution Logs */}
              <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                <div
                  style={{
                    padding: "14px 18px",
                    borderBottom: "1px solid var(--border-hairline)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                    flexWrap: "wrap",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 500, fontSize: 14 }}>
                      {tr(
                        `任务队列与执行日志（${agentTasks.length}）`,
                        `Task Queue & Execution Logs (${agentTasks.length})`,
                      )}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                      {tr(
                        "派发后的任务会由本机在线守护进程自动认领执行，产物以增量提案形式进入「变更评审」",
                        "Dispatched tasks are claimed automatically by your local daemon, submitting outputs as incremental changesets in Review Workbench.",
                      )}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const primaryDomain =
                            ontologies.find(
                              (o) => o.kind === "induced" && o.status === "published"
                            ) || ontologies.find((o) => o.kind === "induced");
                          const slugHint = primaryDomain
                            ? `目标 ontology_slug 为 ${primaryDomain.slug}。`
                            : "";
                          const task = await api.createAgentTask(namespaceSlug, {
                            task_type: "mine_ontology",
                            title: tr("Agent 完整本体挖掘 (L1+L2)", "Full Agent Ontology Mining (L1+L2)"),
                            prompt: `${slugHint}请按 onto-mine Skill 执行完整 L1+L2 挖掘：先运行 \`ontopulse mine baseline --out baseline.json\` 获取 L1 结构基线，再深度阅读源码/文档/样本补齐状态机规则、治理指标、只读算子、Wiki 与 Playbook，以 mining_mode="agent_l1_l2" 提交单一提案。`,
                            context: {
                              ...(primaryDomain ? { ontology_slug: primaryDomain.slug } : {}),
                              mining_pipeline: "l1_l2",
                            },
                          });
                          setSelectedTaskId(task.id);
                          await loadGovernance();
                          onBanner(
                            tr(
                              "已创建本体挖掘任务，等待本机 Agent 守护进程认领。",
                              "Ontology mining task queued; awaiting claim by local Agent daemon.",
                            ),
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Plus size={13} strokeWidth={1.5} /> {tr("派发本体挖掘任务", "Dispatch Mining Task")}
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const primaryDomain =
                            ontologies.find(
                              (o) => o.kind === "induced" && o.status === "published"
                            ) || ontologies.find((o) => o.kind === "induced");
                          const slugHint = primaryDomain
                            ? `目标 ontology_slug 为 ${primaryDomain.slug}。`
                            : "";
                          const task = await api.createAgentTask(namespaceSlug, {
                            task_type: "eval_diagnose",
                            title: tr("回归评测诊断与修复", "Regression Eval Diagnosis & Fix"),
                            prompt: `${slugHint}运行回归评测并针对失败场景输出最小修复提案。`,
                            context: primaryDomain ? { ontology_slug: primaryDomain.slug } : {},
                          });
                          setSelectedTaskId(task.id);
                          await loadGovernance();
                          onBanner(
                            tr(
                              "已创建评测诊断任务，等待本机 Agent 守护进程认领。",
                              "Eval diagnosis task queued; awaiting claim by local Agent daemon.",
                            ),
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Play size={13} strokeWidth={1.5} /> {tr("派发评测诊断任务", "Dispatch Eval Task")}
                    </button>
                  </div>
                </div>
                {agentTasks.length === 0 ? (
                  <div
                    style={{
                      padding: "24px",
                      textAlign: "center",
                      color: "var(--ink-muted)",
                      fontSize: 13,
                    }}
                  >
                    {tr(
                      "暂无派发任务。点击右上角按钮即可将本体挖掘或评测诊断任务放入队列，由本机 Agent Runtime 认领执行。",
                      "No dispatched tasks yet. Use the buttons above to queue a mining or eval diagnosis task for your local Agent Runtime.",
                    )}
                  </div>
                ) : (
                  <>
                    <table className="table-clean">
                      <thead>
                        <tr>
                          <th style={{ width: 130 }}>{tr("任务类型", "Task Type")}</th>
                          <th>{tr("摘要 / 指令", "Summary / Prompt")}</th>
                          <th style={{ width: 92 }}>{tr("状态", "Status")}</th>
                          <th style={{ width: 156 }}>{tr("创建时间", "Created At")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {agentTasks.map((t) => {
                          const stMeta = TASK_STATUS_META[t.status];
                          const st = stMeta
                            ? { label: tr(stMeta.labelZh, stMeta.labelEn), cls: stMeta.cls }
                            : { label: t.status, cls: "" };
                          const isSelected = selectedTask?.id === t.id;
                          return (
                            <tr
                              key={t.id}
                              onClick={() => setSelectedTaskId(t.id)}
                              style={{
                                cursor: "pointer",
                                background: isSelected ? "var(--accent-soft)" : undefined,
                              }}
                            >
                              <td style={{ fontWeight: 500 }}>
                                {pairLabel(TASK_TYPE_LABEL, t.task_type)}
                              </td>
                              <td style={{ color: "var(--ink-secondary)", fontSize: 12.5 }}>
                                {t.result_summary || t.title || t.prompt || "-"}
                              </td>
                              <td>
                                <span className={`tag ${st.cls}`}>{st.label}</span>
                              </td>
                              <td className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                                {t.created_at ? new Date(t.created_at).toLocaleString(locale) : "-"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                    {selectedTask && selectedTask.log_tail && (
                      <div
                        style={{
                          padding: "12px 18px",
                          borderTop: "1px solid var(--border-hairline)",
                          background: "var(--bg-canvas)",
                        }}
                      >
                        <div
                          style={{
                            fontSize: 12,
                            fontWeight: 500,
                            color: "var(--ink-secondary)",
                            marginBottom: 6,
                          }}
                        >
                          {tr(
                            `执行日志（任务 ${selectedTask.id.slice(0, 8)}）`,
                            `Execution Log (Task ${selectedTask.id.slice(0, 8)})`,
                          )}
                        </div>
                        <pre className="code-block" style={{ margin: 0, maxHeight: 200, overflow: "auto" }}>
                          {selectedTask.log_tail}
                        </pre>
                      </div>
                    )}
                  </>
                )}
              </div>

              {/* Collapsed Optional Legacy Direct LLM Config */}
              <details className="card" style={{ padding: "14px 18px" }}>
                <summary
                  style={{
                    fontSize: 13.5,
                    fontWeight: 500,
                    color: "var(--ink-secondary)",
                    cursor: "pointer",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <span>
                    {tr(
                      "高级选项：内置直连大模型 API 配置（可选，未挂载本机 Agent 时用于服务端直连）",
                      "Advanced: Built-in Direct LLM API Config (optional server-side fallback when no local agent is attached)",
                    )}
                  </span>
                  <span className={`tag ${llmConfigured ? "tag-positive" : ""}`} style={{ marginLeft: 8 }}>
                    <span className={`status-dot ${llmConfigured ? "positive" : "neutral"}`} />
                    {llmConfigured
                      ? tr("已配置直连通道", "Direct LLM Configured")
                      : tr("离线确定性引擎", "Offline Deterministic Engine")}
                  </span>
                </summary>
                <div style={{ display: "grid", gap: 14, marginTop: 14 }}>
                  <div className="field">
                    <label className="field-label">API Base URL</label>
                    <input
                      className="input mono"
                      placeholder={tr(
                        "https://api.openai.com/v1 或 http://host.docker.internal:11434/v1",
                        "https://api.openai.com/v1 or http://host.docker.internal:11434/v1",
                      )}
                      value={llmBaseUrl}
                      onChange={(e) => setLlmBaseUrl(e.target.value)}
                    />
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">{tr("对话模型 (Chat Model)", "Chat Model")}</label>
                      <input
                        className="input mono"
                        placeholder="gpt-4o / qwen2.5:14b"
                        value={llmModel}
                        onChange={(e) => setLlmModel(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">{tr("向量模型 (Embedding Model)", "Embedding Model")}</label>
                      <input
                        className="input mono"
                        placeholder="text-embedding-3-small"
                        value={embModel}
                        onChange={(e) => setEmbModel(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="field" style={{ maxWidth: 420 }}>
                    <label className="field-label">
                      {tr("API Key（留空保持现有密钥不变）", "API Key (leave blank to keep existing key)")}
                    </label>
                    <input
                      type="password"
                      className="input"
                      placeholder="sk-..."
                      value={llmKey}
                      onChange={(e) => setLlmKey(e.target.value)}
                    />
                  </div>

                  {llmTestMsg && (
                    <div
                      style={{
                        padding: "10px 12px",
                        borderRadius: "var(--radius-md)",
                        fontSize: 13,
                        background: llmTestMsg.ok
                          ? "var(--sem-positive-bg)"
                          : "var(--sem-negative-bg)",
                        color: llmTestMsg.ok ? "var(--sem-positive)" : "var(--sem-negative)",
                      }}
                    >
                      {llmTestMsg.text}
                    </div>
                  )}

                  <div style={{ display: "flex", gap: 8, paddingTop: 4 }}>
                    <button
                      className="btn btn-primary"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await api.updateLlmSettings({
                            llm_base_url: llmBaseUrl,
                            llm_model: llmModel,
                            embedding_model: embModel,
                            ...(llmKey ? { llm_api_key: llmKey } : {}),
                          });
                          setLlmKey("");
                          await loadGovernance();
                          onBanner(tr("模型配置已热生效。", "LLM configuration applied."));
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      {tr("保存配置", "Save Config")}
                    </button>
                    <button
                      className="btn"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const res = await api.testLlmSettings();
                          setLlmTestMsg({ ok: res.ok, text: res.message });
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <PlugZap size={15} strokeWidth={1.5} /> {tr("测试连通性", "Test Connection")}
                    </button>
                  </div>
                </div>
              </details>
            </>
          );
        })()}
      </div>
    </div>
  );
}
