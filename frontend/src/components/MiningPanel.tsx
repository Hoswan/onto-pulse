import { useState } from "react";
import { ArrowRight, ScanSearch } from "lucide-react";
import { useI18n } from "../i18n";
import type { AgentRuntimeInfo, DataSource } from "../types";

interface Props {
  sources: DataSource[];
  agents: AgentRuntimeInfo[];
  blocked: boolean;
  pending: boolean;
  openSources: () => void;
  settings?: () => void;
  start: (sourceIds: string[], agentId: string, goal: string) => Promise<void>;
}

export function MiningPanel({ sources, agents, blocked, pending, openSources, settings, start }: Props) {
  const { tr } = useI18n();
  const [excluded, setExcluded] = useState<string[]>([]);
  const [agentId, setAgentId] = useState("");
  const [goal, setGoal] = useState("");
  const ready = sources.filter((s) => s.sync_status === "ready");
  const selected = ready.filter((s) => !excluded.includes(s.id));
  const online = agents.filter((a) => a.status === "online");
  const available = !agentId || online.some((a) => a.id === agentId);

  const form = (
    <form
      className="mining-options"
      onSubmit={(event) => {
        event.preventDefault();
        if (selected.length && available && !blocked)
          void start(selected.map((s) => s.id), agentId, goal.trim());
      }}
    >
      <div className="mining-run">
        <div>
          <strong>
            {agentId
              ? tr("本地助手挖掘", "Local Agent Runtime Mining")
              : tr("从已扫描的资料中提取对象、关系和规则", "Extract objects, relations, operators, rules, and wikis from scanned sources")}
          </strong>
          <p>{tr("挖掘结果先生成待确认的变更，发布后才会更新图谱。", "Mining generates a reviewable changeset first; the graph updates only after publishing.")}</p>
        </div>
        <button className="btn btn-primary" disabled={blocked || !available || !selected.length}>
          <ScanSearch size={16} /> {tr("开始挖掘", "Start Mining")}
        </button>
      </div>
      {ready.length !== sources.length && (
        <p className="desk-warning">
          {tr(`${sources.length - ready.length} 个来源尚未就绪，已排除。`, `${sources.length - ready.length} source(s) are not ready and were excluded.`)}
          <button type="button" className="btn btn-ghost" onClick={openSources}>{tr("检查数据源", "Inspect Sources")}</button>
        </p>
      )}
      <details>
        <summary>{tr(`挖掘范围 · 已选 ${selected.length} 个来源`, `Mining Scope · ${selected.length} source(s) selected`)}</summary>
        <fieldset disabled={blocked}>
          <legend>{tr("选择参与本次挖掘的来源", "Select sources to include in this mining run")}</legend>
          {ready.map((s) => (
            <label key={s.id}>
              <input
                type="checkbox"
                checked={!excluded.includes(s.id)}
                onChange={(e) => setExcluded(e.target.checked
                  ? excluded.filter((id) => id !== s.id)
                  : [...excluded, s.id])}
              />
              {s.name} <small>{s.kind}</small>
            </label>
          ))}
        </fieldset>
        <p>{tr("这里选择的是挖掘资料。试算时仍会运行工作空间的发布检查。", "This selects mining inputs. Preview and publish will still run all workspace evaluation gates.")}</p>
      </details>
      <details>
        <summary>
          {tr("挖掘方式", "Engine")} · {agentId ? tr("本地助手", "Local Agent") : tr("内置挖掘", "Built-in Miner")}
        </summary>
        <label>
          {tr("运行方式", "Execution mode")}
          <select value={agentId} disabled={blocked} onChange={(e) => setAgentId(e.target.value)}>
            <option value="">{tr("内置挖掘", "Built-in Miner")}</option>
            {online.map((a) => <option key={a.id} value={a.id}>{a.display_name || a.provider}</option>)}
            {!available && <option value={agentId}>{tr("已选助手不可用", "Selected runtime unavailable")}</option>}
          </select>
        </label>
        {!online.length && (
          <p>{tr("内置挖掘可直接使用。", "Built-in mining works out of the box.")}{settings
            ? <button type="button" className="btn btn-ghost" onClick={settings}>{tr("连接本地助手", "Connect Local Runtime")} <ArrowRight size={14} /></button>
            : tr("如需本地助手，请联系管理员。", "Ask an administrator to connect a local agent runtime.")}</p>
        )}
        {agentId && (
          <>
            <p>{tr("所选来源会写入任务说明。助手按工作空间授权访问资料，模型服务可能收到任务内容。", "Selected sources are included in the task brief. The runtime accesses data under workspace grant permissions.")}</p>
            <label>
              {tr("挖掘目标（选填）", "Mining goal (optional)")}
              <textarea value={goal} disabled={blocked} maxLength={1500}
                onChange={(e) => setGoal(e.target.value)}
                placeholder={tr("例如，梳理哪些订单符合退款条件", "e.g., Model refund eligibility rules and alert root-cause operators")} />
            </label>
          </>
        )}
      </details>
    </form>
  );

  return pending ? (
    <details className="mining-again">
      <summary>{tr("重新挖掘", "Re-run Mining")}</summary>
      {form}
    </details>
  ) : form;
}
