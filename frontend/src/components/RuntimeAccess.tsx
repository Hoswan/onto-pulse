import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Copy, PlugZap, X } from "lucide-react";
import { api } from "../api";
import type { AgentRuntimeInfo, AgentTaskInfo } from "../types";
import "./runtime.css";

const providers = {
  codex: ["Codex", "codex"],
  claude: ["Claude Code", "claude"],
  opencode: ["OpenCode", "opencode"],
  antigravity: ["Antigravity", "agy"],
  cursor: ["Cursor", "cursor-agent"],
  custom: ["自定义命令", "ONTOPULSE_CUSTOM_RUNTIME_CMD"],
} as const;
type Provider = keyof typeof providers;

export function runtimeName(rt: AgentRuntimeInfo) {
  const label = providers[rt.provider]?.[0] || rt.provider;
  const name =
    rt.display_name && rt.display_name !== rt.provider + " @ " + rt.hostname
      ? rt.display_name
      : rt.hostname || rt.machine_id;
  return label + " · " + name;
}

// Each active page uses one event stream for both runtime availability and task progress.
export function useAgentFeed(ns: string, enabled: boolean) {
  const [agents, setAgents] = useState<AgentRuntimeInfo[]>([]);
  const [tasks, setTasks] = useState<AgentTaskInfo[]>([]);
  useEffect(() => {
    if (!ns || !enabled) return;
    let alive = true;
    let fallback: number | undefined;
    const stream = new EventSource(`/api/v1/namespaces/${ns}/tasks/events`);
    stream.onmessage = (event) => {
      const data = JSON.parse(event.data);
      setAgents(data.runtimes);
      setTasks(data.tasks);
    };
    stream.onopen = () => {
      window.clearInterval(fallback);
      fallback = undefined;
    };
    stream.onerror = () => {
      if (!alive || fallback !== undefined) return;
      const poll = async () => {
        try {
          const [runtimes, recent] = await Promise.all([api.listRuntimes(ns), api.listAgentTasks(ns)]);
          if (alive && stream.readyState !== EventSource.OPEN) {
            setAgents(runtimes);
            setTasks(recent);
          }
        } catch {
          if (alive) setAgents([]);
        }
      };
      void poll();
      fallback = window.setInterval(poll, 5000);
    };
    return () => {
      alive = false;
      stream.close();
      window.clearInterval(fallback);
    };
  }, [ns, enabled]);
  return { agents, tasks };
}

function Command({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState(false);
  return (
    <div className="runtime-command">
      <code>{text}</code>
      <button
        className="btn btn-sm"
        type="button"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(text);
            setError(false);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 2000);
          } catch {
            setError(true);
          }
        }}
      >
        {copied ? <Check size={14} /> : <Copy size={14} />}
        {error ? "请手动复制" : copied ? "已复制" : "复制"}
      </button>
    </div>
  );
}

interface SetupProps {
  ns: string;
  admin: boolean;
  agents: AgentRuntimeInfo[];
}

