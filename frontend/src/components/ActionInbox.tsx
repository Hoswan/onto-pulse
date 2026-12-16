import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronRight, RefreshCw } from "lucide-react";
import { workspace } from "../api";
import { approve, askText } from "./dialog";
import { ResultTable } from "./ResultTable";
import "./actions.css";

type Balance = { amount: number | string; count: number };
export type Offer = {
  outcomes?: { completed: Balance; uncertain: Balance; outstanding: Balance };
  required_levels?: number;
  can_resume?: boolean;
  label: string;
  name: string;
  description: string;
  token?: string;
  checks?: string[];
  blocked?: string;
  ttl_minutes: number;
  once_per_object: boolean;
};
type Row = Record<string, unknown>;
type Response = {
  ok: boolean;
  state?: string;
  resume?: boolean;
  error?: string;
  summary?: string;
  request_id: string;
  receipt?: string;
};
export type Ticket = {
  id: string;
  action: string;
  label: string;
  state: string;
  actor: string;
  reviewer?: string;
  applicant_name?: string;
  reviewer_name?: string;
  can_review: boolean;
  resume: boolean;
  can_reconcile: boolean;
  lookup_available: boolean;
  required_levels: number;
  completed_levels: number;
  approvals: { actor: string; name: string }[];
  can_execute: boolean;
  own: boolean;
  expires_at: string;
  created_at: string;
  decision: {
    question?: string;
    recipe?: string;
    version?: number;
    basis?: string;
    scope?: Row;
    unit?: string;
    summary?: { amount: string | number; count: number };
    items?: Row[];
    checks?: string[];
    fingerprint?: string;
    policy?: string;
    action?: string;
    issued?: number;
    target_name?: string;
    impact?: string;
    steps?: { step: string; class_name?: string; row_count: number; started_at: string }[];
  };
  params: Row;
  history: { at: string; actor: string; state: string; note: string }[];
};
const states: Record<string, string> = {
  pending: "待审批",
  first_approved: "初审通过",
  manual_check: "人工核实",
  matched: "回执匹配",
  not_executed: "已确认未执行",
  approved: "待执行",
  rejected: "已拒绝",
  expired: "已过期",
  invalidated: "已失效",
  dispatching: "提交中，等待确认",
  uncertain: "结果待核实",
  succeeded: "执行成功",
  consumed: "旧版已提交",
};
const stamp = (v: string) => new Date(v).toLocaleString("zh-CN", { hour12: false });
function total(d: Ticket["decision"]) {
  return d.summary
    ? `${Number(d.summary.amount).toLocaleString("zh-CN", { maximumFractionDigits: 20 })} ${d.unit || ""} · ${d.summary.count} 项`
    : "";
}

