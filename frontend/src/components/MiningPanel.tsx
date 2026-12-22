import { useEffect, useState } from "react";
import { ArrowRight, Check, Copy, Cpu, ScanSearch, Terminal } from "lucide-react";
import { useI18n } from "../i18n";
import type { AgentRuntimeInfo, DataSource } from "../types";

interface Props {
  namespaceSlug?: string;
  domainSlug?: string;
  sources: DataSource[];
  agents: AgentRuntimeInfo[];
  blocked: boolean;
  pending: boolean;
  openSources: () => void;
  settings?: () => void;
  start: (sourceIds: string[], agentId: string, goal: string) => Promise<void>;
}

export function MiningPanel({
  namespaceSlug = "",
  domainSlug = "enterprise-domain",
  sources,
  agents,
  blocked,
  pending,
  openSources,
  settings,
  start,
}: Props) {
  const { tr } = useI18n();
  const online = agents.filter((a) => a.status === "online");
  const [excluded, setExcluded] = useState<string[]>([]);
  const [agentId, setAgentId] = useState(() => online[0]?.id || "");
  const [explicitL1Only, setExplicitL1Only] = useState(false);
  const [goal, setGoal] = useState("");
  const [copiedKey, setCopiedKey] = useState<"" | "setup" | "prompt">("");

  useEffect(() => {
    if (explicitL1Only) return;
    if (online.length > 0 && (!agentId || !online.some((a) => a.id === agentId))) {
      setAgentId(online[0].id);
    } else if (online.length === 0 && agentId) {
      setAgentId("");
    }
  }, [online, agentId, explicitL1Only]);

  const ready = sources.filter((s) => s.sync_status === "ready");
  const selected = ready.filter((s) => !excluded.includes(s.id));
  const useAgent = Boolean(agentId) && online.some((a) => a.id === agentId);
  const selectedRuntime = online.find((a) => a.id === agentId);

  const serverOrigin = typeof window !== "undefined" ? window.location.origin : "http://localhost:8000";
  const setupCmd = `ontopulse setup --url "${serverOrigin}" --workspace "${namespaceSlug || "<workspace>"}"\nontopulse daemon start`;
  const skillPrompt = tr(
    `请使用已安装的 onto-mine Skill 对工作空间 ${namespaceSlug || "<workspace>"}（ontology_slug: ${domainSlug}）执行完整 L1+L2 本体挖掘：1) 先运行 ontopulse mine baseline --out baseline.json 获取 L1 结构基线；2) 结合源码、业务文档与样本数据深挖状态机/规则/指标/只读算子与 Concept Wiki / Playbook；3) 合并为单一提案并带 mining_mode="agent_l1_l2" 通过 ontopulse proposal submit 提交。`,
    `Use the synced onto-mine Skill to run full L1+L2 ontology mining for workspace ${namespaceSlug || "<workspace>"} (ontology_slug: ${domainSlug}): 1) run \`ontopulse mine baseline --out baseline.json\` for the deterministic L1 baseline; 2) inspect the codebase, docs, and live samples for state machines, rules, governed metrics, read-only query operators, Concept Wikis, and Playbooks; 3) merge into one proposal with \`mining_mode: "agent_l1_l2"\` and submit via \`ontopulse proposal submit\`.`,
  );

  async function copyText(kind: "setup" | "prompt", text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(kind);
      window.setTimeout(() => setCopiedKey(""), 2200);
    } catch {
      // Clipboard may be unavailable in restricted contexts
    }
  }

  const form = (
    <form
      className="mining-options"
      onSubmit={(event) => {
        event.preventDefault();
        if (selected.length && !blocked) {
          void start(selected.map((s) => s.id), useAgent ? agentId : "", goal.trim());
        }
      }}
    >
      <div className="mining-run">
        <div style={{ display: "grid", gap: 6 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span
              className={`tag ${useAgent ? "tag-positive" : "tag-warning"}`}
              style={{ fontSize: 11.5, display: "inline-flex", alignItems: "center", gap: 4 }}
            >
              <Cpu size={12} />
              {useAgent
                ? tr("Agent 完整挖掘 (L1 + L2)", "Full Agent Mining (L1 + L2)")
                : tr("仅快速结构预扫 (仅 L1 · 无 Agent)", "Structural Pre-Scan Only (L1 · No Agent)")}
            </span>
            {useAgent && selectedRuntime && (
              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                {selectedRuntime.display_name || selectedRuntime.provider}
              </span>
            )}
          </div>
          <strong>
            {useAgent
              ? tr(
                  "按 onto-mine Skill 自动执行 L1 结构基线 + L2 深度业务语义挖掘",
                  "Run unified onto-mine Skill: L1 structural baseline + L2 deep semantic & logic mining",
                )
              : tr(
                  "当前未启用 Agent：仅执行确定性结构预扫（不含状态机、复杂规则、指标与算子深挖）",
                  "No Agent active: deterministic structural pre-scan only (excludes state machines, complex rules, metrics & operators)",
                )}
          </strong>
          <p style={{ margin: 0 }}>
            {useAgent
              ? tr(
                  "先由 L1 引擎秒级抽取物理表、列、外键与冲突基线，再由本地 Agent 深度阅读代码与文档补齐状态机、规则、指标、算子、Wiki 与 Playbook，合并为单一提案进入评审。",
                  "Stage 1 (L1) extracts tables, columns, foreign keys & conflicts in milliseconds; Stage 2 (L2) uses your Agent Runtime to mine state machines, rules, metrics, operators, Wikis & Playbooks into one unified proposal.",
                )
              : tr(
                  "推荐连接本地 Agent Runtime 或直接在 Claude Code / Codex / Antigravity 中执行 onto-mine Skill 以获得完整挖掘效果。",
                  "Connect a local Agent Runtime or run the onto-mine Skill inside Claude Code / Codex / Antigravity for full L1+L2 mining.",
                )}
          </p>
        </div>
        <button
          className={`btn ${useAgent ? "btn-primary" : "btn-secondary"}`}
          disabled={blocked || !selected.length}
        >
          <ScanSearch size={16} />{" "}
          {useAgent
            ? tr("启动 Agent 完整挖掘 (L1+L2)", "Start Full Agent Mining (L1+L2)")
            : tr("仅运行结构预扫 (L1)", "Run Structural Pre-Scan (L1)")}
        </button>
      </div>

      {/* Explicit Execution Mode Selector (never hidden when runtimes exist) */}
      {online.length > 0 ? (
        <div
          style={{
            display: "flex",
            gap: 12,
            flexWrap: "wrap",
            alignItems: "center",
            padding: "10px 12px",
            borderRadius: 8,
            border: "1px solid var(--border-hairline)",
            background: "var(--bg-subtle, rgba(15, 23, 42, 0.02))",
          }}
        >
          <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <span>{tr("执行方式", "Execution Engine")}</span>
            <select
              value={useAgent ? agentId : ""}
              disabled={blocked}
              onChange={(e) => {
                const v = e.target.value;
                setAgentId(v);
                setExplicitL1Only(v === "");
              }}
            >
              {online.map((a) => (
                <option key={a.id} value={a.id}>
                  {tr("Agent 完整挖掘 (L1+L2) · ", "Full Agent (L1+L2) · ")}
                  {a.display_name || a.provider}
                </option>
              ))}
              <option value="">
                {tr("仅快速结构预扫 (仅 L1 · 无 Agent)", "Structural Pre-Scan Only (L1 · No Agent)")}
              </option>
            </select>
          </label>
          {useAgent && (
            <label style={{ flex: "1 1 260px", display: "grid", gap: 4, fontSize: 12.5 }}>
              <span style={{ color: "var(--ink-muted)" }}>
                {tr("本次深挖重点（选填）", "Mining focus (optional)")}
              </span>
              <input
                type="text"
                value={goal}
                disabled={blocked}
                maxLength={1500}
                onChange={(e) => setGoal(e.target.value)}
                placeholder={tr(
                  "例如：深挖状态机校验差异、核心风控指标与排障算子",
                  "e.g., Mine state-machine constraints, core KPIs, and troubleshooting operators",
                )}
              />
            </label>
          )}
        </div>
      ) : (
        <div
          style={{
            padding: "12px 14px",
            borderRadius: 8,
            border: "1px solid var(--border-hairline)",
            background: "var(--bg-subtle, rgba(15, 23, 42, 0.02))",
            display: "grid",
            gap: 8,
            fontSize: 12.5,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 500 }}>
            <Terminal size={14} />
            <span>
              {tr(
                "接入本地 Coding Agent（Claude Code / Codex / Antigravity）启用完整 L1+L2 挖掘：",
                "Connect your local Coding Agent (Claude Code / Codex / Antigravity) for full L1+L2 mining:",
              )}
            </span>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => void copyText("setup", setupCmd)}
            >
              {copiedKey === "setup" ? <Check size={13} /> : <Copy size={13} />}
              {copiedKey === "setup"
                ? tr("已复制 Setup + Daemon 命令", "Copied setup & daemon commands")
                : tr("复制 ontopulse setup + daemon 命令", "Copy `ontopulse setup` + daemon")}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void copyText("prompt", skillPrompt)}
            >
              {copiedKey === "prompt" ? <Check size={13} /> : <Copy size={13} />}
              {copiedKey === "prompt"
                ? tr("已复制 Agent 挖掘指令", "Copied Agent mining prompt")
                : tr("复制 Coding Agent 挖掘指令 (onto-mine)", "Copy Coding Agent Prompt (onto-mine)")}
            </button>
            {settings && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={settings}>
                {tr("前往配置 Agent Runtime", "Configure Agent Runtime")} <ArrowRight size={13} />
              </button>
            )}
          </div>
        </div>
      )}

      {ready.length !== sources.length && (
        <p className="desk-warning">
          {tr(
            `${sources.length - ready.length} 个来源尚未就绪，已排除。`,
            `${sources.length - ready.length} source(s) are not ready and were excluded.`,
          )}
          <button type="button" className="btn btn-ghost" onClick={openSources}>
            {tr("检查数据源", "Inspect Sources")}
          </button>
        </p>
      )}
      <details>
        <summary>
          {tr(`挖掘范围 · 已选 ${selected.length} 个来源`, `Mining Scope · ${selected.length} source(s) selected`)}
        </summary>
        <fieldset disabled={blocked}>
          <legend>{tr("选择参与本次挖掘的来源", "Select sources to include in this mining run")}</legend>
          {ready.map((s) => (
            <label key={s.id}>
              <input
                type="checkbox"
                checked={!excluded.includes(s.id)}
                onChange={(e) =>
                  setExcluded(
                    e.target.checked
                      ? excluded.filter((id) => id !== s.id)
                      : [...excluded, s.id],
                  )
                }
              />
              {s.name} <small>{s.kind}</small>
            </label>
          ))}
        </fieldset>
        <p>
          {tr(
            "这里选择的是挖掘资料。试算与发布时仍会运行工作空间的完整验收门禁。",
            "This selects mining inputs. Preview and publish will still run all workspace evaluation gates.",
          )}
        </p>
      </details>
    </form>
  );

  return pending ? (
    <details className="mining-again">
      <summary>{tr("重新挖掘", "Re-run Mining")}</summary>
      {form}
    </details>
  ) : (
    form
  );
}
