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
          void start(
            selected.map((s) => s.id),
            useAgent ? agentId : "",
            goal.trim(),
          );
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
              {useAgent ? tr("助手在线", "Agent online") : tr("结构扫描", "Structure scan")}
            </span>
            {useAgent && selectedRuntime && (
              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                {selectedRuntime.display_name || selectedRuntime.provider}
              </span>
            )}
          </div>
          <strong>
            {useAgent
              ? tr("结合数据、代码与业务文档生成一份提案", "Use data, code and documents to prepare a proposal")
              : tr("先识别对象、字段和关联关系", "Identify objects, fields and relationships")}
          </strong>
          <p style={{ margin: 0 }}>
            {useAgent
              ? tr(
                  "选择需要分析的来源。助手会给出业务定义和支持证据，由审批人核对后发布。",
                  "Select sources. Your agent will propose business definitions and evidence for review.",
                )
              : tr(
                  "如需识别业务规则、指标和操作流程，请先连接本地助手。",
                  "Connect a local agent for business rules, metrics and workflows.",
                )}
          </p>
        </div>
        <button
          className={`btn ${useAgent ? "btn-primary" : "btn-secondary"}`}
          disabled={blocked || !selected.length}
        >
          <ScanSearch size={16} />{" "}
          {useAgent ? tr("开始本体挖掘", "Start mining") : tr("扫描结构", "Scan structure")}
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
                  {tr("本体挖掘 · ", "Agent mining · ")}
                  {a.display_name || a.provider}
                </option>
              ))}
              <option value="">{tr("结构扫描", "Structure scan")}</option>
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
                  "例如，找出哪些客户需要核查，并说明销售负责人如何确定",
                  "e.g., Mine state-machine constraints, core KPIs, and troubleshooting operators",
                )}
              />
            </label>
          )}
        </div>
      ) : (
        <details>
          <summary>
            <Terminal size={14} />{" "}
            {tr(
              "如何连接 Codex、Claude Code、OpenCode 或 Antigravity",
              "Connect Codex, Claude Code, OpenCode or Antigravity",
            )}
          </summary>
          <p>
            {tr(
              "在助手所在的电脑完成初始化并启动运行端。也可复制指令，在现有对话里运行。",
              "Set up the runtime on the computer that hosts the agent, or paste the mining prompt into an existing chat.",
            )}
          </p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button type="button" className="btn btn-sm" onClick={() => void copyText("setup", setupCmd)}>
              {copiedKey === "setup" ? <Check size={13} /> : <Copy size={13} />}
              {copiedKey === "setup"
                ? tr("已复制初始化命令", "Copied setup & daemon commands")
                : tr("复制 setup + daemon 命令", "Copy setup & daemon commands")}
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void copyText("prompt", skillPrompt)}>
              {copiedKey === "prompt" ? <Check size={13} /> : <Copy size={13} />}
              {copiedKey === "prompt"
                ? tr("已复制 Agent 挖掘指令", "Copied Agent mining prompt")
                : tr("复制 Coding Agent 提示词", "Copy Coding Agent Prompt")}
            </button>
            {settings && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={settings}>
                {tr("配置 Agent Runtime", "Configure Agent Runtime")} <ArrowRight size={13} />
              </button>
            )}
          </div>
        </details>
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
          {tr(
            `挖掘范围 · 已选 ${selected.length} 个来源`,
            `Mining Scope · ${selected.length} source(s) selected`,
          )}
        </summary>
        <fieldset disabled={blocked}>
          <legend>{tr("选择参与本次挖掘的来源", "Select sources to include in this mining run")}</legend>
          {ready.map((s) => (
            <label key={s.id}>
              <input
                type="checkbox"
                checked={!excluded.includes(s.id)}
                onChange={(e) =>
                  setExcluded(e.target.checked ? excluded.filter((id) => id !== s.id) : [...excluded, s.id])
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
