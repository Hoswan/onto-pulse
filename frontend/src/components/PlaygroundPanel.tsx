import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Copy,
  Database,
  MinusCircle,
  Play,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { LivingGraphResponse, RetrievalTraceStep } from "../types";

interface Props {
  namespaceSlug: string;
}

type Mode = "retrieve" | "sql";

interface DynamicPreset {
  kind: string;
  question: string;
}

const ROUTE_LABEL: Record<string, [string, string]> = {
  tier1_governed_metric: ["治理指标直算", "Governed Metric"],
  tier2_recipe: ["跨源计算方案", "Cross-Source Recipe"],
  tier2_ontology_sql: ["本体联邦 SQL", "Ontology Federated SQL"],
  tier2_federated_api: ["联邦 API 直连", "Federated API"],
  tier2_federated_mcp: ["外部 MCP 直连", "External MCP"],
  tier3_agentic_graphrag: ["图谱与文档检索", "Graph & Document Retrieval"],
};

const ENGINE_LABEL: Record<string, [string, string]> = {
  direct_readonly_postgres: ["PostgreSQL 只读直连", "PostgreSQL Read-only Direct"],
  direct_readonly_mysql: ["MySQL 只读直连", "MySQL Read-only Direct"],
  duckdb_federated: ["DuckDB 联邦只读引擎", "DuckDB Federated Read-only"],
  federated_api: ["REST API 实时直连", "REST API Live Direct"],
  federated_mcp: ["外部 MCP 实时调用", "External MCP Live Call"],
  graph_and_docs: ["本地本体图谱与文档索引", "Local Ontology Graph & Doc Index"],
};

const CITATION_TYPE_LABEL: Record<string, [string, string]> = {
  governed_metric: ["治理指标", "Governed Metric"],
  ontology_class: ["本体映射", "Ontology Mapping"],
  r2rml_table: ["物理表映射", "Physical Table Mapping"],
  doc_or_code_chunk: ["文档 / 代码片段", "Doc / Code Chunk"],
  api_endpoint: ["REST 接口", "REST Endpoint"],
  mcp_tool: ["MCP 工具", "MCP Tool"],
  sql_firewall: ["安全防火墙", "SQL Firewall"],
};

