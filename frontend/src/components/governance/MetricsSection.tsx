import { Fragment, useState } from "react";
import { Check, Loader2, Pencil, Play, Plus, Trash2, X } from "lucide-react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import type { ExecutionRecipe } from "../../types";
import { approve } from "../dialog";
import { Disclosure } from "../Disclosure";

interface Props {
  namespaceSlug: string;
  builder: boolean;
  metrics: Array<Record<string, unknown>>;
  experiences: ExecutionRecipe[];
  onReload: () => Promise<void>;
  onBanner: (msg: string) => void;
}

const RECIPE_TRUST_META: Record<string, { labelZh: string; labelEn: string; cls: string }> = {
  verified: { labelZh: "已认证", labelEn: "Verified", cls: "tag-positive" },
  candidate: { labelZh: "待认证", labelEn: "Candidate", cls: "tag-warning" },
  stale: { labelZh: "已过期", labelEn: "Stale", cls: "tag-negative" },
};

const RECIPE_PROTOCOL_LABEL: Record<string, [string, string]> = {
  sql: ["数据库", "Database"],
  rest_api: ["REST 接口", "REST API"],
  mcp_server: ["MCP 工具", "MCP Tool"],
  documents: ["文档", "Documents"],
  codebase: ["代码库", "Codebase"],
};

