import { useState } from "react";
import { CheckCircle2, PlugZap, Upload, X } from "lucide-react";
import { api } from "../api";
import type { DataSource } from "../types";

interface Props {
  namespaceSlug: string;
  onClose: () => void;
  onCreated: () => Promise<void>;
}

const SOURCE_KINDS: Array<{ kind: DataSource["kind"]; label: string; hint: string }> = [
  { kind: "postgres", label: "PostgreSQL", hint: "Keep Data In Place · 只读 Schema 采集 + 联邦直连查询" },
  { kind: "mysql", label: "MySQL / MariaDB", hint: "Keep Data In Place · 只读 Schema 采集 + 联邦直连查询" },
  { kind: "duckdb", label: "DuckDB / Parquet / CSV", hint: "零拷贝分析湖仓文件或 .duckdb 数据库" },
  { kind: "sqlite", label: "SQLite", hint: "本地 SQLite 数据库文件" },
  { kind: "codebase", label: "代码库 (Git URL / 本地)", hint: "Tree-sitter AST + SQLGlot 挖掘 ORM、枚举与 SQL 血缘" },
  { kind: "documents", label: "业务文档 (上传 / 目录)", hint: "支持 PDF / DOCX / Markdown / TXT" },
  { kind: "rest_api", label: "REST / OpenAPI 服务", hint: "Keep Data In Place · 契约解析 + 运行时联邦 GET" },
  { kind: "mcp_server", label: "外部 MCP Server", hint: "Keep Data In Place · 发现上游工具并联邦转发只读调用" },
];

