import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  CheckCircle2,
  Copy,
  Cpu,
  FileCode2,
  KeyRound,
  Play,
  PlugZap,
  Plus,
  Upload,
} from "lucide-react";
import { api } from "../api";
import type { EvalRun, OntologyInfo, W3CExport } from "../types";

interface Props {
  namespaceSlug: string;
  ontologies: OntologyInfo[];
  evalRuns: EvalRun[];
  onRefresh: () => Promise<void>;
  onBanner: (msg: string) => void;
}

type SectionKey = "llm" | "mcp" | "metrics" | "w3c" | "eval";

const NAV_ITEMS: Array<{ key: SectionKey; label: string; icon: typeof Cpu }> = [
  { key: "llm", label: "模型与向量", icon: Cpu },
  { key: "mcp", label: "MCP 接入与授权", icon: KeyRound },
  { key: "metrics", label: "Tier 1 治理指标", icon: BarChart3 },
  { key: "w3c", label: "W3C 标准导入导出", icon: FileCode2 },
  { key: "eval", label: "反馈与回归评测", icon: Activity },
];

export function GovernanceCenter({
  namespaceSlug,
  ontologies,
  evalRuns,
  onRefresh,
  onBanner,
}: Props) {
  const [section, setSection] = useState<SectionKey>("llm");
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
  const [mName, setMName] = useState("");
  const [mSynonyms, setMSynonyms] = useState("");
  const [mSql, setMSql] = useState("");
  const [mUnit, setMUnit] = useState("CNY");

  const [grants, setGrants] = useState<Array<Record<string, unknown>>>([]);
  const [gName, setGName] = useState("");
  const [gTables, setGTables] = useState("");
  const [gDenyCols, setGDenyCols] = useState("");
  const [latestApiKey, setLatestApiKey] = useState("");

  // W3C Export & BYOO Import
  const [w3cExport, setW3CExport] = useState<W3CExport | null>(null);
  const [byooSlug, setByooSlug] = useState("");
  const [byooName, setByooName] = useState("");
  const [byooTurtle, setByooTurtle] = useState("");

  const loadGovernance = useCallback(async () => {
    const [llmCfg, mList, gList] = await Promise.all([
      api.getLlmSettings(),
      api.listMetrics(namespaceSlug),
      api.listGrants(namespaceSlug),
    ]);
    setLlmBaseUrl(String(llmCfg.llm_base_url || ""));
    setLlmModel(String(llmCfg.llm_model || ""));
    setEmbModel(String(llmCfg.embedding_model || ""));
    setLlmConfigured(Boolean(llmCfg.is_configured));
    setMetrics(mList);
    setGrants(gList);
  }, [namespaceSlug]);

  useEffect(() => {
    void loadGovernance();
  }, [loadGovernance]);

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
      <div className="settings-shell">
        {/* Left Sticky Settings Navigation */}
        <aside className="settings-nav" aria-label="治理与设置导航">
          <div className="settings-nav-label">治理与系统设置</div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.key}
                type="button"
                className={`settings-nav-item ${section === item.key ? "active" : ""}`}
                onClick={() => setSection(item.key)}
              >
                <Icon size={16} strokeWidth={1.5} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </aside>

        {/* Right Focused Content Column (max-width: 780px) */}
        <div className="settings-content">
          {section === "llm" && (
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">大模型与向量引擎</h2>
                  <p className="card-desc">
                    兼容 OpenAI 协议，支持 Ollama、vLLM、DeepSeek、OpenAI 等，修改后热生效无需重启容器
                  </p>
                </div>
                <span className={`tag ${llmConfigured ? "tag-positive" : ""}`}>
                  <span className={`status-dot ${llmConfigured ? "positive" : "neutral"}`} />
                  {llmConfigured ? "已激活" : "离线确定性模式"}
                </span>
              </div>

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

                <div className="field" style={{ maxWidth: 380 }}>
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
          )}

          {section === "mcp" && (
            <>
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
                    <h2 className="card-title">Webhook 即时增量触发（可选）</h2>
                    <p className="card-desc">
                      系统已按数据源类型默认开启定时自动增量巡检，无需配置 Webhook；如需 Git Push 或 CI 发版秒级触发，可按需填入下方单一地址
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

              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">访问凭证与 SQL 防火墙授权 (Grant Profiles)</h2>
                    <p className="card-desc">
                      为不同消费 Agent 签发细粒度 X-Grant-Key，按表白名单与敏感列黑名单自动拦截越权查询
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
            </>
          )}

          {section === "metrics" && (
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Tier 1 治理指标库</h2>
                  <p className="card-desc">预编译只读 SQL 指标，MCP 查询命中同义词时 0-LLM 毫秒级确定性直出</p>
                </div>
                <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                  共 {metrics.length} 项
                </span>
              </div>

              <div
                style={{
                  display: "grid",
                  gap: 12,
                  paddingBottom: 20,
                  marginBottom: 20,
                  borderBottom: "1px solid var(--border-hairline)",
                }}
              >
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
                      placeholder="CNY"
                      value={mUnit}
                      onChange={(e) => setMUnit(e.target.value)}
                    />
                  </div>
                </div>

                <div className="field">
                  <label className="field-label">只读 SQL 表达式（自动经过 AST 防火墙校验）</label>
                  <textarea
                    className="textarea mono"
                    rows={2}
                    placeholder="SELECT COUNT(*) AS active_orders FROM t_ord_main WHERE is_deleted = 0"
                    value={mSql}
                    onChange={(e) => setMSql(e.target.value)}
                  />
                </div>

                <div>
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
                          description: `Governed metric ${mName.trim()}`,
                          sql_expression: mSql.trim(),
                          unit: mUnit,
                        });
                        setMName("");
                        setMSynonyms("");
                        setMSql("");
                        await loadGovernance();
                        onBanner("治理指标已通过 SQL AST 校验并发布。");
                      } catch (e) {
                        onBanner(`指标创建失败：${String(e)}`);
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Plus size={15} strokeWidth={1.5} /> 发布指标
                  </button>
                </div>
              </div>

              {metrics.length === 0 ? (
                <p style={{ fontSize: 13, color: "var(--ink-muted)", margin: 0 }}>暂无已发布的治理指标。</p>
              ) : (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>同义词</th>
                      <th>只读 SQL</th>
                      <th style={{ width: 72 }}>单位</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.map((m) => (
                      <tr key={String(m.id)}>
                        <td className="mono" style={{ fontWeight: 500 }}>
                          {String(m.name)}
                        </td>
                        <td style={{ color: "var(--ink-secondary)" }}>
                          {((m.synonyms as string[]) || []).join("、") || "-"}
                        </td>
                        <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {String(m.sql_expression)}
                        </td>
                        <td className="mono">{String(m.unit || "-")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {section === "w3c" && (
            <>
              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">W3C 本体标准导出 (OWL 2 / R2RML / SHACL)</h2>
                    <p className="card-desc">使用 Rust pyoxigraph 校验语法合规性，无损导出标准 Turtle</p>
                  </div>
                </div>

                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>Slug</th>
                      <th>名称</th>
                      <th>类型</th>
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
                            导出 Turtle
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                {w3cExport && (
                  <div style={{ marginTop: 16, paddingTop: 16, borderTop: "1px solid var(--border-hairline)" }}>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        marginBottom: 10,
                        fontSize: 13,
                        color: w3cExport.validation.valid ? "var(--sem-positive)" : "var(--sem-negative)",
                      }}
                    >
                      <CheckCircle2 size={15} strokeWidth={1.5} />
                      <span>
                        pyoxigraph 严格校验：{w3cExport.validation.valid ? "通过" : "存在语法或模型问题"}
                      </span>
                    </div>
                    <pre className="code-block">{w3cExport.owl_turtle}</pre>
                    {w3cExport.r2rml_turtle.includes("TriplesMap") && (
                      <pre className="code-block" style={{ marginTop: 10 }}>
                        {w3cExport.r2rml_turtle}
                      </pre>
                    )}
                  </div>
                )}
              </div>

              <div className="card">
                <div className="card-header">
                  <div>
                    <h2 className="card-title">导入自有本体 (BYOO OWL / Turtle)</h2>
                    <p className="card-desc">直接导入行业标准本体（如 FIBO、Schema.org 或企业既有 Turtle）</p>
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

          {section === "eval" && (
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">断言式回归评测与 Trace 自学习</h2>
                  <p className="card-desc">
                    从 Agent 纠偏轨迹自动生成二期修订草稿，并在发布前对照基线监测质量回归
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    className="btn btn-sm"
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
                    className="btn btn-primary btn-sm"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        await api.runEvaluation(namespaceSlug);
                        await onRefresh();
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Play size={14} strokeWidth={1.5} /> 运行评测
                  </button>
                </div>
              </div>

              {evalRuns.length === 0 ? (
                <p style={{ fontSize: 13, color: "var(--ink-muted)", margin: 0 }}>
                  暂无评测记录，点击右上角「运行评测」建立基线。
                </p>
              ) : (
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th>运行时间</th>
                      <th>通过场景</th>
                      <th>得分</th>
                      <th>较基线变化</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evalRuns.map((r) => (
                      <tr key={r.id}>
                        <td className="tabular" style={{ color: "var(--ink-secondary)" }}>
                          {new Date(r.created_at).toLocaleString()}
                        </td>
                        <td className="mono tabular">
                          {r.passed_scenarios} / {r.total_scenarios}
                        </td>
                        <td>
                          <span
                            className={`tag mono tabular ${
                              r.score >= 0.8 ? "tag-positive" : r.score >= 0.5 ? "tag-warning" : "tag-negative"
                            }`}
                          >
                            {Math.round(r.score * 100)}%
                          </span>
                        </td>
                        <td className="mono tabular" style={{ color: "var(--ink-secondary)" }}>
                          {r.delta_score === null
                            ? "基线"
                            : `${r.delta_score >= 0 ? "+" : ""}${Math.round(r.delta_score * 100)}%`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
