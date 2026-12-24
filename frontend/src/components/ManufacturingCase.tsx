import { useEffect, useState } from "react";
import { ArrowRight, Check } from "lucide-react";
import { workspace } from "../api";
import { useI18n } from "../i18n";
import type { ChangesetDetail } from "../types";
import { ResultTable } from "./ResultTable";
import "./business.css";

function Pathway({ open }: { open?: (name: string) => void }) {
  const { tr } = useI18n();
  const step = (name: string, text: string) =>
    open ? (
      <button className="case-focus" onClick={() => open(name)}>
        {text} ↗
      </button>
    ) : (
      <strong>{text}</strong>
    );
  return (
    <div className="case-steps">
      <span>
        {tr("质量事件", "Quality case")}
        {step("QualityCase", "SIM-0524")}
      </span>
      <ArrowRight size={16} />
      <span>
        {tr("采购明细 706", "Purchase line 706")}
        {step("PurchaseLine", tr("链条 952", "Chain 952"))}
      </span>
      <ArrowRight size={16} />
      <span>
        {tr("直接装配", "Assembly")}
        {step("AssemblyPart", tr("有效物料清单", "Effective BOM"))}
      </span>
      <ArrowRight size={16} />
      <span>
        {tr("2024 年 5 月", "May 2024")}
        {step("SalesOrder", tr("经销订单", "Dealer orders"))}
      </span>
      <ArrowRight size={16} />
      <span>
        {tr("按订单归属", "Ownership")}
        {step("Dealer", tr("客户与跟进人", "Dealers & owners"))}
      </span>
    </div>
  );
}

export function CaseWelcome({ busy, sample, create }: { busy: boolean; sample: () => void; create: () => void }) {
  const { tr } = useI18n();
  return (
    <main className="case-page case-welcome">
      <div className="case-top">
        <div>
          <div className="atlas-kicker">{tr("制造集团示例", "Manufacturing sample")} · AdventureWorks</div>
          <h1>
            {tr(
              "一批链条有质量风险，哪些客户需要核查？",
              "Which customers might be affected by a faulty batch of chains?",
            )}
          </h1>
          <p>
            {tr(
              "从一条采购记录出发，沿装配和销售关系找到订单、客户与跟进人。",
              "Trace a purchase through production and sales to find orders, dealers and account owners.",
            )}
          </p>
        </div>
      </div>
      <Pathway />
      <p>
        {tr(
          "使用微软虚构企业样本和模拟事件。数据随项目提供，不需要连接自己的数据库或配置助手。",
          "Uses a fictional Microsoft sample and a simulated incident. No database or agent setup required.",
        )}
      </p>
      <div className="case-actions">
        <button className="btn btn-primary" disabled={busy} onClick={sample}>
          {busy ? tr("正在准备示例…", "Preparing sample…") : tr("体验制造集团示例", "Explore AdventureWorks")}
          <ArrowRight size={15} />
        </button>
        <button className="btn" disabled={busy} onClick={create}>
          {tr("创建自己的工作空间", "Create your own workspace")}
        </button>
      </div>
    </main>
  );
}

