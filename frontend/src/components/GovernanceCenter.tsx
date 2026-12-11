import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Copy,
  Database,
  KeyRound,
  Play,
  PlugZap,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import type { EvalRun, EvalScenario, OntologyInfo, W3CExport } from "../types";

export type GovernanceSection = "ontologies" | "metrics" | "serving" | "eval" | "settings";

const EVAL_ROUTE_LABEL: Record<string, string> = {
  tier1_governed_metric: "治理指标直算",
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
  namespaceSlug: string;
  ontologies: OntologyInfo[];
  evalRuns: EvalRun[];
  onRefresh: () => Promise<void>;
  onBanner: (msg: string) => void;
}

export function GovernanceCenter({
  section,
  namespaceSlug,
  ontologies,
  evalRuns,
  onRefresh,
  onBanner,
}: Props) {
  const [busy, setBusy] = useState(false);

  // LLM Settings state
  const [llmBaseUrl, setLlmBaseUrl] = useState("https://api.openai.com/v1");
  const [llmModel, setLlmModel] = useState("gpt-4o");
  const [embModel, setEmbModel] = useState("text-embedding-3-small");
  const [llmKey, setLlmKey] = useState("");
  const [llmConfigured, setLlmConfigured] = useState(false);
  const [llmTestMsg, setLlmTestMsg] = useState<{ ok: boolean; text: string } | null>(null);

  // Metrics & Grants state
  const [metrics, setMetrics] = useState<Array<Record<string, unknown>>>([]);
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
  const [clientTab, setClientTab] = useState<"claude" | "cursor" | "generic" | "curl">("claude");
  const [mcpTestRes, setMcpTestRes] = useState<{
    ok: boolean;
    tools: Array<{ name: string; description: string }>;
    error?: string;
  } | null>(null);

  // Eval Scenarios & Selected Run state
  const [evalScenarios, setEvalScenarios] = useState<EvalScenario[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [showNewScenarioForm, setShowNewScenarioForm] = useState(false);
  const [scName, setScName] = useState("");
  const [scQuestion, setScQuestion] = useState("");
  const [scExpectedTier, setScExpectedTier] = useState("");
  const [scAssertType, setScAssertType] = useState("has_data");
  const [scAssertVal, setScAssertVal] = useState("true");

  // W3C Export & BYOO Import
  const [w3cExport, setW3CExport] = useState<W3CExport | null>(null);
  const [byooSlug, setByooSlug] = useState("");
  const [byooName, setByooName] = useState("");
  const [byooTurtle, setByooTurtle] = useState("");

  const loadGovernance = useCallback(async () => {
    const [llmCfg, mList, gList, scList, lgRes] = await Promise.all([
      api.getLlmSettings(),
      api.listMetrics(namespaceSlug),
      api.listGrants(namespaceSlug),
      api.listEvalScenarios(namespaceSlug),
      api.getLivingGraph(namespaceSlug).catch(() => null),
    ]);
    setLlmBaseUrl(String(llmCfg.llm_base_url || ""));
    setLlmModel(String(llmCfg.llm_model || ""));
    setEmbModel(String(llmCfg.embedding_model || ""));
    setLlmConfigured(Boolean(llmCfg.is_configured));
    setMetrics(mList);
    setGrants(gList);
    setEvalScenarios(scList);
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
  }, [namespaceSlug]);

  useEffect(() => {
    setLatestApiKey("");
    setMcpTestRes(null);
    setSelectedTables([]);
    void loadGovernance();
  }, [loadGovernance, namespaceSlug]);

  useEffect(() => {
    if (evalRuns.length === 0) {
      setSelectedRunId(null);
      return;
    }
    if (!selectedRunId || !evalRuns.some((r) => r.id === selectedRunId)) {
      setSelectedRunId(evalRuns[0].id);
    }
  }, [evalRuns, selectedRunId]);

  const scopedMcpUrl = `${window.location.origin}/api/v1/namespaces/${namespaceSlug}/mcp`;
  const effectiveKey = latestApiKey || "<可选：填入下方生成的 X-Grant-Key>";
  const hasRealKey = Boolean(latestApiKey);

  const clientSnippets: Record<"claude" | "cursor" | "generic" | "curl", { title: string; hint: string; code: string }> = {
    claude: {
      title: "Claude Code CLI 一行命令接入",
      hint: "在终端执行即可挂载当前工作空间（已预绑定工作空间，无需在 Prompt 中重复传参）",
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
      title: "直接通过 REST API 问答（无需 MCP 客户端）",
      hint: "任意业务系统或自研脚本可直接调用统一语义检索接口",
      code: `curl -X POST "${window.location.origin}/api/v1/namespaces/${namespaceSlug}/retrieve/ask" \\\n  -H "Content-Type: application/json" \\\n${
        hasRealKey ? `  -H "X-Grant-Key: ${latestApiKey}" \\\n` : ""
      }  -d '{"question": "查询当前核心业务指标"}'`,
    },
  };

  return (
    <div className="page-scroll">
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
                          publish_immediately: true,
                        });
                        setByooSlug("");
                        setByooName("");
                        setByooTurtle("");
                        await onRefresh();
                        onBanner(`BYOO 导入成功：共导入 ${String(res.classes_imported)} 个类。`);
                      } catch (e) {
                        onBanner(`BYOO 导入失败：${String(e)}`);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Upload size={15} strokeWidth={1.5} /> 导入并发布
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
                          onBanner("指标已通过校验并发布。");
                        } catch (e) {
                          onBanner(`指标创建失败：${String(e)}`);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <Plus size={15} strokeWidth={1.5} /> 发布指标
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
          </>
        )}

        {/* ============================================================
            3. MCP 与授权 (MCP Integration + Grants + Optional Webhook)
            ============================================================ */}
        {section === "serving" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">Agent 接入</h1>
                <p className="page-subtitle">
                  通过工作空间专属 MCP 地址，让 Claude Code、Cursor、Dify 或自研 Agent 零配置调用已发布的指标、本体与受保护只读 SQL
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
                      ["claude", "Claude Code"],
                      ["cursor", "Cursor"],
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
                <span>内置 5 个 MCP 工具：</span>
                {[
                  ["onto_retrieve", "统一问数与检索"],
                  ["onto_search", "查业务对象"],
                  ["onto_traverse", "查关联路径"],
                  ["onto_execute_sql", "只读联邦 SQL"],
                  ["onto_report_trace", "上报纠偏反馈"],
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
            4. 质量评测 (Eval Gate & Trace Feedback Loop)
            ============================================================ */}
        {section === "eval" && (() => {
          const selectedRun =
            evalRuns.find((r) => r.id === selectedRunId) || evalRuns[0] || null;
          return (
            <>
              <div className="page-header">
                <div>
                  <h1 className="page-title">质量评测与反馈自学习</h1>
                  <p className="page-subtitle">
                    针对已发布本体与物理数据源执行真实端到端检索测试，逐条核验路由、SQL 返回与断言结果
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, flexShrink: 0 }}>
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        const res = await api.mineTraces(namespaceSlug);
                        onBanner(
                          `Trace 反馈挖掘完成：分析 ${String(res.analyzed_traces ?? 0)} 条，生成 ${String(
                            res.proposals_created ?? 0
                          )} 条提案。`
                        );
                        await onRefresh();
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    挖掘 Trace 反馈
                  </button>
                  <button
                    className="btn btn-primary"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        const run = await api.runEvaluation(namespaceSlug);
                        await Promise.all([onRefresh(), loadGovernance()]);
                        setSelectedRunId(run.id);
                        if (run.total_scenarios === 0) {
                          onBanner("当前工作空间尚无已发布的本体或指标，无法生成可执行评测场景。");
                        } else {
                          onBanner(
                            `回归评测完成：共真实执行 ${run.total_scenarios} 个场景，通过 ${run.passed_scenarios} 个（${Math.round(
                              run.score * 100
                            )}%）。`
                          );
                        }
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Play size={14} strokeWidth={1.5} /> {busy ? "评测执行中..." : "运行回归评测"}
                  </button>
                </div>
              </div>

              {/* Card 1: Eval Scenario Suite */}
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">评测场景集（{evalScenarios.length}）</h2>
                    <p className="card-desc">
                      每条场景会真实触发一次检索请求并检验路由、返回数据与引用锚点；首次运行时若为空将自动基于当前已发布本体派生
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
                          <option value="has_data">返回非空数据</option>
                          <option value="contains">回答包含关键词</option>
                          <option value="cites_anchor">引用指定锚点</option>
                          <option value="not_contains">回答不包含词</option>
                        </select>
                      </div>
                      <div className="field">
                        <label className="field-label">断言目标值</label>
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
                            await api.createEvalScenario(namespaceSlug, {
                              name: scName.trim(),
                              question: scQuestion.trim(),
                              expected_tier: scExpectedTier || null,
                              assertions:
                                scAssertType === "has_data" || scAssertVal.trim()
                                  ? [{ type: scAssertType, value: scAssertVal.trim() || "true" }]
                                  : [],
                            });
                            setScName("");
                            setScQuestion("");
                            setScExpectedTier("");
                            setScAssertType("has_data");
                            setScAssertVal("true");
                            setShowNewScenarioForm(false);
                            await loadGovernance();
                            onBanner("评测场景已保存。");
                          } finally {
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
                    尚未配置评测场景。点击「自动生成场景」或直接点击右上角「运行回归评测」，系统将基于当前已发布指标、映射表与关系自动创建真实用例。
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
                                    {a.type !== "has_data" && a.value ? `: ${a.value}` : ""}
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

              {/* Card 2: Selected Run Per-Scenario Proof */}
              {selectedRun && (
                <div className="card">
                  <div className="card-header">
                    <div>
                      <h2 className="card-title">
                        逐场景执行与断言明细
                        <span
                          className="tabular"
                          style={{ fontWeight: 400, fontSize: 12.5, color: "var(--ink-muted)", marginLeft: 8 }}
                        >
                          {new Date(selectedRun.created_at).toLocaleString()}
                        </span>
                      </h2>
                      <p className="card-desc">
                        每条记录均来自该次回归评测的真实接口返回、实际执行 SQL 与断言校验结果
                      </p>
                    </div>
                    <span
                      className={`tag mono tabular ${
                        selectedRun.total_scenarios === 0
                          ? "tag-warning"
                          : selectedRun.score >= 0.8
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
                      该次运行未包含可执行场景（旧记录或尚未发布本体）。点击「运行回归评测」即可重新生成并真实执行。
                    </div>
                  ) : (
                    <div className="eval-detail-list">
                      {selectedRun.results.map((item, idx) => (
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
                            <pre className="code-block" style={{ marginTop: 8, marginBottom: 8, fontSize: 12 }}>
                              {item.sql}
                            </pre>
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

              {/* Card 3: Historical Runs */}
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
                  <span style={{ fontWeight: 500, fontSize: 14 }}>历史回归记录</span>
                  <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    点击任意一行可切换查看该次逐场景明细
                  </span>
                </div>
                {evalRuns.length === 0 ? (
                  <div style={{ padding: "32px 24px", textAlign: "center", color: "var(--ink-muted)" }}>
                    暂无评测记录，点击右上角「运行回归评测」建立基线。
                  </div>
                ) : (
                  <table className="table-clean">
                    <thead>
                      <tr>
                        <th>运行时间</th>
                        <th>通过场景</th>
                        <th>总耗时</th>
                        <th>得分</th>
                        <th>较基线变化</th>
                      </tr>
                    </thead>
                    <tbody>
                      {evalRuns.map((r) => {
                        const totalMs = (r.results || []).reduce(
                          (acc, it) => acc + (Number(it.latency_ms) || 0),
                          0
                        );
                        const isSelected = selectedRun?.id === r.id;
                        return (
                          <tr
                            key={r.id}
                            onClick={() => setSelectedRunId(r.id)}
                            style={{
                              cursor: "pointer",
                              background: isSelected ? "var(--accent-soft)" : undefined,
                            }}
                          >
                            <td className="tabular" style={{ color: "var(--ink-secondary)" }}>
                              {new Date(r.created_at).toLocaleString()}
                            </td>
                            <td className="mono tabular">
                              {r.passed_scenarios} / {r.total_scenarios}
                            </td>
                            <td className="mono tabular" style={{ color: "var(--ink-secondary)" }}>
                              {totalMs} ms
                            </td>
                            <td>
                              {r.total_scenarios === 0 ? (
                                <span className="tag tag-warning">0 场景</span>
                              ) : (
                                <span
                                  className={`tag mono tabular ${
                                    r.score >= 0.8
                                      ? "tag-positive"
                                      : r.score >= 0.5
                                      ? "tag-warning"
                                      : "tag-negative"
                                  }`}
                                >
                                  {Math.round(r.score * 100)}%
                                </span>
                              )}
                            </td>
                            <td className="mono tabular" style={{ color: "var(--ink-secondary)" }}>
                              {r.delta_score === null
                                ? "基线"
                                : `${r.delta_score >= 0 ? "+" : ""}${Math.round(r.delta_score * 100)}%`}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                )}
              </div>
            </>
          );
        })()}

        {/* ============================================================
            5. 系统设置 (LLM & Embedding Engine Hot Config)
            ============================================================ */}
        {section === "settings" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">系统设置</h1>
                <p className="page-subtitle">
                  大模型与向量引擎配置（兼容 OpenAI 协议，支持 Ollama、vLLM、DeepSeek、OpenAI，修改后热生效）
                </p>
              </div>
              <span className={`tag ${llmConfigured ? "tag-positive" : ""}`}>
                <span className={`status-dot ${llmConfigured ? "positive" : "neutral"}`} />
                {llmConfigured ? "已激活模型通道" : "离线确定性模式"}
              </span>
            </div>

            <div className="card">
              <div style={{ display: "grid", gap: 16 }}>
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
                      background: llmTestMsg.ok ? "var(--sem-positive-bg)" : "var(--sem-negative-bg)",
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
            </div>
          </>
        )}
      </div>
    </div>
  );
}
