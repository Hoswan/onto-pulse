import { isStructureScan, miningRecords, miningRequest, taskStatus } from "../utils/mining";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { AgentRuntimeInfo, AgentTaskInfo, ChangesetSummary, DataSource, OntologyInfo } from "../types";
import { MiningPanel } from "./MiningPanel";

interface Props {
  proposals: ChangesetSummary[];
  namespaceSlug: string;
  sources: DataSource[];
  ontologies: OntologyInfo[];
  pendingCount: number;

  onRefresh: () => Promise<void>;
  onOpenSources: () => void;
  onOpenSettings?: () => void;
  onOpenReview?: (changesetId?: string | null) => void;
  onNotify: (msg: string, tone?: "info" | "success" | "error") => void;
}

export function MiningPage({
  namespaceSlug,
  proposals,
  sources,
  ontologies,
  pendingCount,

  onRefresh,
  onOpenSources,
  onOpenSettings,
  onOpenReview,
  onNotify,
}: Props) {
  const { tr } = useI18n();
  const [agents, setAgents] = useState<AgentRuntimeInfo[]>([]);
  const [history, setHistory] = useState<AgentTaskInfo[]>([]);
  const [busy, setBusy] = useState(false);

  const records = miningRecords(proposals, history);
  const active = history.some((t) => ["queued", "claimed", "running"].includes(t.status));
  const refresh = useRef(onRefresh);
  refresh.current = onRefresh;
  const domainObj = ontologies.find((o) => o.kind !== "builtin" && o.slug !== "manual");
  const domainSlug = domainObj?.slug || "enterprise-domain";

  useEffect(() => {
    if (!namespaceSlug) return;
    let alive = true;
    let previous: Set<string> | undefined;
    const load = () =>
      Promise.all([
        api.listRuntimes(namespaceSlug).catch(() => []),
        api.listAgentTasks(namespaceSlug).catch(() => []),
      ]).then(([rts, tasks]) => {
        if (!alive) return;
        setAgents(rts);
        const runs = tasks.filter((t) => t.task_type === "mine_ontology");
        const completed = runs.filter((t) => t.result_changeset_id);
        const changed = previous && completed.some((t) => !previous?.has(t.id));
        previous = new Set(completed.map((t) => t.id));
        setHistory(runs);
        if (changed) void refresh.current();
      });
    void load();
    const timer = window.setInterval(() => void load(), 6000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [namespaceSlug]);

  const handleStart = async (sourceIds: string[], runtimeId: string, goal: string) => {
    setBusy(true);
    try {
      if (runtimeId) {
        const created = await api.createAgentTask(namespaceSlug, {
          ...miningRequest(namespaceSlug, domainSlug, sourceIds, goal, tr),
          runtime_id: runtimeId,
        });
        setHistory((prev) => [created, ...prev.filter((t) => t.id !== created.id)]);
        onNotify(tr("挖掘任务已提交", "Mining task submitted."), "success");
      } else {
        const res = await api.runMining(namespaceSlug, domainSlug, domainObj?.name, sourceIds);
        await onRefresh();
        const csId = res?.id || null;
        onNotify(
          tr("结构扫描完成，已生成待评审提案", "Structure scan complete. The proposal is ready for review."),
          "success",
        );

        onOpenReview?.(csId);
      }
    } catch (e) {
      onNotify(tr(`发起挖掘失败：${String(e)}`, `Mining failed: ${String(e)}`), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="task-page">
      <div className="case-top">
        <div>
          <h1>{tr("本体挖掘", "Ontology mining")}</h1>
          <p>
            {tr(
              "选择数据源，识别业务对象、关系和规则。提案通过评审后发布。",
              "Discover objects, relationships and definitions from data, code and documents. Review before publication.",
            )}
          </p>
        </div>
        {onOpenReview ? (
          <button className="btn" onClick={() => onOpenReview()}>
            {tr(`变更评审 · ${pendingCount}`, `Review · ${pendingCount}`)}
          </button>
        ) : (
          <span>{tr("提案将交由审批人核对", "Proposals go to a reviewer")}</span>
        )}
      </div>
      <div className="case-actions">
        <button className="task-link" onClick={onOpenSources}>
          {tr(`${sources.length} 个来源`, `${sources.length} sources`)}
        </button>
        {onOpenSettings && (
          <button className="task-link" onClick={onOpenSettings}>
            {tr("配置运行端", "Configure runtime")} →
          </button>
        )}
      </div>

      <MiningPanel
        namespaceSlug={namespaceSlug}
        domainSlug={domainSlug}
        sources={sources}
        agents={agents}
        blocked={busy || active}
        pending={pendingCount > 0}
        openSources={onOpenSources}
        settings={onOpenSettings}
        start={handleStart}
      />
      <h2>{tr("挖掘记录", "Mining history")}</h2>
      {!records.length && <p>{tr("暂无挖掘记录", "No mining history")}</p>}
      {records.map(({ change, task, at }) => {
        const state =
          change?.status === "published"
            ? tr(`已发布 v${change.published_version}`, `Published v${change.published_version}`)
            : change?.status === "in_review"
              ? tr("待评审", "In review")
              : change
                ? tr("已关闭", "Closed")
                : taskStatus(task!.status, tr);
        const proposalId = change?.id || task?.result_changeset_id;
        const title = change?.title || String(task?.context?.goal || tr("本体挖掘", "Ontology mining"));
        return (
          <article className="case-check mining-record" key={proposalId || task?.id}>
            <div>
              <strong>{title}</strong>
              <p>
                {state} ·{" "}
                {new Date(at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                {change && isStructureScan(change) && tr(" · 结构扫描", " · Structure scan")}
              </p>
              {task && (task.error_message || task.log_tail || task.result_summary) && (
                <details>
                  <summary>{tr("运行详情", "Run details")}</summary>
                  {task.error_message && <p>{task.error_message}</p>}
                  {task.result_summary && <p>{task.result_summary}</p>}
                  {task.log_tail && <pre className="code-block">{task.log_tail}</pre>}
                </details>
              )}
            </div>
            {onOpenReview && proposalId && (
              <button className="btn" onClick={() => onOpenReview(proposalId)}>
                {tr("查看提案", "View proposal")}
              </button>
            )}
          </article>
        );
      })}
    </main>
  );
}