export function DecisionAction({
  offer,
  ns,
  summary,
  inbox,
}: {
  offer: Offer;
  ns: string;
  summary: string;
  inbox: () => void;
}) {
  const [resume, setResume] = useState(false);
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(""),
    [error, setError] = useState("");
  if (offer.blocked)
    return (
      <div className="action-hint">
        {offer.outcomes && (
          <dl className="action-balances">
            {(
              [
                ["已确认", offer.outcomes.completed],
                ["待核实", offer.outcomes.uncertain],
                ["尚未发送", offer.outcomes.outstanding],
              ] as const
            ).map(([label, v]) => (
              <div key={label}>
                <dt>
                  {label} · {v.count} 项
                </dt>
                <dd>{Number(v.amount).toLocaleString("zh-CN", { maximumFractionDigits: 20 })}</dd>
              </div>
            ))}
          </dl>
        )}
        <p>{offer.blocked}</p>
        <button className="btn" onClick={inbox}>
          查看处理记录
        </button>
      </div>
    );
  if (submitted)
    return (
      <div className="action-sent" role="status">
        <Check size={16} />
        {offer.required_levels === 0 ? "已自动批准" : "已提交审批"} · {submitted.slice(0, 8)}
        <button className="btn" onClick={inbox}>
          查看我的待办
          <ChevronRight size={14} />
        </button>
      </div>
    );
  if (!open)
    return (
      <button className="btn btn-primary" onClick={() => setOpen(true)}>
        {offer.label}
      </button>
    );
  return (
    <form
      className="action-confirm"
      onSubmit={async (e) => {
        e.preventDefault();
        const note = new FormData(e.currentTarget).get("note");
        setBusy(true);
        setError("");
        try {
          const r = await workspace<Response>(ns, "exec/action", {
            action_name: offer.name,
            decision_token: offer.token,
            submit: true,
            resume,
            note,
          });
          if (!r.ok) throw Error(r.error || "无法申请");
          setSubmitted(r.request_id);
        } catch (err) {
          setError(String(err));
        } finally {
          setBusy(false);
        }
      }}
    >
      <h3>
        {offer.label} · {summary}
      </h3>
      {offer.description && <p>{offer.description}</p>}
      <p>
        申请包含全部查询结果，表格筛选不改变范围。
        {offer.required_levels === 0
          ? "符合自动审批规则。"
          : offer.required_levels === 2
            ? "需两位负责人依次批准。"
            : "需另一位负责人批准。"}
        有效期 {offer.ttl_minutes} 分钟。
      </p>
      <ul>
        {offer.checks?.map((c, i) => (
          <li key={i}>
            <Check size={14} />
            {c}
          </li>
        ))}
        {offer.once_per_object && (
          <li>
            <Check size={14} />
            每个对象只允许提交执行一次
          </li>
        )}
      </ul>
      <label>
        申请说明（选填）
        <input name="note" maxLength={500} />
      </label>
      {error && <p role="alert">{error}</p>}
      {offer.can_resume && (
        <label className="action-resume">
          <input type="checkbox" checked={resume} onChange={(e) => setResume(e.target.checked)} />
          授权系统在批准后自动复核并执行一次，无需我再次确认
        </label>
      )}
      <div className="action-buttons">
        <button className="btn btn-primary" disabled={busy}>
          {busy
            ? "正在复核…"
            : resume
              ? "提交并授权执行"
              : offer.required_levels === 0
                ? "提交申请"
                : "提交审批"}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={() => setOpen(false)}>
          取消
        </button>
      </div>
    </form>
  );
}

