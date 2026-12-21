import { useCallback, useEffect, useMemo, useState, useRef, Suspense, lazy } from "react";
import {
  Activity,
  ListChecks,
  ChevronDown,
  Database,
  GitPullRequest,
  Inbox,
  Workflow,
  KeyRound,
  ScanSearch,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  Settings,
  X,
} from "lucide-react";
import { DecisionDesk } from "./components/DecisionDesk";
import { api, workspace, type Identity } from "./api";
import { approve, askText } from "./components/dialog";
import { Alerts, PlatformAccess } from "./components/Operations";
import { ActionInbox } from "./components/ActionInbox";
import { ActionDefinitions } from "./components/ActionDefinitions";
import { AddSourceModal } from "./components/AddSourceModal";
import type { GovernanceSection } from "./components/GovernanceCenter";

import { PlaygroundPanel } from "./components/PlaygroundPanel";

import type {
  ChangesetDetail,
  ChangesetSummary,
  DataSource,
  EvalRun,
  Namespace,
  OntologyInfo,
} from "./types";

const ReviewWorkbench = lazy(() =>
  import("./components/ReviewWorkbench").then((m) => ({ default: m.ReviewWorkbench })),
);
const LivingGraphView = lazy(() =>
  import("./components/LivingGraphView").then((m) => ({ default: m.LivingGraphView })),
);
const GovernanceCenter = lazy(() =>
  import("./components/GovernanceCenter").then((m) => ({ default: m.GovernanceCenter })),
);
const PlaybooksView = lazy(() =>
  import("./components/PlaybooksView").then((m) => ({ default: m.PlaybooksView })),
);

type ActiveView =
  | "inbox"
  | "actions"
  | "access"
  | "alerts"
  | "audit"
  | "desk"
  | "mine"
  | "scenarios"
  | "live"
  | "review"
  | "ontologies"
  | "metrics"
  | "playbooks"
  | "sources"
  | "playground"
  | "serving"
  | "eval"
  | "settings";

const VIEW_META: Record<ActiveView, { group: string; label: string }> = {
  inbox: { group: "业务", label: "我的待办" },
  actions: { group: "配置", label: "业务动作" },
  access: { group: "平台设置", label: "用户与权限" },
  alerts: { group: "平台设置", label: "告警通知" },
  audit: { group: "平台设置", label: "审计日志" },
  desk: { group: "业务", label: "决策台" },
  mine: { group: "本体", label: "本体挖掘" },
  scenarios: { group: "本体评测", label: "评测场景" },
  live: { group: "本体", label: "本体图谱" },
  review: { group: "本体挖掘", label: "变更评审" },
  ontologies: { group: "本体图谱", label: "本体目录" },
  metrics: { group: "本体图谱", label: "指标口径" },
  playbooks: { group: "本体图谱", label: "场景手册" },
  sources: { group: "配置", label: "数据源" },
  playground: { group: "本体评测", label: "检索验证" },
  serving: { group: "配置", label: "Agent 接入" },
  eval: { group: "本体", label: "本体评测" },
  settings: { group: "平台设置", label: "助手与运行端" },
};

