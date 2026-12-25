import { miningRequest } from "../utils/mining";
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
  const skillPrompt = selected.length
    ? miningRequest(
        namespaceSlug || "<workspace>",
        domainSlug || "enterprise-domain",
        selected.map((s) => s.id),
        goal,
        tr,
      ).prompt
    : "";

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
              {useAgent ? tr("运行端在线", "Agent online") : tr("结构扫描", "Structure scan")}
            </span>
            {useAgent && selectedRuntime && (
              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                {selectedRuntime.display_name || selectedRuntime.provider}
              </span>
            )}
          </div>
          <strong>
            {useAgent
              ? tr("生成本体提案", "Create an ontology proposal")
              : tr("识别对象、字段和关系", "Identify objects, fields and relationships")}
          </strong>
          <p style={{ margin: 0 }}>
            {useAgent
              ? tr(
                  "根据选定的数据、代码和文档提取业务定义及依据。",
                  "Select sources. Your agent will propose business definitions and evidence for review.",
                )
              : tr(
                  "连接运行端后可进一步提取业务规则、指标和操作流程。",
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
                {tr("挖掘目标（选填）", "Mining focus (optional)")}
              </span>
              <input
                type="text"
                value={goal}
                disabled={blocked}
                maxLength={1500}
                onChange={(e) => setGoal(e.target.value)}
                placeholder={tr(
                  "描述想解决的业务问题，以及需要核对的规则和指标",
                  "Describe the business question, rules and metrics you want to investigate",
                )}
              />
            </label>
          )}
        </div>
      ) : (
        <details>
          <summary>
            <Terminal size={14} /> {tr("运行端接入说明", "Runtime setup")}
          </summary>
          <p>
            {tr(
              "在运行端所在设备执行初始化命令，或将挖掘指令交给已配置的 Agent。",
              "Set up the runtime on the computer that hosts the agent, or paste the mining prompt into an existing chat.",
            )}
          </p>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button type="button" className="btn btn-sm" onClick={() => void copyText("setup", setupCmd)}>
              {copiedKey === "setup" ? <Check size={13} /> : <Copy size={13} />}
              {copiedKey === "setup"
                ? tr("已复制初始化命令", "Copied setup & daemon commands")
                : tr("复制初始化命令", "Copy setup & daemon commands")}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              disabled={!selected.length}
              onClick={() => void copyText("prompt", skillPrompt)}
            >
              {copiedKey === "prompt" ? <Check size={13} /> : <Copy size={13} />}
              {copiedKey === "prompt"
                ? tr("已复制 Agent 挖掘指令", "Copied Agent mining prompt")
                : tr("复制挖掘指令", "Copy Coding Agent Prompt")}
            </button>
            {settings && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={settings}>
                {tr("配置运行端", "Configure Agent Runtime")} <ArrowRight size={13} />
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
            "试算与发布将执行工作空间的全部评测。",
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