function renderInlineFormatted(text: string) {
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
            padding: "1px 5px",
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

function formatSqlPretty(sql: string): string {
  return sql
    .trim()
    .replace(/\s+/g, " ")
    .replace(/\s+(FROM|WHERE|GROUP BY|ORDER BY|HAVING|LIMIT|LEFT JOIN|INNER JOIN|JOIN)\s+/gi, "\n$1 ");
}

export function PlaygroundPanel({ namespaceSlug }: Props) {
  const { tr } = useI18n();
  const [mode, setMode] = useState<Mode>("retrieve");
  const [question, setQuestion] = useState("");
  const [askRes, setAskRes] = useState<Record<string, unknown> | null>(null);
  const [sql, setSql] = useState("");
  const [sqlRes, setSqlRes] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [copiedSql, setCopiedSql] = useState(false);

  const [graph, setGraph] = useState<LivingGraphResponse | null>(null);
  const [llmConfigured, setLlmConfigured] = useState<boolean>(false);
  const [llmModel, setLlmModel] = useState<string>("");

  const labelFrom = (map: Record<string, [string, string]>, key: string, fallback?: string) =>
    map[key] ? tr(map[key][0], map[key][1]) : fallback ?? key;

  useEffect(() => {
    let cancelled = false;
    setAskRes(null);
    setSqlRes(null);

    const loadContext = async () => {
      const [gRes, llmRes] = await Promise.allSettled([
        api.getLivingGraph(namespaceSlug),
        api.getLlmSettings(),
      ]);
      if (cancelled) return;
      if (llmRes.status === "fulfilled") {
        setLlmConfigured(Boolean(llmRes.value.is_configured));
        setLlmModel(String(llmRes.value.llm_model || ""));
      }
      if (gRes.status === "fulfilled") {
        setGraph(gRes.value);
      } else {
        setGraph(null);
      }
    };
    void loadContext();
    return () => {
      cancelled = true;
    };
  }, [namespaceSlug]);

  const { presets, defaultTable, defaultSql } = useMemo(() => {
    const list: DynamicPreset[] = [];
    const metrics = graph?.metrics || [];
    const mappedClasses = (graph?.classes || []).filter((c) => c.is_mapped && c.primary_table);
    const relations = (graph?.edges || []).filter((e) => e.kind === "relation");
    const classById = new Map((graph?.classes || []).map((c) => [c.id, c]));

    if (metrics.length > 0) {
      const m = metrics[0];
      const alias = m.synonyms?.[0] || m.name;
      list.push({
        kind: tr("指标直算", "Metric"),
        question: tr(`帮我查一下当前${alias}是多少？`, `What is the current ${alias}?`),
      });
    }
    if (mappedClasses.length > 0) {
      const cls = mappedClasses[0];
      const hasStatus = cls.properties.some((p) => p.name.toLowerCase() === "status");
      list.push({
        kind: tr("本体查询", "Ontology Query"),
        question: hasStatus
          ? tr(`统计 ${cls.name} 的 status 分布`, `Show status distribution of ${cls.name}`)
          : tr(`查询 ${cls.name} 的总数有多少`, `What is the total count of ${cls.name}?`),
      });
    }
    const domainRel = relations.find((e) => {
      const s = classById.get(e.source);
      const t = classById.get(e.target);
      return s?.is_mapped && t?.is_mapped;
    });
    if (domainRel) {
      const s = classById.get(domainRel.source);
      const t = classById.get(domainRel.target);
      if (s && t) {
        list.push({
          kind: tr("图谱与文档", "Graph & Docs"),
          question: tr(
            `${s.name} 和 ${t.name} 之间的业务关系是什么？`,
            `What is the business relationship between ${s.name} and ${t.name}?`,
          ),
        });
      }
    } else if (mappedClasses.length >= 2) {
      list.push({
        kind: tr("图谱与文档", "Graph & Docs"),
        question: tr(
          `${mappedClasses[0].name} 和 ${mappedClasses[1].name} 之间的业务关系是什么？`,
          `What is the business relationship between ${mappedClasses[0].name} and ${mappedClasses[1].name}?`,
        ),
      });
    }

    const firstMapped = mappedClasses[0];
    const tbl = firstMapped?.primary_table || "";
    let dSql = "";
    if (firstMapped && tbl) {
      const hasStatus = firstMapped.properties.some((p) => p.name.toLowerCase() === "status");
      dSql = hasStatus
        ? `SELECT status, COUNT(*) AS cnt FROM ${tbl} GROUP BY status ORDER BY cnt DESC`
        : `SELECT COUNT(*) AS total_count FROM ${tbl}`;
    }

    return {
      presets: list,
      defaultTable: tbl,
      defaultSql: dSql,
    };
  }, [graph, tr]);

  useEffect(() => {
    if (presets.length > 0) {
      setQuestion(presets[0].question);
    } else {
      setQuestion("");
    }
    if (defaultSql) {
      setSql(defaultSql);
    } else {
      setSql("");
    }
  }, [namespaceSlug, presets, defaultSql]);

  const runAsk = async (q?: string) => {
    const target = (q ?? question).trim();
    if (!target) return;
    if (q) setQuestion(q);
    setBusy(true);
    setCopiedSql(false);
    try {
      setAskRes(await api.askRetrieve(namespaceSlug, target));
    } catch (e) {
      setAskRes({ error: String(e) });
    } finally {
      setBusy(false);
    }
  };

  const runSql = async () => {
    if (!sql.trim()) return;
    setBusy(true);
    try {
      setSqlRes(await api.executeSql(namespaceSlug, sql));
    } catch (e) {
      setSqlRes({ error: String(e) });
    } finally {
      setBusy(false);
    }
  };

  const askRows = Array.isArray(askRes?.data)
    ? (askRes.data as Array<Record<string, unknown>>).filter(
        (r) => r && typeof r === "object" && !Array.isArray(r)
      )
    : [];
  const askCols = askRows.length > 0 ? Object.keys(askRows[0]) : [];
  const askTrace = (askRes?.trace as RetrievalTraceStep[] | undefined) || [];
  const citations = (askRes?.citations as Array<Record<string, unknown>> | undefined) || [];
  const askSql = typeof askRes?.sql === "string" ? askRes.sql : "";
  const askTier = typeof askRes?.tier === "string" ? askRes.tier : "";
  const askEngine = typeof askRes?.execution_mode === "string" ? askRes.execution_mode : "";
  const askSourceName = typeof askRes?.data_source_name === "string" ? askRes.data_source_name : "";

  const sqlRows = (sqlRes?.rows as Array<Record<string, unknown>> | undefined) || [];
  const sqlCols = sqlRows.length > 0 ? Object.keys(sqlRows[0]) : [];
  const sqlEngine = typeof sqlRes?.execution_mode === "string" ? sqlRes.execution_mode : "";
  const sqlSourceName = typeof sqlRes?.data_source_name === "string" ? sqlRes.data_source_name : "";

  return (
    <div className="page-scroll">
      <div className="page-container" style={{ maxWidth: 960 }}>
        <div className="page-header">
          <div>
            <h1 className="page-title">{tr("检索验证与只读 SQL", "Retrieval Playground & Read-only SQL")}</h1>
            <p className="page-subtitle">
              {tr(
                "真实直连当前工作空间已发布本体与物理数据源，逐步展示路由决策、SQL 防火墙校验与数据库执行明细",
                "Connect directly to this workspace's published ontology and physical data sources, inspecting routing decisions, SQL firewall validation, and execution traces.",
              )}
            </p>
          </div>
          <div className="segmented">
            <button
              type="button"
              className={`segmented-btn ${mode === "retrieve" ? "active" : ""}`}
              onClick={() => setMode("retrieve")}
            >
              {tr("语义检索", "Semantic Retrieval")}
            </button>
            <button
              type="button"
              className={`segmented-btn ${mode === "sql" ? "active" : ""}`}
              onClick={() => setMode("sql")}
            >
              {tr("联邦只读 SQL", "Federated Read-only SQL")}
            </button>
          </div>
        </div>

        {/* Honest execution mode explanation strip */}
        <div className="mode-notice">
          <Sparkles size={14} strokeWidth={1.5} style={{ flexShrink: 0, color: llmConfigured ? "var(--accent)" : "var(--ink-muted)" }} />
          <span>
            {llmConfigured ? (
              <>
                {tr("当前已接入大模型 ", "LLM connected: ")}
                <span className="mono">{llmModel}</span>
                {tr(
                  "：已发布指标仍直连物理库毫秒级直算，复杂问句与图谱综合会调用模型生成。",
                  ": published metrics still compute directly on physical databases in milliseconds; complex queries and graph synthesis invoke the LLM.",
                )}
              </>
            ) : (
              <>
                {tr("当前为", "Running in ")}
                <strong>{tr("本地确定性模式", "local deterministic mode")}</strong>
                {tr(
                  "（未配置外部大模型）：标准指标与联邦 SQL 直接在物理数据库实时计算（通常 5–50 ms 返回），图谱问答直接返回本地召回证据；如需大模型自然语言总结，可由管理员在「平台设置」中配置模型。",
                  " (no external LLM configured): governed metrics and federated SQL execute directly against physical databases (typically 5–50 ms), and graph QA returns locally recalled evidence. Admins can configure an LLM in Platform Settings for natural-language synthesis.",
                )}
              </>
            )}
          </span>
        </div>

        {mode === "retrieve" ? (
          <div className="card">
            <div className="field" style={{ marginBottom: 12 }}>
              <label className="field-label">
                {tr(
                  "业务问题（自动匹配当前工作空间的治理指标、映射物理表或图谱文档）",
                  "Business Question (automatically routed to governed metrics, mapped tables, or graph/docs)",
                )}
              </label>
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  placeholder={tr(
                    "输入与当前工作空间已发布本体或指标相关的问题...",
                    "Ask a question about this workspace's published ontology or metrics...",
                  )}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !busy) void runAsk();
                  }}
                />
                <button
                  className="btn btn-primary"
                  disabled={busy || !question.trim()}
                  onClick={() => runAsk()}
                >
                  <Play size={14} strokeWidth={1.5} /> {busy ? tr("执行中...", "Running...") : tr("执行检索", "Run Query")}
                </button>
              </div>
            </div>

            {presets.length > 0 ? (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 16 }}>
                {presets.map((preset) => (
                  <button
                    key={preset.question}
                    className="chip-btn"
                    disabled={busy}
                    onClick={() => runAsk(preset.question)}
                  >
                    <span className="chip-kind">{preset.kind}</span>
                    {preset.question}
                  </button>
                ))}
              </div>
            ) : (
              <div style={{ fontSize: 12.5, color: "var(--ink-muted)", marginBottom: 16 }}>
                {tr(
                  "当前工作空间暂无已发布的本体类或指标，请先在「数据源」执行扫描并在「变更评审」发布后验证检索。",
                  "No published ontology classes or metrics in this workspace yet. Scan data sources and publish changes in Review Workbench first.",
                )}
              </div>
            )}

            {askRes && (
              <div style={{ borderTop: "1px solid var(--border-hairline)", paddingTop: 16 }}>
                {askRes.error ? (
                  <div className="callout-negative">
                    <AlertCircle size={16} strokeWidth={1.5} />
                    <span>{String(askRes.error)}</span>
                  </div>
                ) : (
                  <>
                    {/* Execution Proof Summary Bar */}
                    <div className="exec-meta-bar">
                      {askTier && (
                        <span className="tag tag-accent">
                          {labelFrom(ROUTE_LABEL, askTier)}
                        </span>
                      )}
                      {askEngine && (
                        <span className="tag">
                          <Database size={12} strokeWidth={1.5} />
                          {labelFrom(ENGINE_LABEL, askEngine)}
                          {askSourceName ? ` · ${askSourceName}` : ""}
                        </span>
                      )}
                      {askRes.latency_ms !== undefined && (
                        <span className="tag mono tabular">{String(askRes.latency_ms)} ms</span>
                      )}
                      {askRows.length > 0 && (
                        <span className="tag mono tabular">
                          {tr(`返回 ${askRows.length} 行`, `${askRows.length} rows`)}
                        </span>
                      )}
                      {askRes.llm_calls !== undefined && (
                        <span className="tag tabular">
                          {Number(askRes.llm_calls) === 0
                            ? tr("直连计算 · 0 次大模型", "Direct compute · 0 LLM calls")
                            : tr(`大模型调用 ${String(askRes.llm_calls)} 次`, `${String(askRes.llm_calls)} LLM calls`)}
                        </span>
                      )}
                    </div>

                    {/* Answer */}
                    {Boolean(askRes.answer) && (
                      <div className="ask-answer-box">
                        {String(askRes.answer)
                          .split("\n")
                          .map((line, i) => (
                            <div key={i} style={{ minHeight: line ? undefined : 6 }}>
                              {renderInlineFormatted(line)}
                            </div>
                          ))}
                      </div>
                    )}

                    {/* Structured Result Table from Real DB Execution */}
                    {askRows.length > 0 && (
                      <div style={{ marginBottom: 16 }}>
                        <div className="field-label" style={{ marginBottom: 6 }}>
                          {tr(
                            `物理数据源实时返回结果（${askRows.length} 行）`,
                            `Live Physical Source Result (${askRows.length} rows)`,
                          )}
                        </div>
                        <div className="table-wrap">
                          <table className="table-clean">
                            <thead>
                              <tr>
                                {askCols.map((c) => (
                                  <th key={c} className="mono">
                                    {c}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {askRows.map((row, ri) => (
                                <tr key={ri}>
                                  {askCols.map((c) => (
                                    <td key={c} className="mono tabular">
                                      {row[c] === null || row[c] === undefined ? "NULL" : String(row[c])}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    {/* Actual SQL Executed */}
                    {askSql && (
                      <div style={{ marginBottom: 16 }}>
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            marginBottom: 6,
                          }}
                        >
                          <span className="field-label" style={{ margin: 0 }}>
                            {tr("实际下发执行的只读 SQL", "Executed Read-only SQL")}
                          </span>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => {
                              void navigator.clipboard.writeText(askSql);
                              setCopiedSql(true);
                              setTimeout(() => setCopiedSql(false), 1800);
                            }}
                          >
                            <Copy size={12} strokeWidth={1.5} />
                            {copiedSql ? tr("已复制", "Copied") : tr("复制 SQL", "Copy SQL")}
                          </button>
                        </div>
                        <pre className="code-block">{formatSqlPretty(askSql)}</pre>
                      </div>
                    )}

                    {/* Step-by-step Execution Trace */}
                    {askTrace.length > 0 && (
                      <div style={{ marginBottom: 16 }}>
                        <div className="field-label" style={{ marginBottom: 8 }}>
                          {tr(`执行链路追踪（${askTrace.length} 步）`, `Execution Trace (${askTrace.length} steps)`)}
                        </div>
                        <div className="trace-list">
                          {askTrace.map((st, idx) => (
                            <div key={`${st.step}-${idx}`} className="trace-step">
                              <span className={`trace-icon trace-icon-${st.status}`}>
                                {st.status === "ok" ? (
                                  <CheckCircle2 size={14} strokeWidth={1.75} />
                                ) : st.status === "blocked" ? (
                                  <ShieldAlert size={14} strokeWidth={1.75} />
                                ) : (
                                  <MinusCircle size={14} strokeWidth={1.5} />
                                )}
                              </span>
                              <div className="trace-body">
                                <div className="trace-top">
                                  <span className="trace-label">{st.label}</span>
                                  <span className="trace-ms mono tabular">{st.duration_ms} ms</span>
                                </div>
                                <div className="trace-detail">{st.detail}</div>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Citations */}
                    {citations.length > 0 && (
                      <div style={{ marginBottom: 14 }}>
                        <div className="field-label" style={{ marginBottom: 6 }}>
                          {tr(`引用依据 (${citations.length})`, `Citations (${citations.length})`)}
                        </div>
                        <div className="evidence-list">
                          {citations.map((c, idx) => (
                            <div key={idx} className="evidence-card">
                              <div className="evidence-card-top">
                                <span className="tag">
                                  {labelFrom(
                                    CITATION_TYPE_LABEL,
                                    String(c.type || ""),
                                    String(c.type || tr("引用", "Citation")),
                                  )}
                                </span>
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
                        {tr("查看原始响应 JSON", "View Raw Response JSON")}
                      </summary>
                      <pre className="code-block" style={{ marginTop: 8 }}>
                        {JSON.stringify(askRes, null, 2)}
                      </pre>
                    </details>
                  </>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">{tr("只读联邦 SQL 与安全防火墙", "Read-only Federated SQL & Firewall")}</h2>
                <p className="card-desc">
                  {tr(
                    "所有查询先经 SQLGlot 语法树校验（仅允许只读 SELECT 并拦截越权表/敏感列），单源直连下推、跨源自动走 DuckDB 联邦",
                    "All queries pass SQLGlot AST validation (read-only SELECT only; unauthorized tables and PII columns blocked), pushing single-source queries down and federating cross-source via DuckDB.",
                  )}
                </p>
              </div>
              <span className="tag tag-positive">
                <ShieldCheck size={13} strokeWidth={1.5} /> {tr("只读保护开启", "Read-only Guard Active")}
              </span>
            </div>

            <div className="field" style={{ marginBottom: 12 }}>
              <label className="field-label">{tr("SQL 查询语句", "SQL Query")}</label>
              <textarea
                className="textarea mono"
                rows={6}
                style={{ minHeight: 150 }}
                placeholder="SELECT ... FROM ..."
                value={sql}
                onChange={(e) => setSql(e.target.value)}
              />
            </div>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 16 }}>
              <button
                className="btn btn-primary"
                disabled={busy || !sql.trim()}
                onClick={runSql}
              >
                <Play size={14} strokeWidth={1.5} />{" "}
                {busy ? tr("执行中...", "Running...") : tr("执行只读查询", "Run Read-only Query")}
              </button>
              {defaultSql && (
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => setSql(defaultSql)}
                >
                  {tr("恢复当前工作空间示例", "Reset Workspace Example")}
                </button>
              )}
              <button
                className="btn"
                disabled={busy}
                onClick={() => setSql(`DROP TABLE ${defaultTable || "t_sub_contract"}`)}
              >
                {tr("测试防火墙拦截 (DROP TABLE)", "Test Firewall Block (DROP TABLE)")}
              </button>
            </div>

            {sqlRes && (
              <div style={{ borderTop: "1px solid var(--border-hairline)", paddingTop: 16 }}>
                {sqlRes.blocked_by_firewall || sqlRes.error ? (
                  <div className="callout-negative">
                    <AlertCircle size={16} strokeWidth={1.5} />
                    <span>
                      {sqlRes.blocked_by_firewall
                        ? tr("安全防火墙已拦截：", "Blocked by SQL firewall: ")
                        : tr("执行失败：", "Execution failed: ")}
                      {String(sqlRes.error)}
                    </span>
                  </div>
                ) : (
                  <>
                    <div className="exec-meta-bar">
                      {sqlEngine && (
                        <span className="tag tag-accent">
                          <Database size={12} strokeWidth={1.5} />
                          {labelFrom(ENGINE_LABEL, sqlEngine)}
                          {sqlSourceName ? ` · ${sqlSourceName}` : ""}
                        </span>
                      )}
                      <span className="tag mono tabular">
                        {tr(`返回 ${sqlRows.length} 行`, `${sqlRows.length} rows`)}
                      </span>
                      {sqlRes.latency_ms !== undefined && (
                        <span className="tag mono tabular">{String(sqlRes.latency_ms)} ms</span>
                      )}
                    </div>

                    {typeof sqlRes.sanitized_sql === "string" && (
                      <div style={{ marginBottom: 12 }}>
                        <div className="field-label" style={{ marginBottom: 6 }}>
                          {tr("防火墙改写后实际执行 SQL", "Sanitized SQL Executed")}
                        </div>
                        <pre className="code-block">{formatSqlPretty(sqlRes.sanitized_sql)}</pre>
                      </div>
                    )}

                    {sqlRows.length > 0 ? (
                      <div className="table-wrap">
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
                                    {row[c] === null || row[c] === undefined ? "NULL" : String(row[c])}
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