export function App() {
  const [namespaces, setNamespaces] = useState<Namespace[]>([]);
  const [activeNs, setActiveNs] = useState<string>("");
  const currentSpace = useRef(activeNs);
  currentSpace.current = activeNs;
  const [loadedSpace, setLoadedSpace] = useState("");
  const [view, setView] = useState<ActiveView>("desk");
  const [oidc, setOidc] = useState(false);
  useEffect(() => {
    void api
      .options()
      .then((options) => setOidc(options.oidc))
      .catch(() => setOidc(false));
  }, []);
  const [identity, setIdentity] = useState<Identity>();
  const role = identity?.role;
  const admin = role === "admin";
  const builder = admin || role === "data_engineer";
  const reviewer = admin || role === "steward";
  const [todoCount, setTodoCount] = useState(0);
  useEffect(() => {
    setTodoCount(0);
    if (!activeNs || !role || view === "inbox") return;
    let alive = true;
    const load = () =>
      workspace<{ count: number }>(activeNs, "action-requests?count=true")
        .then((r) => {
          if (alive) setTodoCount(r.count);
        })
        .catch(() => {
          if (alive) setTodoCount(0);
        });
    void load();
    const timer = window.setInterval(() => {
      if (!document.hidden) void load();
    }, 30000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [activeNs, role, view]);
  const platformViews: ActiveView[] = admin
    ? ["access", "settings", "alerts", "audit"]
    : role === "steward"
      ? ["alerts", "audit"]
      : ["alerts"];
  const platform = platformViews.includes(view);
  const showWorkbench = !!role && role !== "consumer";
  useEffect(() => {
    api
      .identity()
      .then(setIdentity)
      .catch(() => setLocked(true));
  }, []);
  const [locked, setLocked] = useState(false);
  const [attempt, setAttempt] = useState("");
  useEffect(() => {
    const lock = () => {
      setIdentity(undefined);
      setLocked(true);
    };
    window.addEventListener("need-admin", lock);
    return () => window.removeEventListener("need-admin", lock);
  }, []);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => window.innerWidth <= 760);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 760px)");
    const update = () => setSidebarCollapsed(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  function navigate(next: ActiveView) {
    setStatusBanner("");
    setView(next);
    if (window.innerWidth <= 760) setSidebarCollapsed(true);
  }

  const [sources, setSources] = useState<DataSource[]>([]);
  const [changesets, setChangesets] = useState<ChangesetSummary[]>([]);
  const [activeCsId, setActiveCsId] = useState<string>("");
  const [csDetail, setCsDetail] = useState<ChangesetDetail | null>(null);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);

  const [ontologies, setOntologies] = useState<OntologyInfo[]>([]);
  const [evalRuns, setEvalRuns] = useState<EvalRun[]>([]);
  const [drift, setDrift] = useState<Record<string, unknown> | null>(null);

  const [showAddSource, setShowAddSource] = useState(false);
  const [busy, setBusy] = useState(false);
  const [statusBanner, setStatusBanner] = useState<string>("");

  const loadNamespaces = useCallback(async () => {
    if (!identity) return;
    const list = await api.listNamespaces();
    setNamespaces(list);
    if (list.length > 0 && !activeNs) {
      setActiveNs(list[0].slug);
    }
  }, [activeNs, identity]);

  const loadWorkspace = useCallback(
    async (slug: string) => {
      if (!slug || !role) return;
      if (role === "consumer") {
        setLoadedSpace(slug);
        return;
      }
      const [srcList, csList, ontoList, runList, driftRes] = await Promise.all([
        api.listSources(slug),
        api.listChangesets(slug),
        api.listOntologies(slug),
        api.listEvalRuns(slug),
        api.getDrift(slug),
      ]);
      if (currentSpace.current !== slug) return;
      setLoadedSpace(slug);
      setSources(srcList);
      setChangesets(csList);
      setOntologies(ontoList);
      setEvalRuns(runList);
      setDrift(driftRes);

      if (csList.length > 0) {
        const targetId = csList[0].id;
        setActiveCsId(targetId);
        const detail = await api.getChangesetDetail(slug, targetId);
        if (currentSpace.current !== slug) return;
        setCsDetail(detail);
        if (detail.agenda.next_recommended_item) {
          setSelectedItemId(detail.agenda.next_recommended_item.id);
        } else if (detail.items.length > 0) {
          setSelectedItemId(detail.items[0].id);
        }
      } else {
        setActiveCsId("");
        setCsDetail(null);
        setSelectedItemId(null);
      }
    },
    [role],
  );

  useEffect(() => {
    void loadNamespaces().catch((e) => setStatusBanner(e.message));
  }, [loadNamespaces]);

  useEffect(() => {
    if (activeNs) {
      void loadWorkspace(activeNs).catch((e) => setStatusBanner(e.message));
    }
  }, [activeNs, loadWorkspace]);

  // Gently poll sources & changesets every 30s so background worker auto-drift drafts appear live
  useEffect(() => {
    if (!activeNs || !role || role === "consumer") return;
    const timer = window.setInterval(async () => {
      if (document.visibilityState !== "visible" || busy) return;
      try {
        const [srcList, csList, driftRes] = await Promise.all([
          api.listSources(activeNs),
          api.listChangesets(activeNs),
          api.getDrift(activeNs),
        ]);
        if (currentSpace.current !== activeNs) return;
        setSources(srcList);
        setChangesets(csList);
        setDrift(driftRes);
      } catch {
        // silent background poll
      }
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [activeNs, busy, role]);

  const refreshChangeset = async (csId = activeCsId) => {
    if (!activeNs || !csId) return;
    const detail = await api.getChangesetDetail(activeNs, csId);
    const catalog = await api.listOntologies(activeNs);
    if (currentSpace.current !== activeNs) return;
    setCsDetail(detail);
    setOntologies(catalog);
  };

  const handleCreateNamespace = async () => {
    const rawSlug = await askText("工作空间标识（小写字母、数字或短横线，如 erp-prod）");
    if (!rawSlug || !rawSlug.trim()) return;
    const slug = rawSlug
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_-]/g, "-");
    const name = await askText("工作空间显示名称", slug);
    if (!name) return;
    setBusy(true);
    try {
      await api.createNamespace(slug, name);
      await loadNamespaces();
      setActiveNs(slug);
      navigate("mine");
      setStatusBanner(`已创建空间 ${name}（${slug}），并初始化内置系统本体。`);
    } catch (e) {
      setStatusBanner(`创建失败：${String(e)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleBootstrapDemo = async () => {
    setBusy(true);
    setStatusBanner("正在核对订单、履约记录和业务规范…");
    try {
      let targetSlug = activeNs;
      if (!targetSlug) {
        targetSlug = "oms-demo";
        try {
          await api.createNamespace(targetSlug, "OMS 企业示范空间");
        } catch {
          // namespace may already exist
        }
        await loadNamespaces();
        setActiveNs(targetSlug);
      }
      const res = await api.bootstrapDemo(targetSlug);
      if (!res.ok) throw new Error("未找到示例，请检查部署中的 examples 目录");
      await loadWorkspace(targetSlug);
      navigate("mine");
      setStatusBanner("订单示例已就绪。请先核对分歧，系统会按你的选择试算。");
    } catch (e) {
      setStatusBanner(`初始化失败：${String(e)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleSendChat = async (message: string) => {
    if (!activeNs || !activeCsId) return;
    setBusy(true);
    try {
      await api.chatCopilot(activeNs, activeCsId, message, selectedItemId);
      await refreshChangeset(activeCsId);
    } finally {
      setBusy(false);
    }
  };

  const handleBatchApproveP2 = async () => {
    if (!activeNs || !activeCsId) return;
    setBusy(true);
    try {
      const r = await api.batchApproveP2(activeNs, activeCsId);
      setStatusBanner(`已批量确认 ${r.approved_count} 项 P2 高置信度映射。`);
      await refreshChangeset(activeCsId);
    } finally {
      setBusy(false);
    }
  };

  const handlePublish = async () => {
    if (!activeNs || !activeCsId) return;
    setBusy(true);
    try {
      const trial = await api.preview(activeNs, activeCsId);
      if (!trial.ready)
        throw new Error(
          trial.unresolved ? "还有待裁决的口径分歧" : "有检查未通过，" + trial.failures.join("、"),
        );
      if (
        !(await approve(
          `试算通过 ${trial.passed}/${trial.checks} 项检查，含 ${trial.business.length} 项业务样本。确认发布全部未拒绝的变更？`,
        ))
      )
        return;
      const res = await api.publishChangeset(activeNs, activeCsId, true, trial.digest);
      const metricsPub = Number(res.metrics_published || 0);
      setStatusBanner(
        `本体 v${String(res.published_version)} 已发布：${String(res.classes_published)} 个类、${String(
          res.relations_published,
        )} 条关系` +
          (metricsPub > 0 ? `、${metricsPub} 项治理指标` : "") +
          `，W3C 校验${res.w3c_valid ? "通过" : "发现问题"}。`,
      );
      await loadWorkspace(activeNs);
    } catch (e) {
      setStatusBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleItemDecision = async (itemId: string, status: "approved" | "rejected") => {
    if (!activeNs || !activeCsId) return;
    setBusy(true);
    try {
      await api.updateItemDecision(activeNs, activeCsId, itemId, status, `Studio 手动标记 ${status}`);
      await refreshChangeset(activeCsId);
    } finally {
      setBusy(false);
    }
  };

  const activeNsObj = useMemo(
    () => namespaces.find((n) => n.slug === activeNs) || null,
    [namespaces, activeNs],
  );

  const driftEvents = (drift?.drifts as Array<Record<string, unknown>> | undefined) || [];
  const driftHasChanges = Boolean(drift?.has_drift) || driftEvents.length > 0;
  const currentMeta = VIEW_META[view];

  const pendingChanges = changesets.filter((c) => {
    if (!["draft", "in_review"].includes(c.status)) return false;
    const base = c.summary_json.base_version;
    const target = ontologies.find((o) => o.id === c.ontology_id);
    return base == null || target?.status !== "published" || target.version === base;
  });
  const pendingCount = pendingChanges.length;
  const lastRun = evalRuns.find((run) => !run.is_preview && run.total_scenarios > 0);
  const failures = lastRun ? lastRun.total_scenarios - lastRun.passed_scenarios : 0;
  type NavItem = {
    key: ActiveView;
    icon: typeof Activity;
    visible: boolean;
    badge?: string | number;
    tabs?: ActiveView[];
  };
  const groups: { label: string; items: NavItem[] }[] = [
    {
      label: "业务",
      items: [
        { key: "desk", icon: Activity, visible: true },
        { key: "inbox", icon: Inbox, visible: !!activeNs, badge: todoCount },
      ],
    },
    {
      label: "本体",
      items: [
        { key: "live", icon: Network, visible: admin, tabs: ["live", "ontologies", "metrics", "playbooks"],
          badge: driftHasChanges ? "漂移" : undefined },
        { key: "mine", icon: ScanSearch, visible: builder, badge: pendingCount,
          tabs: admin ? ["mine", "review"] : undefined },
        { key: "review", icon: GitPullRequest, visible: role === "steward", badge: pendingCount },
        { key: "eval", icon: ListChecks, visible: showWorkbench, badge: failures ? `${failures} 未通过` : undefined,
          tabs: reviewer ? ["eval", "scenarios", "playground"] : ["eval", "playground"] },
      ],
    },
    {
      label: "配置",
      items: [
        { key: "sources", icon: Database, visible: builder },
        { key: "actions", icon: Workflow, visible: showWorkbench },
        { key: "serving", icon: KeyRound, visible: admin },
      ],
    },
  ];
  const parent = groups.flatMap((g) => g.items)
    .find((item) => item.visible && (item.key === view || item.tabs?.includes(view)));
  const tabs = platform ? platformViews : parent?.tabs;
  const isGovernanceView =
    view === "ontologies" || view === "metrics" || view === "serving" ||
    view === "eval" || view === "scenarios" || view === "settings";
  const needsSpace = !activeNs && view !== "desk" && view !== "mine";
  const tabLabels: Partial<Record<ActiveView, string>> = {
    live: "图谱视图", mine: "挖掘与发布", eval: "评测结果",
  };

  return (
    <div className="app-shell">
      {locked && (
        <div className="desk-lock">
          <form
            onSubmit={async (e) => {
              e.preventDefault();

              try {
                await api.login(attempt.trim());
                location.reload();
              } catch {
                setStatusBanner("凭据无效或服务不可达，请重试");
              }
            }}
          >
            <h2>登录工作台</h2>
            <p>用工作空间密钥或管理员密钥登录，会话有效期为 8 小时。</p>
            <input
              required
              type="password"
              aria-label="登录密钥"
              value={attempt}
              onChange={(e) => setAttempt(e.target.value)}
            />
            <p role="alert">{statusBanner}</p>
            <button className="btn btn-primary">进入工作台</button>
            {oidc && <a href="/api/v1/session/oidc">企业登录</a>}
          </form>
        </div>
      )}
      {/* ================================================================
          Enterprise Collapsible Left Navigation Sidebar
          ================================================================ */}
      <aside className={`app-sidebar ${sidebarCollapsed ? "collapsed" : ""}`}>
        <div className="sidebar-brand-row">
          {!sidebarCollapsed && (
            <div className="brand">
              <span className="brand-mark">OP</span>
              <span>onto-pulse</span>
            </div>
          )}
          <button
            className="btn btn-ghost btn-icon"
            onClick={() => setSidebarCollapsed((v) => !v)}
            title={sidebarCollapsed ? "展开导航栏" : "折叠导航栏"}
            aria-label={sidebarCollapsed ? "展开导航栏" : "折叠导航栏"}
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen size={16} strokeWidth={1.5} />
            ) : (
              <PanelLeftClose size={16} strokeWidth={1.5} />
            )}
          </button>
        </div>

        {/* Workspace Switcher */}
        <div className="sidebar-ns">
          {sidebarCollapsed ? (
            <button
              className="btn btn-ghost btn-icon"
              onClick={() => setSidebarCollapsed(false)}
              title={activeNsObj ? `当前空间：${activeNsObj.name}` : "选择工作空间"}
            >
              <span
                className="brand-mark"
                style={{
                  background: "var(--bg-surface)",
                  color: "var(--ink-primary)",
                  border: "1px solid var(--border-strong)",
                }}
              >
                {(activeNsObj?.name || "O").slice(0, 1).toUpperCase()}
              </span>
            </button>
          ) : (
            <>
              {namespaces.length > 0 && (
                <div className="workspace-picker">
                  <select
                    className="ns-select"
                    aria-label="切换工作空间"
                    title={activeNsObj ? `${activeNsObj.name} · ${activeNsObj.slug}` : undefined}
                    value={activeNs}
                    onChange={(e) => {
                      setStatusBanner("");
                      setSources([]);
                      setChangesets([]);
                      setCsDetail(null);
                      setActiveCsId("");
                      setSelectedItemId(null);
                      setOntologies([]);
                      setEvalRuns([]);
                      setLoadedSpace("");
                      setActiveNs(e.target.value);
                    }}
                  >
                    {namespaces.map((ns) => (
                      <option key={ns.id} value={ns.slug}>
                        {ns.name} · {ns.slug}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={16} aria-hidden="true" />
                </div>
              )}
              <button
                className="btn btn-ghost btn-icon"
                style={{ flexShrink: 0 }}
                disabled={busy}
                hidden={!admin}
                onClick={handleCreateNamespace}
                title="新建工作空间"
                aria-label="新建工作空间"
              >
                <Plus size={16} strokeWidth={1.5} />
              </button>
            </>
          )}
        </div>

        <nav className="sidebar-nav" aria-label="主导航">
          {groups.map(({ label, items }, groupIndex) => {
            const visible = items.filter((item) => item.visible);
            if (!visible.length) return null;
            return (
              <div className="sidebar-group" key={label}>
                {groupIndex > 0 && (sidebarCollapsed
                  ? <div className="sidebar-divider" />
                  : <div className="sidebar-group-label">{label}</div>)}
                {visible.map(({ key, icon: Icon, badge }) => {
                  const title = VIEW_META[key].label;
                  const active = parent?.key === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      className={`sidebar-item${active ? " active" : ""}`}
                      aria-label={title}
                      aria-current={active ? "page" : undefined}
                      title={sidebarCollapsed ? title : undefined}
                      onClick={() => navigate(key)}
                    >
                      <Icon size={17} strokeWidth={1.65} />
                      <span className="sidebar-item-label">{sidebarCollapsed && key === "serving" ? "Agent" : title}</span>
                      {!sidebarCollapsed && !!badge && <span className="sidebar-item-count">{badge}</span>}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {/* Account and platform settings */}
        <div className="sidebar-footer">
          {identity?.actor !== "local" && (
            <button
              title="退出登录"
              className="sidebar-item"
              onClick={() => api.logout().then(() => location.reload())}
            >
              <KeyRound size={16} />
              {!sidebarCollapsed && "退出登录"}
            </button>
          )}
          {showWorkbench && (
            <button
              type="button"
              className={`sidebar-item ${platform ? "active" : ""}`}
              onClick={() => navigate(admin ? "settings" : role === "steward" ? "audit" : "alerts")}
              title="平台设置"
            >
              <Settings size={16} />
              {!sidebarCollapsed && <span className="sidebar-item-label">平台设置</span>}
            </button>
          )}
        </div>
      </aside>

      {/* ================================================================
          Right Main Column: 48px Breadcrumb Bar + Active View
          ================================================================ */}
      <div className="app-main">
        <header className="context-bar">
          <div className="breadcrumb">
            <span className="breadcrumb-muted" title={activeNsObj?.name || activeNs}>
              {activeNsObj?.name || activeNs || "未选择空间"}
            </span>
            <span className="breadcrumb-sep">/</span>
            {currentMeta.group !== "本体" && (
              <>
                <span className="breadcrumb-muted">{currentMeta.group}</span>
                <span className="breadcrumb-sep">/</span>
              </>
            )}
            <span className="breadcrumb-current">{currentMeta.label}</span>
          </div>

          <div className="context-actions">
            {view === "sources" && (
              <button
                className="btn btn-primary"
                disabled={busy || !activeNs}
                onClick={() => setShowAddSource(true)}
              >
                <Plus size={15} strokeWidth={1.5} /> 添加数据源
              </button>
            )}
            {activeNs && (
              <button
                className="btn btn-ghost btn-icon"
                disabled={busy}
                onClick={() => void loadWorkspace(activeNs)}
                title="刷新工作区"
                aria-label="刷新工作区"
              >
                <RefreshCw size={15} strokeWidth={1.5} />
              </button>
            )}
          </div>
        </header>

        {statusBanner && (
          <div className="status-strip">
            <div className="status-strip-text">
              <span className="status-dot accent" />
              <span>{statusBanner}</span>
            </div>
            <button
              className="btn btn-ghost btn-icon"
              onClick={() => setStatusBanner("")}
              aria-label="关闭通知"
            >
              <X size={14} strokeWidth={1.5} />
            </button>
          </div>
        )}

        {tabs && !needsSpace && (
          <nav className="platform-tabs" aria-label={platform ? "平台设置" : VIEW_META[tabs[0]].label}>
            {tabs.map((v) => (
              <button key={v} aria-current={view === v ? "page" : undefined} onClick={() => navigate(v)}>
                {tabLabels[v] || VIEW_META[v].label}
              </button>
            ))}
          </nav>
        )}
        {identity && activeNs && view === "inbox" && (
          <ActionInbox key={activeNs} ns={activeNs} onCount={setTodoCount} />
        )}
        {platform && activeNs && view === "audit" && (
          <ActionInbox key={"audit:" + activeNs} ns={activeNs} audit />
        )}
        {platform && activeNs && view === "alerts" && <Alerts key={activeNs} ns={activeNs} />}
        {admin && activeNs && view === "access" && <PlatformAccess key={activeNs} ns={activeNs} />}
        {needsSpace && (
          <main className="empty-state">
            <h2>先创建工作空间</h2>
            <p>{admin
              ? "创建工作空间后，从「本体挖掘」接入数据、核对并发布本体。也可以先用订单示例体验。"
              : "请联系管理员分配工作空间。"}</p>
            {admin && <div className="action-buttons">
              <button className="btn btn-primary" disabled={busy} onClick={handleCreateNamespace}>创建工作空间</button>
              <button className="btn" disabled={busy} onClick={handleBootstrapDemo}>用订单示例体验</button>
            </div>}
          </main>
        )}
        {showWorkbench && activeNs && view === "actions" && (
          <ActionDefinitions
            key={activeNs}
            ns={activeNs}
            admin={admin}
            adminOrBuilder={admin || role === "data_engineer"}
            sources={sources}
            ontologies={ontologies}
            refresh={() => loadWorkspace(activeNs)}
            inbox={() => navigate("inbox")}
          />
        )}
        {identity && (view === "desk" || view === "mine") && loadedSpace === activeNs && (
          <DecisionDesk
            role={identity.role}
            mining={view === "mine"}
            openMining={() => navigate("mine")}
            openSources={() => navigate("sources")}
            openEvaluation={() => navigate("eval")}
            openGraph={admin ? () => navigate("live") : undefined}
            key={activeNs}
            ns={activeNs}
            sources={sources}
            changes={pendingChanges}
            ontologies={ontologies}
            runs={evalRuns}
            busy={busy}
            refresh={() => {
              setStatusBanner("");
              return loadWorkspace(activeNs);
            }}
            demo={handleBootstrapDemo}
            add={() => (activeNs ? setShowAddSource(true) : void handleCreateNamespace())}
            settings={() => navigate("settings")}
            inbox={() => navigate("inbox")}
            review={async (id) => {
              await refreshChangeset(id);
              if (currentSpace.current === activeNs) {
                setActiveCsId(id);
                navigate("review");
              }
            }}
          />
        )}
        <Suspense fallback={<p role="status">正在打开工作区…</p>}>
          {/* View 0: 本体图谱 */}
          {view === "live" && activeNs && (
            <LivingGraphView
              key={activeNs}
              namespaceSlug={activeNs}
              onJumpToReview={async (csId) => {
                if (csId) {
                  setActiveCsId(csId);
                  await refreshChangeset(csId);
                }
                navigate("review");
              }}
              onJumpToMining={() => navigate("mine")}
              onJumpToSources={() => navigate("sources")}
              onJumpToPlayground={() => navigate("playground")}
              onBanner={setStatusBanner}
            />
          )}

          {/* View 0b: 场景手册与概念 Wiki */}
          {view === "playbooks" && activeNs && (
            <PlaybooksView
              key={`pb-${activeNs}`}
              namespaceSlug={activeNs}
              onJumpToReview={async (csId) => {
                if (csId) {
                  setActiveCsId(csId);
                  await refreshChangeset(csId);
                }
                navigate("review");
              }}
              onBanner={setStatusBanner}
            />
          )}

          {/* View 1: 变更评审 (Guided Decision-First Review Workbench) */}
          {view === "review" && reviewer && activeNs && (
            <ReviewWorkbench
              sources={sources}
              changesets={changesets}
              activeCsId={activeCsId}
              csDetail={csDetail}
              selectedItemId={selectedItemId}
              busy={busy}
              onSelectChangeset={async (csId) => {
                setActiveCsId(csId);
                const detail = await api.getChangesetDetail(activeNs, csId);
                if (currentSpace.current !== activeNs) return;
                setCsDetail(detail);
                if (detail.agenda.next_recommended_item) {
                  setSelectedItemId(detail.agenda.next_recommended_item.id);
                } else if (detail.items.length > 0) {
                  setSelectedItemId(detail.items[0].id);
                }
              }}
              onSelectItem={setSelectedItemId}
              onItemDecision={handleItemDecision}
              onBatchApproveP2={handleBatchApproveP2}
              onPublish={handlePublish}
              onSendChat={handleSendChat}
              onOpenMining={admin ? () => navigate("mine") : undefined}
            />
          )}

          {/* View 2: 数据源 (Keep Data In Place + Zero-Config Auto Sync) */}
          {view === "sources" && activeNs && (
            <div className="page-scroll">
              <div className="page-container">
                <div className="page-header">
                  <div>
                    <h1 className="page-title">数据源连接</h1>
                    <p className="page-subtitle">
                      按需读取业务数据，定期巡检来源变化。支持关系型数据库、湖仓、代码库、文档、REST API
                      与外部 MCP
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    {admin && !sources.length && (
                      <button className="btn" disabled={busy} onClick={handleBootstrapDemo}>
                        用订单示例体验
                      </button>
                    )}
                    {sources.length > 0 && (
                      <button className="btn" disabled={busy} onClick={() => navigate("mine")}>
                        <ScanSearch size={15} /> 前往本体挖掘
                      </button>
                    )}
                  </div>
                </div>

                <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                  {sources.length === 0 ? (
                    <div style={{ padding: "36px 24px", textAlign: "center", color: "var(--ink-muted)" }}>
                      尚未连接数据源，点击右上角「添加数据源」接入你的数据库、代码库、文档或 API。
                    </div>
                  ) : (
                    <table className="table-clean">
                      <thead>
                        <tr>
                          <th>名称</th>
                          <th>类型</th>
                          <th>自动增量巡检</th>
                          <th>上次变更</th>
                          <th>状态</th>
                          <th style={{ textAlign: "right" }}>操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {sources.map((s) => {
                          const chg = s.last_change_summary || {};
                          const added = Number(chg.assets_added || 0) + Number(chg.chunks_added || 0);
                          const mod = Number(chg.assets_modified || 0) + Number(chg.chunks_modified || 0);
                          const rem = Number(chg.assets_removed || 0);
                          const hasChg = Boolean(chg.has_meaningful_changes);
                          const currentInterval = s.auto_sync_enabled ? s.sync_interval_minutes : 0;

                          return (
                            <tr key={s.id}>
                              <td>
                                <div style={{ fontWeight: 500 }}>{s.name}</div>
                                {s.description && (
                                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                                    {s.description}
                                  </div>
                                )}
                              </td>
                              <td>
                                <span className="tag mono">{s.kind}</span>
                              </td>
                              <td>
                                <select
                                  className="ns-select"
                                  style={{ height: 28, fontSize: 12, maxWidth: 136 }}
                                  aria-label={`${s.name} 自动同步周期`}
                                  value={String(currentInterval)}
                                  disabled={busy}
                                  onChange={async (e) => {
                                    const mins = Number(e.target.value);
                                    setBusy(true);
                                    try {
                                      await api.updateSourceSchedule(activeNs, s.id, {
                                        auto_sync_enabled: mins > 0,
                                        sync_interval_minutes: mins,
                                      });
                                      await loadWorkspace(activeNs);
                                      setStatusBanner(
                                        mins > 0
                                          ? `已将 ${s.name} 自动增量巡检调整为每 ${mins} 分钟。`
                                          : `已将 ${s.name} 设为仅手动扫描。`,
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  <option value="5">每 5 分钟</option>
                                  <option value="15">每 15 分钟</option>
                                  <option value="30">每 30 分钟</option>
                                  <option value="60">每小时</option>
                                  <option value="360">每 6 小时</option>
                                  <option value="1440">每天</option>
                                  <option value="0">仅手动</option>
                                </select>
                              </td>
                              <td
                                className="tabular"
                                style={{ fontSize: 12, color: "var(--ink-secondary)" }}
                              >
                                {!s.last_synced_at ? (
                                  <span style={{ color: "var(--ink-muted)" }}>未扫描</span>
                                ) : hasChg ? (
                                  <span className="tag tag-accent mono tabular">
                                    +{added} / ~{mod}
                                    {rem > 0 ? ` / -${rem}` : ""}
                                  </span>
                                ) : (
                                  <span style={{ color: "var(--ink-muted)" }}>结构无变化</span>
                                )}
                              </td>
                              <td>
                                <span
                                  className={`tag ${
                                    s.sync_status === "ready"
                                      ? "tag-positive"
                                      : s.sync_status === "error" || s.sync_status === "failed"
                                        ? "tag-negative"
                                        : ""
                                  }`}
                                >
                                  <span
                                    className={`status-dot ${
                                      s.sync_status === "ready"
                                        ? "positive"
                                        : s.sync_status === "error" || s.sync_status === "failed"
                                          ? "negative"
                                          : "neutral"
                                    }`}
                                  />
                                  {s.sync_status}
                                </span>
                              </td>
                              <td style={{ textAlign: "right" }}>
                                <button
                                  className="btn btn-sm"
                                  disabled={busy}
                                  onClick={async () => {
                                    setBusy(true);
                                    try {
                                      const res = await api.scanSource(activeNs, s.id);
                                      await loadWorkspace(activeNs);
                                      setStatusBanner(
                                        res.has_meaningful_changes
                                          ? `数据源 ${s.name} 检测到上游变化，已自动生成增量提案。`
                                          : `数据源 ${s.name} 扫描完成，结构无变化。`,
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  <RefreshCw size={13} strokeWidth={1.5} /> 立即扫描
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>

                {drift && (
                  <>
                    <div className="stat-row">
                      <div className="stat-card">
                        <div className="stat-label">上游漂移状态</div>
                        <div className="stat-value" style={{ fontSize: 18 }}>
                          {driftHasChanges ? "检测到变更" : "结构一致"}
                        </div>
                      </div>
                      <div className="stat-card">
                        <div className="stat-label">已接入数据源</div>
                        <div className="stat-value">{sources.length}</div>
                      </div>
                      <div className="stat-card">
                        <div className="stat-label">漂移条目</div>
                        <div className="stat-value">{driftEvents.length}</div>
                      </div>
                    </div>

                    {driftEvents.length > 0 && (
                      <div className="card">
                        <div className="card-header">
                          <h2 className="card-title">漂移详情</h2>
                        </div>
                        <pre className="code-block">{JSON.stringify(drift, null, 2)}</pre>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}

          {/* View 3: 检索验证 */}
          {view === "playground" && activeNs && <PlaygroundPanel namespaceSlug={activeNs} />}

          {/* 本体目录、指标口径、Agent 接入、评测和运行端 */}
          {isGovernanceView && activeNs && (
            <GovernanceCenter
              key={activeNs + ":" + view}
              builder={builder}
              admin={admin}
              onMining={() => navigate(builder ? "mine" : "desk")}
              onDesk={() => navigate("desk")}
              pendingCount={pendingCount}
              section={view as GovernanceSection}
              namespaceSlug={activeNs}
              ontologies={ontologies}
              evalRuns={evalRuns}
              onRefresh={() => loadWorkspace(activeNs)}
              onBanner={setStatusBanner}
            />
          )}
        </Suspense>
      </div>

      {showAddSource && activeNs && (
        <AddSourceModal
          namespaceSlug={activeNs}
          onClose={() => setShowAddSource(false)}
          onCreated={async (mine) => {
            navigate("mine");
            setStatusBanner("扫描完成。");
            if (mine) {
              const domain = ontologies.find((o) => o.kind === "induced" && o.slug !== "manual");
              try {
                await api.runMining(activeNs, domain?.slug || "enterprise-domain", domain?.name);
                setStatusBanner("本体挖掘完成。请核对分歧并试算。");
              } catch (e) {
                setStatusBanner("扫描已完成，本体挖掘失败。" + String(e));
              }
            }
            await loadWorkspace(activeNs);
          }}
        />
      )}
    </div>
  );
}
