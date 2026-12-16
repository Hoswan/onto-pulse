import { useEffect, useState } from "react";
import { api, workspace } from "../api";
import type { DataSource, ExecutionRecipe, OntologyInfo } from "../types";
import { approve } from "./dialog";

type Rule = {
  label: string;
  scope: string;
  field: string;
  op: string;
  value: string | number | (string | number)[];
};
type Policy = {
  recipe?: string;
  bindings?: Record<string, string>;
  conditions?: Rule[];
  once_per_object?: boolean;
  ttl_minutes?: number;
  submit_roles?: string[];
  review_roles?: string[];
  submit_grants?: string[];
  review_grants?: string[];
  receipt_field?: string;
  receipt_path?: string;
  second_review_above?: string;
  auto_approve_up_to?: string;
  second_review_grants?: string[];
};
type Definition = {
  id: string;
  name: string;
  display_name: string;
  description: string;
  data_source_id: string;
  input_schema: { required?: string[]; properties?: Record<string, unknown> };
  policy: Policy;
  status: string;
  binding_spec: { path?: string; tool_name?: string };
};
const roles: Record<string, string> = {
  consumer: "业务查询",
  steward: "业务审批",
  admin: "管理员",
  data_engineer: "数据建模",
};
const ops: Record<string, string> = {
  lte: "不超过",
  lt: "小于",
  gt: "大于",
  gte: "不低于",
  eq: "等于",
  in: "属于",
};
const outputs: Record<string, string> = {
  ids: "对象编号列表",
  amount: "总金额",
  count: "数量",
  items: "逐项编号与金额",
};
const parse = (s: string) => (/^-?(0|[1-9]\d*)(\.\d+)?$/.test(s.trim()) ? Number(s) : s.trim());
export function ActionDefinitions({
  ns,
  admin,
  adminOrBuilder,
  sources,
  ontologies,
  refresh,
  inbox,
}: {
  ns: string;
  admin: boolean;
  adminOrBuilder: boolean;
  sources: DataSource[];
  ontologies: OntologyInfo[];
  refresh: () => Promise<void>;
  inbox: () => void;
}) {
  const [actions, setActions] = useState<Definition[]>([]),
    [recipes, setRecipes] = useState<ExecutionRecipe[]>([]),
    [grants, setGrants] = useState<Record<string, unknown>[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false),
    [edit, setEdit] = useState<Definition | null>();
  const [recipe, setRecipe] = useState(""),
    [rules, setRules] = useState<Rule[]>([]);
  const [submit, setSubmit] = useState(""),
    [review, setReview] = useState("");
  const options = sources.filter((s) => ["rest_api", "sap_odata", "mcp_server"].includes(s.kind));
  useEffect(() => {
    Promise.all([
      workspace<Definition[]>(ns, "actions"),
      api.listExperiences(ns),
      admin ? api.listGrants(ns) : Promise.resolve([]),
    ])
      .then(([defs, plans, people]) => {
        setActions(defs.filter((a) => a.status === "published"));
        setRecipes(
          plans.filter(
            (p) => p.trust_status === "verified" && p.ontology_id && p.steps.at(-1)?.kind === "summarize",
          ),
        );
        setGrants(people.filter((g) => g.is_active));
        setLoaded(true);
      })
      .catch((e) => setMessage(String(e)));
  }, [ns, admin]);
  function start(d: Definition | null) {
    setEdit(d);
    setRecipe(d?.policy.recipe || recipes[0]?.name || "");
    setRules(d?.policy.conditions || []);
    setSubmit(d?.policy.submit_roles?.[0] || "steward");
    setReview(d?.policy.review_roles?.[0] || "steward");
    setMessage("");
  }
  function update(i: number, patch: Partial<Rule>) {
    setRules(rules.map((r, index) => (i === index ? { ...r, ...patch } : r)));
  }
  async function save(fn: () => Promise<string>) {
    setBusy(true);
    setMessage("");
    try {
      setMessage(await fn());
      await refresh();
      setEdit(undefined);
    } catch (err) {
      setMessage(String(err));
    } finally {
      setBusy(false);
    }
  }
  const plan = recipes.find((r) => r.name === recipe);
  const field = (v: string) =>
    Object.entries(edit?.policy.bindings || {}).find(([, key]) => key === v)?.[0] ??
    (!edit && ["ids", "amount"].includes(v) ? v : "");
  function person(type: string, role: string, prev?: string[]) {
    return (
      <label>
        {type === "second" ? "复审凭据" : "限定凭据（可选）"}
        <select key={role} name={type} defaultValue={prev?.[0] || ""}>
          <option value="">{type === "second" ? "不启用复审" : "该岗位全部用户"}</option>
          {prev?.[0] && !grants.some((g) => g.id === prev[0]) && (
            <option value={prev[0]}>原凭据已失效，请重新选择</option>
          )}
          {grants
            .filter((g) => g.role === role)
            .map((g) => (
              <option key={String(g.id)} value={String(g.id)}>
                {String(g.name)} · {String(g.id).slice(0, 8)}
              </option>
            ))}
        </select>
      </label>
    );
  }
  return (
    <main className="desk">
      <div className="desk-inner action-page operations">
        <div className="desk-line">
          <h1>业务动作</h1>
          {edit === undefined && adminOrBuilder && (
            <button className="btn btn-primary" disabled={!loaded} onClick={() => start(null)}>
              新增动作
            </button>
          )}
        </div>
        <p>
          将已验证的计算结果交给业务系统。定义发布后，符合条件的用户可以在决策台申请，默认由另一位负责人审批。
        </p>
        {message && <p role="status">{message}</p>}
        {edit !== undefined && (
          <form
            key={edit?.id || "new"}
            className="action-editor"
            onSubmit={(e) => {
              e.preventDefault();
              const d = Object.fromEntries(new FormData(e.currentTarget));
              void save(async () => {
                const tool = options.find((s) => s.id === d.data_source_id)?.kind === "mcp_server";
                const domain = ontologies.find((o) => o.id === plan?.ontology_id);
                if (
                  recipe &&
                  !Object.keys(outputs).some((k) => ["ids", "items"].includes(k) && String(d[k] || "").trim())
                )
                  throw Error("请映射对象编号列表或逐项编号与金额");
                if (recipe && !domain) throw Error("请选择已发布的计算方案");
                const entries = Object.keys(outputs)
                  .map((k) => [String(d[k] || "").trim(), k])
                  .filter(([v]) => v);
                const bindings = Object.fromEntries(entries);
                if (Object.keys(bindings).length !== entries.length)
                  throw Error("不同结果需要映射到不同参数");
                const required = recipe
                  ? Object.keys(bindings)
                  : String(d.fields || "")
                      .split(",")
                      .map((k) => k.trim())
                      .filter(Boolean);
                if (d.autoLimit && (!d.once || !d.receipt || !d.applicant))
                  throw Error("自动审批需要限定申请凭据、每个对象仅执行一次和回执编号字段。");
                if (
                  Boolean(d.secondLimit) !== Boolean(d.second) ||
                  (d.second && (!d.reviewer || d.reviewer === d.second))
                )
                  throw Error("请填写复审金额，并分别指定两位审批人。");
                if (d.autoLimit && d.secondLimit && Number(d.autoLimit) > Number(d.secondLimit))
                  throw Error("自动审批上限不能高于复审起点。");
                const conditions = rules.map((r) => ({
                  ...r,
                  value: r.op === "in" ? String(r.value).split(",").map(parse) : parse(String(r.value)),
                }));
                await workspace(ns, "actions", {
                  ontology_slug: domain?.slug || "manual",
                  name: d.name,
                  display_name: d.label,
                  description: d.description,
                  replace_id: edit?.id,
                  data_source_id: d.data_source_id,
                  binding_kind: tool ? "mcp_tool" : "api_endpoint",
                  binding_spec: tool ? { tool_name: d.path } : { method: "POST", path: d.path },
                  input_schema: edit?.input_schema?.properties
                    ? edit.input_schema
                    : { ...edit?.input_schema, type: "object", required },
                  policy: {
                    recipe,
                    bindings,
                    conditions,
                    ttl_minutes: Number(d.ttl),
                    once_per_object: !!d.once,
                    receipt_field: d.receipt,
                    receipt_path: d.lookup,
                    auto_approve_up_to: d.autoLimit || null,
                    second_review_above: d.secondLimit || null,
                    second_review_grants: d.second ? [d.second] : [],
                    submit_roles: [submit],
                    review_roles: [review],
                    submit_grants: d.applicant ? [d.applicant] : [],
                    review_grants: d.reviewer ? [d.reviewer] : [],
                  },
                });
                return "已提交定义。请在决策台核对规则、试算并发布。";
              });
            }}
          >
            <h2>执行内容</h2>
            <label>
              业务名称
              <input name="label" required defaultValue={edit?.display_name} placeholder="发起赔付" />
            </label>
            <label>
              动作标识
              <input
                name="name"
                required
                readOnly={!!edit}
                defaultValue={edit?.name}
                pattern="[A-Za-z_][A-Za-z0-9_]*"
                placeholder="recall_payout"
              />
            </label>
            <label className="wide">
              执行影响
              <input
                name="description"
                required
                defaultValue={edit?.description}
                placeholder="将整份赔付清单提交到财务系统"
              />
            </label>
            <label>
              目标系统
              <select name="data_source_id" required defaultValue={edit?.data_source_id || ""}>
                <option value="">选择 REST、OData 或 MCP 来源</option>
                {options.map((s) => (
                  <option value={s.id} key={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              POST 相对路径或 MCP 工具名
              <input
                name="path"
                required
                defaultValue={edit?.binding_spec.path || edit?.binding_spec.tool_name}
              />
            </label>
            <label>
              回执编号字段（可选）
              <input name="receipt" defaultValue={edit?.policy.receipt_field} placeholder="receipt_id" />
            </label>
            <label>
              回执查询路径（可选）
              <input
                name="lookup"
                defaultValue={edit?.policy.receipt_path}
                placeholder="/receipts/{request_id}"
              />
            </label>
            <h2>推导依据与参数</h2>
            <label className="wide">
              计算方案
              <select
                name="recipe"
                value={recipe}
                onChange={(e) => {
                  setRecipe(e.target.value);
                  setRules([]);
                  if (!e.target.value && submit === "consumer") setSubmit("steward");
                }}
              >
                {recipes.map((r) => (
                  <option value={r.name} key={r.id}>
                    {r.question_patterns[0] || r.name} · {r.name}
                  </option>
                ))}
                {!edit && <option value="">独立动作，手动填写参数</option>}
              </select>
            </label>
            {recipe ? (
              <>
                <p className="wide">
                  填写目标系统对应的参数名。未填写的字段不会发送。须包含编号列表或逐项明细。
                </p>
                {Object.entries(outputs).map(([k, label]) => (
                  <label key={k}>
                    {label}
                    <input name={k} defaultValue={field(k)} />
                  </label>
                ))}
                <h2>提交条件</h2>
                <datalist id="result-fields">
                  {Array.from(
                    new Set(
                      (plan?.steps || []).flatMap((step) =>
                        Array.isArray(step.fields) ? step.fields.map(String) : [],
                      ),
                    ),
                  ).map((k) => (
                    <option key={k} value={k} />
                  ))}
                </datalist>
                <label className="wide">
                  <span>
                    <input
                      type="checkbox"
                      name="once"
                      defaultChecked={edit?.policy.once_per_object ?? true}
                    />{" "}
                    每个对象只允许执行一次，跨批次检查重复编号
                  </span>
                </label>
                {rules.map((rule, i) => (
                  <fieldset className="wide" key={i}>
                    <legend>条件 {i + 1}</legend>
                    <label>
                      范围
                      <select
                        value={rule.scope}
                        onChange={(e) =>
                          update(i, {
                            scope: e.target.value,
                            field:
                              e.target.value === "summary"
                                ? "amount"
                                : String(plan?.steps.at(-1)?.field || ""),
                          })
                        }
                      >
                        <option value="summary">整份结果</option>
                        <option value="each">每条明细</option>
                      </select>
                    </label>
                    <label>
                      字段
                      {rule.scope === "summary" ? (
                        <select value={rule.field} onChange={(e) => update(i, { field: e.target.value })}>
                          <option value="amount">金额</option>
                          <option value="count">数量</option>
                        </select>
                      ) : (
                        <input
                          required
                          list="result-fields"
                          value={rule.field}
                          onChange={(e) => update(i, { field: e.target.value })}
                        />
                      )}
                    </label>
                    <label>
                      比较方式
                      <select value={rule.op} onChange={(e) => update(i, { op: e.target.value })}>
                        {Object.entries(ops).map(([v, t]) => (
                          <option key={v} value={v}>
                            {t}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {rule.op === "in" ? "允许值，用逗号分隔" : "比较值"}
                      <input
                        required
                        value={String(rule.value)}
                        onChange={(e) => update(i, { value: e.target.value })}
                      />
                    </label>
                    <label>
                      业务说明
                      <input
                        required
                        value={rule.label}
                        onChange={(e) => update(i, { label: e.target.value })}
                        placeholder="单次赔付不超过 3500 元"
                      />
                    </label>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => setRules(rules.filter((_, j) => j !== i))}
                    >
                      移除条件
                    </button>
                  </fieldset>
                ))}
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    setRules([
                      ...rules,
                      { label: "", scope: "summary", field: "amount", op: "lte", value: "" },
                    ])
                  }
                >
                  添加条件
                </button>
              </>
            ) : (
              <label>
                必填参数，用逗号分隔
                <input name="fields" />
              </label>
            )}
            <h2>申请与审批</h2>
            <label>
              申请和执行岗位
              <select value={submit} onChange={(e) => setSubmit(e.target.value)}>
                {Object.entries(roles)
                  .filter(([r]) => recipe || r !== "consumer")
                  .map(([r, t]) => (
                    <option key={r} value={r}>
                      {t}
                    </option>
                  ))}
              </select>
            </label>
            {admin && person("applicant", submit, edit?.policy.submit_grants)}
            <label>
              审批岗位
              <select value={review} onChange={(e) => setReview(e.target.value)}>
                <option value="steward">业务审批</option>
                <option value="admin">管理员</option>
              </select>
            </label>
            {admin && person("reviewer", review, edit?.policy.review_grants)}
            {admin && recipe && (
              <details className="wide">
                <summary>按金额分级审批（可选）</summary>
                <p>按方案的金额单位判断。留空时每笔都需一人批准。自动审批仍须符合所有业务条件。</p>
                <div className="approval-levels">
                  <label>
                    自动审批上限（含）
                    <input
                      type="number"
                      name="autoLimit"
                      min="0"
                      step="any"
                      defaultValue={edit?.policy.auto_approve_up_to ?? ""}
                    />
                  </label>
                  <label>
                    超过此金额需复审
                    <input
                      type="number"
                      name="secondLimit"
                      min="0"
                      step="any"
                      defaultValue={edit?.policy.second_review_above ?? ""}
                    />
                  </label>
                  {person("second", review, edit?.policy.second_review_grants)}
                </div>
              </details>
            )}
            <label>
              有效期（分钟）
              <input
                type="number"
                name="ttl"
                min={1}
                max={1440}
                defaultValue={edit?.policy.ttl_minutes || 30}
                required
              />
            </label>
            <div className="wide action-buttons">
              <button className="btn btn-primary" disabled={busy}>
                提交评审
              </button>
              <button type="button" className="btn" onClick={() => setEdit(undefined)}>
                取消
              </button>
            </div>
          </form>
        )}
        {edit === undefined && !actions.length && <p>尚未发布业务动作。</p>}
        {edit === undefined &&
          actions.map((a) => (
            <section key={a.id}>
              <div className="desk-line">
                <h2>{a.display_name}</h2>
                <span>{a.policy.recipe || "独立动作"}</span>
              </div>
              <p>{a.description}</p>
              <p>
                {a.policy.submit_roles?.map((r) => roles[r]).join("、")}申请 ·{" "}
                {a.policy.review_roles?.map((r) => roles[r]).join("、")}审批 · {a.policy.ttl_minutes || 30}{" "}
                分钟内有效
              </p>
              <Risk policy={a.policy} />
              {a.policy.conditions?.map((r, i) => (
                <p key={i}>
                  {r.label} · {r.field} {ops[r.op]} {String(r.value)}
                </p>
              ))}
              <div className="action-buttons">
                {admin &&
                  a.policy.recipe &&
                  [
                    a.policy.submit_roles,
                    a.policy.review_roles,
                    a.policy.submit_grants,
                    a.policy.review_grants,
                    a.policy.second_review_grants,
                  ].every((x) => !x || x.length <= 1) && (
                    <button className="btn" onClick={() => start(a)}>
                      修改规则
                    </button>
                  )}
                {adminOrBuilder && (
                  <button
                    className="btn"
                    onClick={async () => {
                      if (await approve("提交停用动作的变更评审？"))
                        void save(async () => {
                          await api.retireAction(ns, a.id);
                          return "已提交停用评审。";
                        });
                    }}
                  >
                    申请停用
                  </button>
                )}
              </div>
              {!a.policy.recipe && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const data = new FormData(e.currentTarget);
                    void save(async () => {
                      const params: Record<string, unknown> = {};
                      for (const [k, v] of data) {
                        try {
                          params[k] = JSON.parse(String(v));
                        } catch {
                          params[k] = v;
                        }
                      }
                      const preview = await workspace<{ ok: boolean; error?: string }>(ns, "exec/action", {
                        action_name: a.name,
                        params,
                        dry_run: true,
                      });
                      if (!preview.ok) throw Error(preview.error);
                      if (!(await approve("预演通过，确认提交审批？"))) return "已预演，未提交。";
                      const r = await workspace<{ ok: boolean; error?: string }>(ns, "exec/action", {
                        action_name: a.name,
                        params,
                        submit: true,
                      });
                      if (!r.ok) throw Error(r.error);
                      inbox();
                      return "已提交审批。";
                    });
                  }}
                >
                  {a.input_schema.required?.map((k) => (
                    <label key={k}>
                      {k}
                      <input required name={k} />
                    </label>
                  ))}
                  <button className="btn" disabled={busy}>
                    预演
                  </button>
                </form>
              )}
            </section>
          ))}
      </div>
    </main>
  );
}

export function ActionReview({
  payload,
  sources,
}: {
  payload: Record<string, unknown>;
  sources: DataSource[];
}) {
  const def = payload as unknown as Definition;
  const policy = def.policy;
  if (!policy) return null;
  const scope = (allowed?: string[], ids?: string[]) =>
    (allowed || []).map((r) => roles[r]).join("、") +
    (ids?.length ? " · 限定凭据 " + ids.join("、") : " · 该岗位全部用户");
  return (
    <div className="desk-decision">
      <strong>
        {def.display_name} · {policy.recipe || "独立动作"}
      </strong>
      <p>{def.description}</p>
      <p>
        目标系统　{sources.find((s) => s.id === def.data_source_id)?.name || "未绑定"} ·{" "}
        {def.binding_spec.path || def.binding_spec.tool_name}
      </p>
      <p>申请与执行　{scope(policy.submit_roles, policy.submit_grants)}</p>
      <p>审批　{scope(policy.review_roles, policy.review_grants)}</p>
      <p>
        有效期 {policy.ttl_minutes} 分钟 ·{" "}
        {policy.once_per_object ? "每个对象限执行一次" : "允许重复申请同一对象"}
      </p>
      <Risk policy={policy} />
      {policy.conditions?.map((rule, i) => (
        <p key={i}>
          {rule.label}（{rule.scope === "each" ? "逐条" : "合计"} · {rule.field} {ops[rule.op]}{" "}
          {String(rule.value)}）
        </p>
      ))}
      {policy.bindings &&
        Object.entries(policy.bindings).map(([name, key]) => (
          <p key={name}>
            {outputs[key]} → {name}
          </p>
        ))}
    </div>
  );
}

function Risk({ policy: p }: { policy: Policy }) {
  return (
    <>
      {p.auto_approve_up_to != null && <p>正金额不超过 {p.auto_approve_up_to} 时自动批准</p>}
      {p.second_review_above != null && (
        <p>
          超过 {p.second_review_above} 需两人依次审批 · 复审凭据 {p.second_review_grants?.join("、")}
        </p>
      )}
      {p.receipt_path && <p>回执查询　{p.receipt_path}</p>}
    </>
  );
}
