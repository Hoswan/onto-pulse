import { useState } from "react";
import { Check, Loader2, Plug, X } from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { DataSource } from "../types";

interface Props {
  namespaceSlug: string;
  source: DataSource;
  onClose: () => void;
  onSaved: (updated: DataSource) => Promise<void> | void;
}

const SQL_KINDS = new Set(["postgres", "mysql", "clickhouse", "starrocks", "snowflake", "hive"]);
const SECRET_KEYS = new Set(["password", "api_key", "token", "bearer_token", "client_secret", "secret", "access_token", "auth_token"]);

export function SourceEditModal({ namespaceSlug, source, onClose, onSaved }: Props) {
  const { tr } = useI18n();
  const cfg = (source.config_redacted || {}) as Record<string, unknown>;

  const [name, setName] = useState(source.name);
  const [description, setDescription] = useState(source.description || "");
  const [autoSync, setAutoSync] = useState(source.auto_sync_enabled);
  const [intervalMinutes, setIntervalMinutes] = useState(source.sync_interval_minutes || 60);
  const [autoMine, setAutoMine] = useState(source.auto_mine_on_drift);

  // Common editable connection fields
  const [host, setHost] = useState(String(cfg.host || ""));
  const [port, setPort] = useState(cfg.port ? String(cfg.port) : "");
  const [database, setDatabase] = useState(String(cfg.database || ""));
  const [user, setUser] = useState(String(cfg.user || cfg.username || ""));
  const [password, setPassword] = useState("");
  const [pathVal, setPathVal] = useState(String(cfg.path || cfg.repo_path || cfg.directory || ""));
  const [baseUrl, setBaseUrl] = useState(String(cfg.base_url || cfg.url || cfg.server_url || cfg.openapi_url || ""));
  const [token, setToken] = useState("");
  const [extraJson, setExtraJson] = useState(() => {
    const rest: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(cfg)) {
      if (
        ["host", "port", "database", "user", "username", "path", "repo_path", "directory", "base_url", "url", "server_url", "openapi_url"].includes(k) ||
        SECRET_KEYS.has(k)
      ) {
        continue;
      }
      rest[k] = v;
    }
    return Object.keys(rest).length > 0 ? JSON.stringify(rest, null, 2) : "";
  });

  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  const buildConfigPatch = (): Record<string, unknown> => {
    const patch: Record<string, unknown> = {};
    if (extraJson.trim()) {
      const parsed = JSON.parse(extraJson);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        Object.assign(patch, parsed);
      }
    }
    if (SQL_KINDS.has(source.kind)) {
      if (host.trim()) patch.host = host.trim();
      if (port.trim()) patch.port = Number(port) || port.trim();
      if (database.trim()) patch.database = database.trim();
      if (user.trim()) patch.user = user.trim();
      if (password.trim()) patch.password = password.trim();
    } else if (source.kind === "sqlite" || source.kind === "duckdb") {
      if (pathVal.trim()) patch.path = pathVal.trim();
    } else if (source.kind === "codebase") {
      if (pathVal.trim()) patch.repo_path = pathVal.trim();
      if (baseUrl.trim()) patch.url = baseUrl.trim();
      if (token.trim()) patch.token = token.trim();
    } else if (source.kind === "documents") {
      if (pathVal.trim()) patch.directory = pathVal.trim();
    } else {
      if (baseUrl.trim()) {
        if ("server_url" in cfg) patch.server_url = baseUrl.trim();
        else if ("base_url" in cfg || source.kind === "rest_api" || source.kind === "sap_odata") patch.base_url = baseUrl.trim();
        else patch.url = baseUrl.trim();
      }
      if (token.trim()) {
        if ("api_key" in cfg) patch.api_key = token.trim();
        else patch.token = token.trim();
      }
    }
    return patch;
  };

  const handleTest = async () => {
    setError(null);
    setTestResult(null);
    setTesting(true);
    try {
      const patch = buildConfigPatch();
      const res = await api.testSourceConfig(namespaceSlug, { kind: source.kind, config: patch });
      setTestResult({ ok: res.ok, message: res.message });
    } catch (e) {
      setTestResult({ ok: false, message: (e as Error).message });
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setError(null);
    setBusy(true);
    try {
      const configPatch = buildConfigPatch();
      const updated = await api.updateSource(namespaceSlug, source.id, {
        name: name.trim(),
        description: description.trim(),
        config: configPatch,
        auto_sync_enabled: autoSync,
        sync_interval_minutes: Math.max(5, Number(intervalMinutes) || 60),
        auto_mine_on_drift: autoMine,
      });
      await onSaved(updated);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 560, width: "92vw" }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>
              {tr("编辑数据源配置", "Edit Data Source")} · <span className="mono">{source.kind}</span>
            </h2>
            <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--ink-muted)" }}>
              {tr("留空密码或密钥字段将保留当前加密凭证不变。", "Leave password or token fields blank to keep existing encrypted credentials.")}
            </p>
          </div>
          <button type="button" className="btn btn-icon btn-ghost" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <form onSubmit={handleSave} style={{ display: "grid", gap: 12, padding: "16px 20px", maxHeight: "74vh", overflowY: "auto" }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <div>
              <label className="form-label">{tr("数据源名称", "Source Name")}</label>
              <input className="input" required value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <label className="form-label">{tr("用途说明", "Description")}</label>
              <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
            </div>
          </div>

          {SQL_KINDS.has(source.kind) && (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 10 }}>
                <div>
                  <label className="form-label">{tr("主机地址", "Host")}</label>
                  <input className="input mono" value={host} onChange={(e) => setHost(e.target.value)} />
                </div>
                <div>
                  <label className="form-label">{tr("端口", "Port")}</label>
                  <input className="input mono" value={port} onChange={(e) => setPort(e.target.value)} />
                </div>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10 }}>
                <div>
                  <label className="form-label">{tr("数据库名", "Database")}</label>
                  <input className="input mono" value={database} onChange={(e) => setDatabase(e.target.value)} />
                </div>
                <div>
                  <label className="form-label">{tr("只读账号", "Read-Only User")}</label>
                  <input className="input mono" value={user} onChange={(e) => setUser(e.target.value)} />
                </div>
                <div>
                  <label className="form-label">{tr("更新密码（选填）", "New Password (Optional)")}</label>
                  <input
                    className="input"
                    type="password"
                    placeholder="••••••••"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </div>
              </div>
            </>
          )}

          {(source.kind === "sqlite" || source.kind === "duckdb" || source.kind === "documents" || source.kind === "codebase") && (
            <div>
              <label className="form-label">
                {source.kind === "codebase"
                  ? tr("本地代码仓路径", "Repository Path")
                  : source.kind === "documents"
                  ? tr("文档目录路径", "Document Directory")
                  : tr("本地文件路径", "Database File Path")}
              </label>
              <input className="input mono" value={pathVal} onChange={(e) => setPathVal(e.target.value)} />
            </div>
          )}

          {(!SQL_KINDS.has(source.kind) && source.kind !== "sqlite" && source.kind !== "duckdb" && source.kind !== "documents") && (
            <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 10 }}>
              <div>
                <label className="form-label">{tr("服务 / 仓库 URL", "Endpoint / Repo URL")}</label>
                <input className="input mono" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
              </div>
              <div>
                <label className="form-label">{tr("更新 Token / 密钥", "New Token / Secret")}</label>
                <input
                  className="input"
                  type="password"
                  placeholder="••••••••"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                />
              </div>
            </div>
          )}

          <div
            style={{
              padding: "10px 12px",
              borderRadius: 8,
              background: "var(--bg-muted)",
              display: "flex",
              flexWrap: "wrap",
              gap: 14,
              alignItems: "center",
            }}
          >
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
              <input type="checkbox" checked={autoSync} onChange={(e) => setAutoSync(e.target.checked)} />
              {tr("定时自动巡检", "Auto-sync schedule")}
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5 }}>
              {tr("间隔（分钟）", "Interval (min)")}
              <input
                className="input"
                type="number"
                min={5}
                max={1440}
                style={{ width: 84, height: 30 }}
                value={intervalMinutes}
                onChange={(e) => setIntervalMinutes(Number(e.target.value))}
              />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
              <input type="checkbox" checked={autoMine} onChange={(e) => setAutoMine(e.target.checked)} />
              {tr("结构变化自动触发挖掘", "Auto-mine on drift")}
            </label>
          </div>

          {extraJson && (
            <div>
              <label className="form-label">{tr("高级连接参数 (JSON)", "Advanced Config (JSON)")}</label>
              <textarea
                className="textarea mono"
                rows={4}
                value={extraJson}
                onChange={(e) => setExtraJson(e.target.value)}
              />
            </div>
          )}

          {testResult && (
            <div
              style={{
                padding: "8px 12px",
                borderRadius: 8,
                fontSize: 12.5,
                background: testResult.ok ? "rgba(5,150,105,0.1)" : "rgba(220,38,38,0.1)",
                color: testResult.ok ? "var(--sem-positive)" : "var(--sem-negative)",
              }}
            >
              {testResult.ok ? tr("连接测试通过：", "Connection OK: ") : tr("连接测试失败：", "Connection failed: ")}
              {testResult.message}
            </div>
          )}

          {error && (
            <div style={{ fontSize: 12.5, color: "var(--sem-negative)" }}>{error}</div>
          )}

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, paddingTop: 6 }}>
            <button type="button" className="btn" disabled={testing || busy} onClick={() => void handleTest()}>
              {testing ? <Loader2 size={14} className="spin" /> : <Plug size={14} />}
              {tr("测试连接", "Test Connection")}
            </button>
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" className="btn" onClick={onClose}>
                {tr("取消", "Cancel")}
              </button>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? <Loader2 size={14} className="spin" /> : <Check size={14} />}
                {tr("保存配置", "Save Changes")}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
