import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, Loader2 } from "lucide-react";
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
  const [activeTask, setActiveTask] = useState<AgentTaskInfo | null>(null);
  const [history, setHistory] = useState<AgentTaskInfo[]>([]);
  const [busy, setBusy] = useState(false);

  const submitted = new Set(history.map((t) => t.result_changeset_id));
  const scans = proposals.filter(
    (c) =>
      !submitted.has(c.id) &&
      (c.origin === "mining" || c.origin === "external_agent" || c.summary_json.sample === "adventure-works"),
  );
  const domainObj = ontologies.find((o) => o.kind !== "builtin" && o.slug !== "manual");
  const domainSlug = domainObj?.slug || "enterprise-domain";

  useEffect(() => {
    if (!namespaceSlug) return;
    let alive = true;
    const load = () =>
      Promise.all([
        api.listRuntimes(namespaceSlug).catch(() => []),
        api.listAgentTasks(namespaceSlug).catch(() => []),
      ]).then(([rts, tasks]) => {
        if (!alive) return;
        setAgents(rts);
        const running = tasks.find(
          (t) => t.task_type === "mine_ontology" && ["queued", "claimed", "running"].includes(t.status),
        );
        setHistory(tasks.filter((t) => t.task_type === "mine_ontology"));
        setActiveTask(running || null);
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
        const names = sources.filter((s) => sourceIds.includes(s.id)).map((s) => s.name);
        const created = await api.createAgentTask(namespaceSlug, {
          runtime_id: runtimeId,
          task_type: "mine_ontology",
          title: goal.slice(0, 100) || tr("Agent 完整本体挖掘 (L1+L2)", "Full Agent Ontology Mining (L1+L2)"),
          prompt: tr(
            `目标 ontology_slug 为 ${domainSlug}。仅分析所选来源 ${JSON.stringify(names)}。\n请严格按 onto-mine Skill 执行 L1+L2 两阶段挖掘：\n1) 先运行 \`ontopulse mine baseline --ontology-slug ${domainSlug} --out baseline.json\` 获取 L1 结构基线；\n2) 深度阅读源码、业务文档与样本数据执行 L2 挖掘，补齐状态机与规则、治理指标、只读算子 (含 sample_params)、Concept Wiki 与完整 Playbook；\n3) 合并为一份 proposal.json（标注 \`mining_mode: "agent_l1_l2"\`），经 \`--dry-run\` 预检后提交。\n${goal}`,
            `Target ontology_slug: ${domainSlug}. Scope to selected sources: ${JSON.stringify(names)}.\nFollow the onto-mine Skill for unified L1+L2 mining:\n1) Run \`ontopulse mine baseline --ontology-slug ${domainSlug} --out baseline.json\` for the deterministic L1 structural baseline;\n2) Inspect source code, docs, and live samples for L2 enrichment: state machines, rules, governed metrics, read-only query operators (with sample_params), Concept Wikis, and whole-doc Playbooks;\n3) Merge into one proposal.json (\`mining_mode: "agent_l1_l2"\`), verify with \`--dry-run\`, and submit.\n${goal}`,
          ),
          context: {
            ontology_slug: domainSlug,
            source_ids: sourceIds,
            mining_pipeline: "l1_l2",
            goal: goal || undefined,
          },
        });
        setActiveTask(created);
        onNotify(
          tr("已交给本机助手，任务完成后可查看待评审提案", "Dispatched L1+L2 mining task to local Agent."),
          "success",
        );
      } else {
        const res = await api.runMining(namespaceSlug, domainSlug, domainObj?.name, sourceIds);
        await onRefresh();
        const csId = res?.id || null;
        onNotify(
          tr("结构扫描完成，已生成待评审提案", "L1 structural pre-scan complete. Opening Review Workbench."),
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
              "选择业务范围，从数据、代码和文档中发现对象、关系与口径。变更经评审核对后才会发布。",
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
            {tr("配置 Agent 运行端", "Configure runtime")} →
          </button>
        )}
      </div>
      {activeTask && (
        <div
          className="panel"
          style={{
            padding: "12px 14px",
            marginBottom: 16,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            borderColor: activeTask.status === "completed" ? "var(--sem-positive)" : "var(--accent)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            {activeTask.status === "completed" ? (
              <CheckCircle2 size={16} color="var(--sem-positive)" />
            ) : (
              <Loader2 size={16} className="spin" color="var(--accent)" />
            )}
            <div>
              <div style={{ fontWeight: 600, fontSize: 13 }}>{activeTask.title}</div>
              <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                {tr("状态：", "Status: ")}
                <span className="mono">{activeTask.status}</span>
                {activeTask.result_summary ? ` · ${activeTask.result_summary}` : ""}
              </div>
            </div>
          </div>
          {onOpenReview && activeTask.result_changeset_id && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => {
                onOpenReview(activeTask.result_changeset_id);
              }}
            >
              {tr("前往评审", "Open Review")} <ArrowRight size={13} />
            </button>
          )}
        </div>
      )}

      <MiningPanel
        namespaceSlug={namespaceSlug}
        domainSlug={domainSlug}
        sources={sources}
        agents={agents}
        blocked={busy}
        pending={pendingCount > 0}
        openSources={onOpenSources}
        settings={onOpenSettings}
        start={handleStart}
      />
      <h2>{tr("挖掘记录", "Mining history")}</h2>
      {scans.map((c) => (
        <div className="case-check" key={c.id}>
          <div>
            <strong>{c.title}</strong>
            <p>
              {c.summary_json.sample === "adventure-works"
                ? tr("结构扫描与预置业务规则", "Schema scan and curated definitions")
                : c.origin === "mining"
                  ? tr("结构扫描", "Structure scan")
                  : tr("外部助手", "External agent")}{" "}
              · {new Date(c.created_at).toLocaleDateString()} ·{" "}
              {c.status === "published"
                ? tr(`已发布 v${c.published_version}`, `Published v${c.published_version}`)
                : c.status === "in_review"
                  ? tr("待评审", "In review")
                  : c.status}
            </p>
          </div>
          {onOpenReview && (
            <button className="btn" onClick={() => onOpenReview(c.id)}>
              {tr("查看提案", "View proposal")}
            </button>
          )}
        </div>
      ))}
      {!history.length && !scans.length && (
        <p>{tr("开始挖掘后，可在这里跟踪任务并查看提案。", "Track your runs and inspect proposals here.")}</p>
      )}
      {history.map((t) => (
        <div className="case-check" key={t.id}>
          <div>
            <strong>{t.title}</strong>
            <p>
              {t.runtime_name} · {t.status}　{t.error_message || t.result_summary}
            </p>
            {t.log_tail && (
              <details>
                <summary>{tr("运行日志", "Logs")}</summary>
                <pre className="code-block">{t.log_tail}</pre>
              </details>
            )}
          </div>
          {onOpenReview && t.result_changeset_id && (
            <button className="btn" onClick={() => onOpenReview(t.result_changeset_id)}>
              {tr("查看提案", "Review")}
            </button>
          )}
        </div>
      ))}
    </main>
  );
}
