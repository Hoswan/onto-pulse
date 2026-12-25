import { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Check,
  Compass,
  Copy,
  Database,
  GitPullRequest,
  KeyRound,
  ListChecks,
  Network,
  ScanSearch,
  Terminal,
  X,
} from "lucide-react";
import { useI18n } from "../i18n";
import type { ActiveView } from "../utils/routing";

interface Props {
  open: boolean;
  sample?: ()=>void;
  activeView: ActiveView;
  namespaceSlug: string;
  workspaceName: string;
  onClose: () => void;
  onNavigate: (view: ActiveView) => void;
}

type GuideChapterId = "quickstart" | "sources" | "mining" | "review" | "assets" | "serve_ops";

function viewToChapter(v: ActiveView): GuideChapterId {
  if (v === "sources") return "sources";
  if (v === "mine") return "mining";
  if (v === "review") return "review";
  if (v === "live" || v === "metrics" || v === "playbooks" || v === "ontologies") return "assets";
  if (v === "eval" || v === "scenarios" || v === "actions" || v === "access" || v === "settings" || v === "alerts" || v === "audit") {
    return "serve_ops";
  }
  return "quickstart";
}

export function WorkflowGuideDrawer({ open, sample, activeView, workspaceName, namespaceSlug, onClose, onNavigate }: Props) {
  const { tr } = useI18n();
  const [chapter, setChapter] = useState<GuideChapterId>(() => viewToChapter(activeView));
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setChapter(viewToChapter(activeView));
    }
  }, [open, activeView]);

  if (!open) return null;

  const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:8000";
  const ws = namespaceSlug || "my-workspace";

  const copyCode = (id: string, text: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedId(id);
    window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1800);
  };

  const chapters: Array<{ id: GuideChapterId; label: string; icon: typeof Compass }> = [
    { id: "quickstart", label: tr("全景 5 分钟上手", "5-Min Quickstart"), icon: Compass },
    { id: "sources", label: tr("1. 数据源与巡检", "1. Data Sources"), icon: Database },
    { id: "mining", label: tr("2. Agent 挖掘配置", "2. Agent Mining"), icon: ScanSearch },
    { id: "review", label: tr("3. 评审与安全发布", "3. Review & Publish"), icon: GitPullRequest },
    { id: "assets", label: tr("4. 本体资产与手册", "4. Assets & Playbooks"), icon: Network },
    { id: "serve_ops", label: tr("5. 评测、动作与接入", "5. Eval, Actions & Serve"), icon: KeyRound },
  ];

  const renderCodeBlock = (id: string, title: string, code: string) => (
    <div className="guide-code-card">
      <div className="guide-code-head">
        <span className="mono">{title}</span>
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => copyCode(id, code)}>
          {copiedId === id ? <Check size={12} /> : <Copy size={12} />}
          {copiedId === id ? tr("已复制", "Copied") : tr("复制", "Copy")}
        </button>
      </div>
      <pre className="code-block" style={{ margin: 0, borderRadius: "0 0 8px 8px", border: "none", fontSize: 12 }}>
        {code}
      </pre>
    </div>
  );

  const jump = (target: ActiveView) => {
    onClose();
    onNavigate(target);
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel guide-drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div className="guide-head-icon">
              <BookOpen size={16} strokeWidth={1.7} />
            </div>
            <div>
              <h2 style={{ margin: 0, fontSize: 16 }}>
                {tr("使用指南与流程演示", "Workflow Guide & Documentation")}
              </h2>
              <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--ink-muted)" }}>
                {tr(
                  "逐步骤讲清每个核心模块的作用、配置方式与最佳实践",
                  "Step-by-step visual walkthroughs of how to configure and operate every workspace.",
                )}
              </p>
            </div>
          </div>
          <button type="button" className="btn btn-icon btn-ghost" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div className="guide-layout">
          <nav className="guide-nav" aria-label={tr("指南目录", "Guide chapters")}>
            {sample&&<button type="button" className="guide-nav-item" onClick={sample}><Network size={16}/>{tr("打开示例空间","Open sample workspace")}</button>}
            {chapters.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                className={`guide-nav-item ${chapter === id ? "is-active" : ""}`}
                onClick={() => setChapter(id)}
              >
                <Icon size={14} strokeWidth={1.6} />
                <span>{label}</span>
              </button>
            ))}
          </nav>

          <div className="guide-content">
            {chapter === "quickstart" && (
              <div className="guide-section">
                <h3>{tr("从数据接入到业务查询", "From data sources to business queries")}</h3>
                <p>
                  {tr(
                    "先接入可访问的数据源，完成挖掘与评审，再使用已发布的本体查询业务数据。",
                    "Connect your sources, review the proposed changes and query the published ontology.",
                  )}
                </p>

                <div className="guide-flow-grid">
                  <div className="guide-step-card">
                    <span className="guide-step-num">1</span>
                    <div>
                      <strong>{tr("接入数据源", "Connect data sources")}</strong>
                      <p>{tr("注册只读数据库、代码仓、业务文档、REST API 或 MCP 服务，自动扫描资产结构与漂移。", "Register read-only DBs, repos, docs, REST APIs, or MCP servers with automatic drift checks.")}</p>
                    </div>
                  </div>
                  <div className="guide-step-card">
                    <span className="guide-step-num">2</span>
                    <div>
                      <strong>{tr("挖掘本体", "Mine the ontology")}</strong>
                      <p>{tr("选择数据源，扫描对象、字段和关系。连接运行端后，可结合代码和文档提取指标、规则和操作流程。", "Select sources and scan for objects, fields and relationships. Connect a runtime to derive metrics, rules and workflows from code and documents.")}</p>
                    </div>
                  </div>
                  <div className="guide-step-card">
                    <span className="guide-step-num">3</span>
                    <div>
                      <strong>{tr("评审与发布", "Review and publish")}</strong>
                      <p>{tr("查看每项变更的依据，确认指标和分歧处理方式。试算通过后发布。", "Inspect the evidence for each change and resolve conflicting definitions. Preview and verify the results before publishing.")}</p>
                    </div>
                  </div>
                  <div className="guide-step-card">
                    <span className="guide-step-num">4</span>
                    <div>
                      <strong>{tr("查询与执行", "Query and act")}</strong>
                      <p>{tr("在「问答」查询业务数据，核对依据并申请操作。Agent 可通过 CLI 或 MCP 访问已授权的对象和查询。", "Use Ask to check answers and request actions. Agents can access authorized objects and queries via CLI or MCP.")}</p>
                    </div>
                  </div>
                </div>

                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("sources")}>
                    {tr("从接入数据源开始", "Start with Data Sources")} <ArrowRight size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => jump("live")}>
                    {tr("浏览已有本体资产", "Browse Ontology Assets")}
                  </button>
                </div>
              </div>
            )}

            {chapter === "sources" && (
              <div className="guide-section">
                <h3>{tr("数据源接入、凭据更新与能力探测", "Data Sources, Credential Rotation & Probing")}</h3>
                <p>
                  {tr(
                    "进入「构建与治理 → 数据源」，支持 PostgreSQL、MySQL、DuckDB、ClickHouse、Snowflake、StarRocks、Hive、代码仓、文档目录/上传、免 OpenAPI 的 REST API 与外部 MCP 服务。",
                    "Under Build & Review → 1. Data Sources, connect RDBMS, warehouses, code repos, docs, declarative REST APIs (no OpenAPI needed), and external MCP servers.",
                  )}
                </p>
                <ul className="guide-list">
                  <li>
                    <strong>{tr("随时改密与排错：", "Edit Credentials & Inspect Errors: ")}</strong>
                    {tr("点击每行「编辑」可修改主机、端口、定时周期或轮换密码（密码栏留空即保留原加密凭据）；若扫描失败，报错会直接以红色提示条显示在对应行内。", "Click Edit on any source to rotate credentials (blank keeps existing secret) or inspect inline sync error banners.")}
                  </li>
                  <li>
                    <strong>{tr("能力探测（Probe）：", "Capability Probing: ")}</strong>
                    {tr("点击「探测」会自动对数据库和 REST 接口执行非破坏性抽样，校验过滤算子（eq/contains/in）与关联跳转是否真实可用，并更新查询契约。", "Click Probe to run non-destructive sampling against objects, operators, and relations to verify filter pushdown.")}
                  </li>
                  <li>
                    <strong>{tr("结构漂移追踪：", "Schema Drift Tracking: ")}</strong>
                    {tr("开启定时巡检后，可查看新增、删除或修改的字段，再决定是否重新挖掘。", "Enable scheduled scans to inspect changes to fields and decide whether to mine again.")}
                  </li>
                </ul>
                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("sources")}>
                    {tr("打开数据源管理", "Open Data Sources")} <ArrowRight size={13} />
                  </button>
                </div>
              </div>
            )}

            {chapter === "mining" && (
              <div className="guide-section">
                <h3>{tr("选择挖掘方式", "Choose a mining method")}</h3>
                <p>
                  {tr(
                    "结构扫描识别对象、字段和关系。要结合代码、业务文档与数据样本提取规则和指标，请连接运行端并选择「开始本体挖掘」。",
                    "A structure scan identifies objects, fields and relationships. Connect a runtime and start mining to derive rules and metrics from code, documents and samples.",
                  )}
                </p>

                {renderCodeBlock(
                  "cli-setup",
                  tr("安装 CLI 并配置工作空间", "Install the CLI and configure your workspace"),
                  `uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"\nontopulse setup --url ${origin} --workspace ${ws}`,
                )}

                {renderCodeBlock(
                  "cli-daemon",
                  tr("启动运行端以接收任务", "Start the runtime to receive tasks"),
                  `ontopulse daemon start`,
                )}

                <div className="guide-callout">
                  <Terminal size={14} style={{ flexShrink: 0, marginTop: 2 }} />
                  <span>
                    {tr(
                      "运行 ontopulse setup 会安装挖掘、查询和评测所需的技能。",
                      "The setup command installs the mining, query and evaluation skills.",
                    )}
                  </span>
                </div>

                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("mine")}>
                    {tr("前往本体挖掘", "Open Mining")} <ArrowRight size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => jump("settings")}>
                    {tr("查看已挂载的运行端", "Check Attached Runtimes")}
                  </button>
                </div>
              </div>
            )}

            {chapter === "review" && (
              <div className="guide-section">
                <h3>{tr("三栏变更评审、就地修订与门禁发布", "3-Pane Review, Inline Edits & Safe Publish")}</h3>
                <p>
                  {tr(
                    "任何挖掘提案（含对象、关系、指标、算子、场景手册与概念 Wiki）都不会直接污染线上，必须经过「构建与治理 → 变更评审」确认后原子发布。",
                    "Every mining proposal (objects, relations, metrics, operators, playbooks, wikis) enters Review Workbench before touching production.",
                  )}
                </p>
                <ul className="guide-list">
                  <li>
                    <strong>{tr("确认口径 · ", "Definitions · ")}</strong>
                    {tr("当数据库实时枚举与代码或 PRD 不一致时，系统会阻断发布并展示两边证据；可直接点击「按代码/库表口径确认」或「按业务文档口径确认」，也可在右侧评审助手现场只读查数核实。", "DB-vs-code-vs-doc mismatches block publish until resolved with 1-click choices or live read-only data probes in Review Copilot.")}
                  </li>
                  <li>
                    <strong>{tr("修订提案 · ", "Edit the proposal · ")}</strong>
                    {tr("发现中文名不准确、指标 SQL 需微调或某列漏标 PII 时，直接点「就地修订」修改并保存为已修订状态。", "Fix display names, SQL expressions, Markdown docs, or toggle PII flags inline without regenerating the entire proposal.")}
                  </li>
                  <li>
                    <strong>{tr("试算与回滚 · ", "Preview and rollback · ")}</strong>
                    {tr("发布前核对试算结果和评测报告。在「本体图谱 → 版本与视图」可恢复历史版本。", "Verify preview results and evaluation reports before publishing. Restore earlier versions from Versions and views in the graph.")}
                  </li>
                </ul>
                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("review")}>
                    {tr("前往变更评审", "Open Review Workbench")} <ArrowRight size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => jump("ontologies")}>
                    {tr("查看历史版本与回滚", "Versions & Rollback")}
                  </button>
                </div>
              </div>
            )}

            {chapter === "assets" && (
              <div className="guide-section">
                <h3>{tr("本体图谱、指标与知识库", "Ontology Graph, Metrics & Knowledge")}</h3>
                <p>
                  {tr(
                    "「本体」面向全员开放（非管理员可只读查阅），统一整合对象图谱、治理指标与知识库：",
                    "Ontology is accessible to all workspace roles (read-only for consumers) and brings together the Graph, Metrics, and Knowledge Library:",
                  )}
                </p>
                <ul className="guide-list">
                  <li>
                    <strong>{workspaceName} · </strong>
                    {tr("图谱按自定义视图和对象的领域组织。点击连线查看关联，或选择起点和终点查找关系路径。", "Explore custom views and object domains. Inspect connectors or select two objects to find a path.")}
                  </li>
                  <li>
                    <strong>{tr("知识库（操作手册 + 概念词典）：", "Knowledge Library (Playbooks + Wikis): ")}</strong>
                    {tr("操作手册整篇保留业务步骤与护栏，供消费 Agent 一次读全；概念词典挂载到每个对象、关系、算子、指标与动作，支持在线编辑与锁定。", "Store full operational Playbooks without chunking, and attach human-and-agent Concept Wikis to every ontology primitive.")}
                  </li>
                </ul>
                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("live")}>
                    {tr("打开本体图谱", "Open Ontology Graph")} <ArrowRight size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => jump("playbooks")}>
                    {tr("打开知识库", "Open Knowledge")}
                  </button>
                </div>
              </div>
            )}

            {chapter === "serve_ops" && (
              <div className="guide-section">
                <h3>{tr("质量评测、受控写动作与多端 Agent 接入", "Eval Datasets, Governed Actions & Agent Serving")}</h3>
                <ul className="guide-list">
                  <li>
                    <strong>{tr("评测用例 · ", "Evaluation cases · ")}</strong>
                    {tr("在「本体评测」生成或导入用例，运行评测后检查断言结果与查询。", "Generate or import cases in Evaluation, then run them and inspect the assertions and queries.")}
                  </li>
                  <li>
                    <strong>{tr("动作审批 · ", "Action approvals · ")}</strong>
                    {tr("从已接入的接口创建动作，配置审批要求。在「我的待办」审核申请并核对执行回执。", "Define actions from connected endpoints and set approval rules. Review requests and receipts in Inbox.")}
                  </li>
                  <li>
                    <strong>{tr("访问与告警 · ", "Access and alerts · ")}</strong>
                    {tr("在「平台设置」管理凭证、数据访问范围和告警通知。", "Manage credentials, data access and alerts in Settings.")}
                  </li>
                </ul>
                {renderCodeBlock(
                  "cli-consume",
                  tr("查询命令", "Query commands"),
                  `ontopulse resolve "当前核心指标表现如何？" --compact\nontopulse schema views && ontopulse schema discover\nontopulse playbook search "排障" && ontopulse query object <Object> --limit 10`,
                )}
                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("access")}>
                    {tr("打开访问凭证与接入", "Open Access & Serving")} <ArrowRight size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => jump("scenarios")}>
                    <ListChecks size={13} /> {tr("管理评测集", "Manage Eval Datasets")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
