import { useState } from "react";
import { ArrowRight, ScanSearch } from "lucide-react";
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
          <strong>{agentId ? "本地助手挖掘" : "从已扫描的资料中提取对象、关系和规则"}</strong>
          <p>挖掘结果先生成待确认的变更，发布后才会更新图谱。</p>
        </div>
        <button className="btn btn-primary" disabled={blocked || !available || !selected.length}>
          <ScanSearch size={16} /> 开始挖掘
        </button>
      </div>
      {ready.length !== sources.length && (
        <p className="desk-warning">
          {sources.length - ready.length} 个来源尚未就绪，已排除。
          <button type="button" className="btn btn-ghost" onClick={openSources}>检查数据源</button>
        </p>
      )}
      <details>
        <summary>挖掘范围 · 已选 {selected.length} 个来源</summary>
        <fieldset disabled={blocked}>
          <legend>选择参与本次挖掘的来源</legend>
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
        <p>这里选择的是挖掘资料。试算时仍会运行工作空间的发布检查。</p>
      </details>
      <details>
        <summary>挖掘方式 · {agentId ? "本地助手" : "内置挖掘"}</summary>
        <label>
          运行方式
          <select value={agentId} disabled={blocked} onChange={(e) => setAgentId(e.target.value)}>
            <option value="">内置挖掘</option>
            {online.map((a) => <option key={a.id} value={a.id}>{a.display_name || a.provider}</option>)}
            {!available && <option value={agentId}>已选助手不可用</option>}
          </select>
        </label>
        {!online.length && (
          <p>内置挖掘可直接使用。{settings
            ? <button type="button" className="btn btn-ghost" onClick={settings}>连接本地助手 <ArrowRight size={14} /></button>
            : "如需本地助手，请联系管理员。"}</p>
        )}
        {agentId && (
          <>
            <p>所选来源会写入任务说明。助手按工作空间授权访问资料，模型服务可能收到任务内容。</p>
            <label>
              挖掘目标（选填）
              <textarea value={goal} disabled={blocked} maxLength={1500}
                onChange={(e) => setGoal(e.target.value)} placeholder="例如，梳理哪些订单符合退款条件" />
            </label>
          </>
        )}
      </details>
    </form>
  );

  return pending ? (
    <details className="mining-again">
      <summary>重新挖掘</summary>
      {form}
    </details>
  ) : form;
}
