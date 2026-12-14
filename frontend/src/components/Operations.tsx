import { useEffect, useState } from "react";
import { api, workspace, type Identity } from "../api";
import { approve } from "./dialog";
import { ResultTable } from "./ResultTable";
type Item = {
  id: string;
  action: string;
  state: string;
  params: Record<string, unknown>;
  actor: string;
  expires_at: string;
};
type Action = { name: string; display_name: string; input_schema: { required?: string[] }; status: string };
type Row = Record<string, unknown>;
export function Operations({
  ns,
  identity,
  refresh,
}: {
  ns: string;
  identity: Identity;
  refresh: () => Promise<void>;
}) {
  const [rule, setRule] = useState("nonnegative");
  const [role, setRole] = useState("consumer");
  const [requests, setRequests] = useState<Item[]>([]);
  const [actions, setActions] = useState<Action[]>([]);
  const [sources, setSources] = useState<{ id: string; name: string; kind: string }[]>([]);
  const [audit, setAudit] = useState<Row[]>([]);
  const [alerts, setAlerts] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const reviewer = identity.role !== "data_engineer";
  async function load() {
    const [items, definitions, sources, entries, alerts] = await Promise.all([
      workspace<Item[]>(ns, "action-requests"),
      workspace<Action[]>(ns, "actions"),
      api.listSources(ns),
      reviewer ? workspace<Row[]>(ns, "audit") : [],
      workspace<Row[]>(ns, "alerts"),
    ]);
    setRequests(items);
    setActions(definitions.filter((a) => a.status === "published"));
    setSources(sources.filter((s) => ["rest_api", "sap_odata", "mcp_server"].includes(s.kind)));
    setAudit(entries);
    setAlerts(alerts);
  }
  useEffect(() => {
    void load().catch((e) => setMessage(e.message));
  }, [ns]);
  async function run(fn: () => Promise<string>) {
    setBusy(true);
    setMessage("");
    try {
      setMessage(await fn());
      await load();
    } catch (e) {
      setMessage(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function execute(action_name: string, params: Row, request_id?: string) {
    if (request_id && !(await approve("确认向上游系统提交已批准的动作？此操作会产生实际业务变更。")))
      return "已取消。";
    const r = await workspace<{ ok: boolean; error: string; summary: string }>(ns, "exec/action", {
      action_name,
      params,
      request_id,
      dry_run: !request_id,
    });
    if (!r.ok) throw Error(r.error || r.summary);
    return request_id ? "已执行。" : "预演通过，等待另一位负责人审批。";
  }
  return (
    <main className="desk">
      <div className="desk-inner operations">
        <div className="desk-line">
          <h1>动作与审计</h1>
          <button className="btn" disabled={busy} onClick={() => void run(async () => "已刷新。")}>
            刷新记录
          </button>
        </div>
        {message && <p role="status">{message}</p>}
        <h2>待处理动作</h2>
        {!requests.length && <p>还没有待处理的预演。审批在预演后 30 分钟内有效。</p>}
        {requests.map((r) => (
          <section key={r.id}>
            <strong>
              {r.action} · {r.state === "pending" ? "待审批" : "已批准"}
            </strong>
            <p>
              {r.actor} · 有效至 {new Date(r.expires_at).toLocaleString()}
            </p>
            <dl>
              {Object.entries(r.params).map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                </div>
              ))}
            </dl>
            {reviewer &&
              identity.actor !== r.actor &&
              r.state === "pending" &&
              [true, false].map((ok) => (
                <button
                  className="btn"
                  disabled={busy}
                  key={String(ok)}
                  onClick={() =>
                    void run(async () => {
                      await workspace(ns, `action-requests/${r.id}/approve?approve=${ok}`, {});
                      return ok ? "已批准，由申请人执行。" : "已拒绝。";
                    })
                  }
                >
                  {ok ? "批准" : "拒绝"}
                </button>
              ))}
            {identity.actor === r.actor && r.state === "approved" && (
              <button
                className="btn btn-primary"
                disabled={busy}
                onClick={() => void run(() => execute(r.action, r.params, r.id))}
              >
                执行已批准动作
              </button>
            )}
          </section>
        ))}
        {!!actions.length && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              void run(() => execute(String(data.get("action")), JSON.parse(String(data.get("params")))));
            }}
          >
            <h2>预演已发布动作</h2>
            <select name="action" value={name} required onChange={(e) => setName(e.target.value)}>
              <option value="">选择动作</option>
              {actions.map((a) => (
                <option value={a.name} key={a.name}>
                  {a.display_name}
                </option>
              ))}
            </select>
            <label>
              参数（JSON）
              <textarea
                name="params"
                key={name}
                defaultValue={JSON.stringify(
                  Object.fromEntries(
                    (actions.find((a) => a.name === name)?.input_schema.required || []).map((k) => [k, ""]),
                  ),
                )}
              />
            </label>
            <button className="btn" disabled={busy}>
              预演并申请审批
            </button>
          </form>
        )}
        {identity.role !== "steward" && (
          <details>
            <summary>配置业务动作</summary>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const d = Object.fromEntries(new FormData(e.currentTarget));
                void run(async () => {
                  const tool = sources.find((s) => s.id === d.data_source_id)?.kind === "mcp_server";
                  await workspace(ns, "actions", {
                    name: d.name,
                    display_name: d.label,
                    data_source_id: d.data_source_id,
                    binding_kind: tool ? "mcp_tool" : "api_endpoint",
                    binding_spec: tool ? { tool_name: d.path } : { method: "POST", path: d.path },
                    input_schema: {
                      type: "object",
                      required: String(d.fields)
                        .split(",")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    },
                  });
                  await refresh();
                  return "已提交定义，请到决策台试算和发布。";
                });
              }}
            >
              <label>
                动作标识
                <input required name="name" pattern="[A-Za-z_][A-Za-z0-9_]*" />
              </label>
              <label>
                显示名称
                <input required name="label" />
              </label>
              <label>
                来源
                <select name="data_source_id" required>
                  <option value="">选择 REST 或 MCP 来源</option>
                  {sources.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                POST 相对路径或 MCP 工具名
                <input name="path" required />
              </label>
              <label>
                必填参数，用英文逗号隔开
                <input name="fields" />
              </label>
              <button className="btn" disabled={busy}>
                提交评审
              </button>
            </form>
          </details>
        )}
        {reviewer && (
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
        )}
        {identity.role === "admin" && (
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
        )}
        <h2>来源告警</h2>
        {alerts.length ? <ResultTable rows={alerts} /> : <p>暂无告警。</p>}
        {reviewer && (
          <>
            <h2>最近操作</h2>
            <ResultTable rows={audit} />
          </>
        )}
      </div>
    </main>
  );
}
