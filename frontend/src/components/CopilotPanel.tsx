import { Fragment, useState } from "react";
import { Database, MessageSquare, Send } from "lucide-react";
import type { ChangesetDetail, ChangesetItem } from "../types";

interface Props {
  detail: ChangesetDetail;
  selectedItem: ChangesetItem | null;
  busy: boolean;
  onSendChat: (message: string) => Promise<void>;
}

/** Clean up raw emoji prefixes and render inline **bold** and `code` cleanly. */
function cleanLineText(raw: string): string {
  return raw
    .replace(/^(?:[-•]|\*)\s+/, "• ")
    .replace(/[✅❌🔍⚠️🚀✨💡📊🔥]/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function stripDuplicatedProbeText(text: string, hasStructuredProbes: boolean): string {
  if (!hasStructuredProbes) return text;
  const marker = text.indexOf("**现场只读探查实证");
  if (marker !== -1) {
    return text.slice(0, marker).trim();
  }
  return text;
}

function renderFormattedText(text: string, hasStructuredProbes = false) {
  const effective = stripDuplicatedProbeText(text, hasStructuredProbes);
  const lines = effective.split("\n").filter((l) => l.trim().length > 0);
  return lines.map((line, li) => {
    const cleaned = cleanLineText(line);
    const tokens = cleaned.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
    return (
      <p key={li} className="chat-line">
        {tokens.map((tok, ti) => {
          if (tok.startsWith("**") && tok.endsWith("**")) {
            return (
              <strong key={ti} style={{ fontWeight: 600 }}>
                {tok.slice(2, -2)}
              </strong>
            );
          }
          if (tok.startsWith("`") && tok.endsWith("`")) {
            return (
              <code key={ti} className="chat-inline-code">
                {tok.slice(1, -1)}
              </code>
            );
          }
          return <Fragment key={ti}>{tok}</Fragment>;
        })}
      </p>
    );
  });
}

function renderProbeData(data: unknown) {
  if (Array.isArray(data) && data.length > 0 && typeof data[0] === "object" && data[0] !== null) {
    const rows = data as Array<Record<string, unknown>>;
    const cols = Object.keys(rows[0]).slice(0, 4);
    return (
      <table className="probe-table">
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 8).map((r, ri) => (
            <tr key={ri}>
              {cols.map((c) => (
                <td key={c} className="tabular">
                  {String(r[c] ?? "")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return (
    <pre className="code-block" style={{ marginTop: 6, maxHeight: 140, fontSize: 11 }}>
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}

export function CopilotPanel({ detail, selectedItem, busy, onSendChat }: Props) {
  const [input, setInput] = useState("");
  const { messages, items } = detail;

  const pendingCount = items.filter((i) => i.decision_status === "pending").length;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy) return;
    setInput("");
    await onSendChat(trimmed);
  };

  const quickPrompts = selectedItem
    ? selectedItem.entity_kind === "conflict"
      ? ["展示两边证据", "现场查数核实分布", "以代码为准确认"]
      : ["为什么这样建模", "现场查数验证", "确认通过"]
    : ["把 P2 批量通过"];

  return (
    <aside className="copilot-rail">
      <div className="copilot-header">
        <div className="copilot-title">
          <MessageSquare size={16} strokeWidth={1.5} color="var(--ink-muted)" />
          <span>协同问答 Co-pilot</span>
        </div>
        <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
          待审 {pendingCount} / {items.length}
        </span>
      </div>

      <div className="chat-feed">
        {messages.map((m) => {
          const hasProbes = Boolean(m.probe_results && m.probe_results.length > 0);
          return (
            <div key={m.id} className={`chat-msg ${m.role}`}>
              <div>
                {m.role === "assistant"
                  ? renderFormattedText(m.content, hasProbes)
                  : m.content}
              </div>
              {hasProbes && m.probe_results && (
                <div className="probe-box">
                  <div className="probe-box-head">
                    <Database size={13} strokeWidth={1.5} color="var(--ink-muted)" />
                    <span>实时只读探查实证</span>
                  </div>
                  {m.probe_results.map((pr, idx) => (
                    <div key={idx} style={{ marginTop: idx > 0 ? 8 : 0 }}>
                      <div style={{ color: "var(--ink-secondary)", fontSize: 12 }}>
                        <span className="mono">{pr.source}</span> · {pr.summary}
                      </div>
                      {renderProbeData(pr.data)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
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
          className="input"
          placeholder={
            selectedItem
              ? `针对 ${String(selectedItem.payload_json.name || selectedItem.payload_json.title)} 提问或确认`
              : "追问建模依据、现场查数或确认修订"
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={busy}
        />
        <button
          className="btn btn-primary btn-icon"
          type="submit"
          title="发送"
          aria-label="发送消息"
          disabled={busy || !input.trim()}
        >
          <Send size={15} strokeWidth={1.5} />
        </button>
      </form>
    </aside>
  );
}
