import { useState, useEffect, useMemo } from "react";
import { Sparkles } from "lucide-react";
import { api, workspace } from "../api";
import { useI18n } from "../i18n";
import type { LivingClassNode } from "../types";
import { approve } from "./dialog";
import { ResultTable } from "./ResultTable";

type Row = Record<string, unknown>;
type MetricItem = { id: string; name: string; status?: string; synonyms?: string[] };

function useSave(after: () => Promise<void>) {
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  async function run(fn: () => Promise<string>) {
    setBusy(true);
    setMessage("");
    try {
      setMessage(await fn());
      await after();
    } catch (e) {
      setMessage(String(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, message, run, setMessage };
}

export function ReleaseChecks({ ns, refresh }: { ns: string; refresh: () => Promise<void> }) {
  const { tr } = useI18n();
  const [rule, setRule] = useState("nonnegative");
  const [metrics, setMetrics] = useState<MetricItem[]>([]);
  const { busy, run, message } = useSave(refresh);

  useEffect(() => {
    void api
      .listMetrics(ns)
      .then((list) =>
        setMetrics(
          list
            .map((m) => ({
              id: String(m.id ?? m.name ?? ""),
              name: String(m.name ?? ""),
              status: m.status ? String(m.status) : undefined,
              synonyms: Array.isArray(m.synonyms) ? m.synonyms.map(String) : [],
            }))
            .filter((m) => m.name && (!m.status || m.status === "published")),
        ),
      )
      .catch(() => setMetrics([]));
  }, [ns]);

  const handleQuickMetricCheck = (metric: MetricItem) => {
    void run(async () => {
      await api.createEvalScenario(ns, {
        name: `nonneg_${metric.name}`,
        question: metric.synonyms?.[0] || metric.name,
        scope: { mode: "live", params: {} },
        assertions: [
          {
            type: "nonnegative",
            field: metric.name,
            other: "",
            question: "",
            reference_field: "",
            tolerance: 0,
          },
        ],
      });
      return tr(
        `已为指标「${metric.name}」添加非负发布检查，下次试算自动执行。`,
        `Added non-negative release check for "${metric.name}".`,
      );
    });
  };

  return (
    <div className="operations rule-panel">
      {message && <p role="status">{message}</p>}
      <details>
        <summary>{tr("新增发布检查（支持从指标一键生成）", "Add Release Check (1-Click or Custom)")}</summary>

        {metrics.length > 0 && (
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", margin: "10px 0 12px" }}>
            <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              {tr("一键添加指标非负校验：", "Quick metric check:")}
            </span>
            {metrics.slice(0, 6).map((m) => (
              <button
                key={m.id}
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={() => handleQuickMetricCheck(m)}
              >
                <Sparkles size={12} strokeWidth={1.6} /> {m.name} ≥ 0
              </button>
            ))}
          </div>
        )}

        <form
          className="action-v2-form"
          style={{ marginTop: 8 }}
          onSubmit={(e) => {
            e.preventDefault();
            const d = Object.fromEntries(new FormData(e.currentTarget));
            void run(async () => {
              const historical = d.type === "value_equals";
              const qText = String(d.question || "").trim();
              const autoName =
                String(d.name || "").trim() ||
                `check_${qText.slice(0, 20).replace(/[^A-Za-z0-9]+/g, "_").toLowerCase() || Date.now()}`;
              await api.createEvalScenario(ns, {
                name: autoName,
                question: qText,
                scope: {
                  mode: historical ? "historical" : "live",
                  params: d.month ? { month: d.month } : {},
                },
                assertions: [
                  {
                    type: String(d.type),
                    field: String(d.field),
                    other: String(d.other ?? ""),
                    question: String(d.reference ?? ""),
                    reference_field: String(d.other ?? ""),
                    value: historical ? String(d.expected) : undefined,
                    tolerance: Number(d.tolerance || 0),
                  },
                ],
              });
              return tr("下次试算将执行这项检查。", "This check will run on the next trial simulation.");
            });
          }}
        >
          <label>
            {tr("业务问题", "Business Question")}
            <input name="question" required placeholder={tr("例如：当前净GMV是多少？", "e.g. What is current net GMV?")} />
          </label>
          <label>
            {tr("检查规则", "Rule")}
            <select name="type" value={rule} onChange={(e) => setRule(e.target.value)}>
              <option value="nonnegative">{tr("数值非负", "Non-negative value")}</option>
              <option value="unique">{tr("编号唯一", "Unique IDs")}</option>
              <option value="lte">{tr("不超过另一字段", "Less than or equal to another field")}</option>
              <option value="value_equals">{tr("历史月份对账", "Historical month reconciliation")}</option>
              <option value="reconcile">{tr("对比独立来源指标", "Reconcile against external metric")}</option>
            </select>
          </label>
          <label>
            {tr("结果字段", "Result Field")}
            <input name="field" list="rc-metric-fields" required placeholder={metrics[0]?.name || "amount"} />
            <datalist id="rc-metric-fields">
              {metrics.map((m) => (
                <option key={m.id} value={m.name} />
              ))}
            </datalist>
          </label>
          <label>
            {tr("检查名称（留空自动生成）", "Check Name (auto-generated if blank)")}
            <input name="name" placeholder="gmv_nonnegative" />
          </label>
          {["lte", "reconcile"].includes(rule) && (
            <label>
              {tr("对比字段", "Comparison Field")}
              <input name="other" required />
            </label>
          )}
          {rule === "reconcile" && (
            <label>
              {tr("独立对账指标", "External Reconciliation Metric")}
              <input name="reference" list="rc-metric-fields" required />
            </label>
          )}
          {rule === "value_equals" && (
            <>
              <label>
                {tr("固定月份", "Fixed Month")}
                <input name="month" type="month" required />
              </label>
              <label>
                {tr("历史期望值", "Historical Expected Value")}
                <input name="expected" type="number" step="any" required />
              </label>
            </>
          )}
          {["value_equals", "reconcile"].includes(rule) && (
            <label>
              {tr("允许误差", "Allowed Tolerance")}
              <input name="tolerance" type="number" min="0" step="any" defaultValue={0} />
            </label>
          )}
          <div className="wide action-buttons">
            <button className="btn btn-primary" disabled={busy}>
              {tr("保存检查", "Save Check")}
            </button>
          </div>
        </form>
      </details>
    </div>
  );
}

export function PlatformAccess({ ns }: { ns: string }) {
  const { tr } = useI18n();
  const [grants, setGrants] = useState<Row[]>([]);
  const [classes, setClasses] = useState<LivingClassNode[]>([]);
  const [key, setKey] = useState("");
  const [role, setRole] = useState("consumer");
  const [selectedTable, setSelectedTable] = useState("");
  const [customTable, setCustomTable] = useState("");
  const [selectedField, setSelectedField] = useState("");
  const [customField, setCustomField] = useState("");

  const load = async () => setGrants(await api.listGrants(ns));
  const { busy, run, message, setMessage } = useSave(load);

  useEffect(() => {
    void load().catch((e) => setMessage(String(e)));
    void api
      .getLivingGraph(ns)
      .then((g) => setClasses(g.classes || []))
      .catch(() => setClasses([]));
  }, [ns]);

  const tableOptions = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<{ table: string; label: string; fields: string[] }> = [];
    for (const c of classes) {
      const tbl = (c.primary_table || c.name).toLowerCase();
      if (!tbl || seen.has(tbl)) continue;
      seen.add(tbl);
      out.push({
        table: tbl,
        label: c.primary_table ? `${c.primary_table} · ${c.display_name || c.name}` : c.name,
        fields: c.properties.map((p) => p.name),
      });
    }
    return out;
  }, [classes]);

  const activeTableEntry = useMemo(
    () => tableOptions.find((t) => t.table === selectedTable) || null,
    [tableOptions, selectedTable],
  );

  return (
    <main className="desk">
      <div className="desk-inner operations action-page">
        <h1>{tr("用户与权限", "Users & Permissions")}</h1>
        {message && <p role="status">{message}</p>}
        <details>
          <summary>{tr("分配工作空间权限", "Assign Workspace Access")}</summary>
          <form
            className="action-v2-form"
            style={{ marginTop: 10 }}
            onSubmit={(e) => {
              e.preventDefault();
              const d = Object.fromEntries(new FormData(e.currentTarget));
              void run(async () => {
                const table = (selectedTable === "__custom__" ? customTable : selectedTable)
                  .trim()
                  .toLowerCase();
                const field = (selectedField === "__custom__" ? customField : selectedField).trim();
                const values = String(d.values ?? "")
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean);
                if ((table || field || values.length) && !(table && field && values.length))
                  throw Error(
                    tr(
                      "请同时选择数据表、行权限字段并填写允许值。",
                      "Please specify table, row-level filter field, and allowed values together.",
                    ),
                  );
                const res = await api.createGrant(ns, {
                  name: String(d.name),
                  role: String(d.role),
                  table_allowlist: table ? [table] : [],
                  row_filters: table ? { [table]: { [field]: values } } : {},
                  column_denylist: [],
                  doc_acl_tags: [],
                  auto_deny_pii: true,
                  mcp_actions: Boolean(d.actions),
                });
                setKey(String(res.api_key));
                setSelectedTable("");
                setCustomTable("");
                setSelectedField("");
                setCustomField("");
                return tr(
                  "请妥善保存密钥。离开页面后不再显示。",
                  "Save this key securely. It will not be shown again after leaving this page.",
                );
              });
            }}
          >
            <label>
              {tr("用户或岗位名称", "User or Role Name")}
              <input name="name" required placeholder={tr("例如：华东财务专员", "e.g. east-region-analyst")} />
            </label>
            <label>
              {tr("权限角色", "Role")}
              <select name="role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="consumer">{tr("业务查询", "Business Consumer")}</option>
                <option value="steward">{tr("业务审批", "Business Steward")}</option>
                <option value="data_engineer">{tr("数据建模", "Data Engineer")}</option>
              </select>
            </label>
            <label
              className="wide"
              style={{
                display: "flex",
                flexDirection: "row",
                alignItems: "center",
                gap: 8,
                cursor: "pointer",
              }}
            >
              <input name="actions" type="checkbox" style={{ width: "auto", margin: 0, flexShrink: 0 }} />
              <span>
                {tr(
                  "允许通过 MCP 处理业务动作（仍受岗位与审批规则限制）",
                  "Allow business actions via MCP (still subject to role & approval guardrails)",
                )}
              </span>
            </label>
            {role === "consumer" && (
              <>
                <label>
                  {tr("限定数据表或对象（可选）", "Restrict to Table or Object (optional)")}
                  {tableOptions.length > 0 ? (
                    <select
                      value={selectedTable}
                      onChange={(e) => {
                        setSelectedTable(e.target.value);
                        setSelectedField("");
                      }}
                    >
                      <option value="">{tr("不限定（全部已发布对象）", "No restriction (all published objects)")}</option>
                      {tableOptions.map((opt) => (
                        <option key={opt.table} value={opt.table}>
                          {opt.label}
                        </option>
                      ))}
                      <option value="__custom__">{tr("手动输入表名…", "Enter custom table name…")}</option>
                    </select>
                  ) : (
                    <input
                      value={customTable}
                      onChange={(e) => {
                        setSelectedTable("__custom__");
                        setCustomTable(e.target.value);
                      }}
                      placeholder="t_ord_main"
                    />
                  )}
                </label>

                {selectedTable === "__custom__" && tableOptions.length > 0 && (
                  <label>
                    {tr("自定义表名", "Custom Table Name")}
                    <input value={customTable} onChange={(e) => setCustomTable(e.target.value)} placeholder="t_ord_main" />
                  </label>
                )}

                {(selectedTable || customTable) && (
                  <>
                    <label>
                      {tr("行权限字段", "Row-Level Filter Field")}
                      {activeTableEntry && activeTableEntry.fields.length > 0 ? (
                        <select
                          value={selectedField}
                          onChange={(e) => setSelectedField(e.target.value)}
                        >
                          <option value="">{tr("选择字段…", "Select field…")}</option>
                          {activeTableEntry.fields.map((f) => (
                            <option key={f} value={f}>
                              {f}
                            </option>
                          ))}
                          <option value="__custom__">{tr("手动输入字段名…", "Enter custom field…")}</option>
                        </select>
                      ) : (
                        <input
                          value={customField}
                          onChange={(e) => {
                            setSelectedField("__custom__");
                            setCustomField(e.target.value);
                          }}
                          placeholder="region"
                        />
                      )}
                    </label>

                    {selectedField === "__custom__" && activeTableEntry && (
                      <label>
                        {tr("自定义字段名", "Custom Field Name")}
                        <input value={customField} onChange={(e) => setCustomField(e.target.value)} placeholder="region" />
                      </label>
                    )}

                    <label className="wide">
                      {tr("允许值（英文逗号分隔）", "Allowed Values (comma-separated)")}
                      <input name="values" placeholder="EAST, NORTH" />
                    </label>
                  </>
                )}
              </>
            )}
            <div className="wide action-buttons">
              <button className="btn btn-primary" disabled={busy}>
                {tr("创建凭据", "Create Credential")}
              </button>
            </div>
          </form>
          {key && <code style={{ display: "block", marginTop: 10 }}>{key}</code>}
        </details>
        {grants.map((g) => (
          <section className="desk-line" key={String(g.id)}>
            <div>
              <strong>{String(g.name)}</strong>
              <p>
                {
                  (
                    {
                      consumer: tr("业务查询", "Business Consumer"),
                      steward: tr("业务审批", "Business Steward"),
                      data_engineer: tr("数据建模", "Data Engineer"),
                      runtime: tr("运行端", "Agent Runtime"),
                    } as Record<string, string>
                  )[String(g.role)]
                }{" "}
                · {String(g.id)}
              </p>
            </div>
            <button
              className="btn"
              disabled={busy}
              onClick={async () => {
                if (
                  await approve(
                    tr(
                      "撤销“" + String(g.name) + "”的凭据？相关登录会话和动作授权将失效。",
                      `Revoke credential "${String(g.name)}"? Active sessions and action authorizations will be invalidated.`,
                    ),
                  )
                )
                  void run(async () => {
                    await api.deleteGrant(ns, String(g.id));
                    setKey("");
                    return tr("凭据已撤销。", "Credential revoked.");
                  });
              }}
            >
              {tr("撤销凭据", "Revoke Credential")}
            </button>
          </section>
        ))}
      </div>
    </main>
  );
}

export function Alerts({ ns }: { ns: string }) {
  const { tr } = useI18n();
  const [alerts, setAlerts] = useState<Row[]>([]),
    [error, setError] = useState("");
  useEffect(() => {
    workspace<Row[]>(ns, "alerts")
      .then(setAlerts)
      .catch((e) => setError(String(e)));
  }, [ns]);
  return (
    <main className="desk">
      <div className="desk-inner action-page">
        <h1>{tr("告警通知", "Alerts")}</h1>
        {error ? (
          <p role="alert">{error}</p>
        ) : alerts.length ? (
          <ResultTable rows={alerts} />
        ) : (
          <p>{tr("暂无来源告警。", "No source alerts.")}</p>
        )}
      </div>
    </main>
  );
}
