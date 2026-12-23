import { useEffect, useState } from "react";
import {
  Bot,
  Copy,
  Play,
  PlugZap,
  Plus,
  RefreshCw,
  Terminal,
  Trash2,
  XCircle,
} from "lucide-react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import type { AgentRuntimeInfo, AgentTaskInfo, OntologyInfo } from "../../types";
import { approve } from "../dialog";
import { Disclosure } from "../Disclosure";

interface Props {
  namespaceSlug: string;
  ontologies: OntologyInfo[];
  runtimes: AgentRuntimeInfo[];
  agentTasks: AgentTaskInfo[];
  llmInitial: { baseUrl: string; model: string; embModel: string; configured: boolean };
  onReload: () => Promise<void>;
  onOpenReview?: (changesetId: string) => void;
  onBanner: (msg: string) => void;
}

const RUNTIME_STATUS_META: Record<string, { labelZh: string; labelEn: string; dot: string; cls: string }> = {
  online: { labelZh: "在线空闲", labelEn: "Online", dot: "positive", cls: "tag-positive" },
  busy: { labelZh: "执行中", labelEn: "Busy", dot: "warning", cls: "tag-accent" },
  offline: { labelZh: "已离线", labelEn: "Offline", dot: "neutral", cls: "" },
};

const TASK_TYPE_LABEL: Record<string, [string, string]> = {
  mine_ontology: ["本体挖掘", "Ontology Mining"],
  reconcile_drift: ["漂移对齐", "Drift Reconcile"],
  eval_diagnose: ["评测诊断", "Eval Diagnosis"],
  review_assist: ["评审辅助", "Review Assist"],
};

const TASK_STATUS_META: Record<string, { labelZh: string; labelEn: string; cls: string }> = {
  queued: { labelZh: "排队中", labelEn: "Queued", cls: "" },
  claimed: { labelZh: "已认领", labelEn: "Claimed", cls: "tag-accent" },
  running: { labelZh: "执行中", labelEn: "Running", cls: "tag-accent" },
  completed: { labelZh: "已完成", labelEn: "Completed", cls: "tag-positive" },
  failed: { labelZh: "失败", labelEn: "Failed", cls: "tag-negative" },
  cancelled: { labelZh: "已取消", labelEn: "Cancelled", cls: "" },
};

