import { useCallback, useEffect, useState } from "react";
import {
  Bell,
  Check,
  CheckCircle2,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  Settings2,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { AlertChannelConfig, AlertRecord } from "../types";

interface Props {
  namespaceSlug: string;
  onNotify: (msg: string, tone?: "info" | "success" | "error") => void;
}

const CHANNEL_KINDS: Array<{ value: AlertChannelConfig["kind"]; labelZh: string; labelEn: string }> = [
  { value: "dingtalk", labelZh: "钉钉机器人 (HMAC-SHA256)", labelEn: "DingTalk Bot (HMAC-SHA256)" },
  { value: "feishu", labelZh: "飞书机器人 (HMAC-SHA256)", labelEn: "Feishu / Lark Bot (HMAC-SHA256)" },
  { value: "slack", labelZh: "Slack Incoming Webhook", labelEn: "Slack Incoming Webhook" },
  { value: "webhook", labelZh: "通用 JSON Webhook", labelEn: "Generic JSON Webhook" },
];

export function AlertsCenter({ namespaceSlug, onNotify }: Props) {
  const { tr } = useI18n();
  const [statusFilter, setStatusFilter] = useState<"open" | "acknowledged" | "resolved" | "all">("open");
  const [alerts, setAlerts] = useState<AlertRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Slide-over Drawer for notification channel config
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [channels, setChannels] = useState<AlertChannelConfig[]>([]);
  const [savingChannels, setSavingChannels] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);

  const loadAlerts = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.listAlerts(namespaceSlug, statusFilter);
      setAlerts(data);
    } catch (e) {
      onNotify((e as Error).message, "error");
    } finally {
      setLoading(false);
    }
  }, [namespaceSlug, statusFilter, onNotify]);

  const loadChannels = useCallback(async () => {
    try {
      const res = await api.getAlertChannels();
      setChannels(res.channels || []);
    } catch {
      setChannels([]);
    }
  }, []);

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  useEffect(() => {
    if (drawerOpen) {
      void loadChannels();
    }
  }, [drawerOpen, loadChannels]);

  const handleSetStatus = async (alert: AlertRecord, next: "open" | "acknowledged" | "resolved") => {
    setBusyId(alert.id);
    try {
      await api.updateAlertStatus(namespaceSlug, alert.id, next);
      onNotify(
        next === "acknowledged"
          ? tr("已确认告警", "Alert acknowledged")
          : next === "resolved"
          ? tr("告警已标记解决", "Alert resolved")
          : tr("告警已重新打开", "Alert reopened"),
        "success",
      );
      await loadAlerts();
    } catch (e) {
      onNotify((e as Error).message, "error");
    } finally {
      setBusyId(null);
    }
  };

  const addChannel = () => {
    setChannels((prev) => [
      ...prev,
      {
        id: `ch-${Date.now().toString(36)}`,
        name: tr("运维告警群", "Ops Alerts"),
        kind: "dingtalk",
        webhook_url: "",
        secret: "",
        enabled: true,
        topics: [],
      },
    ]);
  };

  const saveChannels = async () => {
    const valid = channels.filter((c) => c.name.trim() && c.webhook_url.trim());
    setSavingChannels(true);
    try {
      const res = await api.saveAlertChannels(valid);
      setChannels(res.channels || []);
      onNotify(tr("告警通道配置已持久化保存", "Alert channels saved persistently"), "success");
    } catch (e) {
      onNotify((e as Error).message, "error");
    } finally {
      setSavingChannels(false);
    }
  };

  const testChannel = async (ch: AlertChannelConfig) => {
    if (!ch.webhook_url.trim()) {
      onNotify(tr("请先填写 Webhook URL", "Please enter Webhook URL first"), "error");
      return;
    }
    setTestingId(ch.id);
    try {
      const res = await api.testAlertChannel({
        kind: ch.kind,
        webhook_url: ch.webhook_url.trim(),
        secret: ch.secret && !/^\*+$/.test(ch.secret) ? ch.secret : "",
        name: ch.name || "onto-pulse",
      });
      onNotify(
        res.ok
          ? tr(`测试消息发送成功 (${res.message})`, `Test notification sent (${res.message})`)
          : tr(`测试发送失败：${res.message}`, `Test failed: ${res.message}`),
        res.ok ? "success" : "error",
      );
    } catch (e) {
      onNotify((e as Error).message, "error");
    } finally {
      setTestingId(null);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <div className="page-head">
          <div>
            <h1 className="page-title">{tr("告警与通知中心", "Alerts & Notification Channels")}</h1>
            <p className="page-sub">
              {tr(
                "追踪数据源漂移、巡检失败与退场提醒，支持认领/解决状态流转，并持久化配置钉钉、飞书与 Slack 签名通道。",
                "Track source drift, sync failures, and retirement alerts with Ack/Resolve workflow and signed DingTalk/Feishu/Slack channels.",
              )}
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn" onClick={() => void loadAlerts()} disabled={loading}>
              <RefreshCw size={14} className={loading ? "spin" : ""} /> {tr("刷新", "Refresh")}
            </button>
            <button type="button" className="btn btn-primary" onClick={() => setDrawerOpen(true)}>
              <Settings2 size={14} /> {tr("配置通知通道", "Notification Channels")}
            </button>
          </div>
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <div className="segmented-control">
            {(
              [
                ["open", tr("待处理", "Open")],
                ["acknowledged", tr("已认领", "Acknowledged")],
                ["resolved", tr("已解决", "Resolved")],
                ["all", tr("全部", "All")],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                className={`seg-btn ${statusFilter === k ? "active" : ""}`}
                onClick={() => setStatusFilter(k)}
              >
                {label}
              </button>
            ))}
          </div>
          <span className="tabular" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
            {tr(`共 ${alerts.length} 条记录`, `${alerts.length} alert(s)`)}
          </span>
        </div>

        <div className="panel" style={{ overflow: "hidden" }}>
          {loading ? (
            <div style={{ padding: 20, display: "grid", gap: 10 }}>
              <div className="skeleton" style={{ height: 28 }} />
              <div className="skeleton" style={{ height: 28 }} />
              <div className="skeleton" style={{ height: 28 }} />
            </div>
          ) : alerts.length === 0 ? (
            <div className="empty-state" style={{ padding: 48 }}>
              <div className="empty-icon">
                <Bell size={20} strokeWidth={1.5} />
              </div>
              <h2 style={{ fontSize: 15 }}>
                {statusFilter === "open"
                  ? tr("当前没有待处理告警", "No open alerts")
                  : tr("该筛选条件下暂无告警", "No alerts matching this filter")}
              </h2>
              <p>
                {tr(
                  "你可以点击右上角「配置通知通道」，把未来告警自动推送到钉钉、飞书或 Slack。",
                  "Configure Notification Channels in the top-right to route future alerts to DingTalk, Feishu, or Slack.",
                )}
              </p>
            </div>
          ) : (
            <table className="table-clean">
              <thead>
                <tr>
                  <th style={{ width: 148 }}>{tr("时间", "Time")}</th>
                  <th style={{ width: 150 }}>{tr("主题", "Topic")}</th>
                  <th>{tr("告警详情", "Message")}</th>
                  <th style={{ width: 100 }}>{tr("状态", "Status")}</th>
                  <th style={{ width: 180, textAlign: "right" }}>{tr("处理动作", "Actions")}</th>
                </tr>
              </thead>
              <tbody>
                {alerts.map((a) => {
                  const rawTime = a.created_at || a.at || "";
                  const formattedTime = rawTime
                    ? rawTime.replace("T", " ").replace(/\.\d+/, "").replace(/Z|\+00:00$/, "").slice(0, 19)
                    : "—";
                  const detailText = a.subject || a.message || a.topic;
                  return (
                    <tr key={a.id}>
                      <td className="mono tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                        {formattedTime}
                      </td>
                      <td>
                        <span className="tag mono">{a.topic}</span>
                      </td>
                      <td style={{ fontSize: 13 }}>
                        <div>{detailText}</div>
                        {a.acknowledged_by && (
                          <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 2 }}>
                            {tr(`处理人：${a.acknowledged_by}`, `Handled by: ${a.acknowledged_by}`)}
                          </div>
                        )}
                      </td>
                    <td>
                      <span
                        className={`tag ${
                          a.status === "resolved"
                            ? "tag-positive"
                            : a.status === "acknowledged"
                            ? "tag-accent"
                            : "tag-warning"
                        }`}
                      >
                        {a.status === "resolved"
                          ? tr("已解决", "Resolved")
                          : a.status === "acknowledged"
                          ? tr("已认领", "Acked")
                          : tr("待处理", "Open")}
                      </span>
                    </td>
                    <td style={{ textAlign: "right" }}>
                      <div style={{ display: "inline-flex", gap: 6 }}>
                        {a.status === "open" && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={busyId === a.id}
                            onClick={() => void handleSetStatus(a, "acknowledged")}
                          >
                            <Check size={12} /> {tr("认领", "Ack")}
                          </button>
                        )}
                        {a.status !== "resolved" ? (
                          <button
                            type="button"
                            className="btn btn-sm btn-primary"
                            disabled={busyId === a.id}
                            onClick={() => void handleSetStatus(a, "resolved")}
                          >
                            <CheckCircle2 size={12} /> {tr("解决", "Resolve")}
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={busyId === a.id}
                            onClick={() => void handleSetStatus(a, "open")}
                          >
                            <RotateCcw size={12} /> {tr("重开", "Reopen")}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Right Slide-Over Drawer for Alert Notification Channels */}
      {drawerOpen && (
        <div className="drawer-backdrop" onClick={() => setDrawerOpen(false)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div>
                <h2 style={{ margin: 0, fontSize: 16 }}>
                  {tr("通知通道配置（持久化）", "Notification Channels (Persisted)")}
                </h2>
                <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--ink-muted)" }}>
                  {tr(
                    "加密保存在数据库，API 与后台 Worker 多副本共享，支持钉钉/飞书加签校验。",
                    "Encrypted in PostgreSQL and shared across API & Worker replicas with DingTalk/Feishu HMAC-SHA256 signing.",
                  )}
                </p>
              </div>
              <button type="button" className="btn btn-icon btn-ghost" onClick={() => setDrawerOpen(false)}>
                <X size={16} />
              </button>
            </div>

            <div style={{ flex: 1, overflowY: "auto", padding: 18, display: "grid", gap: 14, alignContent: "start" }}>
              {channels.map((ch, idx) => (
                <div key={ch.id} className="panel" style={{ padding: 14, display: "grid", gap: 10 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <input
                      className="input"
                      style={{ flex: 1 }}
                      placeholder={tr("通道名称（如：数据平台告警群）", "Channel name")}
                      value={ch.name}
                      onChange={(e) => {
                        const next = [...channels];
                        next[idx] = { ...ch, name: e.target.value };
                        setChannels(next);
                      }}
                    />
                    <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12, whiteSpace: "nowrap" }}>
                      <input
                        type="checkbox"
                        checked={ch.enabled}
                        onChange={(e) => {
                          const next = [...channels];
                          next[idx] = { ...ch, enabled: e.target.checked };
                          setChannels(next);
                        }}
                      />
                      {tr("启用", "Enabled")}
                    </label>
                    <button
                      type="button"
                      className="btn btn-icon btn-ghost"
                      title={tr("删除通道", "Remove")}
                      onClick={() => setChannels((prev) => prev.filter((item) => item.id !== ch.id))}
                    >
                      <Trash2 size={14} color="var(--sem-negative)" />
                    </button>
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                    <div>
                      <label className="form-label">{tr("渠道类型", "Channel Kind")}</label>
                      <select
                        className="input"
                        value={ch.kind}
                        onChange={(e) => {
                          const next = [...channels];
                          next[idx] = { ...ch, kind: e.target.value as AlertChannelConfig["kind"] };
                          setChannels(next);
                        }}
                      >
                        {CHANNEL_KINDS.map((k) => (
                          <option key={k.value} value={k.value}>
                            {tr(k.labelZh, k.labelEn)}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="form-label">
                        {tr("加签密钥 Secret（选填）", "Signing Secret (Optional)")}
                      </label>
                      <input
                        className="input"
                        type="password"
                        placeholder={ch.has_secret ? "****** (已保存)" : "SEC..."}
                        value={ch.secret}
                        onChange={(e) => {
                          const next = [...channels];
                          next[idx] = { ...ch, secret: e.target.value };
                          setChannels(next);
                        }}
                      />
                    </div>
                  </div>

                  <div>
                    <label className="form-label">Webhook URL</label>
                    <input
                      className="input mono"
                      placeholder="https://oapi.dingtalk.com/robot/send?access_token=..."
                      value={ch.webhook_url}
                      onChange={(e) => {
                        const next = [...channels];
                        next[idx] = { ...ch, webhook_url: e.target.value };
                        setChannels(next);
                      }}
                    />
                  </div>

                  <div style={{ display: "flex", justifyContent: "flex-end" }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={testingId === ch.id}
                      onClick={() => void testChannel(ch)}
                    >
                      {testingId === ch.id ? <Loader2 size={12} className="spin" /> : <Send size={12} />}
                      {tr("发送测试消息", "Send Test")}
                    </button>
                  </div>
                </div>
              ))}

              <button type="button" className="btn" onClick={addChannel}>
                <Plus size={14} /> {tr("新增通知通道", "Add Notification Channel")}
              </button>
            </div>

            <div className="modal-foot" style={{ padding: "12px 18px", borderTop: "1px solid var(--border-subtle)", display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn" onClick={() => setDrawerOpen(false)}>
                {tr("关闭", "Close")}
              </button>
              <button type="button" className="btn btn-primary" disabled={savingChannels} onClick={() => void saveChannels()}>
                {savingChannels ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
                {tr("保存全部通道", "Save Channels")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
