import { useState } from "react";
import { Play, ShieldCheck } from "lucide-react";
import { api } from "../api";

interface Props {
  namespaceSlug: string;
}

export function PlaygroundPanel({ namespaceSlug }: Props) {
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

  return (
    <div className="page-scroll">
      <div className="card">
        <h2>3-Tier 确定性检索验证台（MCP `onto_retrieve`）</h2>
        <div style={{ display: "flex", gap: 8, marginBottom: 10, flexWrap: "wrap" }}>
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
        <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
          <input
            className="chat-input"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button className="btn btn-primary" disabled={busy} onClick={() => runAsk()}>
            <Play size={14} /> 检索
          </button>
        </div>
        {askRes && (
          <pre className="code-block">{JSON.stringify(askRes, null, 2)}</pre>
        )}
      </div>

      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
          <ShieldCheck size={16} color="#047857" />
          <h2 style={{ margin: 0 }}>DuckDB 联邦只读 SQL & AST 安全防火墙（MCP `onto_execute_sql`）</h2>
        </div>
        <textarea
          style={{
            width: "100%",
            minHeight: 84,
            fontFamily: "var(--font-mono)",
            fontSize: 12.5,
            padding: 10,
            borderRadius: 6,
            border: "1px solid var(--border-strong)",
            marginBottom: 10,
          }}
          value={sql}
          onChange={(e) => setSql(e.target.value)}
        />
        <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
          <button className="btn btn-primary" disabled={busy} onClick={runSql}>
            <Play size={14} /> 执行只读查询
          </button>
          <button
            className="btn"
            disabled={busy}
            onClick={() => {
              setSql("DROP TABLE t_ord_sub");
            }}
          >
            测试防火墙拦截 (DROP TABLE)
          </button>
        </div>
        {sqlRes && <pre className="code-block">{JSON.stringify(sqlRes, null, 2)}</pre>}
      </div>
    </div>
  );
}
