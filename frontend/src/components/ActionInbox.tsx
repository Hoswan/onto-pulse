import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronRight, RefreshCw } from "lucide-react";
import { workspace } from "../api";
import { type Lang, useI18n } from "../i18n";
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
const STATES_MAP: Record<string, [string, string]> = {
  pending: ["待审批", "Pending Approval"],
  first_approved: ["初审通过", "First Approved"],
  manual_check: ["人工核实", "Manual Verification"],
  matched: ["回执匹配", "Receipt Matched"],
  not_executed: ["已确认未执行", "Confirmed Not Executed"],
  approved: ["待执行", "Ready to Execute"],
  rejected: ["已拒绝", "Rejected"],
  expired: ["已过期", "Expired"],
  invalidated: ["已失效", "Invalidated"],
  dispatching: ["提交中，等待确认", "Dispatching, Awaiting Confirmation"],
  uncertain: ["结果待核实", "Outcome Pending Verification"],
  succeeded: ["执行成功", "Succeeded"],
  consumed: ["旧版已提交", "Legacy Submitted"],
};
const stateLabel = (state: string, tr: (zh: string, en: string) => string) =>
  STATES_MAP[state] ? tr(STATES_MAP[state][0], STATES_MAP[state][1]) : state;
const stamp = (v: string, lang: Lang) =>
  new Date(v).toLocaleString(lang === "en" ? "en-US" : "zh-CN", { hour12: false });
