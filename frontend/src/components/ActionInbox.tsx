import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ChevronRight, RefreshCw } from "lucide-react";
import { api, workspace } from "../api";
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
    scope_labels?: Record<string, string>;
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
            .map(([k, v]) => `${d.scope_labels?.[k] || k} ${v}`)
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
  ns,reviews=[],review,
  audit = false,
  onCount,
}: {
  ns: string;
  audit?: boolean;
  onCount?: (n: number) => void;
  reviews?: {id:string;title:string}[];
  review?:(id:string)=>void;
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

  const [drawerOp, setDrawerOp] = useState<{ ticket: Ticket; op: "approve" | "reject" | "execute" | "manual" | "lookup" } | null>(null);
  const [drawerNote, setDrawerNote] = useState("");
  const [drawerReceipt, setDrawerReceipt] = useState("");
  const [stateFilter, setStateFilter] = useState<string>("all");
  const [auditQuery, setAuditQuery] = useState("");
  const [auditActor, setAuditActor] = useState("");
  const [auditStatusFilter, setAuditStatusFilter] = useState<"all" | "ok" | "error">("all");
  const [auditRows, setAuditRows] = useState<Record<string, unknown>[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);

  const loadFilteredAudit = useCallback(async () => {
    if (!audit) return;
    setAuditLoading(true);
    try {
      const data = await api.listAudit(ns, {
        q: auditQuery.trim() || undefined,
        actor: auditActor.trim() || undefined,
        status_min: auditStatusFilter === "error" ? 400 : auditStatusFilter === "ok" ? 200 : undefined,
        status_max: auditStatusFilter === "ok" ? 399 : undefined,
        limit: 250,
      });
      setAuditRows(data as unknown as Record<string, unknown>[]);
    } catch {
      setAuditRows(raw);
    } finally {
      setAuditLoading(false);
    }
  }, [audit, ns, auditQuery, auditActor, auditStatusFilter, raw]);

  useEffect(() => {
    if (audit) {
      void loadFilteredAudit();
    }
  }, [audit, loadFilteredAudit]);

  const exportAuditCsv = () => {
    const source = auditRows.length > 0 ? auditRows : raw;
    if (source.length === 0) return;
    const cols = ["at", "actor", "operation", "status", "detail"];
    const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [cols.join(","), ...source.map((r) => cols.map((c) => esc(r[c])).join(","))];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `ontopulse-audit-${ns}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  async function process(t: Ticket, op: string) {
    if (op === "lookup") {
      await executeOp(t, "lookup", "", "");
      return;
    }
    setDrawerNote("");
    setDrawerReceipt("");
    setDrawerOp({ ticket: t, op: op as "approve" | "reject" | "execute" | "manual" | "lookup" });
  }

  async function executeOp(t: Ticket, op: string, note: string, receipt: string) {
    const execute = op === "execute",
      pass = op === "approve";
    const check = op === "manual" || op === "lookup";
    if (op === "manual" && !receipt.trim()) {
      setMessage(tr("请输入已在目标账本核实的回执编号", "Please enter the verified receipt ID"));
      return;
    }
    setBusy(true);
    try {
      const r = check
        ? await workspace<Response>(ns, `action-requests/${t.id}/reconcile`, { note, receipt })
        : execute
          ? await workspace<Response>(ns, "exec/action", { action_name: t.action, request_id: t.id })
          : await workspace<Response>(ns, `action-requests/${t.id}/approve?approve=${pass}`, { note });
      setDrawerOp(null);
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

  const needle = filter.trim().toLowerCase();
  const filteredRecords = records.filter((t) => {
    if (stateFilter !== "all" && t.state !== stateFilter) return false;
    if (!needle) return true;
    const hay = [
      t.label,
      t.id,
      t.action,
      t.actor,
      t.reviewer,
      ...t.history.map((h) => h.note || ""),
    ]
      .join(" ")
      .toLowerCase();
    return hay.includes(needle);
  });

  return (
    <main className="desk">
      <div className="desk-inner action-page">
        <div className="desk-line">
          <h1>{audit ? tr("审计日志", "Audit Log") : tr("我的待办", "Action Inbox")}</h1>
          <div style={{ display: "flex", gap: 8 }}>
            {audit && (
              <button className="btn" type="button" onClick={exportAuditCsv}>
                {tr("导出 CSV", "Export CSV")}
              </button>
            )}
            <button className="btn" disabled={busy} onClick={() => void (audit ? loadFilteredAudit() : load())}>
              <RefreshCw size={14} />
              {tr("刷新记录", "Refresh")}
            </button>
          </div>
        </div>
        {message && <p role="status">{message}</p>}
        {!loaded && !message && (
          <div style={{ display: "grid", gap: 10, margin: "12px 0" }}>
            <div className="skeleton" style={{ height: 52 }} />
            <div className="skeleton" style={{ height: 52 }} />
          </div>
        )}
        {!audit&&!!reviews.length&&<section><h2>{tr("可参与的口径评审","Available reviews")} <small>{reviews.length}</small></h2>
          {reviews.map(c=><div className="case-check" key={c.id}><span>{c.title}</span><button className="task-link" onClick={()=>review?.(c.id)}>{tr("查看影响","Review impact")} →</button></div>)}</section>}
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
          {audit ? tr("业务动作记录", "Business Actions") : tr("我的申请", "My Requests")}{" "}
          <small>{tr(`显示 ${filteredRecords.length} / ${records.length} 条`, `Showing ${filteredRecords.length} / ${records.length}`)}</small>
        </h2>
        {records.length > 0 && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <input
              className="input"
              style={{ flex: 1, minWidth: 220 }}
              aria-label={tr("搜索申请", "Search requests")}
              placeholder={tr("按名称、申请编号、申请人或回执搜索（不区分大小写）", "Search by name, request ID, actor, or receipt")}
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <select
              className="input"
              style={{ width: 150 }}
              value={stateFilter}
              onChange={(e) => setStateFilter(e.target.value)}
            >
              <option value="all">{tr("全部状态", "All States")}</option>
              <option value="pending">{tr("待审批", "Pending")}</option>
              <option value="approved">{tr("已批准", "Approved")}</option>
              <option value="succeeded">{tr("已执行", "Succeeded")}</option>
              <option value="rejected">{tr("已拒绝", "Rejected")}</option>
              <option value="failed">{tr("执行失败", "Failed")}</option>
            </select>
          </div>
        )}
        {loaded && !filteredRecords.length && (
          <p>
            {audit
              ? tr("暂无匹配的业务动作记录。", "No matching business action records.")
              : tr(
                  "在问答台查询后，可从符合条件的结果发起申请。",
                  "Run a query in Query Desk to submit a request from eligible results.",
                )}
          </p>
        )}
        {filteredRecords.map((t) => (
          <TicketRecord ticket={t} key={t.id} />
        ))}
        {audit && (
          <section className="panel" style={{ padding: 14, marginTop: 18 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 13.5 }}>
                {tr(`接口访问审计（${auditRows.length} 条）`, `API Access Audit (${auditRows.length})`)}
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <input
                  className="input"
                  style={{ width: 180 }}
                  placeholder={tr("搜索操作或详情…", "Filter operation / detail…")}
                  value={auditQuery}
                  onChange={(e) => setAuditQuery(e.target.value)}
                />
                <input
                  className="input"
                  style={{ width: 130 }}
                  placeholder={tr("操作人…", "Actor…")}
                  value={auditActor}
                  onChange={(e) => setAuditActor(e.target.value)}
                />
                <select
                  className="input"
                  style={{ width: 120 }}
                  value={auditStatusFilter}
                  onChange={(e) => setAuditStatusFilter(e.target.value as "all" | "ok" | "error")}
                >
                  <option value="all">{tr("全部状态码", "All HTTP")}</option>
                  <option value="ok">{tr("成功 (2xx/3xx)", "OK (2xx/3xx)")}</option>
                  <option value="error">{tr("异常 (4xx/5xx)", "Errors (4xx+)")}</option>
                </select>
              </div>
            </div>
            {auditLoading ? (
              <div style={{ display: "grid", gap: 8 }}>
                <div className="skeleton" style={{ height: 26 }} />
                <div className="skeleton" style={{ height: 26 }} />
              </div>
            ) : (
              <ResultTable rows={auditRows.length > 0 ? auditRows : raw} />
            )}
          </section>
        )}
      </div>

      {/* Right Slide-Over Drawer for Approval / Reject / Execute / Reconcile */}
      {drawerOp && (
        <div className="drawer-backdrop" onClick={() => setDrawerOp(null)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div>
                <h2 style={{ margin: 0, fontSize: 16 }}>
                  {drawerOp.op === "approve"
                    ? tr("审批通过确认", "Confirm Approval")
                    : drawerOp.op === "reject"
                    ? tr("驳回动作申请", "Reject Action Request")
                    : drawerOp.op === "execute"
                    ? tr("执行受控动作", "Execute Governed Action")
                    : tr("人工回执对账核销", "Manual Receipt Reconciliation")}
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--ink-muted)" }}>
                  {drawerOp.ticket.label} · <span className="mono">{drawerOp.ticket.id}</span>
                </p>
              </div>
              <button type="button" className="btn btn-icon btn-ghost" onClick={() => setDrawerOp(null)}>
                ×
              </button>
            </div>
            <div style={{ flex: 1, overflowY: "auto", padding: 18, display: "grid", gap: 12, alignContent: "start" }}>
              <div className="panel" style={{ padding: 12, background: "var(--bg-muted)", fontSize: 12.5 }}>
                <div>
                  <strong>{tr("动作标识：", "Action: ")}</strong>
                  <span className="mono">{drawerOp.ticket.action}</span>
                </div>
                <div style={{ marginTop: 4 }}>
                  <strong>{tr("申请人：", "Requester: ")}</strong>
                  {drawerOp.ticket.actor}
                </div>
                {total(drawerOp.ticket.decision, lang, tr) && (
                  <div style={{ marginTop: 4 }}>
                    <strong>{tr("影响范围：", "Impact: ")}</strong>
                    {total(drawerOp.ticket.decision, lang, tr)}
                  </div>
                )}
              </div>

              {drawerOp.op === "execute" && (
                <div
                  style={{
                    padding: "10px 12px",
                    borderRadius: 8,
                    background: "rgba(245,158,11,0.1)",
                    fontSize: 12.5,
                    color: "#92400e",
                  }}
                >
                  {tr(
                    "确认后将直接调用目标业务系统执行，并可能产生不可撤销的变更。",
                    "Confirming will invoke the target system and may apply irreversible changes.",
                  )}
                </div>
              )}

              {drawerOp.op === "manual" && (
                <div>
                  <label className="form-label">
                    {tr("已核实的回执编号 *", "Verified Receipt ID *")}
                  </label>
                  <input
                    className="input mono"
                    autoFocus
                    placeholder={tr("填写目标系统返回的回执编号", "Receipt ID from the target system")}
                    value={drawerReceipt}
                    onChange={(e) => setDrawerReceipt(e.target.value)}
                  />
                </div>
              )}

              {(drawerOp.op === "reject" || drawerOp.op === "manual" || drawerOp.op === "approve") && (
                <div>
                  <label className="form-label">
                    {drawerOp.op === "reject"
                      ? tr("拒绝原因", "Rejection Reason")
                      : drawerOp.op === "manual"
                      ? tr("对账依据说明", "Reconciliation Note")
                      : tr("审批意见（选填）", "Approval Note (Optional)")}
                  </label>
                  <textarea
                    className="textarea"
                    rows={4}
                    placeholder={tr("填写说明，将记入审计追踪…", "Recorded in audit trail…")}
                    value={drawerNote}
                    onChange={(e) => setDrawerNote(e.target.value)}
                  />
                </div>
              )}
            </div>
            <div style={{ padding: "12px 18px", borderTop: "1px solid var(--border-subtle)", display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={() => setDrawerOp(null)}>
                {tr("取消", "Cancel")}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || (drawerOp.op === "manual" && !drawerReceipt.trim())}
                onClick={() => void executeOp(drawerOp.ticket, drawerOp.op, drawerNote, drawerReceipt)}
              >
                {drawerOp.op === "approve"
                  ? tr("确认批准", "Confirm Approve")
                  : drawerOp.op === "reject"
                  ? tr("确认驳回", "Confirm Reject")
                  : drawerOp.op === "execute"
                  ? tr("立即执行", "Execute Now")
                  : tr("核销回执", "Reconcile Receipt")}
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