function TicketRecord({
  ticket: t,
  process,
  busy,
}: {
  ticket: Ticket;
  process?: (t: Ticket, op: string) => void;
  busy?: boolean;
}) {
  const d = t.decision;
  const last = t.history.at(-1);
  const active = process && (t.can_review || t.can_execute || t.can_reconcile);
  return (
    <article className="ticket" data-state={t.state}>
      <div className="desk-line">
        <h3>{t.label}</h3>
        <span className="ticket-state">
          {t.state === "approved" && t.resume
            ? "已批准，等待自动执行"
            : t.state === "pending" && t.required_levels === 2
              ? t.completed_levels
                ? "待复审"
                : "待初审"
              : states[t.state] || t.state}
        </span>
      </div>
      {d.summary && <strong className="ticket-total">{total(d)}</strong>}
      <p className="ticket-meta" title={t.actor}>
        {t.own ? "我" : t.applicant_name || t.actor}申请 · {stamp(t.created_at)}
        {["pending", "approved"].includes(t.state) && ` · 有效至 ${stamp(t.expires_at)}`}
      </p>
      {t.resume && t.state === "pending" && <p>申请人已授权，审批完成后将自动执行。</p>}
      {t.can_reconcile && <p>请按申请编号核对目标账本。确认之前请勿再次发送。</p>}
      {d.question && <p>{d.question}</p>}
      {active && d.impact && <p>{d.impact}</p>}
      {d.scope && Object.keys(d.scope).length > 0 && (
        <p>
          范围 ·{" "}
          {Object.entries(d.scope)
            .map(([k, v]) => `${k === "lot" ? "批次" : k} ${v}`)
            .join("、")}
        </p>
      )}
      {last?.note && (
        <p>
          {t.state === "succeeded" ? "回执编号" : t.state === "pending" ? "申请说明" : "处理说明"}　
          {last.note}
        </p>
      )}
      {d.items && (
        <details open={!!active}>
          <summary>核对明细与依据</summary>
          <p>
            {d.basis}　口径版本 {d.version}
          </p>
          <p>{d.checks?.join(" · ")}</p>
          <ResultTable rows={d.items.map(({ id, amount }) => ({ id, amount }))} />
        </details>
      )}
      {Object.keys(t.params).length > 0 && (
        <dl>
          {Object.entries(t.params).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
            </div>
          ))}
        </dl>
      )}
      <details>
        <summary>处理记录 · {t.id.slice(0, 8)}</summary>
        <ol className="ticket-history">
          {d.issued && (
            <li>
              <time>{stamp(new Date(d.issued * 1000).toISOString())}</time>推导完成 · {d.recipe}
            </li>
          )}
          {t.history.map((e, i) => (
            <li key={i}>
              <time>{stamp(e.at)}</time>
              {({ pending: "申请", approved: "批准", dispatching: "提交执行" } as Record<string, string>)[
                e.state
              ] || states[e.state]}{" "}
              ·{" "}
              <span title={e.actor}>
                {e.actor === t.actor
                  ? t.applicant_name || t.actor
                  : t.approvals?.find((a) => a.actor === e.actor)?.name ||
                    (e.actor.startsWith("policy:") ? "自动审批" : e.actor)}
              </span>{" "}
              {e.note}
            </li>
          ))}
        </ol>
        {d.target_name && <p>目标系统　{d.target_name}</p>}
        {d.steps && (
          <p>申请时复算　{d.steps.map((s) => `${s.class_name || s.step}（${s.row_count}）`).join(" → ")}</p>
        )}
        <p>申请编号　{t.id}</p>
        <p>申请身份　{t.actor}</p>
        {t.reviewer && <p>审批身份　{t.reviewer}</p>}
        {d.fingerprint && <p>结果摘要　{d.fingerprint}</p>}
        {d.action && <p>动作版本　{d.action}</p>}
      </details>
      {active && (
        <div className="action-buttons">
          {t.can_review && (
            <>
              <button className="btn btn-primary" disabled={busy} onClick={() => process(t, "approve")}>
                批准
              </button>
              <button className="btn" disabled={busy} onClick={() => process(t, "reject")}>
                拒绝
              </button>
            </>
          )}
          {t.can_reconcile && (
            <>
              {t.lookup_available && (
                <button className="btn btn-primary" disabled={busy} onClick={() => process(t, "lookup")}>
                  查询并核对回执
                </button>
              )}
              <button className="btn" disabled={busy} onClick={() => process(t, "manual")}>
                补录已核实回执
              </button>
            </>
          )}
          {t.can_execute && (
            <button className="btn btn-primary" disabled={busy} onClick={() => process(t, "execute")}>
              确认执行
            </button>
          )}
        </div>
      )}
    </article>
  );
}

