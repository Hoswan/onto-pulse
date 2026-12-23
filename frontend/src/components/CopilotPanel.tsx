import { useEffect, useRef, useState } from "react";
import { AlertCircle, Database, Loader2, MessageSquare, Send } from "lucide-react";
import { useI18n } from "../i18n";
import type { ChangesetDetail, ChangesetItem } from "../types";
import { MarkdownText } from "./MarkdownText";

interface Props {
  detail: ChangesetDetail;
  selectedItem: ChangesetItem | null;
  busy: boolean;
  isPublished?: boolean;
  onSendChat: (message: string) => Promise<void>;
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
  return <MarkdownText content={effective} compact />;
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

export function CopilotPanel({ detail, selectedItem, busy, isPublished = false, onSendChat }: Props) {
  const { tr } = useI18n();
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const feedRef = useRef<HTMLDivElement | null>(null);
  const { messages, items } = detail;

  useEffect(() => {
    const el = feedRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages.length, sending]);

  const pendingCount = items.filter((i) => i.decision_status === "pending").length;
  const focusTitle = selectedItem
    ? String(selectedItem.payload_json.name || selectedItem.payload_json.title || "")
    : "";

  const dispatchMessage = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || busy || sending) return;
    setChatError(null);
    setSending(true);
    try {
      await onSendChat(trimmed);
    } catch (e) {
      setChatError((e as Error).message || tr("发送失败，请稍后重试", "Failed to send message"));
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy || sending) return;
    setInput("");
    await dispatchMessage(trimmed);
  };

  const quickPrompts = isPublished
    ? [tr("查看来源证据", "Show source evidence"), tr("现场查数复核", "Run live probe")]
    : selectedItem
    ? selectedItem.entity_kind === "conflict"
      ? [
          tr("展示两边证据", "Show both evidences"),
          tr("现场查数核实分布", "Probe live distribution"),
          tr("以文档为准确认", "Approve doc definition"),
          tr("以代码为准确认", "Approve code definition"),
        ]
      : [
          tr("为什么这样判断", "Explain rationale"),
          tr("现场查数验证", "Verify with live probe"),
          tr("确认通过", "Approve item"),
        ]
    : [tr("把常规项批量通过", "Batch approve P2 items")];

  return (
    <aside className="copilot-rail">
      <div className="copilot-header">
        <div className="copilot-title">
          <MessageSquare size={15} strokeWidth={1.5} color="var(--ink-muted)" />
          <span>{tr("评审助手", "Review Copilot")}</span>
        </div>
        <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
          {isPublished
            ? tr("只读复核", "Read-only")
            : tr(`待审 ${pendingCount} / ${items.length}`, `Pending ${pendingCount} / ${items.length}`)}
        </span>
      </div>

      {focusTitle && (
        <div className="copilot-focus-bar" title={focusTitle}>
          <span className="copilot-focus-label">{tr("当前项", "Focus")}</span>
          <span className="copilot-focus-name">{focusTitle}</span>
        </div>
      )}

      <div className="chat-feed" ref={feedRef}>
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
                    <span>{tr("实时只读探查实证", "Live Read-Only Probe Evidence")}</span>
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
        {sending && (
          <div className="chat-msg assistant" style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--ink-muted)" }}>
            <Loader2 size={14} className="spin" />
            <span>{tr("正在分析证据并现场查数…", "Analyzing evidence & probing live data…")}</span>
          </div>
        )}
        {chatError && (
          <div
            className="chat-msg assistant"
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              color: "var(--sem-negative)",
              borderColor: "color-mix(in srgb, var(--sem-negative) 30%, transparent)",
            }}
          >
            <AlertCircle size={14} />
            <span>{chatError}</span>
          </div>
        )}
      </div>

      <div className="quick-prompts">
        {quickPrompts.map((q) => (
          <button
            key={q}
            type="button"
            className="chip-btn"
            disabled={busy || sending}
            onClick={() => void dispatchMessage(q)}
          >
            {q}
          </button>
        ))}
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        <input
          className="input"
          placeholder={
            focusTitle
              ? tr(
                  `针对「${focusTitle.slice(0, 12)}」提问或查数…`,
                  `Ask or probe "${focusTitle.slice(0, 14)}"…`,
                )
              : tr("追问依据或现场查数…", "Ask for evidence or probe data…")
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={busy || sending}
        />
        <button
          className="btn btn-primary btn-icon"
          type="submit"
          title={tr("发送", "Send")}
          aria-label={tr("发送消息", "Send message")}
          disabled={busy || sending || !input.trim()}
        >
          {sending ? <Loader2 size={15} className="spin" /> : <Send size={15} strokeWidth={1.5} />}
        </button>
      </form>
    </aside>
  );
}