export function AddSourceModal({ namespaceSlug, onClose, onCreated }: Props) {
  const [kind, setKind] = useState<DataSource["kind"]>("postgres");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  // RDBMS fields
  const [host, setHost] = useState("host.docker.internal");
  const [port, setPort] = useState("5432");
  const [database, setDatabase] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  // Path / Git / API / MCP fields
  const [pathVal, setPathVal] = useState("");
  const [codeMode, setCodeMode] = useState<"git" | "local">("git");
  const [gitUrl, setGitUrl] = useState("");
  const [gitBranch, setGitBranch] = useState("");
  const [gitToken, setGitToken] = useState("");

  const [docMode, setDocMode] = useState<"upload" | "local">("upload");
  const [uploadFiles, setUploadFiles] = useState<FileList | null>(null);

  const [baseUrl, setBaseUrl] = useState("");
  const [openapiUrl, setOpenapiUrl] = useState("");
  const [mcpEndpoint, setMcpEndpoint] = useState("");
  const [bearerToken, setBearerToken] = useState("");

  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const buildConfig = (): Record<string, unknown> => {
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
        ? { git_url: gitUrl, branch: gitBranch || undefined, token: gitToken || undefined, name: name || undefined }
        : { path: pathVal, name: name || undefined };
    }
    if (kind === "documents") {
      return { path: pathVal };
    }
    if (kind === "rest_api") {
      return {
        base_url: baseUrl,
        openapi_url: openapiUrl || undefined,
        bearer_token: bearerToken || undefined,
        name: name || undefined,
      };
    }
    return {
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

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      if (kind === "documents" && docMode === "upload") {
        if (!uploadFiles || uploadFiles.length === 0) {
          setTestResult({ ok: false, message: "请选择至少一个 PDF/DOCX/MD/TXT 文件" });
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
        });
        await api.scanSource(namespaceSlug, created.id);
      }
      await onCreated();
      onClose();
    } catch (err) {
      setTestResult({ ok: false, message: String(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(15, 23, 42, 0.45)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 100,
        padding: 20,
      }}
    >
      <form
        onSubmit={handleSave}
        style={{
          background: "#ffffff",
          borderRadius: 12,
          width: "100%",
          maxWidth: 620,
          maxHeight: "90vh",
          overflowY: "auto",
          padding: 24,
          boxShadow: "0 20px 50px rgba(15,23,42,0.22)",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>添加零拷贝数据源（Keep Data In Place）</h2>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 14 }}>
          {SOURCE_KINDS.map((sk) => (
            <button
              key={sk.kind}
              type="button"
              onClick={() => {
                setKind(sk.kind);
                setPort(sk.kind === "mysql" ? "3306" : "5432");
                setTestResult(null);
              }}
              style={{
                textAlign: "left",
                padding: "9px 11px",
                borderRadius: 8,
                border: kind === sk.kind ? "1.5px solid #1d4ed8" : "1px solid #e2e8f0",
                background: kind === sk.kind ? "#eff6ff" : "#ffffff",
                cursor: "pointer",
              }}
            >
              <div style={{ fontWeight: 600, fontSize: 13 }}>{sk.label}</div>
              <div style={{ fontSize: 11, color: "#64748b", marginTop: 2 }}>{sk.hint}</div>
            </button>
          ))}
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 12 }}>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>数据源名称 *</label>
            <input
              className="chat-input"
              style={{ width: "100%", marginTop: 4 }}
              required
              placeholder="例如 erp-postgres / crm-api"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div>
            <label style={{ fontSize: 12, fontWeight: 600 }}>业务说明</label>
            <input
              className="chat-input"
              style={{ width: "100%", marginTop: 4 }}
              placeholder="例如 核心订单库 / 外部工单 MCP"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
        </div>

        {(kind === "postgres" || kind === "mysql") && (
          <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 10, marginBottom: 12 }}>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Host</label>
              <input className="chat-input" style={{ width: "100%", marginTop: 4 }} value={host} onChange={(e) => setHost(e.target.value)} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Port</label>
              <input className="chat-input" style={{ width: "100%", marginTop: 4 }} value={port} onChange={(e) => setPort(e.target.value)} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Database</label>
              <input className="chat-input" style={{ width: "100%", marginTop: 4 }} value={database} onChange={(e) => setDatabase(e.target.value)} />
            </div>
            <div>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Username</label>
              <input className="chat-input" style={{ width: "100%", marginTop: 4 }} value={username} onChange={(e) => setUsername(e.target.value)} />
            </div>
            <div style={{ gridColumn: "1 / -1" }}>
              <label style={{ fontSize: 12, fontWeight: 600 }}>Password（Fernet 加密落盘，推荐只读账号）</label>
              <input type="password" className="chat-input" style={{ width: "100%", marginTop: 4 }} value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
          </div>
        )}

        {(kind === "duckdb" || kind === "sqlite") && (
          <div style={{ marginBottom: 12 }}>
            <label style={{ fontSize: 12, fontWeight: 600 }}>文件路径或 Parquet/CSV 目录路径</label>
            <input
              className="chat-input"
              style={{ width: "100%", marginTop: 4 }}
              placeholder="/workspace/examples/oms_demo/lake"
              value={pathVal}
              onChange={(e) => setPathVal(e.target.value)}
            />
          </div>
        )}

        {kind === "codebase" && (
          <div style={{ marginBottom: 12 }}>
            <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
              <button type="button" className={`btn btn-sm ${codeMode === "git" ? "btn-primary" : ""}`} onClick={() => setCodeMode("git")}>
                Git URL 自动浅克隆
              </button>
              <button type="button" className={`btn btn-sm ${codeMode === "local" ? "btn-primary" : ""}`} onClick={() => setCodeMode("local")}>
                容器/本地路径
              </button>
            </div>
            {codeMode === "git" ? (
              <div style={{ display: "grid", gap: 8 }}>
                <input className="chat-input" placeholder="https://gitlab.corp.com/team/oms-service.git" value={gitUrl} onChange={(e) => setGitUrl(e.target.value)} />
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                  <input className="chat-input" placeholder="分支 (可选, 如 main)" value={gitBranch} onChange={(e) => setGitBranch(e.target.value)} />
                  <input type="password" className="chat-input" placeholder="Access Token (私有库可选)" value={gitToken} onChange={(e) => setGitToken(e.target.value)} />
                </div>
              </div>
            ) : (
              <input className="chat-input" style={{ width: "100%" }} placeholder="/workspace/examples/oms_demo/codebase" value={pathVal} onChange={(e) => setPathVal(e.target.value)} />
            )}
          </div>
        )}

        {kind === "documents" && (
          <div style={{ marginBottom: 12 }}>
            <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
              <button type="button" className={`btn btn-sm ${docMode === "upload" ? "btn-primary" : ""}`} onClick={() => setDocMode("upload")}>
                <Upload size={13} /> 直接上传文件
              </button>
              <button type="button" className={`btn btn-sm ${docMode === "local" ? "btn-primary" : ""}`} onClick={() => setDocMode("local")}>
                容器/本地目录
              </button>
            </div>
            {docMode === "upload" ? (
              <input
                type="file"
                multiple
                accept=".md,.markdown,.txt,.pdf,.docx"
                onChange={(e) => setUploadFiles(e.target.files)}
              />
            ) : (
              <input className="chat-input" style={{ width: "100%" }} placeholder="/workspace/examples/oms_demo/docs" value={pathVal} onChange={(e) => setPathVal(e.target.value)} />
            )}
          </div>
        )}

        {kind === "rest_api" && (
          <div style={{ display: "grid", gap: 8, marginBottom: 12 }}>
            <input className="chat-input" placeholder="Base URL, 如 https://erp.internal/api" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
            <input className="chat-input" placeholder="OpenAPI Spec URL (默认 {base_url}/openapi.json)" value={openapiUrl} onChange={(e) => setOpenapiUrl(e.target.value)} />
            <input type="password" className="chat-input" placeholder="Bearer Token (可选)" value={bearerToken} onChange={(e) => setBearerToken(e.target.value)} />
          </div>
        )}

        {kind === "mcp_server" && (
          <div style={{ display: "grid", gap: 8, marginBottom: 12 }}>
            <input className="chat-input" placeholder="外部 MCP HTTP JSON-RPC 地址, 如 http://jira-mcp:8080/mcp" value={mcpEndpoint} onChange={(e) => setMcpEndpoint(e.target.value)} />
            <input type="password" className="chat-input" placeholder="Bearer Token (可选)" value={bearerToken} onChange={(e) => setBearerToken(e.target.value)} />
          </div>
        )}

        {testResult && (
          <div
            style={{
              padding: "8px 12px",
              borderRadius: 6,
              marginBottom: 12,
              fontSize: 12.5,
              background: testResult.ok ? "#ecfdf5" : "#fef2f2",
              color: testResult.ok ? "#065f46" : "#991b1b",
            }}
          >
            {testResult.ok ? "✅ " : "❌ "}
            {testResult.message}
          </div>
        )}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          {!(kind === "documents" && docMode === "upload") && (
            <button type="button" className="btn" disabled={busy} onClick={handleTest}>
              <PlugZap size={14} /> 测试连接
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={busy}>
            <CheckCircle2 size={14} /> 保存并立即扫描
          </button>
        </div>
      </form>
    </div>
  );
}
