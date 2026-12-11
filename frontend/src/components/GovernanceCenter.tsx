import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Copy,
  Database,
  KeyRound,
  Play,
  PlugZap,
  Plus,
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
  const [gTables, setGTables] = useState("");
  const [gDenyCols, setGDenyCols] = useState("");
  const [latestApiKey, setLatestApiKey] = useState("");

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
    const [llmCfg, mList, gList, scList] = await Promise.all([
      api.getLlmSettings(),
      api.listMetrics(namespaceSlug),
      api.listGrants(namespaceSlug),
      api.listEvalScenarios(namespaceSlug),
    ]);
    setLlmBaseUrl(String(llmCfg.llm_base_url || ""));
    setLlmModel(String(llmCfg.llm_model || ""));
    setEmbModel(String(llmCfg.embedding_model || ""));
    setLlmConfigured(Boolean(llmCfg.is_configured));
    setMetrics(mList);
    setGrants(gList);
    setEvalScenarios(scList);
  }, [namespaceSlug]);

  useEffect(() => {
    void loadGovernance();
  }, [loadGovernance]);

  useEffect(() => {
    if (evalRuns.length === 0) {
      setSelectedRunId(null);
      return;
    }
    if (!selectedRunId || !evalRuns.some((r) => r.id === selectedRunId)) {
      setSelectedRunId(evalRuns[0].id);
    }
  }, [evalRuns, selectedRunId]);

  const mcpSnippet = JSON.stringify(
    {
      mcpServers: {
        "onto-pulse": {
          url: `${window.location.origin}/api/v1/mcp`,
          transport: "http-jsonrpc",
          defaultNamespace: namespaceSlug,
        },
      },
    },
    null,
    2
  );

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
                <h1 className="page-title">MCP 与授权</h1>
                <p className="page-subtitle">
                  对外暴露标准 MCP 工具集，通过 Grant Profile 按表白名单与敏感列黑名单管控下游 AI Agent 访问边界
                </p>
              </div>
            </div>

            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">MCP 客户端接入配置</h2>
                  <p className="card-desc">复制下方配置到 Claude Code、Cursor 或自研 Agent 的 MCP 设置中</p>
                </div>
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    void navigator.clipboard.writeText(mcpSnippet);
                    onBanner("已复制 MCP 接入配置到剪贴板。");
                  }}
                >
                  <Copy size={14} strokeWidth={1.5} /> 复制 JSON
                </button>
              </div>
              <pre className="code-block">{mcpSnippet}</pre>
            </div>

            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">访问凭证与 SQL 防火墙授权 (Grant Profiles)</h2>
                  <p className="card-desc">
                    为不同消费 Agent 签发细粒度 X-Grant-Key，自动拦截未授权表及敏感 PII 列读取
                  </p>
                </div>
                <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                  已签发 {grants.length} 个
                </span>
              </div>

              <div style={{ display: "grid", gap: 12, marginBottom: 16 }}>
                <div className="field">
                  <label className="field-label">凭证名称</label>
                  <input
                    className="input"
                    placeholder="例如 finance-analyst"
                    value={gName}
                    onChange={(e) => setGName(e.target.value)}
                  />
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  <div className="field">
                    <label className="field-label">允许访问的表白名单（逗号分隔，留空不限）</label>
                    <input
                      className="input mono"
                      placeholder="t_ord_main, t_ord_sub"
                      value={gTables}
                      onChange={(e) => setGTables(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">禁止读取的敏感列黑名单（逗号分隔）</label>
                    <input
                      className="input mono"
                      placeholder="phone, owner_email"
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
                          table_allowlist: gTables
                            .split(",")
                            .map((s) => s.trim())
                            .filter(Boolean),
                          column_denylist: gDenyCols
                            .split(",")
                            .map((s) => s.trim())
                            .filter(Boolean),
                          doc_acl_tags: [],
                        });
                        setLatestApiKey(String(res.api_key || ""));
                        setGName("");
                        setGTables("");
                        setGDenyCols("");
                        await loadGovernance();
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <KeyRound size={15} strokeWidth={1.5} /> 生成受限 API Key
                  </button>
                </div>
              </div>

              {latestApiKey && (
                <div
                  style={{
                    padding: "10px 12px",
                    background: "var(--sem-positive-bg)",
                    borderRadius: "var(--radius-md)",
                    fontSize: 12.5,
                    marginBottom: 16,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                  }}
                >
                  <span className="mono" style={{ color: "var(--sem-positive)" }}>
                    一次性密钥：{latestApiKey}
                  </span>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      void navigator.clipboard.writeText(latestApiKey);
                      onBanner("已复制 Grant API Key。");
                    }}
                  >
                    复制
                  </button>
                </div>
              )}

              {grants.length > 0 && (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>角色</th>
                      <th>表白名单</th>
                      <th>敏感列黑名单</th>
                    </tr>
                  </thead>
                  <tbody>
                    {grants.map((g, i) => (
                      <tr key={String(g.id || i)}>
                        <td style={{ fontWeight: 500 }}>{String(g.name)}</td>
                        <td>
                          <span className="tag">{String(g.role || "consumer")}</span>
                        </td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {((g.table_allowlist as string[]) || []).join(", ") || "全部"}
                        </td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {((g.column_denylist as string[]) || []).join(", ") || "无"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>

            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Webhook 即时增量触发（可选）</h2>
                  <p className="card-desc">
                    系统已默认开启定时自动增量巡检，无需配置 Webhook；如需 Git Push 或 CI 发版秒级触发，可按需填入下方单一地址
                  </p>
                </div>
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    const url = `${window.location.origin}/api/v1/namespaces/${namespaceSlug}/sources/webhook`;
                    void navigator.clipboard.writeText(url);
                    onBanner("已复制 Webhook 触发地址到剪贴板。");
                  }}
                >
                  <Copy size={14} strokeWidth={1.5} /> 复制地址
                </button>
              </div>
              <pre className="code-block">
                {`POST ${window.location.origin}/api/v1/namespaces/${namespaceSlug}/sources/webhook`}
              </pre>
            </div>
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