export function CaseReview({
  detail,
  busy,
  confirm,
  inspect,
  publish,
}: {
  detail: ChangesetDetail;
  busy: boolean;
  confirm: (id: string) => void;
  inspect: () => void;
  publish: () => void;
}) {
  const { tr } = useI18n();
  const decisions = detail.items.filter((i) => i.triage_bucket === "p0_conflict");
  const ready = decisions.every((i) => ["approved", "amended"].includes(i.decision_status));
  return (
    <main className="case-page">
      <div className="case-top">
        <div>
          <div className="atlas-kicker">AdventureWorks · {tr("制造集团演练", "Manufacturing exercise")}</div>
          <h1>
            {tr(
              "一款零件出现质量风险，哪些客户需要核查？",
              "Which customers may be affected by a component issue?",
            )}
          </h1>
          <p>
            {tr(
              "从采购员、供应商到整车与经销商，沿一条业务关系追到负责人。",
              "Follow purchasing, assembly and sales to find the owners.",
            )}
          </p>
        </div>
      </div>
      <Pathway />
      <div className="case-note">
        {tr(
          "这是模拟事件。订单和物料只能证明可能受到影响，缺少批次证据时不能认定产品有缺陷。",
          "This simulated incident indicates potential exposure only. The sample has no serial-level traceability.",
        )}
      </div>
      <div className="case-top">
        <h2>{tr("发布前请核对", "Review before publishing")}</h2>
        <button className="task-link" onClick={inspect}>
          {tr(`查看全部 ${detail.items.length} 项变更`, `Inspect all ${detail.items.length} changes`)} →
        </button>
      </div>
      {decisions.map((item) => {
        const p = item.payload_json,
          done = item.decision_status === "approved" || item.decision_status === "amended";
        return (
          <div className="case-check" key={item.id}>
            <div>
              <strong>{String(p.display_name || (p.synonyms as string[])?.[0] || p.name)}</strong>
              <p>{String(p.description || item.decision_dossier.rationale)}</p>
            </div>
            {done ? (
              <span>
                <Check size={15} /> {tr("已核对", "Reviewed")}
              </span>
            ) : (
              <button
                className="btn"
                disabled={busy || item.decision_status !== "pending"}
                onClick={() => confirm(item.id)}
              >
                {tr("确认此项", "Confirm")}
              </button>
            )}
          </div>
        );
      })}
      <div className="case-actions">
        <button className="btn btn-primary" disabled={!ready || busy} onClick={publish}>
          {tr("试算并核对发布结果", "Simulate and review release")}
        </button>
        <span>
          {tr(
            "试算通过后仍需确认。发布后即可在图谱和问答中使用。",
            "Publication requires confirmation after the checks.",
          )}
        </span>
      </div>
    </main>
  );
}

