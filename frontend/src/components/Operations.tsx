import { useState, useEffect } from "react";
import { api, workspace } from "../api";
import { useI18n } from "../i18n";
import { approve } from "./dialog";
import { ResultTable } from "./ResultTable";

type Row = Record<string, unknown>;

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
  const { busy, run, message } = useSave(refresh);
  return (
    <div className="operations rule-panel">
      {message && <p role="status">{message}</p>}
      <details>
        <summary>{tr("新增发布检查", "Add Release Check")}</summary>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const d = Object.fromEntries(new FormData(e.currentTarget));
            void run(async () => {
              const historical = d.type === "value_equals";
              await api.createEvalScenario(ns, {
                name: String(d.name),
                question: String(d.question),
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
            {tr("检查名称", "Check Name")}
            <input name="name" required />
          </label>
          <label>
            {tr("业务问题", "Business Question")}
            <input name="question" required />
          </label>
          <label>
            {tr("规则", "Rule")}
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
            <input name="field" required />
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
              <input name="reference" required />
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
          <button className="btn" disabled={busy}>
            {tr("保存检查", "Save Check")}
          </button>
        </form>
      </details>
    </div>
  );
}

export function PlatformAccess({ ns }: { ns: string }) {
  const { tr } = useI18n();
  const [grants, setGrants] = useState<Row[]>([]);
  const [key, setKey] = useState(""),
    [role, setRole] = useState("consumer");
  const load = async () => setGrants(await api.listGrants(ns));
  const { busy, run, message, setMessage } = useSave(load);
  useEffect(() => {
    void load().catch((e) => setMessage(String(e)));
  }, [ns]);
  return (
    <main className="desk">
      <div className="desk-inner operations action-page">
        <h1>{tr("用户与权限", "Users & Permissions")}</h1>
        {message && <p role="status">{message}</p>}
        <details>
          <summary>{tr("分配工作空间权限", "Assign Workspace Access")}</summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const d = Object.fromEntries(new FormData(e.currentTarget));
              void run(async () => {
                const table = String(d.table ?? "")
                    .trim()
                    .toLowerCase(),
                  field = String(d.field ?? "").trim(),
                  values = String(d.values ?? "")
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean);
                if ((table || field || values.length) && !(table && field && values.length))
                  throw Error(
                    tr(
                      "请同时填写表名、行权限字段和允许值。",
                      "Please specify table name, row-level filter field, and allowed values together.",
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
                return tr(
                  "请妥善保存密钥。离开页面后不再显示。",
                  "Save this key securely. It will not be shown again after leaving this page.",
                );
              });
            }}
          >
            <label>
              {tr("用户或岗位", "User or Role Name")}
              <input name="name" required />
            </label>
            <label>
              {tr("权限", "Role")}
              <select name="role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="consumer">{tr("业务查询", "Business Consumer")}</option>
                <option value="steward">{tr("业务审批", "Business Steward")}</option>
                <option value="data_engineer">{tr("数据建模", "Data Engineer")}</option>
              </select>
            </label>
            <label>
              {tr(
                "允许通过 MCP 处理业务动作（仍受岗位限制）",
                "Allow business actions via MCP (still subject to role limits)",
              )}
              <input name="actions" type="checkbox" />
            </label>
            {role === "consumer" && (
              <>
                {" "}
                <label>
                  {tr("限定数据表或远端对象", "Restrict to Table or Remote Object")}
                  <input name="table" />
                </label>
                <label>
                  {tr("行权限字段", "Row-Level Filter Field")}
                  <input name="field" />
                </label>
                <label>
                  {tr("允许值，用英文逗号隔开", "Allowed Values (comma-separated)")}
                  <input name="values" />
                </label>
              </>
            )}
            <button className="btn" disabled={busy}>
              {tr("创建凭据", "Create Credential")}
            </button>
          </form>
          {key && <code>{key}</code>}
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
