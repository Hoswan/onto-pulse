import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  Copy,
  KeyRound,
  Loader2,
  Play,
  Plus,
  Shield,
  Terminal,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { LivingClassNode, OidcGroupMappingRule } from "../types";
import { approve } from "./dialog";

interface Props {
  namespaceSlug: string;
  onNotify: (msg: string, tone?: "info" | "success" | "error") => void;
}

type SnippetTab = "cli" | "claude" | "cursor" | "mcp" | "rest";

export function AccessAndServingView({ namespaceSlug, onNotify }: Props) {
  const { tr } = useI18n();
  const [grants, setGrants] = useState<Array<Record<string, unknown>>>([]);
  const [classes, setClasses] = useState<LivingClassNode[]>([]);
  const [loading, setLoading] = useState(true);
  const [createdKey, setCreatedKey] = useState<{ name: string; key: string } | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Create credential drawer
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [grantName, setGrantName] = useState("");
  const [grantRole, setGrantRole] = useState("consumer");
  const [selectedTables, setSelectedTables] = useState<string[]>([]);
  const [autoDenyPii, setAutoDenyPii] = useState(true);
  const [mcpActions, setMcpActions] = useState(false);
  const [rowTable, setRowTable] = useState("");
  const [rowField, setRowField] = useState("");
  const [rowValues, setRowValues] = useState("");
  const [creating, setCreating] = useState(false);

  // Integration snippets & live MCP test
  const [snippetTab, setSnippetTab] = useState<SnippetTab>("cli");
  const [testingMcp, setTestingMcp] = useState(false);
  const [mcpTools, setMcpTools] = useState<Array<{ name: string; description: string }>>([]);

  // Dynamic OIDC Group Mappings
  const [oidcOpen, setOidcOpen] = useState(false);
  const [oidcMappings, setOidcMappings] = useState<OidcGroupMappingRule[]>([]);
  const [savingOidc, setSavingOidc] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [gList, lg] = await Promise.all([
        api.listGrants(namespaceSlug),
        api.getLivingGraph(namespaceSlug).catch(() => null),
      ]);
      setGrants(gList);
      setClasses(lg?.classes || []);
    } catch (e) {
      onNotify((e as Error).message, "error");
    } finally {
      setLoading(false);
    }
  }, [namespaceSlug, onNotify]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (oidcOpen) {
      void api
        .getOidcMappings()
        .then((res) => setOidcMappings(res.mappings || []))
        .catch(() => setOidcMappings([]));
    }
  }, [oidcOpen]);

  const tableOptions = useMemo(() => {
    const seen = new Set<string>();
    const out: Array<{ table: string; label: string; fields: string[] }> = [];
    for (const c of classes) {
      const tbl = (c.primary_table || c.name).toLowerCase();
      if (!tbl || seen.has(tbl)) continue;
      seen.add(tbl);
      out.push({
        table: tbl,
        label: c.primary_table ? `${c.primary_table} · ${c.display_name || c.name}` : c.name,
        fields: c.properties.map((p) => p.name),
      });
    }
    return out;
  }, [classes]);

  const activeRowTableEntry = useMemo(
    () => tableOptions.find((t) => t.table === rowTable) || null,
    [tableOptions, rowTable],
  );

  const copyText = (id: string, text: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedId(id);
    onNotify(tr("已复制到剪贴板", "Copied to clipboard"), "info");
    setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1800);
  };

  const handleCreateGrant = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!grantName.trim()) return;
    setCreating(true);
    try {
      const rowFilters: Record<string, Record<string, string[]>> = {};
      if (rowTable.trim() && rowField.trim() && rowValues.trim()) {
        const vals = rowValues
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean);
        if (vals.length > 0) {
          rowFilters[rowTable.trim()] = { [rowField.trim()]: vals };
        }
      }
      const res = await api.createGrant(namespaceSlug, {
        name: grantName.trim(),
        role: grantRole,
        table_allowlist: selectedTables,
        column_denylist: [],
        doc_acl_tags: [],
        row_filters: rowFilters,
        auto_deny_pii: autoDenyPii,
        mcp_actions: mcpActions,
      });
      const rawKey = String(res.key || res.api_key || "");
      if (rawKey) {
        setCreatedKey({ name: grantName.trim(), key: rawKey });
      }
      setDrawerOpen(false);
      setGrantName("");
      setSelectedTables([]);
      setRowTable("");
      setRowField("");
      setRowValues("");
      onNotify(tr(`已签发凭证「${grantName.trim()}」`, `Issued credential "${grantName.trim()}"`), "success");
      await loadAll();
    } catch (err) {
      onNotify((err as Error).message, "error");
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (grant: Record<string, unknown>) => {
    const id = String(grant.id || "");
    const name = String(grant.name || id);
    const ok = await approve(
      tr(`吊销访问密钥「${name}」`, `Revoke credential "${name}"`),
      tr(
        "吊销后使用该密钥的 Agent、CLI 或脚本将立即失去访问权限，且无法恢复。",
        "Agents, CLIs, and scripts using this key will immediately lose access. This cannot be undone.",
      ),
      tr("确认吊销", "Revoke Key"),
    );
    if (!ok) return;
    try {
      await api.deleteGrant(namespaceSlug, id);
      onNotify(tr(`已吊销密钥「${name}」`, `Revoked "${name}"`), "info");
      await loadAll();
    } catch (err) {
      onNotify((err as Error).message, "error");
    }
  };

  const handleTestMcp = async () => {
    setTestingMcp(true);
    try {
      const res = await api.testScopedMcp(namespaceSlug, createdKey?.key);
      const tools = res.result?.tools || [];
      setMcpTools(tools);
      onNotify(
        tr(`MCP 连通正常，已暴露 ${tools.length} 个工具`, `MCP connected (${tools.length} tools exposed)`),
        "success",
      );
    } catch (err) {
      onNotify((err as Error).message, "error");
    } finally {
      setTestingMcp(false);
    }
  };

  const handleSaveOidc = async () => {
    setSavingOidc(true);
    try {
      const clean = oidcMappings.filter((m) => m.group.trim() && m.workspace_slug.trim());
      const res = await api.saveOidcMappings(clean);
      setOidcMappings(res.mappings || []);
      onNotify(tr("OIDC 组织/角色映射已持久化保存", "OIDC group mappings saved"), "success");
    } catch (err) {
      onNotify((err as Error).message, "error");
    } finally {
      setSavingOidc(false);
    }
  };

  const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:8000";
  const keyPlaceholder = createdKey?.key || "<YOUR_GRANT_KEY>";

  const snippets: Record<SnippetTab, string> = {
    cli: `# 1. Install CLI & sync bundled Agent Skills (onto-mine / onto-consume / onto-eval)
uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"
ontopulse setup --url ${origin} --workspace ${namespaceSlug} --key ${keyPlaceholder} --non-interactive

# 2. Fast-path query or progressive schema discovery
ontopulse resolve "当前核心指标表现如何？" --compact
ontopulse schema discover`,
    claude: `{
  "mcpServers": {
    "onto-pulse-${namespaceSlug}": {
      "type": "http",
      "url": "${origin}/api/v1/namespaces/${namespaceSlug}/mcp",
      "headers": {
        "X-Grant-Key": "${keyPlaceholder}"
      }
    }
  }
}`,
    cursor: `{
  "mcpServers": {
    "onto-pulse": {
      "url": "${origin}/api/v1/namespaces/${namespaceSlug}/mcp",
      "headers": {
        "X-Grant-Key": "${keyPlaceholder}"
      }
    }
  }
}`,
    mcp: `curl -X POST "${origin}/api/v1/namespaces/${namespaceSlug}/mcp" \\
  -H "Content-Type: application/json" \\
  -H "X-Grant-Key: ${keyPlaceholder}" \\
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'`,
    rest: `curl -X POST "${origin}/api/v1/namespaces/${namespaceSlug}/retrieve/ask" \\
  -H "Content-Type: application/json" \\
  -H "X-Grant-Key: ${keyPlaceholder}" \\
  -d '{"question":"查询核心指标与异常记录"}'`,
  };

  const roleLabel = (r: string) => {
    switch (r) {
      case "admin":
        return tr("管理员", "Admin");
      case "data_engineer":
        return tr("数据工程师", "Data Engineer");
      case "steward":
        return tr("业务治理员", "Steward");
      default:
        return tr("业务消费 / Agent", "Consumer / Agent");
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container">
        <div className="page-head">
          <div>
            <h1 className="page-title">{tr("访问凭证与 Agent 接入", "Access Credentials & Agent Serving")}</h1>
            <p className="page-sub">
              {tr(
                "统一管理当前空间的 API / MCP / CLI 访问密钥、表与行级权限、自动 PII 脱敏，以及一键复制多端接入配置。",
                "Unified API / MCP / CLI credentials, table & row-level scopes, automatic PII redaction, and ready-to-paste client configs.",
              )}
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn" onClick={() => setOidcOpen((v) => !v)}>
              <Users size={14} /> {tr("OIDC 组织映射", "OIDC Group Mappings")}
            </button>
            <button type="button" className="btn btn-primary" onClick={() => setDrawerOpen(true)}>
              <Plus size={14} /> {tr("签发新凭证", "Issue Credential")}
            </button>
          </div>
        </div>

        {/* One-time newly created key banner */}
        {createdKey && (
          <div
            className="panel"
            style={{
              padding: "14px 16px",
              marginBottom: 16,
              borderColor: "var(--sem-positive)",
              background: "rgba(5,150,105,0.06)",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
              <div>
                <div style={{ fontWeight: 600, fontSize: 13.5, color: "var(--sem-positive)" }}>
                  {tr(`已签发密钥「${createdKey.name}」— 请立即复制保存（仅展示一次）`, `Issued "${createdKey.name}" — copy now (shown once)`)}
                </div>
                <div className="mono" style={{ fontSize: 12.5, marginTop: 6, wordBreak: "break-all" }}>
                  {createdKey.key}
                </div>
              </div>
              <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => copyText("new-key", createdKey.key)}>
                  {copiedId === "new-key" ? <Check size={13} /> : <Copy size={13} />}
                  {copiedId === "new-key" ? tr("已复制", "Copied") : tr("复制密钥", "Copy Key")}
                </button>
                <button type="button" className="btn btn-icon btn-sm" onClick={() => setCreatedKey(null)}>
                  <X size={13} />
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Section 1: Unified Credentials Table */}
        <div className="panel" style={{ marginBottom: 18, overflow: "hidden" }}>
          <div style={{ padding: "12px 16px", borderBottom: "1px solid var(--border-subtle)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600, fontSize: 13.5 }}>
              <KeyRound size={15} color="var(--ink-muted)" />
              {tr("已签发访问凭证", "Issued Credentials")}
              <span className="tag tabular">{grants.length}</span>
            </div>
            <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              {tr("所有凭证均自动继承 PII 脱敏与只读 SQL 防火墙", "All keys inherit PII redaction & read-only SQL firewall")}
            </span>
          </div>

          {loading ? (
            <div style={{ padding: 18, display: "grid", gap: 10 }}>
              <div className="skeleton" style={{ height: 28 }} />
              <div className="skeleton" style={{ height: 28 }} />
            </div>
          ) : grants.length === 0 ? (
            <div style={{ padding: 32, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
              {tr("尚未签发任何空间凭证。点击右上角「签发新凭证」创建受控密钥。", "No credentials issued yet. Click Issue Credential above.")}
            </div>
          ) : (
            <table className="table-clean">
              <thead>
                <tr>
                  <th>{tr("名称", "Name")}</th>
                  <th style={{ width: 130 }}>{tr("角色", "Role")}</th>
                  <th>{tr("数据范围 & 安全护栏", "Data Scope & Guardrails")}</th>
                  <th style={{ width: 110, textAlign: "right" }}>{tr("操作", "Action")}</th>
                </tr>
              </thead>
              <tbody>
                {grants.map((g) => {
                  const id = String(g.id || "");
                  const role = String(g.role || "consumer");
                  const tables = Array.isArray(g.table_allowlist) ? (g.table_allowlist as string[]) : [];
                  const rowFilters = (g.row_filters && typeof g.row_filters === "object" ? g.row_filters : {}) as Record<string, unknown>;
                  const rowKeys = Object.keys(rowFilters);
                  return (
                    <tr key={id}>
                      <td style={{ fontWeight: 500 }}>
                        <div>{String(g.name || "unnamed")}</div>
                        <div className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                          {String(g.key_prefix || id.slice(0, 8))}…
                        </div>
                      </td>
                      <td>
                        <span className={`tag ${role === "admin" ? "tag-accent" : ""}`}>{roleLabel(role)}</span>
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                          {tables.length > 0 ? (
                            <span className="tag mono">
                              {tr(`限表: ${tables.join(", ")}`, `Tables: ${tables.join(", ")}`)}
                            </span>
                          ) : (
                            <span className="tag">{tr("空间全部已发布表", "All published tables")}</span>
                          )}
                          {rowKeys.length > 0 && (
                            <span className="tag tag-warning">
                              {tr(`行级过滤 (${rowKeys.length} 表)`, `Row RLS (${rowKeys.length} tbl)`)}
                            </span>
                          )}
                          {g.auto_deny_pii !== false && (
                            <span className="tag tag-positive">
                              <Shield size={10} /> {tr("自动脱敏 PII", "Auto PII Redact")}
                            </span>
                          )}
                          {Boolean(g.mcp_actions) && (
                            <span className="tag tag-accent">{tr("允许提写动作", "MCP Actions")}</span>
                          )}
                        </div>
                      </td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          style={{ color: "var(--sem-negative)" }}
                          onClick={() => void handleRevoke(g)}
                        >
                          <Trash2 size={12} /> {tr("吊销", "Revoke")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        {/* Section 2: 5-Client Integration Snippets + Live MCP Verification */}
        <div className="panel" style={{ padding: 16, marginBottom: 18 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600, fontSize: 13.5 }}>
              <Terminal size={15} color="var(--ink-muted)" />
              {tr("一键接入配置（CLI / Claude / Cursor / MCP / REST）", "Quick Client Integration")}
            </div>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <button type="button" className="btn btn-sm" disabled={testingMcp} onClick={() => void handleTestMcp()}>
                {testingMcp ? <Loader2 size={12} className="spin" /> : <Play size={12} />}
                {tr("在线测试 MCP 工具", "Test MCP Tools")}
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => copyText(`snip-${snippetTab}`, snippets[snippetTab])}
              >
                {copiedId === `snip-${snippetTab}` ? <Check size={12} /> : <Copy size={12} />}
                {tr("复制代码", "Copy")}
              </button>
            </div>
          </div>

          <div className="segmented-control" style={{ marginBottom: 10 }}>
            {(
              [
                ["cli", "CLI + Skill"],
                ["claude", "Claude Code"],
                ["cursor", "Cursor / IDE"],
                ["mcp", "MCP JSON-RPC"],
                ["rest", "REST API"],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                className={`seg-btn ${snippetTab === k ? "active" : ""}`}
                onClick={() => setSnippetTab(k)}
              >
                {label}
              </button>
            ))}
          </div>

          <pre className="code-block" style={{ fontSize: 12, whiteSpace: "pre-wrap", margin: 0 }}>
            {snippets[snippetTab]}
          </pre>

          {mcpTools.length > 0 && (
            <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-subtle)" }}>
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-muted)", marginBottom: 6 }}>
                {tr(`MCP 实时暴露工具（${mcpTools.length}）`, `Live Exposed MCP Tools (${mcpTools.length})`)}
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {mcpTools.map((t) => (
                  <span key={t.name} className="tag mono" title={t.description}>
                    {t.name}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Section 3: Collapsible Dynamic OIDC Group Mappings (DB-backed) */}
        {oidcOpen && (
          <div className="panel" style={{ padding: 16 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
              <div>
                <div style={{ fontWeight: 600, fontSize: 13.5 }}>
                  {tr("企业 OIDC 组织 / 组映射（数据库持久化）", "Enterprise OIDC Group Mappings (Persisted)")}
                </div>
                <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                  {tr(
                    "无需重启服务，动态将 IdP 的 groups/roles claim 映射到工作空间与角色（覆盖 .env 静态映射的回退项）。",
                    "Dynamically map IdP groups/roles claims to workspaces and roles without restarting services.",
                  )}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  setOidcMappings((prev) => [
                    ...prev,
                    { group: "", workspace_slug: namespaceSlug, role: "consumer" },
                  ])
                }
              >
                <Plus size={12} /> {tr("添加映射", "Add Rule")}
              </button>
            </div>

            {oidcMappings.length === 0 ? (
              <div style={{ fontSize: 12.5, color: "var(--ink-muted)", padding: "8px 0" }}>
                {tr("暂无动态映射规则，点击右上角添加。", "No dynamic mappings configured yet.")}
              </div>
            ) : (
              <div style={{ display: "grid", gap: 8, marginBottom: 12 }}>
                {oidcMappings.map((m, idx) => (
                  <div key={idx} style={{ display: "grid", gridTemplateColumns: "1fr 1fr 150px 36px", gap: 8 }}>
                    <input
                      className="input mono"
                      placeholder="idp-group-name"
                      value={m.group}
                      onChange={(e) => {
                        const next = [...oidcMappings];
                        next[idx] = { ...m, group: e.target.value };
                        setOidcMappings(next);
                      }}
                    />
                    <input
                      className="input mono"
                      placeholder={namespaceSlug}
                      value={m.workspace_slug}
                      onChange={(e) => {
                        const next = [...oidcMappings];
                        next[idx] = { ...m, workspace_slug: e.target.value };
                        setOidcMappings(next);
                      }}
                    />
                    <select
                      className="input"
                      value={m.role}
                      onChange={(e) => {
                        const next = [...oidcMappings];
                        next[idx] = { ...m, role: e.target.value as OidcGroupMappingRule["role"] };
                        setOidcMappings(next);
                      }}
                    >
                      <option value="consumer">consumer</option>
                      <option value="steward">steward</option>
                      <option value="data_engineer">data_engineer</option>
                      <option value="admin">admin</option>
                    </select>
                    <button
                      type="button"
                      className="btn btn-icon btn-ghost"
                      onClick={() => setOidcMappings((prev) => prev.filter((_, i) => i !== idx))}
                    >
                      <Trash2 size={14} color="var(--sem-negative)" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button type="button" className="btn btn-primary btn-sm" disabled={savingOidc} onClick={() => void handleSaveOidc()}>
                {savingOidc ? <Loader2 size={12} className="spin" /> : <Check size={12} />}
                {tr("保存映射规则", "Save Mappings")}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Right Slide-Over Drawer: Issue New Credential */}
      {drawerOpen && (
        <div className="drawer-backdrop" onClick={() => setDrawerOpen(false)}>
          <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h2 style={{ margin: 0, fontSize: 16 }}>{tr("签发受控访问凭证", "Issue Scoped Credential")}</h2>
              <button type="button" className="btn btn-icon btn-ghost" onClick={() => setDrawerOpen(false)}>
                <X size={16} />
              </button>
            </div>
            <form onSubmit={handleCreateGrant} style={{ flex: 1, overflowY: "auto", padding: 18, display: "grid", gap: 14, alignContent: "start" }}>
              <div>
                <label className="form-label">{tr("凭证名称（标识调用方或成员）", "Credential Name")}</label>
                <input
                  className="input"
                  required
                  placeholder={tr("例如：财务分析 Agent / 张三", "e.g. Finance Agent / Alice")}
                  value={grantName}
                  onChange={(e) => setGrantName(e.target.value)}
                />
              </div>

              <div>
                <label className="form-label">{tr("权限角色", "Role")}</label>
                <select className="input" value={grantRole} onChange={(e) => setGrantRole(e.target.value)}>
                  <option value="consumer">{tr("业务消费 / Agent（只读查询与提单）", "Consumer / Agent (Read & Propose)")}</option>
                  <option value="steward">{tr("业务治理员（评审与审批）", "Business Steward (Review & Approve)")}</option>
                  <option value="data_engineer">{tr("数据工程师（数据源与建模）", "Data Engineer (Sources & Modeling)")}</option>
                  <option value="admin">{tr("空间管理员（全权限）", "Workspace Admin (Full Access)")}</option>
                </select>
              </div>

              {tableOptions.length > 0 && (
                <div>
                  <label className="form-label">
                    {tr("表级访问白名单（不勾选表示允许空间全部已发布表）", "Table Allowlist (leave unchecked for all published tables)")}
                  </label>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {tableOptions.map((opt) => {
                      const checked = selectedTables.includes(opt.table);
                      return (
                        <label
                          key={opt.table}
                          className="tag"
                          style={{
                            cursor: "pointer",
                            background: checked ? "rgba(37,99,235,0.12)" : "var(--bg-surface)",
                            borderColor: checked ? "var(--accent)" : "var(--border-subtle)",
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            style={{ marginRight: 4 }}
                            onChange={(e) =>
                              setSelectedTables((prev) =>
                                e.target.checked ? [...prev, opt.table] : prev.filter((x) => x !== opt.table),
                              )
                            }
                          />
                          <span className="mono">{opt.label}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="panel" style={{ padding: 12, display: "grid", gap: 8, background: "var(--bg-muted)" }}>
                <div style={{ fontSize: 12, fontWeight: 600 }}>
                  {tr("行级数据隔离（可选，如仅限特定大区/门店）", "Row-Level Security (Optional)")}
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <select className="input" value={rowTable} onChange={(e) => { setRowTable(e.target.value); setRowField(""); }}>
                    <option value="">{tr("选择表…", "Select table…")}</option>
                    {tableOptions.map((t) => (
                      <option key={t.table} value={t.table}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                  <select className="input" value={rowField} onChange={(e) => setRowField(e.target.value)} disabled={!rowTable}>
                    <option value="">{tr("选择字段…", "Select field…")}</option>
                    {(activeRowTableEntry?.fields || []).map((f) => (
                      <option key={f} value={f}>
                        {f}
                      </option>
                    ))}
                  </select>
                </div>
                <input
                  className="input"
                  placeholder={tr("允许的值，逗号分隔（如：east, north）", "Allowed values, comma-separated (e.g. east, north)")}
                  value={rowValues}
                  onChange={(e) => setRowValues(e.target.value)}
                />
              </div>

              <div style={{ display: "grid", gap: 8 }}>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
                  <input type="checkbox" checked={autoDenyPii} onChange={(e) => setAutoDenyPii(e.target.checked)} />
                  {tr("自动脱敏所有 PII 敏感字段（推荐开启）", "Automatically redact all PII fields (recommended)")}
                </label>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}>
                  <input type="checkbox" checked={mcpActions} onChange={(e) => setMcpActions(e.target.checked)} />
                  {tr("允许通过 MCP 发起受控写动作申请", "Allow proposing governed write actions via MCP")}
                </label>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
                <button type="button" className="btn" onClick={() => setDrawerOpen(false)}>
                  {tr("取消", "Cancel")}
                </button>
                <button type="submit" className="btn btn-primary" disabled={creating}>
                  {creating ? <Loader2 size={14} className="spin" /> : <KeyRound size={14} />}
                  {tr("生成并签发密钥", "Issue Key")}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