type Dealer = {
  customer_id: number;
  lines: number;
  order_ids: string;
  models: string;
  supplier_name: string;
  buyer: string;
  quality_owner: string;
  dealer: string;
  owner: string;
  region: string;
  orders: number;
  amount_usd: number;
};
export function CaseInvestigation({
  ns,
  graph,
  inbox,
  ask,
  showObject,
}: {
  ns: string;
  showObject: (name: string) => void;
  graph: () => void;
  inbox: () => void;
  ask: () => void;
}) {
  const { tr } = useI18n();
  const [rows, setRows] = useState<Dealer[]>();
  const [error, setError] = useState("");
  const [stage, setStage] = useState<"start" | "preview" | "submitted">("start");
  const [working, setWorking] = useState(false);
  const [request, setRequest] = useState("");
  const table: Record<string, unknown>[] = (rows || []).map((r) => ({
    [tr("经销商", "Dealer")]: r.dealer,
    [tr("负责人", "Owner")]: r.owner,
    [tr("区域", "Region")]: r.region,
    [tr("订单号", "Order IDs")]: r.order_ids,
    [tr("明细数", "Lines")]: r.lines,
    [tr("待核查金额", "Exposure")]: r.amount_usd,
  }));

  useEffect(() => {
    let ignore = false;
    workspace<{ ok: boolean; rows: Dealer[]; error?: string; has_more?: boolean }>(ns, "query/operator", {
      operator: "QualityCase.trace_dealers",
      params: { case_code: "SIM-0524" },
      limit: 200,
    })
      .then((res) => {
        if (ignore) return;
        if (
          !res.ok ||
          res.has_more ||
          !res.rows?.length ||
          res.rows.some(
            (r) =>
              !r.customer_id ||
              !r.owner ||
              !r.order_ids ||
              !Number.isFinite(r.lines) ||
              !Number.isFinite(r.amount_usd),
          )
        )
          setError(res.error || tr("未取得完整核查结果，已停止申请。", "Incomplete results. Request disabled."));
        else setRows(res.rows);
      })
      .catch((e) => {
        if (!ignore) setError(String(e));
      });
    return () => {
      ignore = true;
    };
  }, [ns, tr]);
  async function submit() {
    const preview = stage === "start";
    setWorking(true);
    setError("");
    try {
      const res = await workspace<{ ok: boolean; error?: string; request_id: string }>(ns, "exec/action", {
        action_name: "OpenQualityReview",
        simulation_only: true,
        params: { case_code: "SIM-0524" },
        dry_run: preview,
        submit: !preview,
        note: tr(
          "演练 SIM-0524，申请质量部核对采购行 706 的实际批次。",
          "SIM-0524 · Verify batch for purchase line 706.",
        ),
      });
      if (!res.ok) throw Error(res.error);
      setStage(preview ? "preview" : "submitted");
      if (!preview) setRequest(res.request_id);
    } catch (e) {
      setError(String(e));
    } finally {
      setWorking(false);
    }
  }
  return (
    <main className="case-page">
      <div className="case-top">
        <div>
          <button className="task-link" onClick={graph}>
            ← {tr("返回本体图谱", "Back to graph")}
          </button>
          <h1>{tr("零件质量追溯", "Component traceability")}</h1>
        </div>
        <button className="btn" onClick={ask}>
          {tr("去问答核对指标", "Check metrics in Ask")}
        </button>
      </div>
      <Pathway open={showObject} />
      {error && <p role="alert">{error}</p>}
      {!rows && !error && (
        <p role="status">{tr("正在核对原始订单与物料清单…", "Checking orders against the bill of materials…")}</p>
      )}
      {rows && (
        <>
          <div className="case-stats">
            {[
              [tr("涉及经销商", "Dealers"), new Set(rows.map((r) => r.customer_id)).size],
              [tr("销售代表", "Sales representatives"), new Set(rows.map((r) => r.owner)).size],
              [tr("销售订单", "Orders"), rows.reduce((sum, r) => sum + r.orders, 0)],
              [tr("销售明细", "Order lines"), rows.reduce((sum, r) => sum + r.lines, 0)],
              [
                tr("待核查销售额 · USD", "Exposure · USD"),
                rows.reduce((sum, r) => sum + Math.round(r.amount_usd * 100), 0) / 100,
              ],
            ].map(([title, val]) => (
              <span key={title}>
                {title}
                <strong>{val.toLocaleString()}</strong>
              </span>
            ))}
          </div>
          <p>
            {tr(
              `质量负责人 ${rows[0].quality_owner} · 采购员 ${rows[0].buyer} · 供应商 ${rows[0].supplier_name}`,
              `Quality lead ${rows[0].quality_owner} · Buyer ${rows[0].buyer} · Supplier ${rows[0].supplier_name}`,
            )}
          </p>
          <p>
            {tr(
              "按经销商、订单销售代表及区域分组。一个经销商可对应多名跟进人。此金额仅代表核查范围，不是已确认损失。",
              "Grouped by dealer, seller and territory. One dealer can have several owners. This is potential exposure only.",
            )}
          </p>
          <div className="case-note">
            {stage === "submitted"
              ? tr(
                  `申请 ${request} 已提交，需由另一位审批人在待办中处理。`,
                  `Request ${request} awaits independent approval.`,
                )
              : stage === "preview"
                ? tr(
                    "预演通过。仅生成模拟核查回执，不会对外联系或写入业务系统。提交后需另一位审批人确认。",
                    "Preview passed. An independent reviewer must approve. Only a simulated receipt will be recorded.",
                  )
                : tr(
                    "下一步由质量负责人核对批次。复核前不能直接判定召回。",
                    "Verify the batch with quality assurance before deciding on a recall.",
                  )}
            <div className="case-actions">
              <button
                className="btn btn-primary"
                disabled={working}
                onClick={stage === "submitted" ? inbox : submit}
              >
                {stage === "submitted"
                  ? tr("查看我的申请", "My requests")
                  : stage === "preview"
                    ? tr("提交模拟复核申请", "Submit simulated review")
                    : tr("预演批次复核", "Preview batch review")}
              </button>
            </div>
          </div>
          <ResultTable
            rows={table}
            lineage={(row) => {
              const source = rows[table.indexOf(row)];
              return [
                tr(
                  `客户账户 ${source.customer_id} · 销售订单 ${source.order_ids} · ${source.lines} 条明细`,
                  `Customer ${source.customer_id} · Order ${source.order_ids} · ${source.lines} lines`,
                ),
                tr("用到链条 952 的车型", "Models using part 952") + " · " + source.models,
              ];
            }}
            evidence={["SIM-0524 · QualityCase.trace_dealers", "exposure.sql · quality.md"]}
          />
        </>
      )}
    </main>
  );
}
