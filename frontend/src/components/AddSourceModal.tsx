import { useState } from "react";
import { AlertCircle, CheckCircle2, PlugZap, Upload, X } from "lucide-react";
import { api } from "../api";
import type { DataSource } from "../types";

interface Props {
  namespaceSlug: string;
  onClose: () => void;
  onCreated: (mine: boolean) => Promise<void>;
}

const SOURCE_KINDS: Array<{ kind: DataSource["kind"]; label: string; hint: string }> = [
  { kind: "postgres", label: "PostgreSQL", hint: "只读 Schema 采集与联邦直连查询" },
  { kind: "hive", label: "Hive", hint: "PyHive 只读连接" },
  { kind: "starrocks", label: "StarRocks", hint: "MySQL 兼容协议" },
  { kind: "snowflake", label: "Snowflake", hint: "SQLAlchemy 只读连接" },
  { kind: "clickhouse", label: "ClickHouse", hint: "SQLAlchemy 只读连接" },
  { kind: "sap_odata", label: "SAP OData", hint: "通过 OpenAPI 描述读取 OData v4 集合" },
  { kind: "mysql", label: "MySQL / MariaDB", hint: "只读 Schema 采集与联邦直连查询" },
  { kind: "duckdb", label: "DuckDB / Parquet / CSV", hint: "直接读取湖仓文件或本地库" },
  { kind: "sqlite", label: "SQLite", hint: "本地 SQLite 文件" },
  { kind: "codebase", label: "代码库 (Git / 本地)", hint: "AST 与 SQLGlot 挖掘 ORM、枚举和血缘" },
  { kind: "documents", label: "业务文档 (上传 / 目录)", hint: "支持 PDF、DOCX、Markdown、TXT" },
  { kind: "rest_api", label: "REST / OpenAPI 服务", hint: "契约解析与运行时联邦只读 GET" },
  { kind: "mcp_server", label: "外部 MCP Server", hint: "发现上游工具并联邦转发只读调用" },
];

