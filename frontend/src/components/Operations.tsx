import { useState, useEffect } from "react";
import { api, workspace } from "../api";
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
  const [rule, setRule] = useState("nonnegative");
  const { busy, run, message } = useSave(refresh);
  return (
    <div className="operations rule-panel">
      {message && <p role="status">{message}</p>}
      <details>
        <summary>新增发布检查</summary>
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
              return "下次试算将执行这项检查。";
            });
          }}
        >
          <label>
            检查名称
            <input name="name" required />
          </label>
          <label>
            业务问题
            <input name="question" required />
          </label>
          <label>
            规则
            <select name="type" value={rule} onChange={(e) => setRule(e.target.value)}>
              <option value="nonnegative">数值非负</option>
              <option value="unique">编号唯一</option>
              <option value="lte">不超过另一字段</option>
              <option value="value_equals">历史月份对账</option>
              <option value="reconcile">对比独立来源指标</option>
            </select>
          </label>
          <label>
            结果字段
            <input name="field" required />
          </label>
          {["lte", "reconcile"].includes(rule) && (
            <label>
              对比字段
              <input name="other" required />
            </label>
          )}
          {rule === "reconcile" && (
            <label>
              独立对账指标
              <input name="reference" required />
            </label>
          )}
          {rule === "value_equals" && (
            <>
              <label>
                固定月份
                <input name="month" type="month" required />
              </label>
              <label>
                历史期望值
                <input name="expected" type="number" step="any" required />
              </label>
            </>
          )}
          {["value_equals", "reconcile"].includes(rule) && (
            <label>
              允许误差
              <input name="tolerance" type="number" min="0" step="any" defaultValue={0} />
            </label>
          )}
          <button className="btn" disabled={busy}>
            保存检查
          </button>
        </form>
      </details>
    </div>
  );
}

export function PlatformAccess({ ns }: { ns: string }) {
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
        <h1>用户与权限</h1>
        {message && <p role="status">{message}</p>}
        <details>
          <summary>分配工作空间权限</summary>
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
                  throw Error("请同时填写表名、行权限字段和允许值。");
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
                return "请妥善保存密钥。离开页面后不再显示。";
              });
            }}
          >
            <label>
              用户或岗位
              <input name="name" required />
            </label>
            <label>
              权限
              <select name="role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="consumer">业务查询</option>
                <option value="steward">业务审批</option>
                <option value="data_engineer">数据建模</option>
              </select>
            </label>
            <label>允许通过 MCP 处理业务动作（仍受岗位限制）<input name="actions" type="checkbox"/></label>
            {role === "consumer" && (
              <>
                {" "}
                <label>
                  限定数据表或远端对象
                  <input name="table" />
                </label>
                <label>
                  行权限字段
                  <input name="field" />
                </label>
                <label>
                  允许值，用英文逗号隔开
                  <input name="values" />
                </label>
              </>
            )}
            <button className="btn" disabled={busy}>
              创建凭据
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
                      consumer: "业务查询",
                      steward: "业务审批",
                      data_engineer: "数据建模",
                      runtime: "运行端",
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
                if (await approve("撤销“" + String(g.name) + "”的凭据？相关登录会话和动作授权将失效。"))
                  void run(async () => {
                    await api.deleteGrant(ns, String(g.id));
                    setKey("");
                    return "凭据已撤销。";
                  });
              }}
            >
              撤销凭据
            </button>
          </section>
        ))}
      </div>
    </main>
  );
}

export function Alerts({ ns }: { ns: string }) {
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
        <h1>告警通知</h1>
        {error ? (
          <p role="alert">{error}</p>
        ) : alerts.length ? (
          <ResultTable rows={alerts} />
        ) : (
          <p>暂无来源告警。</p>
        )}
      </div>
    </main>
  );
}
