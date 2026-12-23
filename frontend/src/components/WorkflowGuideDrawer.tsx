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
  activeView: ActiveView;
  namespaceSlug: string;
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

export function WorkflowGuideDrawer({ open, activeView, namespaceSlug, onClose, onNavigate }: Props) {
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
                <h3>{tr("onto-pulse 端到端闭环全景", "End-to-End Lifecycle Overview")}</h3>
                <p>
                  {tr(
                    "onto-pulse 采用「零拷贝接入 → 本机 Coding Agent 深度挖掘 → 人工裁决与门禁发布 → 业务问答与 Agent 统一消费」四步闭环。业务数据始终留在原系统，平台仅沉淀可审计的语义契约。",
                    "onto-pulse connects your existing systems zero-copy, delegates deep L1+L2 mining to your own Coding Agent, enforces human review + simulation gates before publish, and serves humans and AI agents through symmetric CLI & MCP interfaces.",
                  )}
                </p>

                <div className="guide-flow-grid">
                  <div className="guide-step-card">
                    <span className="guide-step-num">1</span>
                    <div>
                      <strong>{tr("接入数据源（零拷贝）", "Connect Sources (Zero-Copy)")}</strong>
                      <p>{tr("注册只读数据库、代码仓、业务文档、REST API 或 MCP 服务，自动扫描资产结构与漂移。", "Register read-only DBs, repos, docs, REST APIs, or MCP servers with automatic drift checks.")}</p>
                    </div>
                  </div>
                  <div className="guide-step-card">
                    <span className="guide-step-num">2</span>
                    <div>
                      <strong>{tr("挖掘本体（L1 基线 + BYO Agent L2）", "Mine Ontology (L1 + BYO Agent L2)")}</strong>
                      <p>{tr("内置引擎毫秒级提取 100% 表/列/外键/枚举冲突；挂载你本机的 Claude Code / Codex / Antigravity 深挖状态机、指标、查询算子与场景手册。", "Deterministic L1 extracts 100% tables/columns/FKs/enum drift in ms; your local Coding Agent enriches state machines, metrics, operators, and playbooks.")}</p>
                    </div>
                  </div>
                  <div className="guide-step-card">
                    <span className="guide-step-num">3</span>
                    <div>
                      <strong>{tr("裁决冲突 & 门禁试算发布", "Review Conflicts & Gated Publish")}</strong>
                      <p>{tr("在变更评审中一键裁决库表/代码/文档三方分歧、就地修改字段与 PII 标记，经 Savepoint 试算与评测门禁通过后原子发布。", "Resolve DB/code/doc conflicts, amend labels/PII inline, and atomically publish only after Savepoint preview and eval gates pass.")}</p>
                    </div>
                  </div>
                  <div className="guide-step-card">
                    <span className="guide-step-num">4</span>
                    <div>
                      <strong>{tr("业务问答 & Agent 消费", "Query Desk & Agent Consumption")}</strong>
                      <p>{tr("业务人员在「问答台」直接查数、导出并提单审批；外部 Agent 通过 CLI/MCP 渐进发现对象、调用只读算子、读取整篇场景手册并执行受控写动作。", "Business users ask questions and submit governed actions; external agents consume objects, operators, and full playbooks via CLI or MCP.")}</p>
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
                    "进入「构建与评审 → 1. 数据源」，支持 PostgreSQL、MySQL、DuckDB、ClickHouse、Snowflake、StarRocks、Hive、代码仓、文档目录/上传、免 OpenAPI 的 REST API 与外部 MCP 服务。",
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
                    {tr("开启定时巡检后，上游新增表/列或枚举变动会自动列在页面下方的结构漂移清单中，并可一键进入挖掘对齐。", "Enable auto-sync to detect upstream schema/enum drift automatically and align via incremental mining.")}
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
                <h3>{tr("为什么推荐用本机 Coding Agent 做完整挖掘？", "Why BYO Coding Agent (L1+L2) Mining?")}</h3>
                <p>
                  {tr(
                    "平台内置的「快速预扫（L1）」零模型依赖、毫秒级抽出全部物理表/列/主键/外键/PII/枚举漂移；而真正的企业业务语义（复杂状态机、前后端校验差异、治理指标 SQL、只读查询算子、概念 Wiki 与完整排查 Playbook）交给用户自带的 Claude Code / Codex / Antigravity 通过官方 onto-mine Skill 完成，既不锁死模型供应商，又能直接阅读本地私有代码仓。",
                    "Built-in L1 extracts 100% of physical schemas, keys, PII, FKs, and enum drift in milliseconds. Deep L2 semantics (state machines, validation drift, governed KPIs, query operators, Concept Wikis, and full Playbooks) are mined by your own Coding Agent via the bundled onto-mine Skill — zero vendor lock-in and full local repo access.",
                  )}
                </p>

                {renderCodeBlock(
                  "cli-setup",
                  tr("步骤 1：安装 CLI 并一键同步官方 Skills（onto-mine / onto-consume / onto-eval）", "Step 1: Install CLI & Auto-Sync Bundled Agent Skills"),
                  `uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"\nontopulse setup --url ${origin} --workspace ${ws}`,
                )}

                {renderCodeBlock(
                  "cli-daemon",
                  tr("步骤 2（可选）：启动本地守护进程，让 Studio 一键派发挖掘与评测任务", "Step 2 (Optional): Start Local Daemon for 1-Click Studio Dispatch"),
                  `ontopulse daemon start\n# 或者直接在你的 Claude Code / Codex / Antigravity 对话中说：\n# "请按照 onto-mine Skill 为当前工作空间 ${ws} 执行完整的 L1+L2 本体挖掘并提交提案"`,
                )}

                <div className="guide-callout">
                  <Terminal size={14} style={{ flexShrink: 0, marginTop: 2 }} />
                  <span>
                    {tr(
                      "提示：运行 ontopulse setup 时会自动把 onto-mine、onto-consume、onto-eval 三个标准 Skill 同步到你本机的 Agent 目录，无需手动拷贝提示词。",
                      "Tip: ontopulse setup automatically installs onto-mine, onto-consume, and onto-eval into your local agent skills directory.",
                    )}
                  </span>
                </div>

                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("mine")}>
                    {tr("前往挖掘与发布", "Open Mine & Publish")} <ArrowRight size={13} />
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
                    "任何挖掘提案（含对象、关系、指标、算子、场景手册与概念 Wiki）都不会直接污染线上，必须经过「构建与评审 → 3. 变更评审」确认后原子发布。",
                    "Every mining proposal (objects, relations, metrics, operators, playbooks, wikis) enters Review Workbench before touching production.",
                  )}
                </p>
                <ul className="guide-list">
                  <li>
                    <strong>{tr("P0 跨源冲突优先裁决：", "P0 Conflict Resolution: ")}</strong>
                    {tr("当数据库实时枚举与代码或 PRD 不一致时，系统会阻断发布并展示两边证据；可直接点击「按代码/库表口径确认」或「按业务文档口径确认」，也可在右侧评审助手现场只读查数核实。", "DB-vs-code-vs-doc mismatches block publish until resolved with 1-click choices or live read-only data probes in Review Copilot.")}
                  </li>
                  <li>
                    <strong>{tr("就地修订（无需打回重跑）：", "Inline Revision: ")}</strong>
                    {tr("发现中文名不准确、指标 SQL 需微调或某列漏标 PII 时，直接点「就地修订」修改并保存为已修订状态。", "Fix display names, SQL expressions, Markdown docs, or toggle PII flags inline without regenerating the entire proposal.")}
                  </li>
                  <li>
                    <strong>{tr("Savepoint 试算 + 评测门禁 + 随时回滚：", "Savepoint Preview, Eval Gate & Rollback: ")}</strong>
                    {tr("发布前自动在事务快照中试算回归评测；若线上发布后需回退，可在「本体资产 → 版本与视图」一键回滚至任意历史版本。", "Pre-publish Savepoint preview runs regression checks atomically; roll back to any prior snapshot anytime under Ontology Assets → Versions & Views.")}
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
                <h3>{tr("本体资产、场景手册（Playbook）与概念 Wiki", "Ontology Assets, Playbooks & Concept Wikis")}</h3>
                <p>
                  {tr(
                    "「本体资产」面向全员开放（非管理员可只读查阅），统一收敛了图谱探索、指标词典、非结构化知识与语义视图：",
                    "Ontology Assets is accessible to all workspace roles (read-only for consumers) and unifies the Explorer, Metrics, Playbooks/Wikis, and Semantic Views:",
                  )}
                </p>
                <ul className="guide-list">
                  <li>
                    <strong>{tr("大规模三视图探索器：", "3-Mode Explorer: ")}</strong>
                    {tr("支持「1 跳/2 跳焦点子图」「可搜索对象目录表」「域聚类与邻接矩阵」三种视图，上百个本体也不卡顿；右侧属性面板点「在问答台试查」会自动带入查询语句。", "Switch between Ego Focus Graph, Searchable Catalog Table, and Domain Matrix; click Test in Query Desk to jump with a prefilled query.")}
                  </li>
                  <li>
                    <strong>{tr("整篇场景手册（绝不切块）：", "Whole-Doc Playbooks (Never Chunked): ")}</strong>
                    {tr("把排障 SOP、合规排查流程整篇沉淀并绑定业务对象，消费侧 Agent 检索到后可一次读全，也支持从真实成功轨迹一键蒸馏生成提案。", "Store end-to-end SOPs whole so agents never lose critical steps to naive RAG chunking, or distill playbooks from successful traces.")}
                  </li>
                  <li>
                    <strong>{tr("5 原语概念 Wiki：", "5-Primitive Concept Wikis: ")}</strong>
                    {tr("每个对象、关系、算子、指标、动作均可挂载人机共读的业务释义文档，并支持在侧栏直接在线编辑和人工锁定。", "Attach human-and-agent readable Concept Wikis to objects, relations, operators, metrics, and actions with inline editing and human pinning.")}
                  </li>
                </ul>
                <div className="guide-actions-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => jump("live")}>
                    {tr("进入本体探索器", "Open Ontology Explorer")} <ArrowRight size={13} />
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => jump("playbooks")}>
                    {tr("查看场景手册", "Browse Playbooks")}
                  </button>
                </div>
              </div>
            )}

            {chapter === "serve_ops" && (
              <div className="guide-section">
                <h3>{tr("质量评测、受控写动作与多端 Agent 接入", "Eval Datasets, Governed Actions & Agent Serving")}</h3>
                <ul className="guide-list">
                  <li>
                    <strong>{tr("评测集与回归门禁：", "Eval Datasets & Gates: ")}</strong>
                    {tr("在「质量与动作 → 评测集」支持一键自动生成基线用例、CSV/JSONL 批量导入、单用例实时试跑，并在「评测结果」查看断言明细与 SQL。", "Auto-generate baseline cases, batch-import CSV/JSONL, dry-run single cases, and enforce release gates.")}
                  </li>
                  <li>
                    <strong>{tr("零表单业务动作：", "Zero-Form Governed Actions: ")}</strong>
                    {tr("在「质量与动作 → 业务动作」自动扫描 REST/MCP 可写接口，一键套用安全预设提审；执行走「预演 → 一/二级审批 → 回执对账」，在「我的待办」通过右侧抽屉一屏审批。", "Auto-discover REST/MCP write endpoints, apply safety presets, and review approvals + receipt reconciliation via the Action Inbox slide-over drawer.")}
                  </li>
                  <li>
                    <strong>{tr("访问凭证与告警通道：", "Credentials, OIDC & Signed Alerts: ")}</strong>
                    {tr("在「平台设置 → 访问凭证与接入」统一签发带表/行级权限和自动 PII 脱敏的密钥，复制 Claude Code / Cursor / CLI / MCP 片段即连即用；在「告警通知」可持久化配置钉钉/飞书加签和 Slack 通道，并在工作空间菜单一键导出/导入整空间资产包跨环境迁移。", "Issue table/row-scoped PII-redacted keys with 1-click Claude/Cursor/CLI/MCP snippets, configure signed DingTalk/Feishu/Slack alert channels, and export/import full workspace bundles across environments.")}
                  </li>
                </ul>
                {renderCodeBlock(
                  "cli-consume",
                  tr("消费侧 Agent 常用 CLI 渐进式披露命令", "Consumer Agent Progressive CLI Commands"),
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