export function AddSourceModal({ namespaceSlug, onClose, onCreated }: Props) {
  const [minimal, setMinimal] = useState(false);
  const [kind, setKind] = useState<DataSource["kind"]>("postgres");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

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
  const [endpointsJson, setEndpointsJson] = useState(
    JSON.stringify(
      [
        {
          name: "AppLog",
          method: "POST",
          path: "/logs/search",
          entity_kind: "observation",
          identifier_field: "log_id",
          items_path: "data.items",
          body_template: { app: "{{app_name}}", from: "{{start_time}}", to: "{{end_time}}" },
          query_contract: {
            required_inputs: ["app_name"],
            required_input_groups: [{ mode: "any_of", fields: ["start_time", "trace_id"] }],
          },
          response_fields: ["log_id", "app_name", "level", "message", "latency_ms", "timestamp"],
        },
      ],
      null,
      2,
    ),
  );
  const [mcpEndpoint, setMcpEndpoint] = useState("");
  const [bearerToken, setBearerToken] = useState("");

  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const [url, setUrl] = useState("");
  const [advanced, setAdvanced] = useState("");
  const warehouse = ["snowflake", "starrocks", "hive", "clickhouse"].includes(kind);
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
    if (kind === "rest_api" || kind === "sap_odata") {
      const baseCfg: Record<string, unknown> = {
        ...(advanced.trim() ? JSON.parse(advanced) : {}),
        base_url: baseUrl,
        bearer_token: bearerToken || undefined,
        name: name || undefined,
      };
      if (kind === "rest_api" && restMode === "declarative") {
        baseCfg.endpoints = JSON.parse(endpointsJson || "[]");
        if (healthPath.trim()) baseCfg.health_path = healthPath.trim();
      } else {
        baseCfg.openapi_url = openapiUrl || undefined;
      }
      return baseCfg;
    }
    return {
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
    setStage("正在接入数据");
    setBusy(true);
    try {
      if (kind === "documents" && docMode === "upload") {
        if (!uploadFiles || uploadFiles.length === 0) {
          setTestResult({ ok: false, message: "请至少选择一个 PDF、DOCX、MD 或 TXT 文件。" });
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
        setStage("正在扫描结构");
        await api.scanSource(namespaceSlug, created.id);
      }
      setStage(mine ? "正在挖掘本体" : "正在更新");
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
            <h2 style={{ fontSize: 16 }}>添加数据源</h2>
            <p className="card-desc">业务记录按需读取。默认保存结构、统计、部分枚举值及文档与代码索引。</p>
          </div>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="关闭">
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
                <div className="kind-option-title">{sk.label}</div>
                <div className="kind-option-hint">{sk.hint}</div>
              </button>
            ))}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div className="field">
              <label className="field-label">数据源名称</label>
              <input
                className="input"
                required
                placeholder="例如 erp-postgres"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div className="field">
              <label className="field-label">业务说明</label>
              <input
                className="input"
                placeholder="例如 核心订单库"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </div>

          {warehouse && (
            <label className="field">
              只读 SQLAlchemy 连接地址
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
              <small>请先在服务端安装相应方言驱动。</small>
            </label>
          )}
          {["rest_api", "sap_odata", "mcp_server"].includes(kind) && (
            <details>
              <summary>授权、证书与分页</summary>
              <p>可在下方指定 OAuth 2.0 客户端、证书路径和游标字段。</p>
              <textarea
                className="input mono"
                aria-label="连接选项"
                value={advanced}
                onChange={(e) => setAdvanced(e.target.value)}
                placeholder={'{"pagination":{"items":"items","next":"next_token","param":"cursor"}}'}
              />
            </details>
          )}
          {(kind === "postgres" || kind === "mysql") && (
            <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 12 }}>
              <div className="field">
                <label className="field-label">主机地址 (Host)</label>
                <input className="input" value={host} onChange={(e) => setHost(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">端口 (Port)</label>
                <input className="input tabular" value={port} onChange={(e) => setPort(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">数据库名 (Database)</label>
                <input className="input" value={database} onChange={(e) => setDatabase(e.target.value)} />
              </div>
              <div className="field">
                <label className="field-label">用户名 (Username)</label>
                <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} />
              </div>
              <div className="field" style={{ gridColumn: "1 / -1" }}>
                <label className="field-label">密码（Fernet 加密落盘，建议使用只读账号）</label>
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
              <label className="field-label">文件路径或 Parquet / CSV 目录</label>
              <input
                className="input mono"
                placeholder="/workspace/examples/oms_demo/lake"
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
                  Git URL 浅克隆
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${codeMode === "local" ? "active" : ""}`}
                  onClick={() => setCodeMode("local")}
                >
                  容器或本地路径
                </button>
              </div>
              {codeMode === "git" ? (
                <div style={{ display: "grid", gap: 12 }}>
                  <div className="field">
                    <label className="field-label">Git 仓库地址</label>
                    <input
                      className="input mono"
                      placeholder="https://gitlab.corp.com/team/oms-service.git"
                      value={gitUrl}
                      onChange={(e) => setGitUrl(e.target.value)}
                    />
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    <div className="field">
                      <label className="field-label">分支（可选）</label>
                      <input
                        className="input"
                        placeholder="main"
                        value={gitBranch}
                        onChange={(e) => setGitBranch(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label className="field-label">访问令牌（私有库可选）</label>
                      <input
                        type="password"
                        className="input"
                        placeholder="不持久化到 .git/config"
                        value={gitToken}
                        onChange={(e) => setGitToken(e.target.value)}
                      />
                    </div>
                  </div>
                </div>
              ) : (
                <div className="field">
                  <label className="field-label">代码目录路径</label>
                  <input
                    className="input mono"
                    placeholder="/workspace/examples/oms_demo/codebase"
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
                  <Upload size={14} strokeWidth={1.5} /> 直接上传文件
                </button>
                <button
                  type="button"
                  className={`segmented-btn ${docMode === "local" ? "active" : ""}`}
                  onClick={() => setDocMode("local")}
                >
                  容器或本地目录
                </button>
              </div>
              {docMode === "upload" ? (
                <div className="field">
                  <label className="field-label">选择文档（支持多选）</label>
                  <input
                    type="file"
                    multiple
                    accept=".md,.markdown,.txt,.pdf,.docx"
                    onChange={(e) => setUploadFiles(e.target.files)}
                  />
                </div>
              ) : (
                <div className="field">
                  <label className="field-label">文档目录路径</label>
                  <input
                    className="input mono"
                    placeholder="/workspace/examples/oms_demo/docs"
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
                    OpenAPI 规范
                  </button>
                  <button
                    type="button"
                    className={`segmented-btn ${restMode === "declarative" ? "active" : ""}`}
                    onClick={() => setRestMode("declarative")}
                  >
                    免 OpenAPI 声明式端点（GET / POST）
                  </button>
                </div>
              )}
              <div className="field">
                <label className="field-label">服务基础地址 (Base URL)</label>
                <input
                  className="input mono"
                  placeholder="https://erp.internal/api"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                />
              </div>
              {kind === "rest_api" && restMode === "declarative" ? (
                <>
                  <div className="field">
                    <label className="field-label">健康检查路径（可选，如 /health）</label>
                    <input
                      className="input mono"
                      placeholder="/health"
                      value={healthPath}
                      onChange={(e) => setHealthPath(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label className="field-label">
                      声明式只读端点列表（JSON，支持 POST 查询模板、Observation 必填输入契约与 items_path）
                    </label>
                    <textarea
                      className="input mono"
                      rows={8}
                      value={endpointsJson}
                      onChange={(e) => setEndpointsJson(e.target.value)}
                    />
                  </div>
                </>
              ) : (
                <div className="field">
                  <label className="field-label">
                    OpenAPI Spec 地址（默认 {"{base_url}/openapi.json"}）
                  </label>
                  <input
                    className="input mono"
                    placeholder="https://erp.internal/openapi.json"
                    value={openapiUrl}
                    onChange={(e) => setOpenapiUrl(e.target.value)}
                  />
                </div>
              )}
              <div className="field">
                <label className="field-label">Bearer Token（可选）</label>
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
                <label className="field-label">外部 MCP HTTP JSON-RPC 地址</label>
                <input
                  className="input mono"
                  placeholder="http://jira-mcp:8080/mcp"
                  value={mcpEndpoint}
                  onChange={(e) => setMcpEndpoint(e.target.value)}
                />
              </div>
              <div className="field">
                <label className="field-label">Bearer Token（可选）</label>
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
            <p>上传的文件及正文索引会保存在服务端。</p>
          ) : (
            <label className="field-label">
              <input type="checkbox" checked={minimal} onChange={(e) => setMinimal(e.target.checked)} />{" "}
              仅保留结构和统计数量，关闭枚举值及正文索引。部分规则将无法自动发现。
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
            扫描后自动挖掘本体，交由我审阅
          </label>
          <div style={{ display: "flex", gap: 8 }}>
            {!(kind === "documents" && docMode === "upload") && (
              <button type="button" className="btn" disabled={busy} onClick={handleTest}>
                <PlugZap size={15} strokeWidth={1.5} /> 测试连接
              </button>
            )}
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy && stage ? stage : "保存并扫描"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
