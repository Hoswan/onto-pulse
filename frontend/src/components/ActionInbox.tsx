import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronRight, RefreshCw } from "lucide-react";
import { workspace } from "../api";
import { approve, askText } from "./dialog";
import { ResultTable } from "./ResultTable";
import "./actions.css";

export type Offer = {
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
type Response = { ok: boolean; error?: string; summary?: string; request_id: string; receipt?: string };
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
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState(""),
    [error, setError] = useState("");
  if (offer.blocked)
    return (
      <p className="action-hint">
        {offer.label}暂不可用。{offer.blocked}
      </p>
    );
  if (submitted)
    return (
      <div className="action-sent" role="status">
        <Check size={16} />
        已提交审批 · {submitted.slice(0, 8)}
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
            dry_run: true,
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
        申请包含本次查询的全部结果，表格筛选不改变提交范围。需由另一位负责人审批，申请后 {offer.ttl_minutes}{" "}
        分钟内由你确认执行。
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
      <div className="action-buttons">
        <button className="btn btn-primary" disabled={busy}>
          {busy ? "正在复核…" : "提交审批"}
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
  const active = process && (t.can_review || t.can_execute);
  return (
    <article className="ticket" data-state={t.state}>
      <div className="desk-line">
        <h3>{t.label}</h3>
        <span className="ticket-state">{states[t.state] || t.state}</span>
      </div>
      {d.summary && <strong className="ticket-total">{total(d)}</strong>}
      <p className="ticket-meta" title={t.actor}>
        {t.own ? "我" : t.applicant_name || t.actor}申请 · {stamp(t.created_at)}
        {["pending", "approved"].includes(t.state) && ` · 有效至 ${stamp(t.expires_at)}`}
      </p>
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
                {e.actor === t.actor ? t.applicant_name || t.actor : t.reviewer_name || e.actor}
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
        const tasks = pending.filter((t) => t.can_review || t.can_execute);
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
    const note = op === "reject" ? await askText("请填写拒绝原因") : "";
    if (note === null) return;
    if (
      op !== "reject" &&
      !(await approve(
        `${execute ? "将提交到业务系统，可能产生不可撤销的变更。确认执行" : "批准后需由申请人执行。确认批准"}“${t.label}”${total(t.decision)}？`,
      ))
    )
      return;
    setBusy(true);
    try {
      const r = execute
        ? await workspace<Response>(ns, "exec/action", { action_name: t.action, request_id: t.id })
        : await workspace<Response>(ns, `action-requests/${t.id}/approve?approve=${pass}`, { note });
      setMessage(
        !r.ok
          ? r.error || r.summary || "处理失败"
          : execute
            ? `执行成功${r.receipt ? " · 回执 " + r.receipt : ""}`
            : pass
              ? "已批准，等待申请人执行。"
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
