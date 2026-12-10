import { useState } from "react";
import { CheckCheck, Rocket, Send, Sparkles } from "lucide-react";
import type { ChangesetDetail, ChangesetItem } from "../types";

interface Props {
  detail: ChangesetDetail;
  selectedItem: ChangesetItem | null;
  busy: boolean;
  onSendChat: (message: string) => Promise<void>;
  onBatchApproveP2: () => Promise<void>;
  onPublish: () => Promise<void>;
}

export function CopilotPanel({
  detail,
  selectedItem,
  busy,
  onSendChat,
  onBatchApproveP2,
  onPublish,
}: Props) {
  const [input, setInput] = useState("");
  const { agenda, messages, changeset } = detail;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy) return;
    setInput("");
    await onSendChat(trimmed);
  };

  const quickPrompts = selectedItem
    ? selectedItem.entity_kind === "conflict"
      ? [
          "为什么判定为冲突？展示两边证据",
          "查一下 t_ord_sub 的 status 分布",
          "以代码为准，确认通过",
          "以文档为准，确认通过",
        ]
      : [
          "为什么这样建模？有哪些被拒备选方案？",
          "查一下真实数据分布",
          "确认通过",
        ]
    : ["把 P2 批量通过"];

  return (
    <aside className="copilot-rail">
      <div className="copilot-header">
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: 14 }}>
            <Sparkles size={15} color="#1d4ed8" />
            <span>Co-Curation Co-pilot</span>
          </div>
          <span className={`badge ${changeset.status === "published" ? "badge-approved" : "badge-blue"}`}>
            {changeset.status}
          </span>
        </div>

        <div className="progress-strip">
          <span className="badge badge-p0">
            P0 冲突: {agenda.buckets.p0_conflict?.pending ?? 0}/{agenda.buckets.p0_conflict?.total ?? 0}
          </span>
          <span className="badge badge-p1">
            P1 核心: {agenda.buckets.p1_core?.pending ?? 0}/{agenda.buckets.p1_core?.total ?? 0}
          </span>
          <span className="badge badge-p2">
            P2 批过: {agenda.buckets.p2_batch?.pending ?? 0}/{agenda.buckets.p2_batch?.total ?? 0}
          </span>
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          <button
            className="btn btn-sm"
            disabled={busy || (agenda.buckets.p2_batch?.pending ?? 0) === 0}
            onClick={onBatchApproveP2}
          >
            <CheckCheck size={14} /> 一键批过 P2
          </button>
          <button
            className="btn btn-sm btn-emerald"
            disabled={busy || changeset.status === "published"}
            onClick={onPublish}
            style={{ marginLeft: "auto" }}
          >
            <Rocket size={14} /> 发布本体
          </button>
        </div>
      </div>

      <div className="chat-feed">
        {messages.map((m) => (
          <div key={m.id} className={`chat-msg ${m.role}`}>
            <div>{m.content}</div>
            {m.probe_results && m.probe_results.length > 0 && (
              <div className="probe-box">
                <div style={{ fontWeight: 600, marginBottom: 4, color: "#1d4ed8" }}>
                  Live Read-Only Probe Evidence
                </div>
                {m.probe_results.map((pr, idx) => (
                  <div key={idx}>
                    <div>
                      [{pr.source}] {pr.summary}
                    </div>
                    <pre style={{ margin: "4px 0 0", whiteSpace: "pre-wrap" }}>
                      {JSON.stringify(pr.data, null, 2)}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="quick-prompts">
        {quickPrompts.map((q) => (
          <button
            key={q}
            type="button"
            className="chip-btn"
            disabled={busy}
            onClick={() => onSendChat(q)}
          >
            {q}
          </button>
        ))}
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        <input
          className="chat-input"
          placeholder={
            selectedItem
              ? `针对 ${String(selectedItem.payload_json.name || selectedItem.payload_json.title)} 追问或下达决定...`
              : "向 Co-pilot 追问建模依据、现场查数或确认修订..."
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={busy}
        />
        <button className="btn btn-primary" type="submit" disabled={busy || !input.trim()}>
          <Send size={14} />
        </button>
      </form>
    </aside>
  );
}
