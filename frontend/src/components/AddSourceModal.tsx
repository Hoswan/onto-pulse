import { useState } from "react";
import { AlertCircle, Bot, Check, CheckCircle2, PlugZap, Plus, Trash2, Upload, X } from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { DataSource } from "../types";

interface Props {
  namespaceSlug: string;
  onClose: () => void;
  onCreated: (mine: boolean) => Promise<void>;
}

interface DeclarativeEndpointRow {
  name: string;
  method: "GET" | "POST" | "PUT" | "DELETE";
  path: string;
  read_only: boolean;
  required_inputs: string;
  items_path: string;
}

const emptyEndpoint = (): DeclarativeEndpointRow => ({
  name: "", method: "GET", path: "", read_only: true, required_inputs: "", items_path: "",
});

function parseDsnUri(raw: string): {
  host?: string;
  port?: string;
  database?: string;
  username?: string;
  password?: string;
} | null {
  const s = raw.trim();
  if (!s.includes("://")) return null;
  try {
    const normalized = s.replace(/^[a-zA-Z0-9+_-]+:\/\//, "http://");
    const u = new URL(normalized);
    return {
      host: u.hostname || undefined,
      port: u.port || undefined,
      database: u.pathname.replace(/^\//, "") || undefined,
      username: u.username ? decodeURIComponent(u.username) : undefined,
      password: u.password ? decodeURIComponent(u.password) : undefined,
    };
  } catch {
    return null;
  }
}

function parseCurlCommand(raw: string): {
  baseUrl?: string;
  path?: string;
  method?: "GET" | "POST" | "PUT" | "DELETE";
  bearerToken?: string;
  requiredInputs?: string[];
  suggestedName?: string;
} | null {
  const s = raw.trim();
  if (!s) return null;
  const urlMatch = s.match(/https?:\/\/[^\s'"]+/i);
  if (!urlMatch) return null;
  try {
    const u = new URL(urlMatch[0]);
    const methodMatch = s.match(/(?:-X|--request)\s+['"]?(GET|POST|PUT|DELETE|PATCH)['"]?/i);
    const hasData = /(?:^|\s)(?:-d|--data|--data-raw|--data-binary)\s+/.test(s);
    const rawMethod = (methodMatch ? methodMatch[1] : hasData ? "POST" : "GET").toUpperCase();
    const method = (["GET", "POST", "PUT", "DELETE"].includes(rawMethod) ? rawMethod : "POST") as
      | "GET"
      | "POST"
      | "PUT"
      | "DELETE";
    const authMatch = s.match(/Authorization:\s*Bearer\s+([^\s'"]+)/i);
    const reqInputs: string[] = [];
    u.searchParams.forEach((_v, k) => {
      if (!reqInputs.includes(k)) reqInputs.push(k);
    });
    const bodyMatch = s.match(/(?:-d|--data|--data-raw)\s+['"](\{[\s\S]*?\})['"]/);
    if (bodyMatch) {
      try {
        const obj = JSON.parse(bodyMatch[1]);
        if (obj && typeof obj === "object") {
          for (const k of Object.keys(obj)) {
            if (!reqInputs.includes(k)) reqInputs.push(k);
          }
        }
      } catch {
        // Ignore non-JSON body
      }
    }
    const segs = u.pathname.split("/").filter(Boolean);
    const suggestedName = segs.slice(-2).join("_").replace(/[^A-Za-z0-9_]/g, "_") || "custom_endpoint";
    return {
      baseUrl: `${u.protocol}//${u.host}`,
      path: u.pathname || "/",
      method,
      bearerToken: authMatch?.[1],
      requiredInputs: reqInputs,
      suggestedName,
    };
  } catch {
    return null;
  }
}

const SOURCE_KINDS: Array<{
  kind: DataSource["kind"];
  labelZh: string;
  labelEn: string;
  hintZh: string;
  hintEn: string;
}> = [
  {
    kind: "postgres",
    labelZh: "PostgreSQL",
    labelEn: "PostgreSQL",
    hintZh: "只读 Schema 采集与联邦直连查询",
    hintEn: "Read-only schema introspection & federated query",
  },
  {
    kind: "hive",
    labelZh: "Hive",
    labelEn: "Hive",
    hintZh: "PyHive 只读连接",
    hintEn: "PyHive read-only connection",
  },
  {
    kind: "starrocks",
    labelZh: "StarRocks",
    labelEn: "StarRocks",
    hintZh: "MySQL 兼容协议",
    hintEn: "MySQL-compatible protocol",
  },
  {
    kind: "snowflake",
    labelZh: "Snowflake",
    labelEn: "Snowflake",
    hintZh: "SQLAlchemy 只读连接",
    hintEn: "SQLAlchemy read-only connection",
  },
  {
    kind: "clickhouse",
    labelZh: "ClickHouse",
    labelEn: "ClickHouse",
    hintZh: "SQLAlchemy 只读连接",
    hintEn: "SQLAlchemy read-only connection",
  },
  {
    kind: "sap_odata",
    labelZh: "SAP OData",
    labelEn: "SAP OData",
    hintZh: "通过 OpenAPI 描述读取 OData v4 集合",
    hintEn: "Read OData v4 collections via OpenAPI spec",
  },
  {
    kind: "mysql",
    labelZh: "MySQL / MariaDB",
    labelEn: "MySQL / MariaDB",
    hintZh: "只读 Schema 采集与联邦直连查询",
    hintEn: "Read-only schema introspection & federated query",
  },
  {
    kind: "duckdb",
    labelZh: "DuckDB / Parquet / CSV",
    labelEn: "DuckDB / Parquet / CSV",
    hintZh: "直接读取湖仓文件或本地库",
    hintEn: "Read lakehouse files or local databases directly",
  },
  {
    kind: "sqlite",
    labelZh: "SQLite",
    labelEn: "SQLite",
    hintZh: "本地 SQLite 文件",
    hintEn: "Local SQLite file",
  },
  {
    kind: "codebase",
    labelZh: "代码库 (Git / 本地)",
    labelEn: "Codebase (Git / Local)",
    hintZh: "AST 与 SQLGlot 挖掘 ORM、枚举和血缘",
    hintEn: "AST & SQLGlot mining for ORMs, enums & lineage",
  },
  {
    kind: "documents",
    labelZh: "业务文档 (上传 / 目录)",
    labelEn: "Business Docs (Upload / Dir)",
    hintZh: "支持 PDF、DOCX、Markdown、TXT",
    hintEn: "Supports PDF, DOCX, Markdown, TXT",
  },
  {
    kind: "rest_api",
    labelZh: "REST / OpenAPI 服务",
    labelEn: "REST / OpenAPI Service",
    hintZh: "契约解析与运行时联邦查询/动作发现",
    hintEn: "Contract parsing, federated queries & action discovery",
  },
  {
    kind: "mcp_server",
    labelZh: "外部 MCP Server",
    labelEn: "External MCP Server",
    hintZh: "发现上游工具并联邦转发只读/受控调用",
    hintEn: "Discover upstream tools & forward governed calls",
  },
];

export function AddSourceModal({ namespaceSlug, onClose, onCreated }: Props) {
  const { tr, lang } = useI18n();
  const [minimal, setMinimal] = useState(false);
  const [kind, setKind] = useState<DataSource["kind"]>("postgres");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  const [dsnInput, setDsnInput] = useState("");
  const [host, setHost] = useState("host.docker.internal");
  const [port, setPort] = useState("5432");
  const [database, setDatabase] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  const [pathVal, setPathVal] = useState("");
  const [codeMode, setCodeMode] = useState<"git" | "local">("git");
  const [gitUrl, setGitUrl] = useState("");
  const [gitBranch, setGitBranch] = useState("");
  const [gitToken, setGitToken] = useState("");

  const [docMode, setDocMode] = useState<"upload" | "local">("upload");
  const [uploadFiles, setUploadFiles] = useState<FileList | null>(null);

  const [baseUrl, setBaseUrl] = useState("");
  const [openapiUrl, setOpenapiUrl] = useState("");
  const [restMode, setRestMode] = useState<"openapi" | "declarative">("openapi");
  const [healthPath, setHealthPath] = useState("");
  const [curlSnippet, setCurlSnippet] = useState("");
  const [copiedAgentTip, setCopiedAgentTip] = useState(false);
  const [endpointRows, setEndpointRows] = useState(() => [emptyEndpoint()]);
  const [endpointsJsonOverride, setEndpointsJsonOverride] = useState("");
  const [pageItems, setPageItems] = useState("");
  const [pageNext, setPageNext] = useState("");
  const [pageParam, setPageParam] = useState("");

  const [mcpEndpoint, setMcpEndpoint] = useState("");
  const [bearerToken, setBearerToken] = useState("");

  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const [url, setUrl] = useState("");
  const [advanced, setAdvanced] = useState("");
  const warehouse = ["snowflake", "starrocks", "hive", "clickhouse"].includes(kind);

  const buildDeclarativeEndpoints = () => {
    const required = tr("请填写至少一个端点的名称和路径。", "Provide a name and path for at least one endpoint.");
    if (endpointsJsonOverride.trim()) {
      const parsed = JSON.parse(endpointsJsonOverride);
      if (!Array.isArray(parsed) || !parsed.length) throw new Error(required);
      return parsed;
    }
    const rows = endpointRows.filter((r) => r.name.trim() || r.path.trim() || r.required_inputs.trim());
    if (!rows.length || rows.some((r) => !r.name.trim() || !r.path.trim())) throw new Error(required);
    return rows.map((r) => {
      const reqFields = r.required_inputs
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      return {
        name: r.name.trim(),
        method: r.method,
        path: r.path.trim().startsWith("/") ? r.path.trim() : `/${r.path.trim()}`,
        read_only: r.read_only,
        items_path: r.items_path.trim() || undefined,
        query_contract: reqFields.length ? { required_inputs: reqFields } : undefined,
      };
    });
  };

  const buildConfig = (): Record<string, unknown> => {
    if (warehouse) return { url };
    if (kind === "postgres" || kind === "mysql") {
      return {
        host,
        port: Number(port) || (kind === "postgres" ? 5432 : 3306),
        database,
        username,
        password,
      };
    }
    if (kind === "duckdb" || kind === "sqlite") {
      return { path: pathVal };
    }
    if (kind === "codebase") {
      return codeMode === "git"
        ? {
            git_url: gitUrl,
            branch: gitBranch || undefined,
            token: gitToken || undefined,
            name: name || undefined,
          }
        : { path: pathVal, name: name || undefined };
    }
    if (kind === "documents") {
      return { path: pathVal };
    }
    const paginationCfg =
      pageItems.trim() || pageNext.trim() || pageParam.trim()
        ? {
            pagination: {
              items: pageItems.trim() || "items",
              next: pageNext.trim() || "next_token",
              param: pageParam.trim() || "cursor",
            },
          }
        : {};
    if (kind === "rest_api" || kind === "sap_odata") {
      const baseCfg: Record<string, unknown> = {
        ...paginationCfg,
        ...(advanced.trim() ? JSON.parse(advanced) : {}),
        base_url: baseUrl,
        bearer_token: bearerToken || undefined,
        name: name || undefined,
      };
      if (kind === "rest_api" && restMode === "declarative") {
        baseCfg.endpoints = buildDeclarativeEndpoints();
        if (healthPath.trim()) baseCfg.health_path = healthPath.trim();
      } else {
        baseCfg.openapi_url = openapiUrl || undefined;
      }
      return baseCfg;
    }
    return {
      ...paginationCfg,
      ...(advanced.trim() ? JSON.parse(advanced) : {}),
      endpoint_url: mcpEndpoint,
      bearer_token: bearerToken || undefined,
      name: name || undefined,
    };
  };

  const handleTest = async () => {
    setBusy(true);
    setTestResult(null);
    try {
      const res = await api.testSourceConfig(namespaceSlug, { kind, config: buildConfig() });
      setTestResult({ ok: res.ok, message: res.message });
    } catch (e) {
      setTestResult({ ok: false, message: String(e) });
    } finally {
      setBusy(false);
    }
  };

  const [mine, setMine] = useState(true);
  const [stage, setStage] = useState("");
  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setStage(tr("正在接入数据", "Connecting source"));
    setBusy(true);
    try {
      if (kind === "documents" && docMode === "upload") {
        if (!uploadFiles || uploadFiles.length === 0) {
          setTestResult({
            ok: false,
            message: tr(
              "请至少选择一个 PDF、DOCX、MD 或 TXT 文件。",
              "Please select at least one PDF, DOCX, MD, or TXT file.",
            ),
          });
          setBusy(false);
          return;
        }
        await api.uploadDocs(namespaceSlug, name.trim(), description, uploadFiles);
      } else {
        const created = await api.createSource(namespaceSlug, {
          name: name.trim(),
          kind,
          description,
          config: buildConfig(),
          scope_filter: minimal ? { profile_values: "none", index_content: false } : {},
        });
        setStage(tr("正在扫描结构", "Scanning schema"));
        await api.scanSource(namespaceSlug, created.id);
      }
      setStage(mine ? tr("正在挖掘本体", "Mining ontology") : tr("正在更新", "Updating"));
      await onCreated(mine);
      onClose();
    } catch (err) {
      setTestResult({ ok: false, message: String(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal-panel" onSubmit={handleSave} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h2 style={{ fontSize: 16 }}>{tr("添加数据源", "Add Data Source")}</h2>
            <p className="card-desc">
              {tr(
                "业务记录按需读取。默认保存结构、统计、部分枚举值及文档与代码索引。",
                "Business records are queried on demand. By default, schema, statistics, sample enums, and document/code indexes are stored.",
              )}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            onClick={onClose}
            aria-label={tr("关闭", "Close")}
          >
            <X size={16} strokeWidth={1.5} />
          </button>
        </div>

        <div className="modal-body">
          <div className="kind-grid">
            {SOURCE_KINDS.map((sk) => (
              <button
                key={sk.kind}
                type="button"
                className={`kind-option ${kind === sk.kind ? "active" : ""}`}
                onClick={() => {
                  setAdvanced("");
                  setUrl("");
                  setKind(sk.kind);
                  setPort(sk.kind === "mysql" ? "3306" : "5432");
                  setTestResult(null);
                }}
              >
                <div className="kind-option-title">{tr(sk.labelZh, sk.labelEn)}</div>
                <div className="kind-option-hint">{tr(sk.hintZh, sk.hintEn)}</div>
              </button>
            ))}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div className="field">
              <label className="field-label">{tr("数据源名称", "Source Name")}</label>
              <input
                className="input"
                required
                placeholder={tr("例如 main-db", "e.g. main-db")}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div className="field">
              <label className="field-label">{tr("业务说明", "Description")}</label>
              <input
                className="input"
                placeholder={tr("例如 业务数据库", "e.g. Business database")}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </div>

          {warehouse && (
            <label className="field">
              {tr("只读 SQLAlchemy 连接地址", "Read-only SQLAlchemy Connection URL")}
              <input
                required
                type="password"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder={
                  kind === "starrocks"
                    ? "mysql+pymysql://…"
                    : kind === "clickhouse"
                      ? "clickhousedb://…"
                      : kind + "://…"
                }
              />
              <small>
                {tr(
                  "请先在服务端安装相应方言驱动。",
                  "Ensure the corresponding dialect driver is installed on the server.",
                )}
              </small>
            </label>
          )}
          {["rest_api", "sap_odata", "mcp_server"].includes(kind) && (
            <details className="action-v2-advanced">
              <summary>{tr("分页与高级连接选项（可选）", "Pagination & Advanced Connection Options (optional)")}</summary>
              <div style={{ display: "grid", gap: 10, marginTop: 10 }}>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
                  <div className="field">
                    <label className="field-label">{tr("列表字段 (items)", "Items Field")}</label>
                    <input
                      className="input mono"
                      placeholder="items"
                      value={pageItems}
                      onChange={(e) => setPageItems(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">{tr("下一页游标字段", "Next Cursor Field")}</label>
                    <input
                      className="input mono"
                      placeholder="next_token"
                      value={pageNext}
                      onChange={(e) => setPageNext(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">{tr("游标参数名", "Cursor Param")}</label>
                    <input
                      className="input mono"
                      placeholder="cursor"
                      value={pageParam}
                      onChange={(e) => setPageParam(e.target.value)}
                    />
                  </div>
                </div>
                <details>
                  <summary style={{ fontSize: 12, color: "var(--ink-muted)", cursor: "pointer" }}>
                    {tr("OAuth 2.0 / TLS 证书原始 JSON（仅高级场景）", "Raw OAuth 2.0 / TLS JSON (advanced)")}
                  </summary>
                  <textarea
                    className="textarea mono"
                    rows={5}
                    style={{ marginTop: 6, minHeight: 120 }}
                    aria-label={tr("连接选项", "Connection Options")}
                    value={advanced}
                    onChange={(e) => setAdvanced(e.target.value)}
                    placeholder={'{"oauth2":{"token_url":"...","client_id":"..."}}'}
                  />
                </details>
              </div>
            </details>
          )}
          {(kind === "postgres" || kind === "mysql") && (
            <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 12 }}>
              <div className="field" style={{ gridColumn: "1 / -1" }}>
                <label className="field-label">
                  {tr(
                    "粘贴连接串自动填充（可选，省去逐格输入）",
                    "Paste Connection URI to Auto-Fill (optional)",
                  )}
                </label>
                <input
                  className="input mono"
                  placeholder={
                    kind === "postgres"
                      ? "postgresql://readonly:pass@db.internal:5432/database"
                      : "mysql://readonly:pass@db.internal:3306/database"
                  }
                  value={dsnInput}
                  onChange={(e) => {
                    const val = e.target.value;
                    setDsnInput(val);
                    const parsed = parseDsnUri(val);
                    if (parsed) {
                      if (parsed.host) setHost(parsed.host);
                      if (parsed.port) setPort(parsed.port);
                      if (parsed.database) {
                        setDatabase(parsed.database);
                        if (!name.trim()) setName(`${parsed.database}-${kind}`);
                      }
                      if (parsed.username) setUsername(parsed.username);
                      if (parsed.password) setPassword(parsed.password);
                    }
                  }}
                />
              </div>
              <div className="field">
                <label className="field-label">{tr("主机地址 (Host)", "Host")}</label>
                <input className="input" value={host} onChange={(e) => setHost(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">{tr("端口 (Port)", "Port")}</label>
                <input className="input tabular" value={port} onChange={(e) => setPort(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">{tr("数据库名 (Database)", "Database")}</label>
                <input className="input" value={database} onChange={(e) => setDatabase(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">{tr("用户名 (Username)", "Username")}</label>
                <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} />
              </div>
              <div className="field" style={{ gridColumn: "1 / -1" }}>
                <label className="field-label">
                  {tr(
                    "密码（Fernet 加密落盘，建议使用只读账号）",
                    "Password (Fernet-encrypted at rest; read-only account recommended)",
                  )}
                </label>
                <input
                  type="password"
                  className="input"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
            </div>
          )}

          {(kind === "duckdb" || kind === "sqlite") && (
            <div className="field">
              <label className="field-label">
                {tr("文件路径或 Parquet / CSV 目录", "File Path or Parquet / CSV Directory")}
              </label>
              <input
                className="input mono"
                placeholder="/workspace/lake"
                value={pathVal}
                onChange={(e) => setPathVal(e.target.value)}
              />
            </div>
          )}

          {kind === "codebase" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="segmented" style={{ alignSelf: "flex-start" }}>
                <button
                  type="button"
                  className={`segmented-btn ${codeMode === "git" ? "active" : ""}`}
                  onClick={() => setCodeMode("git")}
                >
                  {tr("Git URL 浅克隆", "Git URL Shallow Clone")}
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${codeMode === "local" ? "active" : ""}`}
                  onClick={() => setCodeMode("local")}
                >
                  {tr("容器或本地路径", "Container / Local Path")}
                </button>
              </div>
              {codeMode === "git" ? (
                <div style={{ display: "grid", gap: 12 }}>
                  <div className="field">
                    <label className="field-label">{tr("Git 仓库地址", "Git Repository URL")}</label>
                    <input
                      className="input mono"
                      placeholder="https://git.example.com/team/repository.git"
                      value={gitUrl}
                      onChange={(e) => setGitUrl(e.target.value)}
                    />
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">{tr("分支（可选）", "Branch (optional)")}</label>
                      <input
                        className="input"
                        placeholder="main"
                        value={gitBranch}
                        onChange={(e) => setGitBranch(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">
                        {tr("访问令牌（私有库可选）", "Access Token (optional for private repos)")}
                      </label>
                      <input
                        type="password"
                        className="input"
                        placeholder={tr("不持久化到 .git/config", "Not persisted to .git/config")}
                        value={gitToken}
                        onChange={(e) => setGitToken(e.target.value)}
                      />
                    </div>
                  </div>
                </div>
              ) : (
                <div className="field">
                  <label className="field-label">{tr("代码目录路径", "Code Directory Path")}</label>
                  <input
                    className="input mono"
                    placeholder="/workspace/codebase"
                    value={pathVal}
                    onChange={(e) => setPathVal(e.target.value)}
                  />
                </div>
              )}
            </div>
          )}

          {kind === "documents" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="segmented" style={{ alignSelf: "flex-start" }}>
                <button
                  type="button"
                  className={`segmented-btn ${docMode === "upload" ? "active" : ""}`}
                  onClick={() => setDocMode("upload")}
                >
                  <Upload size={14} strokeWidth={1.5} /> {tr("直接上传文件", "Upload Files")}
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${docMode === "local" ? "active" : ""}`}
                  onClick={() => setDocMode("local")}
                >
                  {tr("容器或本地目录", "Container / Local Directory")}
                </button>
              </div>
              {docMode === "upload" ? (
                <div className="field">
                  <label className="field-label">
                    {tr("选择文档（支持多选）", "Select Documents (multiple allowed)")}
                  </label>
                  <input
                    type="file"
                    multiple
                    accept=".md,.markdown,.txt,.pdf,.docx"
                    onChange={(e) => setUploadFiles(e.target.files)}
                  />
                </div>
              ) : (
                <div className="field">
                  <label className="field-label">{tr("文档目录路径", "Document Directory Path")}</label>
                  <input
                    className="input mono"
                    placeholder="/workspace/docs"
                    value={pathVal}
                    onChange={(e) => setPathVal(e.target.value)}
                  />
                </div>
              )}
            </div>
          )}

          {(kind === "rest_api" || kind === "sap_odata") && (
            <div style={{ display: "grid", gap: 12 }}>
              {kind === "rest_api" && (
                <div className="segmented" style={{ alignSelf: "flex-start" }}>
                  <button
                    type="button"
                    className={`segmented-btn ${restMode === "openapi" ? "active" : ""}`}
                    onClick={() => setRestMode("openapi")}
                  >
                    {tr("OpenAPI 规范", "OpenAPI Spec")}
                  </button>
                  <button
                    type="button"
                    className={`segmented-btn ${restMode === "declarative" ? "active" : ""}`}
                    onClick={() => setRestMode("declarative")}
                  >
                    {tr(
                      "免 OpenAPI 声明式端点（GET / POST）",
                      "Declarative Endpoints without OpenAPI (GET / POST)",
                    )}
                  </button>
                </div>
              )}
              <div className="field">
                <label className="field-label">{tr("服务基础地址 (Base URL)", "Base URL")}</label>
                <input
                  className="input mono"
                  placeholder="https://api.example.com/api"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                />
              </div>
              {kind === "rest_api" && restMode === "declarative" ? (
                <div style={{ display: "grid", gap: 12 }}>
                  {/* Quick 1-paste cURL importer + Agent prompt */}
                  <div
                    style={{
                      padding: 12,
                      borderRadius: "var(--radius-md)",
                      border: "1px solid var(--border-hairline)",
                      background: "var(--bg-canvas)",
                      display: "grid",
                      gap: 8,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <span style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-primary)" }}>
                        {tr("方式 A：粘贴 cURL 自动识别接口与参数", "Option A: Paste cURL to Auto-Parse")}
                      </span>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          const prompt =
                            lang === "en"
                              ? `Inspect this service's router code and register its REST endpoints into onto-pulse workspace "${namespaceSlug}" via POST /api/v1/namespaces/${namespaceSlug}/sources (kind="rest_api", declarative endpoints), then run onto-mine.`
                              : `请读取当前服务的路由代码，自动将其内部 REST 接口以声明式配置注册到 onto-pulse 工作空间 "${namespaceSlug}"（kind="rest_api"），免去人工手写 JSON，然后运行 onto-mine。`;
                          void navigator.clipboard?.writeText(prompt);
                          setCopiedAgentTip(true);
                          window.setTimeout(() => setCopiedAgentTip(false), 1800);
                        }}
                      >
                        {copiedAgentTip ? <Check size={12} /> : <Bot size={12} />}
                        {copiedAgentTip
                          ? tr("已复制 Agent 注册提示词", "Copied Agent Prompt")
                          : tr("方式 B：复制提示词交给 Coding Agent 自动注册", "Option B: Copy Coding Agent Prompt")}
                      </button>
                    </div>
                    <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                      <input
                        className="input mono"
                        style={{ flex: 1, fontSize: 12 }}
                        placeholder={`curl -X POST https://api.example.com/records/search -d '{"id":"123"}'`}
                        value={curlSnippet}
                        onChange={(e) => setCurlSnippet(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn"
                        style={{ height: 36, whiteSpace: "nowrap" }}
                        disabled={!curlSnippet.trim()}
                        onClick={() => {
                          const parsed = parseCurlCommand(curlSnippet);
                          if (!parsed) {
                            setTestResult({
                              ok: false,
                              message: tr("未识别到有效的 URL，请粘贴完整 cURL 命令。", "No valid URL found in cURL command."),
                            });
                            return;
                          }
                          if (parsed.baseUrl) setBaseUrl(parsed.baseUrl);
                          if (parsed.bearerToken) setBearerToken(parsed.bearerToken);
                          const newRow: DeclarativeEndpointRow = {
                            name: parsed.suggestedName || "endpoint",
                            method: parsed.method || "POST",
                            path: parsed.path || "/",
                            read_only: parsed.method === "GET",
                            required_inputs: (parsed.requiredInputs || []).join(", "),
                            items_path: "",
                          };
                          setEndpointRows((prev) =>
                            prev.length === 1 && !prev[0].name && !prev[0].path && !prev[0].required_inputs
                              ? [newRow]
                              : [...prev, newRow],
                          );
                          setCurlSnippet("");
                          setTestResult({
                            ok: true,
                            message: tr(
                              `已自动解析 ${newRow.method} ${newRow.path}（${parsed.requiredInputs?.length || 0} 个参数）`,
                              `Parsed ${newRow.method} ${newRow.path} (${parsed.requiredInputs?.length || 0} params)`,
                            ),
                          });
                        }}
                      >
                        {tr("解析填入", "Parse")}
                      </button>
                    </div>
                  </div>

                  {/* Visual Endpoint Rows */}
                  <div style={{ display: "grid", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <label className="field-label" style={{ margin: 0 }}>
                        {tr(`端点列表（${endpointRows.length}）`, `Endpoints (${endpointRows.length})`)}
                      </label>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          setEndpointRows((prev) => [
                            ...prev,
                            emptyEndpoint(),
                          ])
                        }
                      >
                        <Plus size={12} /> {tr("添加端点", "Add Endpoint")}
                      </button>
                    </div>
                    {endpointRows.map((row, idx) => (
                      <div
                        key={idx}
                        style={{
                          display: "grid",
                          gridTemplateColumns: "82px 1.2fr 1.4fr 1.2fr auto auto",
                          gap: 6,
                          alignItems: "center",
                        }}
                      >
                        <select
                          className="input mono"
                          style={{ height: 32, fontSize: 12 }}
                          value={row.method}
                          onChange={(e) => {
                            const m = e.target.value as DeclarativeEndpointRow["method"];
                            setEndpointRows((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, method: m, read_only: m === "GET" } : r)),
                            );
                          }}
                        >
                          <option value="GET">GET</option>
                          <option value="POST">POST</option>
                          <option value="PUT">PUT</option>
                          <option value="DELETE">DELETE</option>
                        </select>
                        <input
                          className="input mono"
                          style={{ height: 32, fontSize: 12 }}
                          placeholder={tr("工具名称", "Name")}
                          value={row.name}
                          onChange={(e) =>
                            setEndpointRows((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, name: e.target.value } : r)),
                            )
                          }
                        />
                        <input
                          className="input mono"
                          style={{ height: 32, fontSize: 12 }}
                          placeholder="/records/search"
                          value={row.path}
                          onChange={(e) =>
                            setEndpointRows((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, path: e.target.value } : r)),
                            )
                          }
                        />
                        <input
                          className="input mono"
                          style={{ height: 32, fontSize: 12 }}
                          placeholder={tr("必填参数（逗号分隔）", "Required params")}
                          value={row.required_inputs}
                          onChange={(e) =>
                            setEndpointRows((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, required_inputs: e.target.value } : r)),
                            )
                          }
                        />
                        <label
                          style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 11.5, whiteSpace: "nowrap", color: "var(--ink-secondary)" }}
                          title={tr("取消勾选则作为可写候选暴露给「业务动作」", "Uncheck to expose as a write-action candidate")}
                        >
                          <input
                            type="checkbox"
                            checked={row.read_only}
                            onChange={(e) =>
                              setEndpointRows((prev) =>
                                prev.map((r, i) => (i === idx ? { ...r, read_only: e.target.checked } : r)),
                              )
                            }
                          />
                          {tr("只读", "RO")}
                        </label>
                        {endpointRows.length > 1 && (
                          <button
                            type="button"
                            className="btn btn-ghost btn-icon"
                            style={{ width: 28, height: 28 }}
                            onClick={() => setEndpointRows((prev) => prev.filter((_, i) => i !== idx))}
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>

                  {/* Collapsed Advanced Health Check + Raw JSON */}
                  <details className="action-v2-advanced">
                    <summary>{tr("高级端点选项（健康检查 / 原始 JSON 覆盖）", "Advanced Endpoint Options (Health Path / Raw JSON)")}</summary>
                    <div style={{ display: "grid", gap: 10, marginTop: 10 }}>
                      <div className="field">
                        <label className="field-label">
                          {tr("健康检查路径（可选，如 /health）", "Health Check Path (optional, e.g. /health)")}
                        </label>
                        <input
                          className="input mono"
                          placeholder="/health"
                          value={healthPath}
                          onChange={(e) => setHealthPath(e.target.value)}
                        />
                      </div>
                      <div className="field">
                        <label className="field-label">
                          {tr("自定义端点 JSON 覆盖（留空则使用上方可视化列表）", "Raw Endpoints JSON Override (leave blank to use visual list above)")}
                        </label>
                        <textarea
                          className="textarea mono"
                          rows={7}
                          style={{ minHeight: 160 }}
                          placeholder='[{"name":"list_records","method":"POST","path":"/records/search","read_only":true,"items_path":"data.items"}]'
                          value={endpointsJsonOverride}
                          onChange={(e) => setEndpointsJsonOverride(e.target.value)}
                        />
                      </div>
                    </div>
                  </details>
                </div>
              ) : (
                <div className="field">
                  <label className="field-label">
                    {tr(
                      "OpenAPI Spec 地址（默认 {base_url}/openapi.json）",
                      "OpenAPI Spec URL (default {base_url}/openapi.json)",
                    )}
                  </label>
                  <input
                    className="input mono"
                    placeholder="https://api.example.com/openapi.json"
                    value={openapiUrl}
                    onChange={(e) => setOpenapiUrl(e.target.value)}
                  />
                </div>
              )}
              <div className="field">
                <label className="field-label">{tr("Bearer Token（可选）", "Bearer Token (optional)")}</label>
                <input
                  type="password"
                  className="input"
                  value={bearerToken}
                  onChange={(e) => setBearerToken(e.target.value)}
                />
              </div>
            </div>
          )}

          {kind === "mcp_server" && (
            <div style={{ display: "grid", gap: 12 }}>
              <div className="field">
                <label className="field-label">
                  {tr("外部 MCP HTTP JSON-RPC 地址", "External MCP HTTP JSON-RPC Endpoint")}
                </label>
                <input
                  className="input mono"
                  placeholder="https://mcp.example.com/mcp"
                  value={mcpEndpoint}
                  onChange={(e) => setMcpEndpoint(e.target.value)}
                />
              </div>
              <div className="field">
                <label className="field-label">{tr("Bearer Token（可选）", "Bearer Token (optional)")}</label>
                <input
                  type="password"
                  className="input"
                  value={bearerToken}
                  onChange={(e) => setBearerToken(e.target.value)}
                />
              </div>
            </div>
          )}

          {kind === "documents" && docMode === "upload" ? (
            <p>
              {tr(
                "上传的文件及正文索引会保存在服务端。",
                "Uploaded files and full-text indexes are stored on the server.",
              )}
            </p>
          ) : (
            <label className="field-label">
              <input type="checkbox" checked={minimal} onChange={(e) => setMinimal(e.target.checked)} />{" "}
              {tr(
                "仅保留结构和统计数量，关闭枚举值及正文索引。部分规则将无法自动发现。",
                "Retain schema and row counts only; disable enum profiling and content indexing (some rules will not be auto-discovered).",
              )}
            </label>
          )}
          {testResult && (
            <div
              style={{
                padding: "10px 12px",
                borderRadius: "var(--radius-md)",
                fontSize: 13,
                display: "flex",
                alignItems: "center",
                gap: 8,
                background: testResult.ok ? "var(--sem-positive-bg)" : "var(--sem-negative-bg)",
                color: testResult.ok ? "var(--sem-positive)" : "var(--sem-negative)",
              }}
            >
              {testResult.ok ? (
                <CheckCircle2 size={16} strokeWidth={1.5} />
              ) : (
                <AlertCircle size={16} strokeWidth={1.5} />
              )}
              <span>{testResult.message}</span>
            </div>
          )}
        </div>

        <div className="modal-footer" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <label>
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />{" "}
            {tr(
              "扫描后进入本体挖掘，运行端在线时自动开始",
              "Open mining after the scan and start if a runtime is online",
            )}
          </label>
          <div style={{ display: "flex", gap: 8 }}>
            {!(kind === "documents" && docMode === "upload") && (
              <button type="button" className="btn" disabled={busy} onClick={handleTest}>
                <PlugZap size={15} strokeWidth={1.5} /> {tr("测试连接", "Test Connection")}
              </button>
            )}
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy && stage ? stage : tr("保存并扫描", "Save & Scan")}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