export function MetricsSection({ namespaceSlug, builder, metrics, experiences, onReload, onBanner }: Props) {
  const { tr } = useI18n();
  const sep = tr("、", ", ");
  const [busy, setBusy] = useState(false);

  // Manual create state
  const [mName, setMName] = useState("");
  const [mSynonyms, setMSynonyms] = useState("");
  const [mSql, setMSql] = useState("");
  const [mUnit, setMUnit] = useState("");

  // Inline edit state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editSynonyms, setEditSynonyms] = useState("");
  const [editUnit, setEditUnit] = useState("");
  const [editSql, setEditSql] = useState("");

  // Live run result per metric id
  const [runningId, setRunningId] = useState<string | null>(null);
  const [liveResults, setLiveResults] = useState<Record<string, { ok: boolean; valueText: string; latencyMs?: number }>>({});

  const startEdit = (m: Record<string, unknown>) => {
    setEditingId(String(m.id));
    setEditName(String(m.name || ""));
    setEditSynonyms(Array.isArray(m.synonyms) ? (m.synonyms as string[]).join(", ") : "");
    setEditUnit(String(m.unit || ""));
    setEditSql(String(m.sql_expression || ""));
  };

  const saveEdit = async (metricId: string) => {
    if (!editName.trim() || !editSql.trim()) return;
    setBusy(true);
    try {
      await api.updateMetric(namespaceSlug, metricId, {
        name: editName.trim(),
        synonyms: editSynonyms
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
        unit: editUnit.trim(),
        sql_expression: editSql.trim(),
      });
      setEditingId(null);
      await onReload();
      onBanner(tr(`指标「${editName.trim()}」已更新。`, `Metric "${editName.trim()}" updated.`));
    } catch (e) {
      onBanner((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const runLiveMetric = async (m: Record<string, unknown>) => {
    const id = String(m.id);
    const sql = String(m.sql_expression || "");
    if (!sql) return;
    setRunningId(id);
    const started = performance.now();
    try {
      const res = await api.executeSql(namespaceSlug, sql);
      const elapsed = Math.round(performance.now() - started);
      const rows = (res.rows || res.data || []) as Array<Record<string, unknown>>;
      if (rows.length === 0) {
        setLiveResults((prev) => ({
          ...prev,
          [id]: { ok: true, valueText: tr("返回 0 行", "0 rows returned"), latencyMs: elapsed },
        }));
      } else if (rows.length === 1 && Object.keys(rows[0]).length === 1) {
        const val = Object.values(rows[0])[0];
        const unit = m.unit ? ` ${String(m.unit)}` : "";
        setLiveResults((prev) => ({
          ...prev,
          [id]: { ok: true, valueText: `${String(val ?? "—")}${unit}`, latencyMs: elapsed },
        }));
      } else {
        setLiveResults((prev) => ({
          ...prev,
          [id]: {
            ok: true,
            valueText: tr(`${rows.length} 行 · 首行: ${JSON.stringify(rows[0])}`, `${rows.length} rows · first: ${JSON.stringify(rows[0])}`),
            latencyMs: elapsed,
          },
        }));
      }
    } catch (e) {
      setLiveResults((prev) => ({
        ...prev,
        [id]: { ok: false, valueText: (e as Error).message },
      }));
    } finally {
      setRunningId(null);
    }
  };

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">{tr("治理指标与计算方案", "Governed Metrics & Recipes")}</h1>
          <p className="page-subtitle">
            {tr(
              "集中管理已发布的高频指标 SQL 与跨源联邦计算方案，支持一键直连试跑实时值与行内修订。",
              "Manage published KPI SQL formulas and cross-source recipes with 1-click live preview and inline editing.",
            )}
          </p>
        </div>
        <span className="tabular" style={{ fontSize: 13, color: "var(--ink-muted)" }}>
          {tr(`共 ${metrics.length} 项指标 · ${experiences.length} 套方案`, `${metrics.length} metrics · ${experiences.length} recipes`)}
        </span>
      </div>

      {builder && (
        <div className="card" style={{ marginBottom: 16 }}>
          <Disclosure title={tr("高级：手动新增治理指标（只读 SQL）", "Advanced: Manually Add Governed Metric (Read-Only SQL)")}>
            <div style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 140px", gap: 10 }}>
                <div className="field">
                  <label className="field-label">{tr("指标标识 (Name)", "Metric Name")}</label>
                  <input className="input mono" placeholder="net_gmv" value={mName} onChange={(e) => setMName(e.target.value)} />
                </div>
                <div className="field">
                  <label className="field-label">{tr("业务同义词（逗号分隔）", "Synonyms (comma-separated)")}</label>
                  <input
                    className="input"
                    placeholder={tr("净GMV, 有效成交额", "Net GMV, Realized Revenue")}
                    value={mSynonyms}
                    onChange={(e) => setMSynonyms(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label className="field-label">{tr("单位（选填）", "Unit (Optional)")}</label>
                  <input className="input mono" placeholder="CNY / % / count" value={mUnit} onChange={(e) => setMUnit(e.target.value)} />
                </div>
              </div>
              <div className="field">
                <label className="field-label">{tr("只读 SQL 聚合表达式", "Read-Only SQL Expression")}</label>
                <textarea
                  className="textarea mono"
                  rows={3}
                  placeholder="SELECT SUM(total_amount_cents) / 100.0 AS net_gmv FROM orders WHERE status = 'PAID'"
                  value={mSql}
                  onChange={(e) => setMSql(e.target.value)}
                />
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || !mName.trim() || !mSql.trim()}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      await api.createMetric(namespaceSlug, {
                        name: mName.trim(),
                        synonyms: mSynonyms
                          .split(/[,，]/)
                          .map((s) => s.trim())
                          .filter(Boolean),
                        description: tr("人工补充的治理指标", "Manually defined governed metric"),
                        sql_expression: mSql.trim(),
                        unit: mUnit.trim(),
                      });
                      setMName("");
                      setMSynonyms("");
                      setMSql("");
                      setMUnit("");
                      await onReload();
                      onBanner(tr(`已发布指标「${mName.trim()}」。`, `Published metric "${mName.trim()}".`));
                    } catch (e) {
                      onBanner((e as Error).message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <Plus size={14} /> {tr("保存并发布指标", "Save & Publish Metric")}
                </button>
              </div>
            </div>
          </Disclosure>
        </div>
      )}

      <div className="card" style={{ padding: 0, overflow: "hidden", marginBottom: 16 }}>
        {metrics.length === 0 ? (
          <div style={{ padding: "36px 24px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
            {tr(
              "暂无已发布的治理指标。执行多源挖掘后，系统会自动提取指标并在评审发布后显示在此处。",
              "No published governed metrics yet. Run ontology mining to extract metrics and publish them here.",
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
                <th style={{ width: builder ? 185 : 88, textAlign: "right" }}>{tr("操作", "Actions")}</th>
              </tr>
            </thead>
            <tbody>
              {metrics.map((m) => {
                const id = String(m.id);
                const descStr = String(m.description || "");
                const isAgent = descStr.toLowerCase().includes("agent");
                const isEditing = editingId === id;
                const live = liveResults[id];

                return (
                  <Fragment key={id}>
                    <tr>
                      <td>
                        <div className="mono" style={{ fontWeight: 500 }}>
                          {String(m.name)}
                        </div>
                        <div style={{ marginTop: 4 }}>
                          <span className={`tag ${isAgent ? "tag-accent" : ""}`}>
                            {isAgent ? tr("Agent 自动挖掘", "Agent Mined") : tr("手动补充", "Manual Entry")}
                          </span>
                        </div>
                      </td>
                      <td style={{ color: "var(--ink-secondary)" }}>
                        {((m.synonyms as string[]) || []).join(sep) || "-"}
                      </td>
                      <td className="mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                        {String(m.sql_expression)}
                        {live && (
                          <div
                            style={{
                              marginTop: 6,
                              padding: "5px 8px",
                              borderRadius: 6,
                              fontSize: 12,
                              background: live.ok ? "rgba(5,150,105,0.08)" : "rgba(220,38,38,0.08)",
                              color: live.ok ? "var(--sem-positive)" : "var(--sem-negative)",
                            }}
                          >
                            <strong>{live.ok ? tr("实时值：", "Live: ") : tr("试跑失败：", "Error: ")}</strong>
                            {live.valueText}
                            {live.latencyMs !== undefined && (
                              <span style={{ marginLeft: 8, opacity: 0.75 }}>{live.latencyMs}ms</span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="mono">{String(m.unit || "-")}</td>
                      <td style={{ textAlign: "right" }}>
                        <div style={{ display: "inline-flex", gap: 6 }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            title={tr("一键试跑看实时值", "Run live preview")}
                            disabled={runningId === id}
                            onClick={() => void runLiveMetric(m)}
                          >
                            {runningId === id ? <Loader2 size={12} className="spin" /> : <Play size={12} />}
                            {tr("试跑", "Run")}
                          </button>
                          {builder && (
                            <>
                              <button
                                type="button"
                                className="btn btn-sm btn-ghost"
                                title={tr("编辑指标", "Edit metric")}
                                disabled={busy}
                                onClick={() => (isEditing ? setEditingId(null) : startEdit(m))}
                              >
                                <Pencil size={13} strokeWidth={1.5} />
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-ghost"
                                title={tr("删除指标", "Delete metric")}
                                disabled={busy}
                                onClick={async () => {
                                  if (
                                    !(await approve(
                                      tr(`删除治理指标「${String(m.name)}」`, `Delete metric "${String(m.name)}"`),
                                      tr("删除后该指标将不再供问答台或 Agent 直算调用。", "This removes the metric from Query Desk and Agent consumption."),
                                      tr("确认删除", "Delete"),
                                    ))
                                  ) {
                                    return;
                                  }
                                  setBusy(true);
                                  try {
                                    await api.deleteMetric(namespaceSlug, id);
                                    await onReload();
                                    onBanner(tr(`已删除指标「${String(m.name)}」`, `Deleted metric "${String(m.name)}"`));
                                  } catch (e) {
                                    onBanner((e as Error).message);
                                  } finally {
                                    setBusy(false);
                                  }
                                }}
                              >
                                <Trash2 size={13} strokeWidth={1.5} color="var(--sem-negative)" />
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                    {isEditing && (
                      <tr>
                        <td colSpan={5} style={{ background: "var(--bg-muted)", padding: 14 }}>
                          <div style={{ display: "grid", gap: 10 }}>
                            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 120px", gap: 8 }}>
                              <input className="input mono" value={editName} onChange={(e) => setEditName(e.target.value)} />
                              <input
                                className="input"
                                placeholder={tr("同义词（逗号分隔）", "Synonyms (comma-separated)")}
                                value={editSynonyms}
                                onChange={(e) => setEditSynonyms(e.target.value)}
                              />
                              <input
                                className="input mono"
                                placeholder={tr("单位", "Unit")}
                                value={editUnit}
                                onChange={(e) => setEditUnit(e.target.value)}
                              />
                            </div>
                            <textarea
                              className="textarea mono"
                              rows={3}
                              value={editSql}
                              onChange={(e) => setEditSql(e.target.value)}
                            />
                            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                              <button type="button" className="btn btn-sm" onClick={() => setEditingId(null)}>
                                <X size={12} /> {tr("取消", "Cancel")}
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm btn-primary"
                                disabled={busy}
                                onClick={() => void saveEdit(id)}
                              >
                                <Check size={12} /> {tr("保存修改", "Save")}
                              </button>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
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
                "沉淀经验证的跨源计算路径，命中后 1 步直出结果；上游漂移时自动标记失效。",
                "Verified cross-source execution paths for 1-step agent execution; automatically invalidated on schema drift.",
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
            {tr("暂无已沉淀的历史经验。消费侧 Agent 通过 ", "No saved recipes yet. Paths reported via ")}
            <code className="mono">ontopulse exec feedback</code>
            {tr(" 或 ", " or ")}
            <code className="mono">onto_report_trace</code>
            {tr(" 回传成功路径后将自动入库。", " are captured automatically.")}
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
                      <div style={{ fontWeight: 500, color: "var(--ink-primary)" }}>{exp.name}</div>
                      <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 2 }}>
                        {(exp.question_patterns || []).slice(0, 3).join(" / ") || exp.summary || "-"}
                      </div>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                        {(exp.protocol_kinds || []).map((pk) => (
                          <span key={pk} className="tag" style={{ fontSize: 11 }}>
                            {RECIPE_PROTOCOL_LABEL[pk] ? tr(RECIPE_PROTOCOL_LABEL[pk][0], RECIPE_PROTOCOL_LABEL[pk][1]) : pk}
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
                                await onReload();
                                onBanner(
                                  tr(
                                    `经验「${exp.name}」已提交评审，试算并发布后即可复用。`,
                                    `Recipe "${exp.name}" submitted for review.`,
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
                            if (
                              !(await approve(
                                tr(`删除计算方案「${exp.name}」`, `Delete recipe "${exp.name}"`),
                                tr("删除后问答台将不再复用该跨源计算路径。", "This removes the saved cross-source execution path."),
                                tr("确认删除", "Delete"),
                              ))
                            ) {
                              return;
                            }
                            setBusy(true);
                            try {
                              await api.deleteExperience(namespaceSlug, exp.id);
                              await onReload();
                              onBanner(tr(`已删除经验「${exp.name}」。`, `Deleted recipe "${exp.name}".`));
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
  );
}