export function ActionInbox({
  ns,
  audit = false,
  onCount,
}: {
  ns: string;
  audit?: boolean;
  onCount?: (n: number) => void;
}) {
  const [queue, setQueue] = useState<Ticket[]>([]),
    [records, setRecords] = useState<Ticket[]>([]);
  const [raw, setRaw] = useState<Row[]>([]),
    [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false),
    [message, setMessage] = useState("");
  const generation = useRef(0);
  const load = useCallback(async () => {
    const turn = ++generation.current;
    try {
      if (audit) {
        const [items, logs] = await Promise.all([
          workspace<Ticket[]>(ns, "action-history"),
          workspace<Row[]>(ns, "audit"),
        ]);
        if (turn !== generation.current) return;
        setRecords(items);
        setRaw(logs);
      } else {
        const [pending, mine] = await Promise.all([
          workspace<Ticket[]>(ns, "action-requests"),
          workspace<Ticket[]>(ns, "action-requests?mine=true"),
        ]);
        if (turn !== generation.current) return;
        const tasks = pending.filter((t) => t.can_review || t.can_execute || t.can_reconcile);
        setQueue(tasks);
        onCount?.(tasks.length);
        setRecords(mine.filter((t) => !tasks.some((item) => item.id === t.id)));
      }
      setLoaded(true);
    } catch (err) {
      setMessage(String(err));
    }
  }, [ns, audit, onCount]);
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => {
      if (!document.hidden && !audit) void load();
    }, 15000);
    return () => {
      window.clearInterval(timer);
      generation.current++;
    };
  }, [load, audit]);
  async function process(t: Ticket, op: string) {
    const execute = op === "execute",
      pass = op === "approve";
    const check = op === "manual" || op === "lookup";
    const receipt = op === "manual" ? await askText("请输入已在目标账本核实的回执编号") : "";
    if (receipt === null || (op === "manual" && !receipt.trim())) return;
    const note =
      op === "reject"
        ? await askText("请填写拒绝原因")
        : op === "manual"
          ? await askText("填写对账依据，核销后将标记成功")
          : "";
    if (note === null) return;
    if (
      !check &&
      op !== "reject" &&
      !(await approve(
        `${execute ? "将提交到业务系统，可能产生不可撤销的变更。确认执行" : t.required_levels === 2 && !t.completed_levels ? "通过后交给复审人。确认初审通过" : t.resume ? "批准后将自动执行。确认批准" : "批准后需由申请人执行。确认批准"}“${t.label}”${total(t.decision)}？`,
      ))
    )
      return;
    setBusy(true);
    try {
      const r = check
        ? await workspace<Response>(ns, `action-requests/${t.id}/reconcile`, { note, receipt })
        : execute
          ? await workspace<Response>(ns, "exec/action", { action_name: t.action, request_id: t.id })
          : await workspace<Response>(ns, `action-requests/${t.id}/approve?approve=${pass}`, { note });
      setMessage(
        !r.ok
          ? r.error || r.summary || "处理失败"
          : check
            ? r.state === "not_executed"
              ? "已核实未执行，可重新申请。"
              : "已核销 · " + r.receipt
            : execute
              ? `执行成功${r.receipt ? " · 回执 " + r.receipt : ""}`
              : pass
                ? r.state === "pending"
                  ? "已通过初审，等待复审。"
                  : r.resume
                    ? "已批准，等待自动执行。"
                    : "已批准，等待申请人执行。"
                : "已拒绝。",
      );
    } catch (err) {
      setMessage(String(err));
    } finally {
      setBusy(false);
      await load();
    }
  }
  return (
    <main className="desk">
      <div className="desk-inner action-page">
        <div className="desk-line">
          <h1>{audit ? "审计日志" : "我的待办"}</h1>
          <button className="btn" disabled={busy} onClick={() => void load()}>
            <RefreshCw size={14} />
            刷新记录
          </button>
        </div>
        {message && <p role="status">{message}</p>}
        {!loaded && !message && <p>正在读取记录…</p>}
        {!audit && loaded && (
          <>
            <h2>
              等待我处理 <small>{queue.length}</small>
            </h2>
            {!queue.length && <p>暂无需要你审批或执行的申请。</p>}
            {queue.map((t) => (
              <TicketRecord ticket={t} key={t.id} process={process} busy={busy} />
            ))}
          </>
        )}
        <h2>
          {audit ? "业务动作" : "我的申请"} <small>最近 {audit ? 250 : 50} 条</small>
        </h2>
        {records.length > 0 && (
          <input
            className="ticket-filter"
            aria-label="搜索申请"
            placeholder="按名称、申请编号或回执搜索"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        )}
        {loaded && !records.length && (
          <p>{audit ? "暂无业务动作记录。" : "在决策台查询后，可从符合条件的结果发起申请。"}</p>
        )}
        {records
          .filter((t) =>
            [t.label, t.id, t.actor, t.reviewer, t.history.at(-1)?.note].join(" ").includes(filter.trim()),
          )
          .map((t) => (
            <TicketRecord ticket={t} key={t.id} />
          ))}
        {audit && (
          <details>
            <summary>接口访问记录 · 最近 250 条</summary>
            <ResultTable rows={raw} />
          </details>
        )}
      </div>
    </main>
  );
}
