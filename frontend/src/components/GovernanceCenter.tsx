import { useCallback, useEffect, useState } from "react";
import { Copy, KeyRound, Play, Plus, PlugZap, Upload } from "lucide-react";
import { api } from "../api";
import type { EvalRun, OntologyInfo, W3CExport } from "../types";

interface Props {
  namespaceSlug: string;
  ontologies: OntologyInfo[];
  evalRuns: EvalRun[];
  onRefresh: () => Promise<void>;
  onBanner: (msg: string) => void;
}

export function GovernanceCenter({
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
  const [llmStatus, setLlmStatus] = useState<string>("");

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
    setLlmStatus(
      llmCfg.is_configured
        ? `已激活模型通道 (${String(llmCfg.llm_model)})`
        : "未配置 API Key（当前运行在离线确定性引擎模式，可随时填写 Ollama / vLLM / DeepSeek / OpenAI）"
    );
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
      {/* 1. LLM & Embedding Hot Configuration */}
      <div className="card">
        <h2>大模型与向量引擎配置（Model-Agnostic：支持 Ollama / vLLM / DeepSeek / OpenAI）</h2>
        <div style={{ fontSize: 12.5, color: "#475569", marginBottom: 10 }}>{llmStatus}</div>
        <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr 1fr 1fr", gap: 8, marginBottom: 10 }}>
          <input className="chat-input" placeholder="Base URL (如 http://host.docker.internal:11434/v1)" value={llmBaseUrl} onChange={(e) => setLlmBaseUrl(e.target.value)} />
          <input className="chat-input" placeholder="Chat Model" value={llmModel} onChange={(e) => setLlmModel(e.target.value)} />
          <input className="chat-input" placeholder="Embedding Model" value={embModel} onChange={(e) => setEmbModel(e.target.value)} />
          <input type="password" className="chat-input" placeholder="API Key (留空不改)" value={llmKey} onChange={(e) => setLlmKey(e.target.value)} />
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            className="btn btn-primary btn-sm"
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
                onBanner("LLM 运行时配置已热生效（无需重启容器）");
              } finally {
                setBusy(false);
              }
            }}
          >
            保存配置
          </button>
          <button
            className="btn btn-sm"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                const res = await api.testLlmSettings();
                setLlmStatus((res.ok ? "✅ " : "❌ ") + res.message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <PlugZap size={13} /> 测试模型连通性
          </button>
        </div>
      </div>

      {/* 2. MCP Client Integration & Grant Profiles */}
      <div className="card">
        <h2>MCP 消费接入 & 细粒度安全授权（RBAC + SQL AST 防火墙）</h2>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1.2fr", gap: 16 }}>
          <div>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
              Claude Code / Cursor / Agent MCP 接入配置
            </div>
            <pre className="code-block" style={{ margin: 0 }}>{mcpSnippet}</pre>
            <button
              className="btn btn-sm"
              style={{ marginTop: 8 }}
              onClick={() => {
                void navigator.clipboard.writeText(mcpSnippet);
                onBanner("已复制 MCP 接入配置到剪贴板");
              }}
            >
              <Copy size={13} /> 复制配置
            </button>
          </div>

          <div>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>创建受控 Grant Profile（签发 X-Grant-Key）</div>
            <div style={{ display: "grid", gap: 6, marginBottom: 8 }}>
              <input className="chat-input" placeholder="Profile 名称 (如 finance-analyst)" value={gName} onChange={(e) => setGName(e.target.value)} />
              <input className="chat-input" placeholder="表白名单 (逗号分隔, 留空不限, 如 t_ord_main,t_ord_sub)" value={gTables} onChange={(e) => setGTables(e.target.value)} />
              <input className="chat-input" placeholder="列黑名单 (逗号分隔, 如 phone,tracking_no)" value={gDenyCols} onChange={(e) => setGDenyCols(e.target.value)} />
              <button
                className="btn btn-primary btn-sm"
                disabled={busy || !gName.trim()}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await api.createGrant(namespaceSlug, {
                      name: gName.trim(),
                      role: "consumer",
                      table_allowlist: gTables.split(",").map((s) => s.trim()).filter(Boolean),
                      column_denylist: gDenyCols.split(",").map((s) => s.trim()).filter(Boolean),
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
                <KeyRound size={13} /> 生成受限 API Key
              </button>
            </div>
            {latestApiKey && (
              <div style={{ padding: 8, background: "#ecfdf5", borderRadius: 6, fontSize: 12, fontFamily: "var(--font-mono)", marginBottom: 8 }}>
                一次性密钥（请立即保存）：<strong>{latestApiKey}</strong>
              </div>
            )}
            <div style={{ fontSize: 12, color: "#475569" }}>
              已有 {grants.length} 个 Grant Profile：{grants.map((g) => String(g.name)).join(", ") || "无"}
            </div>
          </div>
        </div>
      </div>

      {/* 3. Tier 1 Governed Metrics */}
      <div className="card">
        <h2>Tier 1 治理指标库（0-LLM 毫秒级确定性直出）</h2>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 2fr 80px auto", gap: 8, marginBottom: 12 }}>
          <input className="chat-input" placeholder="指标名 (如 active_orders)" value={mName} onChange={(e) => setMName(e.target.value)} />
          <input className="chat-input" placeholder="同义词 (逗号分隔)" value={mSynonyms} onChange={(e) => setMSynonyms(e.target.value)} />
          <input className="chat-input" placeholder="SELECT COUNT(*) FROM t_ord_main WHERE is_deleted = 0" value={mSql} onChange={(e) => setMSql(e.target.value)} />
          <input className="chat-input" placeholder="单位" value={mUnit} onChange={(e) => setMUnit(e.target.value)} />
          <button
            className="btn btn-primary btn-sm"
            disabled={busy || !mName.trim() || !mSql.trim()}
            onClick={async () => {
              setBusy(true);
              try {
                await api.createMetric(namespaceSlug, {
                  name: mName.trim(),
                  synonyms: mSynonyms.split(",").map((s) => s.trim()).filter(Boolean),
                  description: `Governed metric ${mName.trim()}`,
                  sql_expression: mSql.trim(),
                  unit: mUnit,
                });
                setMName("");
                setMSynonyms("");
                setMSql("");
                await loadGovernance();
                onBanner("治理指标已通过 SQL AST 防火墙校验并发布");
              } catch (e) {
                onBanner(`指标创建失败: ${String(e)}`);
              } finally {
                setBusy(false);
              }
            }}
          >
            <Plus size={13} /> 新增指标
          </button>
        </div>
        <table className="table-clean">
          <thead>
            <tr><th>名称</th><th>同义词</th><th>只读 SQL</th><th>单位</th></tr>
          </thead>
          <tbody>
            {metrics.map((m) => (
              <tr key={String(m.id)}>
                <td><strong>{String(m.name)}</strong></td>
                <td>{((m.synonyms as string[]) || []).join(", ")}</td>
                <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>{String(m.sql_expression)}</td>
                <td>{String(m.unit || "-")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* 4. W3C OWL 2 Export & BYOO Import */}
      <div className="card">
        <h2>W3C 本体标准导出 & BYOO Turtle 导入（OWL 2 / R2RML / SHACL）</h2>
        <table className="table-clean" style={{ marginBottom: 14 }}>
          <thead>
            <tr><th>Slug</th><th>名称</th><th>类型</th><th>状态</th><th>版本</th><th>导出</th></tr>
          </thead>
          <tbody>
            {ontologies.map((o) => (
              <tr key={o.id}>
                <td style={{ fontFamily: "var(--font-mono)" }}>{o.slug}</td>
                <td>{o.name}</td>
                <td><span className="badge badge-p2">{o.kind}</span></td>
                <td><span className={`badge ${o.status === "published" ? "badge-approved" : "badge-p1"}`}>{o.status}</span></td>
                <td>v{o.version}</td>
                <td>
                  <button
                    className="btn btn-sm"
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

        {w3cExport && (
          <div style={{ marginBottom: 16 }}>
            <div style={{ marginBottom: 6, fontSize: 12.5 }}>
              <strong>pyoxigraph 严格校验：</strong> {w3cExport.validation.valid ? "✅ 通过" : "❌ 发现问题"}
            </div>
            <pre className="code-block">{w3cExport.owl_turtle}</pre>
            {w3cExport.r2rml_turtle.includes("TriplesMap") && (
              <pre className="code-block" style={{ marginTop: 8 }}>{w3cExport.r2rml_turtle}</pre>
            )}
          </div>
        )}

        <div style={{ borderTop: "1px solid #e2e8f0", paddingTop: 12 }}>
          <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 8 }}>导入自有本体（BYOO OWL/Turtle）</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 8 }}>
            <input className="chat-input" placeholder="slug (如 fibo-core)" value={byooSlug} onChange={(e) => setByooSlug(e.target.value)} />
            <input className="chat-input" placeholder="本体名称" value={byooName} onChange={(e) => setByooName(e.target.value)} />
          </div>
          <textarea
            style={{ width: "100%", minHeight: 80, fontFamily: "var(--font-mono)", fontSize: 12, padding: 8, borderRadius: 6, border: "1px solid #cbd5e1", marginBottom: 8 }}
            placeholder="@prefix owl: <http://www.w3.org/2002/07/owl#> . ..."
            value={byooTurtle}
            onChange={(e) => setByooTurtle(e.target.value)}
          />
          <button
            className="btn btn-sm btn-primary"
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
                onBanner(`BYOO 导入成功：导入 ${String(res.classes_imported)} 个类`);
              } catch (e) {
                onBanner(`BYOO 导入失败：${String(e)}`);
              } finally {
                setBusy(false);
              }
            }}
          >
            <Upload size={13} /> 导入并发布 BYOO 本体
          </button>
        </div>
      </div>

      {/* 5. Evaluation & Trace Feedback */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h2 style={{ margin: 0 }}>断言式质量回归测评 & Trace 反馈自学习</h2>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="btn btn-sm"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  const res = await api.mineTraces(namespaceSlug);
                  onBanner(`Trace 反馈挖掘完成: ${JSON.stringify(res)}`);
                  await onRefresh();
                } finally {
                  setBusy(false);
                }
              }}
            >
              运行 Trace 自学习挖掘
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
              <Play size={13} /> 运行回归测评
            </button>
          </div>
        </div>
        {evalRuns.length === 0 ? (
          <p style={{ fontSize: 13, color: "#64748b" }}>暂无测评记录，点击「运行回归测评」建立基线。</p>
        ) : (
          <table className="table-clean">
            <thead>
              <tr><th>时间</th><th>通过 / 总场景</th><th>得分</th><th>较基线 Delta</th></tr>
            </thead>
            <tbody>
              {evalRuns.map((r) => (
                <tr key={r.id}>
                  <td>{new Date(r.created_at).toLocaleString()}</td>
                  <td>{r.passed_scenarios} / {r.total_scenarios}</td>
                  <td><span className="badge badge-approved">{Math.round(r.score * 100)}%</span></td>
                  <td>{r.delta_score === null ? "Baseline" : `${r.delta_score >= 0 ? "+" : ""}${Math.round(r.delta_score * 100)}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
