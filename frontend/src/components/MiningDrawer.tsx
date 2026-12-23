import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, Loader2 } from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { AgentRuntimeInfo, AgentTaskInfo, DataSource, OntologyInfo } from "../types";
import { MiningPanel } from "./MiningPanel";
import { SlideOverDrawer } from "./SlideOverDrawer";

interface Props {
  open: boolean;
  namespaceSlug: string;
  sources: DataSource[];
  ontologies: OntologyInfo[];
  pendingCount: number;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onOpenSources: () => void;
  onOpenSettings: () => void;
  onOpenReview: (changesetId?: string | null) => void;
  onNotify: (msg: string, tone?: "info" | "success" | "error") => void;
}

export function MiningDrawer({
  open,
  namespaceSlug,
  sources,
  ontologies,
  pendingCount,
  onClose,
  onRefresh,
  onOpenSources,
  onOpenSettings,
  onOpenReview,
  onNotify,
}: Props) {
  const { tr } = useI18n();
  const [agents, setAgents] = useState<AgentRuntimeInfo[]>([]);
  const [activeTask, setActiveTask] = useState<AgentTaskInfo | null>(null);
  const [busy, setBusy] = useState(false);

  const domainObj = ontologies.find((o) => o.kind !== "builtin" && o.slug !== "manual");
  const domainSlug = domainObj?.slug || "enterprise-domain";

  useEffect(() => {
    if (!open || !namespaceSlug) return;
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
        if (running) setActiveTask(running);
      });
    void load();
    const timer = window.setInterval(() => void load(), 6000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [open, namespaceSlug]);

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
          tr("已派发给本机 Agent 执行 L1+L2 挖掘，完成后自动进入变更评审", "Dispatched L1+L2 mining task to local Agent."),
          "success",
        );
      } else {
        const res = await api.runMining(namespaceSlug, domainSlug, domainObj?.name, sourceIds);
        await onRefresh();
        const csId = res?.id || null;
        onNotify(
          tr("L1 结构预扫完成，已生成待评审提案", "L1 structural pre-scan complete. Opening Review Workbench."),
          "success",
        );
        onClose();
        onOpenReview(csId);
      }
    } catch (e) {
      onNotify(tr(`发起挖掘失败：${String(e)}`, `Mining failed: ${String(e)}`), "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <SlideOverDrawer
      open={open}
      title={tr("发起本体挖掘", "Start Ontology Mining")}
      subtitle={tr(
        "推荐通过本机 Coding Agent (L1+L2 Skill) 深度挖掘业务规则与指标，也可快速运行 L1 结构预扫",
        "Run full L1+L2 mining via your local Coding Agent or execute a fast deterministic L1 structural baseline",
      )}
      size="lg"
      onClose={onClose}
    >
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
          {activeTask.result_changeset_id && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => {
                onClose();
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
        openSources={() => {
          onClose();
          onOpenSources();
        }}
        settings={() => {
          onClose();
          onOpenSettings();
        }}
        start={handleStart}
      />
    </SlideOverDrawer>
  );
}
