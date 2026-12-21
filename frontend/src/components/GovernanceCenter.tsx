import { ReleaseChecks } from "./Operations";
import { useCallback, useEffect, useState } from "react";
import {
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

const EVAL_ROUTE_LABEL: Record<string, string> = {
  tier1_governed_metric: "治理指标直算",
  tier2_recipe: "跨源计算方案",
  tier2_ontology_sql: "本体联邦 SQL",
  tier2_federated_api: "联邦 API 直连",
  tier2_federated_mcp: "外部 MCP 直连",
  tier3_agentic_graphrag: "图谱与文档检索",
};

const EVAL_ENGINE_LABEL: Record<string, string> = {
  direct_readonly_postgres: "PostgreSQL 只读直连",
  direct_readonly_mysql: "MySQL 只读直连",
  duckdb_federated: "DuckDB 联邦引擎",
  federated_api: "REST API 直连",
  federated_mcp: "外部 MCP 直连",
  graph_and_docs: "本体图谱与文档索引",
};

const ASSERTION_TYPE_LABEL: Record<string, string> = {
  expected_tier: "路由校验",
  has_data: "非空数据",
  contains: "包含关键词",
  not_contains: "排除词",
  cites_anchor: "引用锚点",
  tier_equals: "路由匹配",
};

const RECIPE_TRUST_META: Record<string, { label: string; cls: string }> = {
  verified: { label: "已认证", cls: "tag-positive" },
  candidate: { label: "待确认", cls: "tag-warning" },
  stale: { label: "已漂移失效", cls: "tag-negative" },
};

const RECIPE_PROTOCOL_LABEL: Record<string, string> = {
  metric: "治理指标",
  object_query: "对象查询",
  sql: "数据库",
  api_call: "REST API",
  mcp_call: "外部 MCP",
  composite: "多协议编排",
};

const RUNTIME_STATUS_META: Record<string, { label: string; dot: string; cls: string }> = {
  online: { label: "在线空闲", dot: "positive", cls: "tag-positive" },
  busy: { label: "执行中", dot: "accent", cls: "tag-accent" },
  offline: { label: "离线", dot: "neutral", cls: "" },
};

const TASK_TYPE_LABEL: Record<string, string> = {
  mine_ontology: "本体与指标挖掘",
  reconcile_drift: "漂移修复提案",
  eval_diagnose: "评测诊断修复",
  review_assist: "变更评审辅助",
};

const TASK_STATUS_META: Record<string, { label: string; cls: string }> = {
  queued: { label: "待认领", cls: "tag-warning" },
  claimed: { label: "已认领", cls: "tag-accent" },
  running: { label: "执行中", cls: "tag-accent" },
  completed: { label: "已完成", cls: "tag-positive" },
  failed: { label: "失败", cls: "tag-negative" },
  cancelled: { label: "已取消", cls: "" },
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
  const [scAssertVal, setScAssertVal] = useState("true");

  // W3C Export, Semantic Views & BYOO Import
  const [w3cExport, setW3CExport] = useState<W3CExport | null>(null);
  const [views, setViews] = useState<OntologyViewInfo[]>([]);
  const [vSlug, setVSlug] = useState("");
  const [vName, setVName] = useState("");
  const [vDesc, setVDesc] = useState("");
  const [vClasses, setVClasses] = useState("");
  const [byooSlug, setByooSlug] = useState("");
  const [byooName, setByooName] = useState("");
  const [byooTurtle, setByooTurtle] = useState("");

  const evaluation = section === "eval" || section === "scenarios";
  const published = ontologies.some((o) => o.kind !== "builtin" && o.status === "published");
  const latest = evalRuns.find((run) => !run.is_preview) ?? evalRuns[0];
  const loadGovernance = useCallback(async () => {
    // Evaluating a published version never requires admin settings or grant details.
    if (evaluation) {
      const [scenarios, available] = await Promise.all([
        api.listEvalScenarios(namespaceSlug),
        admin ? api.listRuntimes(namespaceSlug) : Promise.resolve([]),
      ]);
      setEvalScenarios(scenarios);
      setRuntimes(available);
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
      for (const cls of lgRes.classes || []) {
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
      setMappedObjects(objs);
      setDetectedPiiCols(Array.from(piiSet));
    } else {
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
  const effectiveKey = latestApiKey || "<可选：填入下方生成的 X-Grant-Key>";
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
      title: "CLI + Portable Skill 接入（Claude Code / Codex / Antigravity / OpenCode 推荐）",
      hint: "一次安装即赋予本机 Agent 业务指标快路径、动态观测查询与实例级多跳图遍历能力，屏蔽底层存储与接口差异",
      code: `# 1. 绑定当前工作空间与访问凭证\n${cliSetupCommand}\n\n# 2. 安装便携式 Skill（支持 claude / codex / antigravity / cursor / all）\nontopulse skill install --target all\n\n# 3. 消费侧核心命令（零 SQL / 零物理表 / 零接口协议泄露）\nontopulse resolve "统计当前核心业务指标" --compact\nontopulse schema views && ontopulse schema discover --view <view_slug>\nontopulse query <业务对象名> --describe\nontopulse query <业务对象名> --latency_ms:gt 5000 --message:contains timeout --limit 20\nontopulse query relation <源对象> <关系名> --id <实例ID> --limit 50\nontopulse exec <业务动作名> --dry-run`,
    },
    claude: {
      title: "Claude Code MCP 一行命令接入",
      hint: "在终端执行即可挂载当前工作空间（已预绑定工作空间，按授权展示可用工具）",
      code: hasRealKey
        ? `claude mcp add --transport http onto-pulse-${namespaceSlug} \\\n  "${scopedMcpUrl}" \\\n  --header "X-Grant-Key: ${latestApiKey}"`
        : `claude mcp add --transport http onto-pulse-${namespaceSlug} \\\n  "${scopedMcpUrl}"`,
    },
    cursor: {
      title: "Cursor (.cursor/mcp.json)",
      hint: "粘贴到项目的 .cursor/mcp.json 即可在 Agent 对话中直接调用企业本体与指标工具",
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
      title: "Dify / Coze / LangGraph 通用 HTTP MCP 配置",
      hint: "支持标准 JSON-RPC 2.0（initialize / tools/list / tools/call），支持 X-Grant-Key 或 Authorization: Bearer",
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
      title: "直接通过 REST API 问答（无需 CLI 或 MCP 客户端）",
      hint: "任意业务系统或自研脚本可直接调用快路径 /resolve 或语义检索接口",
      code: `curl -X POST "${window.location.origin}/api/v1/namespaces/${namespaceSlug}/resolve" \\\n  -H "Content-Type: application/json" \\\n${
        hasRealKey ? `  -H "X-Grant-Key: ${latestApiKey}" \\\n` : ""
      }  -d '{"question": "查询当前核心业务指标"}'`,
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
                <h1 className="page-title">本体目录</h1>
                <p className="page-subtitle">
                  管理已发布与草稿本体资产，支持 pyoxigraph 严格校验、无损 W3C OWL 2 / R2RML 导出与 BYOO Turtle 导入
                </p>
              </div>
              <span className="tabular" style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                共 {ontologies.length} 套本体
              </span>
            </div>

            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              <table className="table-clean">
                <thead>
                  <tr>
                    <th>Slug</th>
                    <th>名称</th>
                    <th>来源类型</th>
                    <th>状态</th>
                    <th>版本</th>
                    <th style={{ textAlign: "right" }}>操作</th>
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
                          导出 Turtle / R2RML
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
                      W3C 导出结果 · pyoxigraph 严格校验：{w3cExport.validation.valid ? "通过" : "发现问题"}
                    </span>
                  </div>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      void navigator.clipboard.writeText(w3cExport.owl_turtle);
                      onBanner("已复制 OWL 2 Turtle 源码到剪贴板。");
                    }}
                  >
                    <Copy size={14} strokeWidth={1.5} /> 复制 OWL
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
                  <h2 className="card-title">语义视图（View 子空间）</h2>
                  <p className="card-desc">
                    按业务域或排障场景切分大型本体，Agent 可通过{" "}
                    <span className="mono">ontopulse schema views</span> 与{" "}
                    <span className="mono">--view</span> 渐进收敛上下文
                  </p>
                </div>
                <span className="tabular" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                  共 {views.length} 个视图
                </span>
              </div>

              {views.length > 0 && (
                <table className="table-clean" style={{ marginBottom: 14 }}>
                  <thead>
                    <tr>
                      <th>Slug</th>
                      <th>视图名称</th>
                      <th>包含对象</th>
                      <th style={{ width: 64, textAlign: "right" }}>操作</th>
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
                          {(v.class_names || []).join(", ") || "全部"}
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
                                onBanner(`已删除视图 ${v.name}`);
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

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 2fr auto", gap: 8, alignItems: "end" }}>
                <div className="field">
                  <label className="field-label">视图 Slug</label>
                  <input
                    className="input mono"
                    placeholder="alert-rca"
                    value={vSlug}
                    onChange={(e) => setVSlug(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label className="field-label">名称</label>
                  <input
                    className="input"
                    placeholder="告警排障视角"
                    value={vName}
                    onChange={(e) => setVName(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label className="field-label">包含对象名（逗号分隔）</label>
                  <input
                    className="input mono"
                    placeholder="AlertEvent, AppLog, AppMeta, DatabaseTable"
                    value={vClasses}
                    onChange={(e) => setVClasses(e.target.value)}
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
                        class_names: vClasses
                          .split(",")
                          .map((s) => s.trim())
                          .filter(Boolean),
                      });
                      setVSlug("");
                      setVName("");
                      setVDesc("");
                      setVClasses("");
                      await loadGovernance();
                      onBanner("语义视图已保存。");
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <Plus size={14} strokeWidth={1.5} /> 保存视图
                </button>
              </div>
            </div>

            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">导入自有本体 (BYOO OWL / Turtle)</h2>
                  <p className="card-desc">直接导入行业标准本体（如 FIBO、Schema.org 或企业既有 Turtle 文件）</p>
                </div>
              </div>
              <div style={{ display: "grid", gap: 12 }}>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  <div className="field">
                    <label className="field-label">本体 Slug</label>
                    <input
                      className="input mono"
                      placeholder="fibo-core"
                      value={byooSlug}
                      onChange={(e) => setByooSlug(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">显示名称</label>
                    <input
                      className="input"
                      placeholder="金融行业核心本体"
                      value={byooName}
                      onChange={(e) => setByooName(e.target.value)}
                    />
                  </div>
                </div>
                <div className="field">
                  <label className="field-label">Turtle 源码</label>
                  <textarea
                    className="textarea mono"
                    rows={5}
                    placeholder="@prefix owl: <http://www.w3.org/2002/07/owl#> ."
                    value={byooTurtle}
                    onChange={(e) => setByooTurtle(e.target.value)}
                  />
                </div>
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
                        await onRefresh();
                        onBanner(`已提交导入评审，共 ${String(res.classes_imported)} 个类。`);
                      } catch (e) {
                        onBanner(`BYOO 导入失败：${String(e)}`);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Upload size={15} strokeWidth={1.5} /> 导入并提交评审
                  </button>
                </div>
              </div>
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
                <h1 className="page-title">指标口径</h1>
                <p className="page-subtitle">
                  由系统从 SQL 模型与业务文档自动提取并经「变更评审」发布的标准业务指标，供下游 Agent 与分析场景直接复用
                </p>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
                <span
                  className="tabular"
                  style={{ fontSize: 13, color: "var(--ink-muted)", whiteSpace: "nowrap" }}
                >
                  已发布 {metrics.length} 项
                </span>
                <button
                  className="btn btn-sm"
                  style={{ whiteSpace: "nowrap" }}
                  onClick={() => setShowManualMetricForm((v) => !v)}
                >
                  <Plus size={14} strokeWidth={1.5} />
                  {showManualMetricForm ? "收起表单" : "手动补充指标"}
                </button>
              </div>
            </div>

            {showManualMetricForm && (
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">手动补充指标</h2>
                    <p className="card-desc">
                      常规指标会随多源扫描自动进入「变更评审」并关联本体血缘；仅在需要临时补充未入库口径时手动录入
                    </p>
                  </div>
                </div>
                <div style={{ display: "grid", gap: 12 }}>
                  <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1.6fr 100px", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">指标标识</label>
                      <input
                        className="input mono"
                        placeholder="active_orders"
                        value={mName}
                        onChange={(e) => setMName(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">业务同义词（逗号分隔）</label>
                      <input
                        className="input"
                        placeholder="有效订单数, 净订单量"
                        value={mSynonyms}
                        onChange={(e) => setMSynonyms(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">单位</label>
                      <input
                        className="input"
                        placeholder="USD"
                        value={mUnit}
                        onChange={(e) => setMUnit(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="field">
                    <label className="field-label">只读 SQL 表达式（自动经过只读校验）</label>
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
                          onBanner("已提交指标定义，请在决策台试算和发布。");
                        } catch (e) {
                          onBanner(`指标创建失败：${String(e)}`);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Plus size={15} strokeWidth={1.5} /> 提交评审
                    </button>
                    <button className="btn" onClick={() => setShowManualMetricForm(false)}>
                      取消
                    </button>
                  </div>
                </div>
              </div>
            )}

            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              {metrics.length === 0 ? (
                <div style={{ padding: "36px 24px", textAlign: "center", color: "var(--ink-muted)" }}>
                  暂无已发布的治理指标。执行多源挖掘后，系统会自动从 SQL 与文档提取指标，评审发布后将显示在此处与「本体图谱」中。
                </div>
              ) : (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>名称与来源</th>
                      <th>同义词</th>
                      <th>只读 SQL</th>
                      <th style={{ width: 72 }}>单位</th>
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
                                {isAgent ? "Agent 自动挖掘" : "手动补充"}
                              </span>
                            </div>
                          </td>
                          <td style={{ color: "var(--ink-secondary)" }}>
                            {((m.synonyms as string[]) || []).join("、") || "-"}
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
                    多协议历史经验库（快路径复用 · {experiences.length}）
                  </div>
                  <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                    将数据库、REST API、外部 MCP 或多步编排的已验证查询沉淀为可复用经验；命中后消费侧 Agent 1 步直出结果，上游表或接口漂移时自动标记失效
                  </div>
                </div>
                <span className="tag mono tabular">
                  已认证 {experiences.filter((e) => e.trust_status === "verified").length} / {experiences.length}
                </span>
              </div>
              {experiences.length === 0 ? (
                <div style={{ padding: "28px 24px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                  暂无已沉淀的历史经验。消费侧 Agent 通过 <code className="mono">ontopulse exec feedback</code> 或{" "}
                  <code className="mono">onto_report_trace</code> 回传成功路径后将自动入库，审核认证即可加速后续同类问答。
                </div>
              ) : (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>经验名称与问法</th>
                      <th style={{ width: 140 }}>覆盖协议</th>
                      <th style={{ width: 100 }}>状态</th>
                      <th style={{ width: 84 }}>复用次数</th>
                      <th style={{ width: 128, textAlign: "right" }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {experiences.map((exp) => {
                      const trust = RECIPE_TRUST_META[exp.trust_status] || {
                        label: exp.trust_status,
                        cls: "",
                      };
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
                                  {RECIPE_PROTOCOL_LABEL[pk] || pk}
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
                                      onBanner(`经验「${exp.name}」已提交评审，试算并发布后即可复用。`);
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  提交评审
                                </button>
                              )}
                              <button
                                type="button"
                                className="btn btn-sm"
                                hidden={Boolean(exp.ontology_id)} title="删除经验"
                                disabled={busy}
                                onClick={async () => {
                                  setBusy(true);
                                  try {
                                    await api.deleteExperience(namespaceSlug, exp.id);
                                    await loadGovernance();
                                    onBanner(`已删除经验「${exp.name}」。`);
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
                <h1 className="page-title">Agent 接入</h1>
                <p className="page-subtitle">
                  支持 CLI + Skill 与工作空间专属 MCP 双协议接入，向消费侧 Agent 仅暴露统一业务语义并自动屏蔽底层存储协议与敏感字段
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
                      onBanner(`MCP 连通性正常：已就绪 ${res.result.tools.length} 个标准工具。`);
                    } else {
                      setMcpTestRes({
                        ok: false,
                        tools: [],
                        error: res.error?.message || "MCP 响应异常",
                      });
                    }
                  } catch (e) {
                    setMcpTestRes({ ok: false, tools: [], error: String(e) });
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <PlugZap size={14} strokeWidth={1.5} /> 验证 MCP 连通性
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
                    ? `MCP 服务已就绪（${scopedMcpUrl}）：暴露 ${mcpTestRes.tools
                        .map((t) => t.name)
                        .join("、")}，已自动绑定当前工作空间，外接 Agent 无需手动传 namespace_slug。`
                    : `MCP 连通性检测失败：${mcpTestRes.error}`}
                </span>
              </div>
            )}

            {/* Step 1: 1-Click Safe Access Key (No manual table/column typing required) */}
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">第 1 步 · 一键签发访问凭证（可选，生产推荐）</h2>
                  <p className="card-desc">
                    系统已从当前已发布本体自动识别 {mappedObjects.length} 个业务对象
                    {detectedPiiCols.length > 0
                      ? ` 与 ${detectedPiiCols.length} 个敏感字段（${detectedPiiCols.join("、")}）`
                      : ""}
                    ，无需手写表名或列名
                  </p>
                </div>
                <span className="tag tag-positive">
                  <ShieldCheck size={13} strokeWidth={1.5} /> 默认自动拦截敏感字段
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
                          ? `已签发安全凭证并自动填入下方配置（已自动拦截敏感列：${blocked.join("、")}）。`
                          : "已签发安全凭证并自动填入下方配置。"
                      );
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <Sparkles size={14} strokeWidth={1.5} /> 一键生成通用分析凭证（自动脱敏 PII）
                </button>

                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => setShowCustomGrant((v) => !v)}
                >
                  <KeyRound size={14} strokeWidth={1.5} />
                  {showCustomGrant ? "收起自定义权限" : "按业务对象自定义范围"}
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
                    已自动填充到下方接入配置 · 一次性密钥：<span className="mono">{latestApiKey}</span>
                  </span>
                  <button
                    className="btn btn-sm"
                    style={{ flexShrink: 0 }}
                    onClick={() => {
                      void navigator.clipboard.writeText(latestApiKey);
                      onBanner("已复制访问密钥。");
                    }}
                  >
                    <Copy size={12} strokeWidth={1.5} /> 复制密钥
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
                    <label className="field-label">凭证名称</label>
                    <input
                      className="input"
                      placeholder="例如 finance-agent"
                      value={gName}
                      onChange={(e) => setGName(e.target.value)}
                    />
                  </div>

                  <div className="field">
                    <label className="field-label">
                      允许访问的业务对象（不勾选表示允许全部已发布对象）
                    </label>
                    {mappedObjects.length === 0 ? (
                      <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                        当前尚无已发布映射对象，默认允许全部。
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
                        自动拦截本体已识别的所有敏感字段
                        {detectedPiiCols.length > 0 && (
                          <span className="mono" style={{ color: "var(--ink-muted)", marginLeft: 6 }}>
                            ({detectedPiiCols.join(", ")})
                          </span>
                        )}
                      </span>
                    </label>

                    <div className="field" style={{ maxWidth: 420 }}>
                      <label className="field-label">额外禁止读取的字段（可选，逗号分隔）</label>
                      <input
                        className="input mono"
                        placeholder="留空即可，一般无需额外填写"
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
                          onBanner("自定义凭证已生成并自动填入下方接入配置。");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <KeyRound size={14} strokeWidth={1.5} /> 生成凭证并填充配置
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Step 2: Copy & Paste Client Integration */}
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">第 2 步 · 复制到你的 Agent 客户端</h2>
                  <p className="card-desc">{clientSnippets[clientTab].hint}</p>
                </div>
                <div className="segmented">
                  {(
                    [
                      ["cli", "CLI + Skill"],
                      ["claude", "Claude Code MCP"],
                      ["cursor", "Cursor MCP"],
                      ["generic", "通用 MCP"],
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
                    onBanner("已复制接入配置到剪贴板。");
                  }}
                >
                  <Copy size={13} strokeWidth={1.5} /> 一键复制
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
                <span>渐进式 MCP 工具（8）：</span>
                {[
                  ["onto_resolve", "快路径与 Context Pack"],
                  ["onto_catalog", "L0 业务目录与 View 分层"],
                  ["onto_schema_show", "L1 对象契约与关联"],
                  ["onto_query_object", "对象与动态观测查询"],
                  ["onto_query_relation", "实例级多跳图遍历"],
                  ["onto_retrieve", "指标与问答检索"],
                  ["onto_exec_action", "受控业务与运维动作"],
                  ["onto_report_trace", "经验沉淀与纠偏"],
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
                  <span style={{ fontWeight: 500, fontSize: 14 }}>已签发凭证（{grants.length}）</span>
                  <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    吊销后对应 Agent 将立即失去访问权限
                  </span>
                </div>
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>凭证名称</th>
                      <th>允许表范围</th>
                      <th>自动拦截敏感字段</th>
                      <th style={{ width: 64, textAlign: "right" }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {grants.map((g, i) => (
                      <tr key={String(g.id || i)}>
                        <td style={{ fontWeight: 500 }}>{String(g.name)}</td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {((g.table_allowlist as string[]) || []).join(", ") || "全部已发布表"}
                        </td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {((g.column_denylist as string[]) || []).join(", ") || "无"}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            title="吊销凭证"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                await api.deleteGrant(namespaceSlug, String(g.id));
                                await loadGovernance();
                                onBanner(`已吊销凭证「${String(g.name)}」。`);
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
                高级选项：CI / Git Push 秒级增量触发 Webhook（一般无需配置，系统已默认开启定时自动巡检）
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
                    onBanner("已复制 Webhook 地址。");
                  }}
                >
                  <Copy size={13} strokeWidth={1.5} /> 复制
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
                <h1 className="page-title">评测场景</h1>
                <p className="page-subtitle">定义哪些问题必须答对。试算时检查候选方案，发布后可反复验证。</p>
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
                      onBanner(`已分析 ${res.analyzed_traces ?? 0} 条查询反馈，生成 ${res.proposals_created ?? 0} 条提案。`);
                    } catch (e) {
                      onBanner(String(e));
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  从查询反馈挖掘
                </button>
              )}
            </div>
              <ReleaseChecks ns={namespaceSlug} refresh={loadGovernance}/>

              {/* Card 1: Eval Scenario Suite */}
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">评测场景集（{evalScenarios.length}）</h2>
                    <p className="card-desc">
                      每个场景包含一个业务问题和一组检查条件。
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexShrink: 0 }}>
                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          const res = await api.autoGenerateEvalScenarios(namespaceSlug);
                          await loadGovernance();
                          onBanner(
                            res.created_count > 0
                              ? `已根据当前已发布本体与指标自动生成 ${res.created_count} 条评测场景。`
                              : "当前已发布本体对应的标准评测场景均已存在，无需重复生成。"
                          );
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Sparkles size={13} strokeWidth={1.5} /> 自动生成场景
                    </button>
                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={() => setShowNewScenarioForm((v) => !v)}
                    >
                      <Plus size={13} strokeWidth={1.5} /> {showNewScenarioForm ? "收起表单" : "新增场景"}
                    </button>
                  </div>
                </div>

                {showNewScenarioForm && (
                  <div
                    style={{
                      padding: 14,
                      borderRadius: "var(--radius-md)",
                      background: "var(--bg-raised)",
                      border: "1px solid var(--border-hairline)",
                      marginBottom: 14,
                      display: "grid",
                      gap: 10,
                    }}
                  >
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1.6fr 1fr", gap: 10 }}>
                      <div className="field">
                        <label className="field-label">场景标识</label>
                        <input
                          className="input mono"
                          placeholder="mrr_check"
                          value={scName}
                          onChange={(e) => setScName(e.target.value)}
                        />
                      </div>
                      <div className="field">
                        <label className="field-label">评测问题</label>
                        <input
                          className="input"
                          placeholder="当前有效MRR是多少？"
                          value={scQuestion}
                          onChange={(e) => setScQuestion(e.target.value)}
                        />
                      </div>
                      <div className="field">
                        <label className="field-label">期望执行路径</label>
                        <select
                          className="input"
                          value={scExpectedTier}
                          onChange={(e) => setScExpectedTier(e.target.value)}
                        >
                          <option value="">不限定</option>
                          <option value="tier1_governed_metric">治理指标直算</option>
                          <option value="tier2_recipe">跨源计算方案</option>
                          <option value="tier2_ontology_sql">本体联邦 SQL</option>
                          <option value="tier3_agentic_graphrag">图谱与文档检索</option>
                        </select>
                      </div>
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "200px 1fr auto", gap: 10, alignItems: "end" }}>
                      <div className="field">
                        <label className="field-label">断言规则</label>
                        <select
                          className="input"
                          value={scAssertType}
                          onChange={(e) => {
                            setScAssertType(e.target.value);
                            if (e.target.value === "has_data") setScAssertVal("true");
                            else if (scAssertVal === "true") setScAssertVal("");
                          }}
                        >
                          <option value="value_equals">数值相等</option>
                          <option value="ids_equal">编号名单一致</option>
                          <option value="row_count">返回行数</option>
                          <option value="has_data">返回非空数据</option>
                          <option value="contains">回答包含关键词</option>
                          <option value="cites_anchor">引用指定锚点</option>
                          <option value="not_contains">回答不包含词</option>
                        </select>
                      </div>
                      <div className="field">
                        {["value_equals","ids_equal"].includes(scAssertType)&&
                          <input className="input" placeholder="结果字段，如 amount 或 ids" value={scField} onChange={e=>setScField(e.target.value)}/>}
                        <label className="field-label">目标值{scAssertType==="ids_equal"&&"（编号用逗号分隔）"}</label>
                        <input
                          className="input mono"
                          placeholder={scAssertType === "has_data" ? "true" : "例如 t_sub_contract 或 16500"}
                          value={scAssertVal}
                          disabled={scAssertType === "has_data"}
                          onChange={(e) => setScAssertVal(e.target.value)}
                        />
                      </div>
                      <button
                        className="btn btn-primary"
                        disabled={busy || !scName.trim() || !scQuestion.trim()}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            const expected=scAssertVal.trim();
                            if(!expected||(["value_equals","ids_equal"].includes(scAssertType)&&!scField.trim()))throw new Error("请补全结果字段或目标值");
                            const numeric=["value_equals","row_count"].includes(scAssertType);
                            if(numeric&&!Number.isFinite(Number(expected)))throw new Error("请填写有效数值");
                            const value=scAssertType==="ids_equal"?expected.split(/[,，]/).map(x=>x.trim()).map(x=>/^(0|[1-9][0-9]*)$/.test(x)&&Number.isSafeInteger(Number(x))?Number(x):x):numeric?Number(expected):expected;
                            await api.createEvalScenario(namespaceSlug, {
                              name: scName.trim(),
                              question: scQuestion.trim(),
                              expected_tier: scExpectedTier || null,
                              assertions:[{type:scAssertType,value,field:scField.trim()||undefined}],
                            });
                            setScName("");
                            setScQuestion("");
                            setScExpectedTier("");
                            setScAssertType("has_data");
                            setScAssertVal("true");
                            setShowNewScenarioForm(false);
                            await loadGovernance();
                            setScField("");
                            onBanner("评测场景已保存。");
                          } catch(e){onBanner(String(e))} finally {
                            setBusy(false);
                          }
                        }}
                      >
                        保存场景
                      </button>
                    </div>
                  </div>
                )}

                {evalScenarios.length === 0 ? (
                  <div style={{ padding: "18px 8px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                    可从已发布的指标和对象自动生成场景，也可以手动添加业务问题和预期结果。
                  </div>
                ) : (
                  <div className="table-wrap">
                    <table className="table-clean" style={{ tableLayout: "fixed", width: "100%" }}>
                      <thead>
                        <tr>
                          <th style={{ width: "42%" }}>评测问题与场景标识</th>
                          <th style={{ width: "16%" }}>期望路径</th>
                          <th style={{ width: "35%" }}>断言条件</th>
                          <th style={{ width: 52, textAlign: "right" }}>操作</th>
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
                                  {EVAL_ROUTE_LABEL[sc.expected_tier] || sc.expected_tier}
                                </span>
                              ) : (
                                <span style={{ color: "var(--ink-muted)", fontSize: 12 }}>自动</span>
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
                                    {ASSERTION_TYPE_LABEL[a.type] || a.type}
                                    {a.type !== "has_data" && a.value != null ? ` · ${a.field ? a.field + " = " : ""}${String(a.value)}` : ""}
                                  </span>
                                ))}
                              </div>
                            </td>
                            <td style={{ textAlign: "right" }}>
                              <button
                                type="button"
                                className="btn btn-sm"
                                title="删除场景"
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
                  <h1 className="page-title">本体评测</h1>
                  <p className="page-subtitle">
                    {published
                      ? evalScenarios.length
                        ? `用 ${evalScenarios.length} 个场景检查已发布版本，优先查看未通过的问题。`
                        : "首次评测会根据已发布的对象和指标自动生成检查场景。"
                      : "发布首个本体后，就能在这里验证业务问题能否得到预期答案。"}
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
                        ? `本体评测完成，${run.passed_scenarios} / ${run.total_scenarios} 项通过。`
                        : "本次没有可执行的场景，请检查发布内容和评测场景。");
                    } catch (e) {
                      onBanner(String(e));
                    } finally {
                      setBusy(false);
                    }
                  }}>
                    <Play size={14} /> {busy ? "处理中…" : "开始评测"}
                  </button>
                )}
              </div>
              {(!published || pendingCount > 0) && (
                <div className="eval-guidance">
                  <span>{pendingCount
                    ? `还有 ${pendingCount} 份待确认变更。要验证未发布的内容，请先试算。`
                    : "还没有已发布的本体。请先完成数据接入、挖掘和发布。"}</span>
                  <button className="btn" onClick={onMining}>
                    {pendingCount ? "核对变更并试算" : builder ? "前往本体挖掘" : "查看当前进度"}
                  </button>
                </div>
              )}
              {published && !selectedRun && (
                <p className="page-subtitle">尚无评测记录。点击「开始评测」查看每个问题的结果和依据。</p>
              )}
              {selectedRun && (
                <div className="eval-guidance">
                  <label>
                    评测记录
                    <span className="workspace-picker">
                      <select className="ns-select" value={selectedRun.id} onChange={(e) => setSelectedRunId(e.target.value)}>
                        {evalRuns.map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.is_preview ? "候选试算" : "线上评测"} · {new Date(r.created_at).toLocaleString("zh-CN")} · {r.passed_scenarios}/{r.total_scenarios}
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
                          title: "评测诊断与修复",
                          prompt: `诊断评测记录 ${selectedRun.id} 中未通过的场景，并提交修复提案。`,
                          context: { eval_run_id: selectedRun.id },
                        });
                        onBanner(`已派发诊断任务 ${task.id.slice(0, 8)}，可在「平台设置 → 助手与运行端」查看进度。`);
                      } catch (e) {
                        onBanner(String(e));
                      } finally {
                        setBusy(false);
                      }
                    }}>
                      <Cpu size={14} /> 请助手诊断
                    </button>
                  ) : published && <button className="btn" onClick={onDesk}>去决策台提问</button>}
                </div>
              )}
              {selectedRun && (
                <div className="card">
                  <div className="card-header">
                    <div>
                      <h2 className="card-title">
                        {selectedRun.is_preview ? "候选试算" : "线上评测"} · 场景与断言明细
                        <span
                          className="tabular"
                          style={{ fontWeight: 400, fontSize: 12.5, color: "var(--ink-muted)", marginLeft: 8 }}
                        >
                          {new Date(selectedRun.created_at).toLocaleString()}
                        </span>
                      </h2>
                      <p className="card-desc">
                        共耗时 {selectedRun.results.reduce((total, r) => total + (r.latency_ms || 0), 0)} ms
                        {selectedRun.delta_score != null && ` · 较基线变化 ${(selectedRun.delta_score * 100).toFixed(1)} 个百分点`}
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
                      {selectedRun.passed_scenarios} / {selectedRun.total_scenarios} 通过（
                      {selectedRun.total_scenarios === 0 ? "无场景" : `${Math.round(selectedRun.score * 100)}%`}）
                    </span>
                  </div>

                  {selectedRun.results.length === 0 ? (
                    <div style={{ padding: "20px 8px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                      这次评测没有可执行的场景。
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
                              {EVAL_ROUTE_LABEL[item.tier_used] || item.tier_used}
                            </span>
                            {item.execution_mode && (
                              <span className="tag">
                                <Database size={11} strokeWidth={1.5} />
                                {EVAL_ENGINE_LABEL[item.execution_mode] || item.execution_mode}
                                {item.data_source_name ? ` · ${item.data_source_name}` : ""}
                              </span>
                            )}
                            <span className="tag mono tabular">{item.latency_ms ?? 0} ms</span>
                            {typeof item.row_count === "number" && item.row_count > 0 && (
                              <span className="tag mono tabular">{item.row_count} 行</span>
                            )}
                          </div>

                          {item.sql && (
                            <details>
                              <summary>查看执行 SQL</summary>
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
                                  [{ASSERTION_TYPE_LABEL[a.type] || a.type}]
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
                    复用你本机已有的 Claude Code、Codex、Antigravity 或 Cursor 执行本体挖掘、漂移修复与评测诊断；请在专用目录启动，模型提供方可能接收任务上下文和查询结果
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexShrink: 0 }}>
                  <span className={`tag ${onlineRuntimes.length > 0 ? "tag-positive" : ""}`}>
                    <span
                      className={`status-dot ${onlineRuntimes.length > 0 ? "positive" : "neutral"}`}
                    />
                    {onlineRuntimes.length > 0
                      ? `${onlineRuntimes.length} 个本机 Agent 在线`
                      : "未挂载本机 Agent"}
                  </span>
                  <button
                    className="btn btn-sm"
                    disabled={busy}
                    onClick={() => void loadGovernance()}
                    title="刷新状态"
                  >
                    <RefreshCw size={13} strokeWidth={1.5} /> 刷新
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
                      已挂载的本机 Agent Runtime（{runtimes.length}）
                    </div>
                    <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                      本机运行 <code className="mono">ontopulse daemon start</code> 后会自动扫描并注册可用 CLI，通过短时效任务令牌安全认领工作空间任务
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
                    尚未检测到在线的本机 Agent Runtime。请先在下方生成专用密钥并按提示连接。
                  </div>
                ) : (
                  <table className="table-clean">
                    <thead>
                      <tr>
                        <th>Runtime</th>
                        <th>主机与版本</th>
                        <th style={{ width: 100 }}>状态</th>
                        <th style={{ width: 156 }}>最近心跳</th>
                        <th style={{ width: 210, textAlign: "right" }}>快速派发</th>
                      </tr>
                    </thead>
                    <tbody>
                      {runtimes.map((rt) => {
                        const st = RUNTIME_STATUS_META[rt.status] || {
                          label: rt.status,
                          dot: "neutral",
                          cls: "",
                        };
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
                                ? new Date(rt.last_heartbeat_at).toLocaleString()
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
                                        title: "多源本体与指标挖掘",
                                        prompt: `${slugHint}扫描当前工作空间已接入数据源，提炼业务对象、关系、敏感字段与指标口径并提交提案至「变更评审」。`,
                                        context: primaryDomain
                                          ? { ontology_slug: primaryDomain.slug }
                                          : {},
                                      });
                                      setSelectedTaskId(task.id);
                                      await loadGovernance();
                                      onBanner(`已向 ${rt.display_name} 派发本体挖掘任务。`);
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  派发挖掘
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
                                        title: "回归评测诊断与修复",
                                        prompt: `${slugHint}执行回归评测并针对失败场景生成最小修复提案。`,
                                        context: primaryDomain
                                          ? { ontology_slug: primaryDomain.slug }
                                          : {},
                                      });
                                      setSelectedTaskId(task.id);
                                      await loadGovernance();
                                      onBanner(`已向 ${rt.display_name} 派发评测诊断任务。`);
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  派发评测
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  title="移除 Runtime"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      await api.deleteRuntime(namespaceSlug, rt.id);
                                      await loadGovernance();
                                      onBanner(`已移除 Runtime「${rt.display_name}」。`);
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
                    <h2 className="card-title">快速挂载本机 Coding Agent</h2>
                    <p className="card-desc">
                      在专用工作目录执行第一行，按提示输入运行端密钥，再执行第二行。请勿把密钥写入命令历史。
                    </p>
                  </div>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      void navigator.clipboard.writeText(daemonSetupSnippet);
                      onBanner("已复制本机挂载命令。");
                    }}
                  >
                    <Copy size={13} strokeWidth={1.5} /> 一键复制
                  </button>
                </div>
                <button className="btn btn-secondary" disabled={busy||!!daemonKey} onClick={async()=>{
                  try {
                    const result=await api.createGrant(namespaceSlug,{role:"runtime",name:"运行端-"+Date.now(),table_allowlist:[],column_denylist:[],doc_acl_tags:[]});
                    setDaemonKey(String(result.api_key));
                  }catch(e){onBanner(String(e))}
                }}>生成运行端密钥</button>
                {daemonKey&&<button className="btn" onClick={async()=>{await navigator.clipboard.writeText(daemonKey);setDaemonKey("");onBanner("已复制，请在终端密钥提示处粘贴。")}}>复制一次并隐藏</button>}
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
                  <span>安装便携式 Skill：</span>
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    onto-consume
                  </span>
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    onto-mine
                  </span>
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    onto-eval
                  </span>
                  <span>（也可跳过守护进程，直接在本地对话中让 Agent 调用 ontopulse CLI 提交提案）</span>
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
                      任务队列与执行日志（{agentTasks.length}）
                    </div>
                    <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                      派发后的任务会由本机在线守护进程自动认领执行，产物以增量提案形式进入「变更评审」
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
                            title: "多源本体与指标挖掘",
                            prompt: `${slugHint}扫描工作空间数据源，挖掘业务对象、关系、敏感字段与指标口径并提交提案。`,
                            context: primaryDomain ? { ontology_slug: primaryDomain.slug } : {},
                          });
                          setSelectedTaskId(task.id);
                          await loadGovernance();
                          onBanner("已创建本体挖掘任务，等待本机 Agent 守护进程认领。");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Plus size={13} strokeWidth={1.5} /> 派发本体挖掘任务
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
                            title: "回归评测诊断与修复",
                            prompt: `${slugHint}运行回归评测并针对失败场景输出最小修复提案。`,
                            context: primaryDomain ? { ontology_slug: primaryDomain.slug } : {},
                          });
                          setSelectedTaskId(task.id);
                          await loadGovernance();
                          onBanner("已创建评测诊断任务，等待本机 Agent 守护进程认领。");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Play size={13} strokeWidth={1.5} /> 派发评测诊断任务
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
                    暂无派发任务。点击右上角按钮即可将本体挖掘或评测诊断任务放入队列，由本机 Agent Runtime 认领执行。
                  </div>
                ) : (
                  <>
                    <table className="table-clean">
                      <thead>
                        <tr>
                          <th style={{ width: 130 }}>任务类型</th>
                          <th>摘要 / 指令</th>
                          <th style={{ width: 92 }}>状态</th>
                          <th style={{ width: 156 }}>创建时间</th>
                        </tr>
                      </thead>
                      <tbody>
                        {agentTasks.map((t) => {
                          const st = TASK_STATUS_META[t.status] || { label: t.status, cls: "" };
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
                                {TASK_TYPE_LABEL[t.task_type] || t.task_type}
                              </td>
                              <td style={{ color: "var(--ink-secondary)", fontSize: 12.5 }}>
                                {t.result_summary || t.title || t.prompt || "-"}
                              </td>
                              <td>
                                <span className={`tag ${st.cls}`}>{st.label}</span>
                              </td>
                              <td className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                                {t.created_at ? new Date(t.created_at).toLocaleString() : "-"}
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
                          执行日志（任务 {selectedTask.id.slice(0, 8)}）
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
                  <span>高级选项：内置直连大模型 API 配置（可选，未挂载本机 Agent 时用于服务端直连）</span>
                  <span className={`tag ${llmConfigured ? "tag-positive" : ""}`} style={{ marginLeft: 8 }}>
                    <span className={`status-dot ${llmConfigured ? "positive" : "neutral"}`} />
                    {llmConfigured ? "已配置直连通道" : "离线确定性引擎"}
                  </span>
                </summary>
                <div style={{ display: "grid", gap: 14, marginTop: 14 }}>
                  <div className="field">
                    <label className="field-label">API Base URL</label>
                    <input
                      className="input mono"
                      placeholder="https://api.openai.com/v1 或 http://host.docker.internal:11434/v1"
                      value={llmBaseUrl}
                      onChange={(e) => setLlmBaseUrl(e.target.value)}
                    />
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">对话模型 (Chat Model)</label>
                      <input
                        className="input mono"
                        placeholder="gpt-4o / qwen2.5:14b"
                        value={llmModel}
                        onChange={(e) => setLlmModel(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">向量模型 (Embedding Model)</label>
                      <input
                        className="input mono"
                        placeholder="text-embedding-3-small"
                        value={embModel}
                        onChange={(e) => setEmbModel(e.target.value)}
                      />
                    </div>
                  </div>

                  <div className="field" style={{ maxWidth: 420 }}>
                    <label className="field-label">API Key（留空保持现有密钥不变）</label>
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
                          onBanner("模型配置已热生效。");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      保存配置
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
                      <PlugZap size={15} strokeWidth={1.5} /> 测试连通性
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
