import { useState } from "react";
import { AlertCircle, Play, ShieldCheck } from "lucide-react";
import { api } from "../api";

interface Props {
  namespaceSlug: string;
}

type Mode = "retrieve" | "sql";

export function PlaygroundPanel({ namespaceSlug }: Props) {
  const [mode, setMode] = useState<Mode>("retrieve");
  const [question, setQuestion] = useState("帮我查一下当前有效GMV是多少？");
  const [askRes, setAskRes] = useState<Record<string, unknown> | null>(null);
  const [sql, setSql] = useState(
    "SELECT status, COUNT(*) AS cnt FROM t_ord_sub GROUP BY status ORDER BY cnt DESC"
  );
  const [sqlRes, setSqlRes] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);

  const runAsk = async (q?: string) => {
    const target = q ?? question;
    if (q) setQuestion(q);
    setBusy(true);
    try {
      setAskRes(await api.askRetrieve(namespaceSlug, target));
    } catch (e) {
      setAskRes({ error: String(e) });
    } finally {
      setBusy(false);
    }
  };

  const runSql = async () => {
    setBusy(true);
    try {
      setSqlRes(await api.executeSql(namespaceSlug, sql));
    } catch (e) {
      setSqlRes({ error: String(e) });
    } finally {
      setBusy(false);
    }
  };

  const sqlRows = (sqlRes?.rows as Array<Record<string, unknown>> | undefined) || [];
  const sqlCols = sqlRows.length > 0 ? Object.keys(sqlRows[0]) : [];
  const citations = (askRes?.citations as Array<Record<string, unknown>> | undefined) || [];

  return (
    <div className="page-scroll">
      <div className="page-container">
        <div className="page-header">
          <div>
            <h1 className="page-title">三层检索与只读 SQL</h1>
            <p className="page-subtitle">
              实时验证 MCP <span className="mono">onto_retrieve</span> 路由与 Keep Data In Place 联邦只读防火墙
            </p>
          </div>
          <div className="segmented">
            <button
              type="button"
              className={`segmented-btn ${mode === "retrieve" ? "active" : ""}`}
              onClick={() => setMode("retrieve")}
            >
              三层语义检索
            </button>
            <button
              type="button"
              className={`segmented-btn ${mode === "sql" ? "active" : ""}`}
              onClick={() => setMode("sql")}
            >
              联邦只读 SQL
            </button>
          </div>
        </div>

        {mode === "retrieve" ? (
          <div className="card">
            <div className="field" style={{ marginBottom: 12 }}>
              <label className="field-label">业务问题（自动路由 Tier 1 指标 / Tier 2 联邦查询 / Tier 3 GraphRAG）</label>
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !busy) void runAsk();
                  }}
                />
                <button className="btn btn-primary" disabled={busy} onClick={() => runAsk()}>
                  <Play size={14} strokeWidth={1.5} /> 检索
                </button>
              </div>
            </div>

            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 16 }}>
              {[
                "帮我查一下当前有效GMV是多少？",
                "统计 Fulfillment 的 status 分布",
                "履约子单和客户订单之间的业务关系是什么？",
              ].map((preset) => (
                <button key={preset} className="chip-btn" onClick={() => runAsk(preset)}>
                  {preset}
                </button>
              ))}
            </div>

            {askRes && (
              <div style={{ borderTop: "1px solid var(--border-hairline)", paddingTop: 16 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
                  {Boolean(askRes.tier) && (
                    <span className="tag tag-accent mono">{String(askRes.tier)}</span>
                  )}
                  {askRes.latency_ms !== undefined && (
                    <span className="tag mono tabular">{String(askRes.latency_ms)} ms</span>
                  )}
                  {askRes.llm_calls !== undefined && (
                    <span className="tag mono tabular">LLM 调用 {String(askRes.llm_calls)}</span>
                  )}
                </div>

                {Boolean(askRes.answer) && (
                  <div
                    style={{
                      fontSize: 13.5,
                      color: "var(--ink-primary)",
                      whiteSpace: "pre-wrap",
                      lineHeight: 1.65,
                      marginBottom: 14,
                    }}
                  >
                    {String(askRes.answer)}
                  </div>
                )}

                {citations.length > 0 && (
                  <div style={{ marginBottom: 14 }}>
                    <div className="field-label" style={{ marginBottom: 6 }}>
                      引用锚点 ({citations.length})
                    </div>
                    <div className="evidence-list">
                      {citations.map((c, idx) => (
                        <div key={idx} className="evidence-card">
                          <div className="evidence-card-top">
                            <span className="tag">{String(c.type || "ref")}</span>
                            <span className="evidence-anchor">{String(c.ref || "")}</span>
                          </div>
                          {Boolean(c.summary) && (
                            <div style={{ color: "var(--ink-secondary)" }}>{String(c.summary)}</div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <details>
                  <summary style={{ fontSize: 12, color: "var(--ink-muted)", cursor: "pointer" }}>
                    查看原始响应 JSON
                  </summary>
                  <pre className="code-block" style={{ marginTop: 8 }}>
                    {JSON.stringify(askRes, null, 2)}
                  </pre>
                </details>
              </div>
            )}
          </div>
        ) : (
          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">只读联邦 SQL 与 AST 安全防火墙</h2>
                <p className="card-desc">
                  通过 SQLGlot 语法树拦截写操作与越权列访问，单源 PostgreSQL / MySQL 直连下推，跨源自动走 DuckDB 联邦
                </p>
              </div>
              <span className="tag tag-positive">
                <ShieldCheck size={13} strokeWidth={1.5} /> 只读保护开启
              </span>
            </div>

            <div className="field" style={{ marginBottom: 12 }}>
              <label className="field-label">SQL 查询语句</label>
              <textarea
                className="textarea mono"
                rows={4}
                value={sql}
                onChange={(e) => setSql(e.target.value)}
              />
            </div>

            <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
              <button className="btn btn-primary" disabled={busy} onClick={runSql}>
                <Play size={14} strokeWidth={1.5} /> 执行查询
              </button>
              <button
                className="btn"
                disabled={busy}
                onClick={() => setSql("DROP TABLE t_ord_sub")}
              >
                填入越权示例 (DROP TABLE)
              </button>
            </div>

            {sqlRes && (
              <div style={{ borderTop: "1px solid var(--border-hairline)", paddingTop: 16 }}>
                {sqlRes.blocked_by_firewall || sqlRes.error ? (
                  <div
                    style={{
                      padding: "10px 14px",
                      borderRadius: "var(--radius-md)",
                      background: "var(--sem-negative-bg)",
                      color: "var(--sem-negative)",
                      fontSize: 13,
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                    }}
                  >
                    <AlertCircle size={16} strokeWidth={1.5} />
                    <span>{String(sqlRes.error)}</span>
                  </div>
                ) : (
                  <>
                    <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
                      {Boolean(sqlRes.execution_mode) && (
                        <span className="tag mono">{String(sqlRes.execution_mode)}</span>
                      )}
                      <span className="tag mono tabular">返回 {sqlRows.length} 行</span>
                      {sqlRes.latency_ms !== undefined && (
                        <span className="tag mono tabular">{String(sqlRes.latency_ms)} ms</span>
                      )}
                    </div>
                    {sqlRows.length > 0 ? (
                      <div style={{ overflowX: "auto" }}>
                        <table className="table-clean">
                          <thead>
                            <tr>
                              {sqlCols.map((c) => (
                                <th key={c} className="mono">
                                  {c}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {sqlRows.map((row, ri) => (
                              <tr key={ri}>
                                {sqlCols.map((c) => (
                                  <td key={c} className="mono tabular">
                                    {String(row[c] ?? "")}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <pre className="code-block">{JSON.stringify(sqlRes, null, 2)}</pre>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