export function RuntimeSetup({ ns, admin, agents }: SetupProps) {
  const [provider, setProvider] = useState<Provider>("codex");
  const [key, setKey] = useState("");
  const [issued, setIssued] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [error, setError] = useState("");
  const [name, bin] = providers[provider];
  const profile = "agent-" + ns;
  const matches = agents.filter((a) => a.provider === provider && a.status !== "offline");
  const setup = `ontopulse --profile ${profile} setup --url ${window.location.origin} --workspace ${ns} --key-stdin`;
  const start = `ontopulse --profile ${profile} daemon start --provider ${provider}`;
  return (
    <section className="runtime-setup">
      <div className="runtime-row">
        <label>
          选择工具
          <span className="workspace-picker">
            <select
              aria-label="选择工具"
              className="ns-select"
              value={provider}
              onChange={(e) => setProvider(e.target.value as Provider)}
            >
              {Object.entries(providers).map(([id, [title]]) => (
                <option key={id} value={id}>
                  {title}
                </option>
              ))}
            </select>
            <ChevronDown size={16} aria-hidden="true" />
          </span>
        </label>
        <span role="status" className="runtime-presence">
          <span className={matches.length ? "dot-on" : "dot-off"} />
          {matches.length
            ? "已连接 · " + matches.map((r) => r.hostname || r.display_name).join("、")
            : name + " 尚未连接"}
        </span>
      </div>
      <ol>
        <li>
          <strong>在安装了 {name} 的电脑上打开终端</strong>
          <p>
            {provider === "custom" ? (
              <>
                先设置 <code>{bin}</code>，包装程序从最后一个参数读取任务。
              </>
            ) : (
              <>
                先完成 {name} 的安装和登录，确认终端能运行 <code>{bin} --version</code>。
              </>
            )}{" "}
            使用专用目录，模型服务可能收到任务资料和查询结果。
          </p>
          <details>
            <summary>还没安装 onto-pulse CLI</summary>
            <p>在项目根目录使用 uv 和 Python 3.12 安装。以下命令适用于 macOS 和 Linux。</p>
            <Command text="(cd backend && uv sync --frozen --python 3.12) && source backend/.venv/bin/activate" />
          </details>
        </li>
        <li>
          <strong>绑定工作空间 {ns}</strong>
          <p>先执行命令，再按提示粘贴运行端密钥。当前电脑已绑定此空间时可跳过。</p>
          <Command key={setup} text={setup} />
          {admin ? (
            <div className="runtime-row">
              {!key && !issued && (
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={issuing}
                  onClick={async () => {
                    setIssuing(true);
                    setError("");
                    try {
                      const grant = await api.createGrant(ns, {
                        role: "runtime",
                        name: "运行端-" + provider + "-" + Date.now(),
                        table_allowlist: [],
                        column_denylist: [],
                        doc_acl_tags: [],
                      });
                      setKey(String(grant.api_key));
                    } catch (e) {
                      setError(String(e));
                    } finally {
                      setIssuing(false);
                    }
                  }}
                >
                  {issuing ? "正在生成…" : "生成运行端密钥"}
                </button>
              )}
              {key && (
                <>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(key);
                        setIssued(true);
                        setKey("");
                        setError("");
                      } catch {
                        setError("浏览器无法自动复制。请展开下方密钥手动复制，粘贴后点击隐藏。");
                      }
                    }}
                  >
                    <Copy size={14} />
                    复制一次并隐藏
                  </button>
                  {error && (
                    <details>
                      <summary>显示密钥以手动复制</summary>
                      <input
                        aria-label="运行端密钥"
                        readOnly
                        value={key}
                        onFocus={(event) => event.currentTarget.select()}
                      />
                    </details>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setIssued(true);
                      setKey("");
                      setError("");
                    }}
                  >
                    隐藏密钥
                  </button>
                </>
              )}
              {issued && <span role="status">密钥已隐藏。可在「平台设置 → 用户与权限」撤销凭据。</span>}
              {error && <span role="alert">{error}</span>}
            </div>
          ) : (
            <p>请向工作空间管理员领取运行端密钥。</p>
          )}
        </li>
        <li>
          <strong>在专用目录启动 {name}，保持终端运行</strong>
          <Command key={start} text={start} />
          <p>连接后，在「本体挖掘」或「本体评测」选择对应的工具和主机。按 Ctrl+C 停止接收任务。</p>
        </li>
      </ol>
    </section>
  );
}

export function RuntimePicker({
  ns,
  agents,
  admin,
  value,
  change,
  disabled,
  label,
}: SetupProps & {
  value: string;
  change: (id: string) => void;
  disabled: boolean;
  label: "挖掘方式" | "评测方式";
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const online = agents.filter((a) => a.status === "online");
  const missing = value && !online.some((a) => a.id === value);
  return (
    <div className="runtime-picker">
      <div className="runtime-row">
        <label>
          {label}
          <span className="workspace-picker">
            <select
              aria-label={label}
              className="ns-select"
              value={value}
              disabled={disabled}
              onChange={(e) => change(e.target.value)}
            >
              <option value="">{label === "挖掘方式" ? "内置挖掘" : "内置评测"}</option>
              {online.map((a) => (
                <option key={a.id} value={a.id}>
                  {runtimeName(a)}
                </option>
              ))}
              {missing && (
                <option value={value} disabled>
                  所选 Agent 不可用
                </option>
              )}
            </select>
            <ChevronDown size={16} aria-hidden="true" />
          </span>
        </label>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => {
            setOpen(true);
            ref.current?.showModal();
          }}
        >
          <PlugZap size={15} />
          接入 Agent
        </button>
      </div>
      {missing ? (
        <p role="status">所选 Agent 忙碌或离线，请等待恢复或重新选择。</p>
      ) : !online.length ? (
        <p>可接入自己的 Codex、Claude Code、OpenCode 或 Antigravity。</p>
      ) : value ? (
        <p>任务会发给所选主机，模型服务可能收到任务资料和查询结果。</p>
      ) : (
        <p>
          已有 {online.length} 个 Agent 可用，在「{label}」中选择。
        </p>
      )}
      <dialog className="runtime-dialog" ref={ref} aria-label="接入本机 Agent" onClose={() => setOpen(false)}>
        <header>
          <h2>接入本机 Agent</h2>
          <button
            type="button"
            aria-label="关闭接入说明"
            className="btn btn-icon"
            onClick={() => ref.current?.close()}
          >
            <X size={17} />
          </button>
        </header>
        {open && <RuntimeSetup ns={ns} admin={admin} agents={agents} />}
      </dialog>
    </div>
  );
}
