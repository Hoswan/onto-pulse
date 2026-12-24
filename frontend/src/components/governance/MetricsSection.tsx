import { useState } from "react";
import { BarChart3, Check, Layers, Loader2, Pencil, Play, Plus, Trash2 } from "lucide-react";
import { api,workspace } from "../../api";
import { useI18n } from "../../i18n";
import type { ExecutionRecipe } from "../../types";
import { approve } from "../dialog";
import { SlideOverDrawer } from "../SlideOverDrawer";

interface Props {
  namespaceSlug: string;
  builder: boolean;
  metrics: Array<Record<string, unknown>>;
  experiences: ExecutionRecipe[];
  showMetric?: (name:string)=>void;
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
  rest_api: ["REST", "REST"],
  mcp_server: ["MCP", "MCP"],
  documents: ["文档", "Docs"],
  codebase: ["代码库", "Codebase"],
};

export function MetricsSection({ namespaceSlug, builder, metrics, experiences, showMetric, onReload, onBanner }: Props) {
  const { tr } = useI18n();
  const sep = tr("、", ", ");
  const [busy, setBusy] = useState(false);

  // Slide-over drawers
  const [editorOpen, setEditorOpen] = useState(false);
  const [recipesDrawerOpen, setRecipesDrawerOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formName, setFormName] = useState("");
  const [formSynonyms, setFormSynonyms] = useState("");
  const [formUnit, setFormUnit] = useState("");
  const [formSql, setFormSql] = useState("");

  // Live run result per metric id
  const [runningId, setRunningId] = useState<string | null>(null);
  const [liveResults, setLiveResults] = useState<
    Record<string, { ok: boolean; valueText: string; latencyMs?: number }>
  >({});

  const openCreate = () => {
    setEditingId(null);
    setFormName("");
    setFormSynonyms("");
    setFormUnit("");
    setFormSql("");
    setEditorOpen(true);
  };

  const openEdit = (m: Record<string, unknown>) => {
    setEditingId(String(m.id));
    setFormName(String(m.name || ""));
    setFormSynonyms(Array.isArray(m.synonyms) ? (m.synonyms as string[]).join(", ") : "");
    setFormUnit(String(m.unit || ""));
    setFormSql(String(m.sql_expression || ""));
    setEditorOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formName.trim() || !formSql.trim()) return;
    setBusy(true);
    try {
      const synonyms = formSynonyms
        .split(/[,，]/)
        .map((s) => s.trim())
        .filter(Boolean);
      if (editingId) {
        await api.updateMetric(namespaceSlug, editingId, {
          name: formName.trim(),
          synonyms,
          unit: formUnit.trim(),
          sql_expression: formSql.trim(),
        });
        onBanner(tr(`指标「${formName.trim()}」已更新`, `Metric "${formName.trim()}" updated`));
      } else {
        await api.createMetric(namespaceSlug, {
          name: formName.trim(),
          synonyms,
          description: tr("人工维护指标", "Manually maintained metric"),
          sql_expression: formSql.trim(),
          unit: formUnit.trim(),
        });
        onBanner(tr(`已发布指标「${formName.trim()}」`, `Published metric "${formName.trim()}"`));
      }
      setEditorOpen(false);
      await onReload();
    } catch (err) {
      onBanner((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const runLiveMetric = async (m: Record<string, unknown>) => {
    const id = String(m.id);

    setRunningId(id);
    const started = performance.now();
    try {
      const res = await workspace<{ok:boolean;error?:string;rows?:Record<string,unknown>[]}>(namespaceSlug,"query/metric",{metric:m.name});
      if(!res.ok)throw Error(res.error||tr("指标未返回有效结果","Metric unavailable"));
      const elapsed = Math.round(performance.now() - started);
      const rows = (res.rows || []) as Array<Record<string, unknown>>;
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
            valueText: tr(
              `${rows.length} 行 · 首行 ${JSON.stringify(rows[0])}`,
              `${rows.length} rows · first ${JSON.stringify(rows[0])}`,
            ),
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
          <h1 className="page-title">{tr("治理指标", "Governed Metrics")}</h1>
          <p className="page-subtitle">
            {tr(
              "查看业务口径与适用条件，按需读取当前值",
              "Published read-only metric SQL definitions with instant live preview and editing",
            )}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexShrink: 0 }}>
          {builder && <button type="button" className="btn btn-sm" onClick={() => setRecipesDrawerOpen(true)}>
            <Layers size={13} strokeWidth={1.6} />
            {tr(`跨源方案 (${experiences.length})`, `Recipes (${experiences.length})`)}
          </button>}
          {builder && (
            <button type="button" className="btn btn-primary btn-sm" onClick={openCreate}>
              <Plus size={14} strokeWidth={1.6} />
              {tr("新增指标", "New Metric")}
            </button>
          )}
        </div>
      </div>

      {metrics.length === 0 ? (
        <div className="panel" style={{ padding: "48px 24px", textAlign: "center" }}>
          <BarChart3 size={22} strokeWidth={1.4} color="var(--ink-muted)" style={{ marginBottom: 10 }} />
          <div style={{ fontWeight: 500, fontSize: 15, marginBottom: 6 }}>
            {tr("暂无已发布指标", "No Published Metrics Yet")}
          </div>
          <p style={{ margin: "0 auto 16px", maxWidth: 420, fontSize: 13, color: "var(--ink-muted)" }}>
            {tr(
              "运行本体挖掘可自动提炼业务指标，也可以点击下方按钮手动定义一条只读 SQL 指标。",
              "Run ontology mining to extract governed KPIs automatically, or define a read-only SQL metric below.",
            )}
          </p>
          {builder && (
            <button type="button" className="btn btn-primary btn-sm" onClick={openCreate}>
              <Plus size={14} /> {tr("新增指标", "New Metric")}
            </button>
          )}
        </div>
      ) : (
        <div className="metric-ledger">
          {metrics.map((m) => {
            const id = String(m.id);
            const descStr = String(m.description || "");
            const isAgent = descStr.toLowerCase().includes("agent");
            const synonyms = ((m.synonyms as string[]) || []).join(sep);
            const unit = String(m.unit || "").trim();
            const live = liveResults[id];

            return (
              <div key={id} className="metric-ledger-row">
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 16, fontWeight: 600, color: "var(--ink-primary)" }}>
                    {String((m.synonyms as string[])?.[0]||m.name)}
                    {showMetric&&<button className="task-link" style={{marginInlineStart:12}} onClick={()=>showMetric(String(m.name))}>{tr("查看图谱","View in graph")} ↗</button>}
                  </div>
                  <div
                    style={{
                      marginTop: 4,
                      fontSize: 12,
                      color: "var(--ink-muted)",
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      flexWrap: "wrap",
                    }}
                  >
                    <span>{isAgent ? tr("Agent 挖掘", "Agent mined") : tr("人工维护", "Manual")}</span>
                    {unit && (
                      <>
                        <span>·</span>
                        <span className="mono">{unit}</span>
                      </>
                    )}
                  </div>
                  {synonyms && (
                    <div style={{ marginTop: 6, fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
                      {String(m.name)}
                    </div>
                  )}
                </div>

                <div style={{ minWidth: 0 }}>
                  <p style={{margin:"0 0 8px",lineHeight:1.6}}>{descStr}</p>{!!m.sql_expression&&<details><summary>{tr("查看计算 SQL","Calculation SQL")}</summary><pre className="metric-sql-pre">{String(m.sql_expression)}</pre></details>}
                  {live && (
                    <div className={`metric-live-pill ${live.ok ? "is-ok" : "is-err"}`}>
                      <span style={{ fontWeight: 600 }}>
                        {live.ok ? tr("实时值", "Live") : tr("执行失败", "Error")}
                      </span>
                      <span className="mono">{live.valueText}</span>
                      {live.latencyMs !== undefined && (
                        <span style={{ opacity: 0.7 }}>{live.latencyMs}ms</span>
                      )}
                    </div>
                  )}
                </div>

                <div style={{ display: "inline-flex", gap: 4, alignItems: "center", flexShrink: 0 }}>
                  <button
                    type="button"
                    className="btn btn-sm"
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
                        className="btn btn-ghost btn-icon"
                        title={tr("编辑指标", "Edit metric")}
                        aria-label={tr("编辑指标", "Edit metric")}
                        disabled={busy}
                        onClick={() => openEdit(m)}
                      >
                        <Pencil size={14} strokeWidth={1.5} />
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-icon"
                        title={tr("删除指标", "Delete metric")}
                        aria-label={tr("删除指标", "Delete metric")}
                        disabled={busy}
                        onClick={async () => {
                          if (
                            !(await approve(
                              tr(`删除指标「${String(m.name)}」`, `Delete metric "${String(m.name)}"`),
                              tr(
                                "删除后问答台与消费侧 Agent 将不再能直算该指标。",
                                "This removes the metric from Ask and Agent consumption.",
                              ),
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
                        <Trash2 size={14} strokeWidth={1.5} color="var(--sem-negative)" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Drawer: Create / Edit Governed Metric */}
      <SlideOverDrawer
        open={editorOpen}
        title={editingId ? tr("编辑治理指标", "Edit Governed Metric") : tr("新增治理指标", "New Governed Metric")}
        subtitle={tr("仅允许只读 SELECT / WITH 查询表达式", "Read-only SELECT / WITH SQL expressions only")}
        size="md"
        onClose={() => setEditorOpen(false)}
      >
        <form onSubmit={(e) => void handleSave(e)} style={{ display: "grid", gap: 14 }}>
          <div className="field">
            <label className="field-label">{tr("指标标识 (Name)", "Metric Name")}</label>
            <input
              required
              className="input mono"
              placeholder="net_gmv_cny"
              value={formName}
              onChange={(e) => setFormName(e.target.value)}
            />
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 132px", gap: 10 }}>
            <div className="field">
              <label className="field-label">{tr("业务同义词（逗号分隔）", "Synonyms (comma-separated)")}</label>
              <input
                className="input"
                placeholder={tr("净GMV, 有效成交额", "Net GMV, Realized Revenue")}
                value={formSynonyms}
                onChange={(e) => setFormSynonyms(e.target.value)}
              />
            </div>
            <div className="field">
              <label className="field-label">{tr("单位（选填）", "Unit")}</label>
              <input
                className="input mono"
                placeholder="CNY / %"
                value={formUnit}
                onChange={(e) => setFormUnit(e.target.value)}
              />
            </div>
          </div>

          <div className="field">
            <label className="field-label">{tr("只读 SQL 聚合表达式", "Read-Only SQL Expression")}</label>
            <textarea
              required
              className="textarea mono"
              rows={6}
              style={{ minHeight: 150, fontSize: 12.5, lineHeight: 1.6 }}
              placeholder="SELECT ROUND(SUM(total_amount_cents) / 100.0, 2) AS net_gmv FROM orders WHERE status = 'PAID'"
              value={formSql}
              onChange={(e) => setFormSql(e.target.value)}
            />
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, paddingTop: 4 }}>
            <button type="button" className="btn" onClick={() => setEditorOpen(false)}>
              {tr("取消", "Cancel")}
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy || !formName.trim() || !formSql.trim()}>
              <Check size={14} /> {editingId ? tr("保存修改", "Save Changes") : tr("保存并发布", "Save & Publish")}
            </button>
          </div>
        </form>
      </SlideOverDrawer>

      {/* Drawer: Cross-Source Execution Recipes */}
      <SlideOverDrawer
        open={recipesDrawerOpen}
        title={tr(`跨源计算方案 (${experiences.length})`, `Cross-Source Recipes (${experiences.length})`)}
        subtitle={tr(
          "沉淀经验证的跨源复用路径，命中后一步直出结果；上游结构漂移时自动标为过期",
          "Verified multi-source execution paths for fast-path reuse; auto-invalidated on schema drift",
        )}
        size="lg"
        onClose={() => setRecipesDrawerOpen(false)}
      >
        {experiences.length === 0 ? (
          <div className="panel" style={{ padding: "36px 20px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
            {tr("暂无沉淀的跨源计算方案。消费侧通过 ", "No saved recipes yet. Paths reported via ")}
            <code className="mono">ontopulse exec feedback</code>
            {tr(" 回传成功路径后将自动入库。", " are captured automatically.")}
          </div>
        ) : (
          <div className="panel" style={{ padding: 0, overflow: "hidden" }}>
            <table className="table-clean">
              <thead>
                <tr>
                  <th>{tr("方案与问法", "Recipe")}</th>
                  <th style={{ width: 120 }}>{tr("协议", "Protocols")}</th>
                  <th style={{ width: 92 }}>{tr("状态", "Status")}</th>
                  <th style={{ width: 64 }}>{tr("复用", "Hits")}</th>
                  <th style={{ width: 112, textAlign: "right" }}>{tr("操作", "Actions")}</th>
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
                        <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                          {(exp.question_patterns || []).slice(0, 3).join(" / ") || exp.summary || "—"}
                        </div>
                      </td>
                      <td style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                        {(exp.protocol_kinds || [])
                          .map((pk) =>
                            RECIPE_PROTOCOL_LABEL[pk] ? tr(RECIPE_PROTOCOL_LABEL[pk][0], RECIPE_PROTOCOL_LABEL[pk][1]) : pk,
                          )
                          .join(" · ") || "—"}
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
                                  onBanner(tr(`方案「${exp.name}」已提交评审`, `Recipe "${exp.name}" submitted for review`));
                                } finally {
                                  setBusy(false);
                                }
                              }}
                            >
                              {tr("提审", "Review")}
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn btn-ghost btn-icon"
                            hidden={Boolean(exp.ontology_id)}
                            title={tr("删除方案", "Delete recipe")}
                            disabled={busy}
                            onClick={async () => {
                              if (
                                !(await approve(
                                  tr(`删除方案「${exp.name}」`, `Delete recipe "${exp.name}"`),
                                  tr("删除后问答台将不再复用该跨源路径。", "This removes the saved execution path."),
                                  tr("确认删除", "Delete"),
                                ))
                              ) {
                                return;
                              }
                              setBusy(true);
                              try {
                                await api.deleteExperience(namespaceSlug, exp.id);
                                await onReload();
                                onBanner(tr(`已删除方案「${exp.name}」`, `Deleted recipe "${exp.name}"`));
                              } finally {
                                setBusy(false);
                              }
                            }}
                          >
                            <Trash2 size={13} strokeWidth={1.5} color="var(--sem-negative)" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SlideOverDrawer>
    </>
  );
}