function total(d: Ticket["decision"], lang: Lang, tr: (zh: string, en: string) => string) {
  const locale = lang === "en" ? "en-US" : "zh-CN";
  return d.summary
    ? `${Number(d.summary.amount).toLocaleString(locale, { maximumFractionDigits: 20 })} ${d.unit || ""} · ${tr(`${d.summary.count} 项`, `${d.summary.count} items`)}`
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
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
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
                ["completed", tr("已确认", "Confirmed"), offer.outcomes.completed],
                ["uncertain", tr("待核实", "Pending Verification"), offer.outcomes.uncertain],
                ["outstanding", tr("尚未发送", "Not Yet Sent"), offer.outcomes.outstanding],
              ] as const
            ).map(([key, label, v]) => (
              <div key={key}>
                <dt>
                  {label} · {tr(`${v.count} 项`, `${v.count} items`)}
                </dt>
                <dd>{Number(v.amount).toLocaleString(locale, { maximumFractionDigits: 20 })}</dd>
              </div>
            ))}
          </dl>
        )}
        <p>{offer.blocked}</p>
        <button className="btn" onClick={inbox}>
          {tr("查看处理记录", "View Processing History")}
        </button>
      </div>
    );
  if (submitted)
    return (
      <div className="action-sent" role="status">
        <Check size={16} />
        {offer.required_levels === 0
          ? tr("已自动批准", "Auto-approved")
          : tr("已提交审批", "Submitted for Approval")}{" "}
        · {submitted.slice(0, 8)}
        <button className="btn" onClick={inbox}>
          {tr("查看我的待办", "Open Action Inbox")}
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
          if (!r.ok) throw Error(r.error || tr("无法申请", "Unable to submit request"));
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
        {tr(
          "申请包含全部查询结果，表格筛选不改变范围。",
          "The request covers all query results; table filters do not alter the scope. ",
        )}
        {offer.required_levels === 0
          ? tr("符合自动审批规则。", "Eligible for auto-approval. ")
          : offer.required_levels === 2
            ? tr("需两位负责人依次批准。", "Requires sequential approval from two reviewers. ")
            : tr("需另一位负责人批准。", "Requires approval from another reviewer. ")}
        {tr(`有效期 ${offer.ttl_minutes} 分钟。`, `Valid for ${offer.ttl_minutes} minutes.`)}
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
            {tr("每个对象只允许提交执行一次", "Each object may only be executed once")}
          </li>
        )}
      </ul>
      <label>
        {tr("申请说明（选填）", "Request Note (optional)")}
        <input name="note" maxLength={500} />
      </label>
      {error && <p role="alert">{error}</p>}
      {offer.can_resume && (
        <label className="action-resume">
          <input type="checkbox" checked={resume} onChange={(e) => setResume(e.target.checked)} />
          {tr(
            "授权系统在批准后自动复核并执行一次，无需我再次确认",
            "Authorize automatic re-check and single execution upon approval without requiring my re-confirmation",
          )}
        </label>
      )}
      <div className="action-buttons">
        <button className="btn btn-primary" disabled={busy}>
          {busy
            ? tr("正在复核…", "Verifying…")
            : resume
              ? tr("提交并授权执行", "Submit & Authorize Execution")
              : offer.required_levels === 0
                ? tr("提交申请", "Submit Request")
                : tr("提交审批", "Submit for Approval")}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={() => setOpen(false)}>
          {tr("取消", "Cancel")}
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
  const { tr, lang } = useI18n();
  const d = t.decision;
  const last = t.history.at(-1);
  const active = process && (t.can_review || t.can_execute || t.can_reconcile);
  const sep = tr("、", ", ");
  return (
    <article className="ticket" data-state={t.state}>
      <div className="desk-line">
        <h3>{t.label}</h3>
        <span className="ticket-state">
          {t.state === "approved" && t.resume
            ? tr("已批准，等待自动执行", "Approved · Auto-execution Pending")
            : t.state === "pending" && t.required_levels === 2
              ? t.completed_levels
                ? tr("待复审", "Pending Second Review")
                : tr("待初审", "Pending First Review")
              : stateLabel(t.state, tr)}
        </span>
      </div>
      {d.summary && <strong className="ticket-total">{total(d, lang, tr)}</strong>}
      <p className="ticket-meta" title={t.actor}>
        {tr(
          `${t.own ? "我" : t.applicant_name || t.actor}申请 · ${stamp(t.created_at, lang)}`,
          `Requested by ${t.own ? "Me" : t.applicant_name || t.actor} · ${stamp(t.created_at, lang)}`,
        )}
        {["pending", "approved"].includes(t.state) &&
          tr(` · 有效至 ${stamp(t.expires_at, lang)}`, ` · Expires ${stamp(t.expires_at, lang)}`)}
      </p>
      {t.resume && t.state === "pending" && (
        <p>
          {tr(
            "申请人已授权，审批完成后将自动执行。",
            "Authorized by requester for automatic execution once approved.",
          )}
        </p>
      )}
      {t.can_reconcile && (
        <p>
          {tr(
            "请按申请编号核对目标账本。确认之前请勿再次发送。",
            "Reconcile against the target ledger using the request ID. Do not resend until verified.",
          )}
        </p>
      )}
      {d.question && <p>{d.question}</p>}
      {active && d.impact && <p>{d.impact}</p>}
      {d.scope && Object.keys(d.scope).length > 0 && (
        <p>
          {tr("范围", "Scope")} ·{" "}
          {Object.entries(d.scope)
            .map(([k, v]) => `${k === "lot" ? tr("批次", "Lot") : k} ${v}`)
            .join(sep)}
        </p>
      )}
      {last?.note && (
        <p>
          {t.state === "succeeded"
            ? tr("回执编号", "Receipt ID")
            : t.state === "pending"
              ? tr("申请说明", "Request Note")
              : tr("处理说明", "Processing Note")}
          {"　"}
          {last.note}
        </p>
      )}
      {d.items && (
        <details open={!!active}>
          <summary>{tr("核对明细与依据", "Review Details & Evidence")}</summary>
          <p>
            {d.basis}
            {tr(`　口径版本 ${d.version}`, ` · Spec v${d.version}`)}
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
        <summary>
          {tr("处理记录", "Processing Log")} · {t.id.slice(0, 8)}
        </summary>
        <ol className="ticket-history">
          {d.issued && (
            <li>
              <time>{stamp(new Date(d.issued * 1000).toISOString(), lang)}</time>
              {tr("推导完成", "Derived")} · {d.recipe}
            </li>
          )}
          {t.history.map((e, i) => (
            <li key={i}>
              <time>{stamp(e.at, lang)}</time>
              {(
                {
                  pending: tr("申请", "Submitted"),
                  approved: tr("批准", "Approved"),
                  dispatching: tr("提交执行", "Dispatched"),
                } as Record<string, string>
              )[e.state] || stateLabel(e.state, tr)}{" "}
              ·{" "}
              <span title={e.actor}>
                {e.actor === t.actor
                  ? t.applicant_name || t.actor
                  : t.approvals?.find((a) => a.actor === e.actor)?.name ||
                    (e.actor.startsWith("policy:") ? tr("自动审批", "Auto-approval") : e.actor)}
              </span>{" "}
              {e.note}
            </li>
          ))}
        </ol>
        {d.target_name && (
          <p>
            {tr("目标系统", "Target System")}
            {"　"}
            {d.target_name}
          </p>
        )}
        {d.steps && (
          <p>
            {tr("申请时复算", "Recomputed at Submission")}
            {"　"}
            {d.steps.map((s) => `${s.class_name || s.step}（${s.row_count}）`).join(" → ")}
          </p>
        )}
        <p>
          {tr("申请编号", "Request ID")}
          {"　"}
          {t.id}
        </p>
        <p>
          {tr("申请身份", "Requester")}
          {"　"}
          {t.actor}
        </p>
        {t.reviewer && (
          <p>
            {tr("审批身份", "Approver")}
            {"　"}
            {t.reviewer}
          </p>
        )}
        {d.fingerprint && (
          <p>
            {tr("结果摘要", "Result Digest")}
            {"　"}
            {d.fingerprint}
          </p>
        )}
        {d.action && (
          <p>
            {tr("动作版本", "Action Version")}
            {"　"}
            {d.action}
          </p>
        )}
      </details>
      {active && (
        <div className="action-buttons">
          {t.can_review && (
            <>
              <button className="btn btn-primary" disabled={busy} onClick={() => process(t, "approve")}>
                {tr("批准", "Approve")}
              </button>
              <button className="btn" disabled={busy} onClick={() => process(t, "reject")}>
                {tr("拒绝", "Reject")}
              </button>
            </>
          )}
          {t.can_reconcile && (
            <>
              {t.lookup_available && (
                <button className="btn btn-primary" disabled={busy} onClick={() => process(t, "lookup")}>
                  {tr("查询并核对回执", "Lookup & Verify Receipt")}
                </button>
              )}
              <button className="btn" disabled={busy} onClick={() => process(t, "manual")}>
                {tr("补录已核实回执", "Record Verified Receipt")}
              </button>
            </>
          )}
          {t.can_execute && (
            <button className="btn btn-primary" disabled={busy} onClick={() => process(t, "execute")}>
              {tr("确认执行", "Confirm Execution")}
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
  const { tr, lang } = useI18n();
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
    const receipt =
      op === "manual"
        ? await askText(
            tr(
              "请输入已在目标账本核实的回执编号",
              "Enter the receipt ID verified in the target ledger",
            ),
          )
        : "";
    if (receipt === null || (op === "manual" && !receipt.trim())) return;
    const note =
      op === "reject"
        ? await askText(tr("请填写拒绝原因", "Enter rejection reason"))
        : op === "manual"
          ? await askText(
              tr(
                "填写对账依据，核销后将标记成功",
                "Enter reconciliation note (will mark request as succeeded)",
              ),
            )
          : "";
    if (note === null) return;
    const summaryText = total(t.decision, lang, tr);
    if (
      !check &&
      op !== "reject" &&
      !(await approve(
        tr(
          `${execute ? "将提交到业务系统，可能产生不可撤销的变更。确认执行" : t.required_levels === 2 && !t.completed_levels ? "通过后交给复审人。确认初审通过" : t.resume ? "批准后将自动执行。确认批准" : "批准后需由申请人执行。确认批准"}“${t.label}”${summaryText}？`,
          execute
            ? `This will submit to the target business system and may cause irreversible changes. Confirm execution of "${t.label}"${summaryText ? ` (${summaryText})` : ""}?`
            : t.required_levels === 2 && !t.completed_levels
              ? `After first approval, this will route to the second reviewer. Confirm first approval for "${t.label}"${summaryText ? ` (${summaryText})` : ""}?`
              : t.resume
                ? `This will execute automatically upon approval. Confirm approval for "${t.label}"${summaryText ? ` (${summaryText})` : ""}?`
                : `After approval, the requester must confirm execution. Confirm approval for "${t.label}"${summaryText ? ` (${summaryText})` : ""}?`,
        ),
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
          ? r.error || r.summary || tr("处理失败", "Processing failed")
          : check
            ? r.state === "not_executed"
              ? tr("已核实未执行，可重新申请。", "Verified not executed; safe to resubmit.")
              : tr("已核销 · ", "Reconciled · ") + r.receipt
            : execute
              ? tr(
                  `执行成功${r.receipt ? " · 回执 " + r.receipt : ""}`,
                  `Executed successfully${r.receipt ? " · Receipt " + r.receipt : ""}`,
                )
              : pass
                ? r.state === "pending"
                  ? tr("已通过初审，等待复审。", "First review passed; awaiting second review.")
                  : r.resume
                    ? tr("已批准，等待自动执行。", "Approved; awaiting automatic execution.")
                    : tr("已批准，等待申请人执行。", "Approved; awaiting requester execution.")
                : tr("已拒绝。", "Rejected."),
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
          <h1>{audit ? tr("审计日志", "Audit Log") : tr("我的待办", "Action Inbox")}</h1>
          <button className="btn" disabled={busy} onClick={() => void load()}>
            <RefreshCw size={14} />
            {tr("刷新记录", "Refresh")}
          </button>
        </div>
        {message && <p role="status">{message}</p>}
        {!loaded && !message && <p>{tr("正在读取记录…", "Loading records…")}</p>}
        {!audit && loaded && (
          <>
            <h2>
              {tr("等待我处理", "Pending My Action")} <small>{queue.length}</small>
            </h2>
            {!queue.length && <p>{tr("暂无需要你审批或执行的申请。", "No requests awaiting your approval or execution.")}</p>}
            {queue.map((t) => (
              <TicketRecord ticket={t} key={t.id} process={process} busy={busy} />
            ))}
          </>
        )}
        <h2>
          {audit ? tr("业务动作", "Business Actions") : tr("我的申请", "My Requests")}{" "}
          <small>{tr(`最近 ${audit ? 250 : 50} 条`, `Latest ${audit ? 250 : 50}`)}</small>
        </h2>
        {records.length > 0 && (
          <input
            className="ticket-filter"
            aria-label={tr("搜索申请", "Search requests")}
            placeholder={tr("按名称、申请编号或回执搜索", "Search by name, request ID, or receipt")}
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        )}
        {loaded && !records.length && (
          <p>
            {audit
              ? tr("暂无业务动作记录。", "No business action records yet.")
              : tr(
                  "在决策台查询后，可从符合条件的结果发起申请。",
                  "Run a query in Decision Desk to submit a request from eligible results.",
                )}
          </p>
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
            <summary>{tr("接口访问记录 · 最近 250 条", "API Access Log · Latest 250")}</summary>
            <ResultTable rows={raw} />
          </details>
        )}
      </div>
    </main>
  );
}