export function RuntimesSettingsSection({
  namespaceSlug,
  ontologies,
  runtimes,
  agentTasks,
  llmInitial,
  onReload,
  onOpenReview,
  onBanner,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const [busy, setBusy] = useState(false);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [daemonKey, setDaemonKey] = useState("");

  const [llmBaseUrl, setLlmBaseUrl] = useState(llmInitial.baseUrl);
  const [llmModel, setLlmModel] = useState(llmInitial.model);
  const [embModel, setEmbModel] = useState(llmInitial.embModel);
  const [llmKey, setLlmKey] = useState("");
  const [llmTestMsg, setLlmTestMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    setLlmBaseUrl(llmInitial.baseUrl);
    setLlmModel(llmInitial.model);
    setEmbModel(llmInitial.embModel);
  }, [llmInitial.baseUrl, llmInitial.model, llmInitial.embModel]);

  const selectedTask = agentTasks.find((t) => t.id === selectedTaskId) || agentTasks[0] || null;
  const onlineRuntimes = runtimes.filter((r) => r.status === "online" || r.status === "busy");
  const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:8000";

  const daemonSetupSnippet = `ontopulse setup --url ${origin} --workspace ${namespaceSlug} --key-stdin\nontopulse daemon start`;

  const dispatchTask = async (taskType: "mine_ontology" | "eval_diagnose", runtimeId?: string, runtimeLabel?: string) => {
    setBusy(true);
    try {
      const primaryDomain =
        ontologies.find((o) => o.kind === "induced" && o.status === "published") ||
        ontologies.find((o) => o.kind === "induced");
      const slugHint = primaryDomain
        ? tr(`目标 ontology_slug 为 ${primaryDomain.slug}。`, `Target ontology_slug is ${primaryDomain.slug}. `)
        : "";
      const prompt =
        taskType === "mine_ontology"
          ? `${slugHint}${tr(
              "请按 onto-mine Skill 执行完整 L1+L2 挖掘：先运行 `ontopulse mine baseline --out baseline.json` 获取 L1 结构基线，再深度阅读源码/文档/样本补齐状态机规则、治理指标、只读算子、Wiki 与 Playbook，以 mining_mode=\"agent_l1_l2\" 提交单一提案。",
              "Follow the onto-mine Skill for full L1+L2 mining: run `ontopulse mine baseline --out baseline.json`, then enrich state machines, rules, metrics, query operators, Concept Wikis, and Playbooks, and submit one unified proposal with mining_mode=\"agent_l1_l2\".",
            )}`
          : `${slugHint}${tr(
              "运行回归评测并针对失败场景输出最小修复提案。",
              "Run regression evaluation and propose minimal fixes for failing scenarios.",
            )}`;
      const task = await api.createAgentTask(namespaceSlug, {
        task_type: taskType,
        ...(runtimeId ? { runtime_id: runtimeId } : {}),
        title:
          taskType === "mine_ontology"
            ? tr("Agent 完整本体挖掘 (L1+L2)", "Full Agent Ontology Mining (L1+L2)")
            : tr("回归评测诊断与修复", "Regression Eval Diagnosis & Fix"),
        prompt,
        context: {
          ...(primaryDomain ? { ontology_slug: primaryDomain.slug } : {}),
          ...(taskType === "mine_ontology" ? { mining_pipeline: "l1_l2" } : {}),
        },
      });
      setSelectedTaskId(task.id);
      await onReload();
      onBanner(
        runtimeLabel
          ? tr(`已向 ${runtimeLabel} 派发任务。`, `Dispatched task to ${runtimeLabel}.`)
          : tr("任务已入队，等待本机 Agent 守护进程认领。", "Task queued; awaiting local Agent daemon claim."),
      );
    } catch (e) {
      onBanner((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">{tr("助手与运行端 (BYO Coding Agent)", "Agent Runtimes & LLM Config")}</h1>
          <p className="page-subtitle">
            {tr(
              "接入你本机的 Claude Code / Codex / Antigravity / Cursor 运行端执行深度 L1+L2 本体挖掘与评测诊断；所有配置持久化保存在数据库中。",
              "Attach your local Claude Code / Codex / Antigravity / Cursor runtime for deep L1+L2 ontology mining & eval diagnosis.",
            )}
          </p>
        </div>
        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void onReload()}>
          <RefreshCw size={13} /> {tr("刷新状态", "Refresh")}
        </button>
      </div>

      {/* Card 1: Attached Runtimes */}
      <div className="card" style={{ padding: 0, overflow: "hidden", marginBottom: 16 }}>
        <div
          style={{
            padding: "14px 18px",
            borderBottom: "1px solid var(--border-hairline)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600, fontSize: 14 }}>
            <Bot size={15} color="var(--ink-muted)" />
            {tr(`已注册运行端（在线 ${onlineRuntimes.length} / ${runtimes.length}）`, `Registered Runtimes (${onlineRuntimes.length} online / ${runtimes.length})`)}
          </div>
        </div>
        {runtimes.length === 0 ? (
          <div style={{ padding: "24px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
            {tr(
              "尚未挂载本机 Coding Agent。按下方步骤执行 ontopulse setup 与 ontopulse daemon start 即可自动注册上线。",
              "No local Coding Agent attached yet. Run ontopulse setup and ontopulse daemon start below to register.",
            )}
          </div>
        ) : (
          <table className="table-clean">
            <thead>
              <tr>
                <th>{tr("名称与主机", "Runtime & Host")}</th>
                <th style={{ width: 110 }}>{tr("引擎", "Provider")}</th>
                <th style={{ width: 100 }}>{tr("状态", "Status")}</th>
                <th style={{ width: 230, textAlign: "right" }}>{tr("操作", "Actions")}</th>
              </tr>
            </thead>
            <tbody>
              {runtimes.map((rt) => {
                const sm = RUNTIME_STATUS_META[rt.status] || RUNTIME_STATUS_META.offline;
                return (
                  <tr key={rt.id}>
                    <td>
                      <div style={{ fontWeight: 500 }}>{rt.display_name}</div>
                      <div className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                        {rt.hostname} · {rt.cli_command} {rt.cli_version}
                      </div>
                    </td>
                    <td>
                      <span className="tag mono">{rt.provider}</span>
                    </td>
                    <td>
                      <span className={`tag ${sm.cls}`}>
                        <span className={`status-dot ${sm.dot}`} />
                        {tr(sm.labelZh, sm.labelEn)}
                      </span>
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div style={{ display: "inline-flex", gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={busy}
                          onClick={() => void dispatchTask("mine_ontology", rt.id, rt.display_name)}
                        >
                          {tr("派发挖掘", "Mine")}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={busy}
                          onClick={() => void dispatchTask("eval_diagnose", rt.id, rt.display_name)}
                        >
                          {tr("派发评测", "Eval")}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost"
                          title={tr("移除运行端", "Remove Runtime")}
                          disabled={busy}
                          onClick={async () => {
                            if (
                              !(await approve(
                                tr(`移除运行端「${rt.display_name}」`, `Remove runtime "${rt.display_name}"`),
                                tr("移除后需重新启动本地 daemon 才会再次注册上线。", "The local daemon must reconnect to re-register this runtime."),
                                tr("确认移除", "Remove"),
                              ))
                            ) {
                              return;
                            }
                            setBusy(true);
                            try {
                              await api.deleteRuntime(namespaceSlug, rt.id);
                              await onReload();
                              onBanner(tr(`已移除运行端「${rt.display_name}」。`, `Removed runtime "${rt.display_name}".`));
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          <Trash2 size={13} strokeWidth={1.5} color="var(--sem-negative)" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Card 2: Local Daemon Onboarding */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-header">
          <div>
            <h2 className="card-title">{tr("快速挂载本机 Coding Agent", "Attach Local Coding Agent")}</h2>
            <p className="card-desc">
              {tr(
                "生成运行端密钥后，在终端执行下方命令并粘贴密钥，即可自动同步 Skill 并连接 Studio 任务队列。",
                "Generate a runtime key, run the commands below in your terminal, and paste the key to sync Skills and connect.",
              )}
            </p>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy || !!daemonKey}
              onClick={async () => {
                try {
                  const result = await api.createGrant(namespaceSlug, {
                    role: "runtime",
                    name: `runtime-${Date.now()}`,
                    table_allowlist: [],
                    column_denylist: [],
                    doc_acl_tags: [],
                  });
                  setDaemonKey(String(result.api_key));
                } catch (e) {
                  onBanner(String(e));
                }
              }}
            >
              {tr("生成运行端密钥", "Generate Runtime Key")}
            </button>
            {daemonKey && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={async () => {
                  await navigator.clipboard.writeText(daemonKey);
                  setDaemonKey("");
                  onBanner(tr("密钥已复制，请在终端提示处粘贴。", "Key copied — paste at the terminal prompt."));
                }}
              >
                <Copy size={12} /> {tr("复制密钥并隐藏", "Copy Key & Hide")}
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                void navigator.clipboard.writeText(daemonSetupSnippet);
                onBanner(tr("已复制本机挂载命令。", "Local daemon setup command copied."));
              }}
            >
              <Copy size={12} /> {tr("复制命令", "Copy Commands")}
            </button>
          </div>
        </div>
        <pre className="code-block">{daemonSetupSnippet}</pre>
        <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", fontSize: 12, color: "var(--ink-muted)" }}>
          <Terminal size={13} strokeWidth={1.5} />
          <span>{tr("自动同步官方 Skills：", "Auto-syncs official Skills:")}</span>
          <span className="tag mono">onto-consume</span>
          <span className="tag mono">onto-mine</span>
          <span className="tag mono">onto-eval</span>
        </div>
      </div>

      {/* Card 3: Agent Task Queue & Execution Logs */}
      <div className="card" style={{ padding: 0, overflow: "hidden", marginBottom: 16 }}>
        <div
          style={{
            padding: "14px 18px",
            borderBottom: "1px solid var(--border-hairline)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div>
            <div style={{ fontWeight: 500, fontSize: 14 }}>
              {tr(`任务队列与执行日志（${agentTasks.length}）`, `Task Queue & Execution Logs (${agentTasks.length})`)}
            </div>
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
              {tr("活跃任务每 8 秒自动刷新状态，完成后可直接一键进入变更评审。", "Active tasks auto-poll every 8s; completed tasks link straight to Review Workbench.")}
            </div>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void dispatchTask("mine_ontology")}>
              <Plus size={13} /> {tr("派发挖掘任务", "Dispatch Mining")}
            </button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void dispatchTask("eval_diagnose")}>
              <Play size={13} /> {tr("派发评测任务", "Dispatch Eval")}
            </button>
          </div>
        </div>

        {agentTasks.length === 0 ? (
          <div style={{ padding: "24px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
            {tr("暂无派发任务。", "No dispatched tasks yet.")}
          </div>
        ) : (
          <>
            <table className="table-clean">
              <thead>
                <tr>
                  <th style={{ width: 120 }}>{tr("任务类型", "Task Type")}</th>
                  <th>{tr("摘要 / 产出", "Summary / Output")}</th>
                  <th style={{ width: 92 }}>{tr("状态", "Status")}</th>
                  <th style={{ width: 150 }}>{tr("创建时间", "Created At")}</th>
                  <th style={{ width: 110, textAlign: "right" }}>{tr("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {agentTasks.map((t) => {
                  const stMeta = TASK_STATUS_META[t.status];
                  const st = stMeta
                    ? { label: tr(stMeta.labelZh, stMeta.labelEn), cls: stMeta.cls }
                    : { label: t.status, cls: "" };
                  const isSelected = selectedTask?.id === t.id;
                  const canCancel = ["queued", "claimed", "running"].includes(t.status);
                  return (
                    <tr
                      key={t.id}
                      onClick={() => setSelectedTaskId(t.id)}
                      style={{ cursor: "pointer", background: isSelected ? "var(--accent-soft)" : undefined }}
                    >
                      <td style={{ fontWeight: 500 }}>
                        {TASK_TYPE_LABEL[t.task_type] ? tr(TASK_TYPE_LABEL[t.task_type][0], TASK_TYPE_LABEL[t.task_type][1]) : t.task_type}
                      </td>
                      <td style={{ color: "var(--ink-secondary)", fontSize: 12.5 }}>
                        <div>{t.result_summary || t.title || t.prompt || "-"}</div>
                      </td>
                      <td>
                        <span className={`tag ${st.cls}`}>{st.label}</span>
                      </td>
                      <td className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                        {t.created_at ? new Date(t.created_at).toLocaleString(locale) : "-"}
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <div style={{ display: "inline-flex", gap: 6 }}>
                          {t.result_changeset_id && onOpenReview && (
                            <button
                              type="button"
                              className="btn btn-sm btn-primary"
                              onClick={(e) => {
                                e.stopPropagation();
                                onOpenReview(t.result_changeset_id!);
                              }}
                            >
                              {tr("去评审 →", "Review →")}
                            </button>
                          )}
                          {canCancel && (
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={busy}
                              onClick={async (e) => {
                                e.stopPropagation();
                                setBusy(true);
                                try {
                                  await api.cancelTask(namespaceSlug, t.id);
                                  await onReload();
                                  onBanner(tr("任务已取消。", "Task cancelled."));
                                } catch (err) {
                                  onBanner((err as Error).message);
                                } finally {
                                  setBusy(false);
                                }
                              }}
                            >
                              <XCircle size={12} /> {tr("取消", "Cancel")}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {selectedTask && selectedTask.log_tail && (
              <div style={{ padding: "12px 18px", borderTop: "1px solid var(--border-hairline)", background: "var(--bg-canvas)" }}>
                <div style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-secondary)", marginBottom: 6 }}>
                  {tr(`执行日志（任务 ${selectedTask.id.slice(0, 8)}）`, `Execution Log (Task ${selectedTask.id.slice(0, 8)})`)}
                </div>
                <pre className="code-block" style={{ margin: 0, maxHeight: 200, overflow: "auto" }}>
                  {selectedTask.log_tail}
                </pre>
              </div>
            )}
          </>
        )}
      </div>

      {/* Card 4: Persisted Direct LLM API Config (Optional) */}
      <div className="card">
        <Disclosure
          title={tr(
            "高级选项：服务端直连大模型 API 配置（可选，加密持久化至数据库）",
            "Advanced: Server Direct LLM API Config (Optional, Encrypted in PostgreSQL)",
          )}
          badge={
            <span className={`tag ${llmInitial.configured ? "tag-positive" : ""}`}>
              <span className={`status-dot ${llmInitial.configured ? "positive" : "neutral"}`} />
              {llmInitial.configured ? tr("已配置直连通道", "Direct LLM Configured") : tr("离线确定性模式", "Offline Mode")}
            </span>
          }
        >
          <div style={{ display: "grid", gap: 14 }}>
            <div className="field">
              <label className="field-label">API Base URL</label>
              <input
                className="input mono"
                placeholder="https://api.openai.com/v1"
                value={llmBaseUrl}
                onChange={(e) => setLlmBaseUrl(e.target.value)}
              />
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
              <div className="field">
                <label className="field-label">{tr("对话模型 (Chat Model)", "Chat Model")}</label>
                <input className="input mono" placeholder="gpt-4o / qwen2.5:14b" value={llmModel} onChange={(e) => setLlmModel(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">{tr("向量模型 (Embedding Model)", "Embedding Model")}</label>
                <input className="input mono" placeholder="text-embedding-3-small" value={embModel} onChange={(e) => setEmbModel(e.target.value)} />
              </div>
            </div>
            <div className="field" style={{ maxWidth: 420 }}>
              <label className="field-label">
                {tr("API Key（留空保持现有加密密钥不变）", "API Key (leave blank to keep existing encrypted key)")}
              </label>
              <input type="password" className="input" placeholder="sk-..." value={llmKey} onChange={(e) => setLlmKey(e.target.value)} />
            </div>
            {llmTestMsg && (
              <div
                style={{
                  padding: "10px 12px",
                  borderRadius: "var(--radius-md)",
                  fontSize: 13,
                  background: llmTestMsg.ok ? "var(--sem-positive-bg)" : "var(--sem-negative-bg)",
                  color: llmTestMsg.ok ? "var(--sem-positive)" : "var(--sem-negative)",
                }}
              >
                {llmTestMsg.text}
              </div>
            )}
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api.updateLlmSettings({
                      llm_base_url: llmBaseUrl,
                      llm_model: llmModel,
                      embedding_model: embModel,
                      ...(llmKey ? { llm_api_key: llmKey } : {}),
                    });
                    setLlmKey("");
                    await onReload();
                    onBanner(tr("模型配置已加密保存并同步至所有节点。", "LLM config persisted & synced across nodes."));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {tr("保存配置", "Save Config")}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await api.testLlmSettings();
                    setLlmTestMsg({ ok: res.ok, text: res.message });
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <PlugZap size={15} strokeWidth={1.5} /> {tr("测试连通性", "Test Connection")}
              </button>
            </div>
          </div>
        </Disclosure>
      </div>
    </>
  );
}
