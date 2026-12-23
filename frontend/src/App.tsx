import { useCallback, useEffect, useMemo, useState, useRef, Suspense, lazy } from "react";
import {
  Activity,
  ListChecks,
  Database,
  GitPullRequest,
  Inbox,
  Workflow,
  KeyRound,
  Moon,
  ScanSearch,
  Search,
  Sun,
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
import { LanguageSwitcher, useI18n } from "./i18n";
import { approve, askText } from "./components/dialog";
import { Alerts, PlatformAccess } from "./components/Operations";
import { ActionInbox } from "./components/ActionInbox";
import { ActionDefinitions } from "./components/ActionDefinitions";
import { AddSourceModal } from "./components/AddSourceModal";
import { CommandPalette } from "./components/CommandPalette";
import { WorkspacePicker } from "./components/WorkspacePicker";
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

const VIEW_META: Record<
  ActiveView,
  { group: string; groupEn: string; label: string; labelEn: string }
> = {
  inbox: { group: "业务", groupEn: "Business", label: "我的待办", labelEn: "My Inbox" },
  actions: { group: "配置", groupEn: "Configure", label: "业务动作", labelEn: "Actions" },
  access: { group: "平台设置", groupEn: "Settings", label: "用户与权限", labelEn: "Users & Access" },
  alerts: { group: "平台设置", groupEn: "Settings", label: "告警通知", labelEn: "Alerts" },
  audit: { group: "平台设置", groupEn: "Settings", label: "审计日志", labelEn: "Audit Log" },
  desk: { group: "业务", groupEn: "Business", label: "决策台", labelEn: "Decision Desk" },
  mine: { group: "本体", groupEn: "Ontology", label: "本体挖掘", labelEn: "Mining" },
  scenarios: { group: "本体评测", groupEn: "Evaluation", label: "评测集", labelEn: "Eval Datasets" },
  live: { group: "本体", groupEn: "Ontology", label: "本体图谱", labelEn: "Ontology Graph" },
  review: { group: "本体挖掘", groupEn: "Mining", label: "变更评审", labelEn: "Review Workbench" },
  ontologies: { group: "本体图谱", groupEn: "Ontology Graph", label: "本体版本", labelEn: "Ontologies" },
  metrics: { group: "本体图谱", groupEn: "Ontology Graph", label: "指标口径", labelEn: "Metrics" },
  playbooks: { group: "本体图谱", groupEn: "Ontology Graph", label: "场景手册", labelEn: "Playbooks" },
  sources: { group: "配置", groupEn: "Configure", label: "数据源", labelEn: "Data Sources" },
  playground: { group: "本体评测", groupEn: "Evaluation", label: "检索验证", labelEn: "Playground" },
  serving: { group: "配置", groupEn: "Configure", label: "Agent 接入", labelEn: "Agent Serving" },
  eval: { group: "本体", groupEn: "Ontology", label: "本体评测", labelEn: "Evaluation" },
  settings: { group: "平台设置", groupEn: "Settings", label: "助手与运行端", labelEn: "Runtimes & LLM" },
};

export function App() {
  const { lang, tr } = useI18n();
  const viewLabel = (v: ActiveView) => (lang === "en" ? VIEW_META[v].labelEn : VIEW_META[v].label);
  const viewGroup = (v: ActiveView) => (lang === "en" ? VIEW_META[v].groupEn : VIEW_META[v].group);
  const [namespaces, setNamespaces] = useState<Namespace[]>([]);
  const [activeNs, setActiveNs] = useState<string>("");
  const currentSpace = useRef(activeNs);
  currentSpace.current = activeNs;
  const [loadedSpace, setLoadedSpace] = useState("");
  const [view, setView] = useState<ActiveView>("desk");
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try {
      return localStorage.getItem("ontopulse-theme") === "dark" ? "dark" : "light";
    } catch {
      return "light";
    }
  });
  const [cmdkOpen, setCmdkOpen] = useState(false);
  const [graphFocusTarget, setGraphFocusTarget] = useState<{
    kind: "object" | "metric" | "operator";
    name: string;
  } | null>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("ontopulse-theme", theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdkOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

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
      label: tr("业务", "Business"),
      items: [
        { key: "desk", icon: Activity, visible: true },
        { key: "inbox", icon: Inbox, visible: !!activeNs, badge: todoCount },
      ],
    },
    {
      label: tr("本体", "Ontology"),
      items: [
        {
          key: "live",
          icon: Network,
          visible: admin,
          tabs: ["live", "ontologies", "metrics", "playbooks"],
          badge:
            driftHasChanges && ontologies.some((o) => o.kind === "induced" && o.status === "published")
              ? tr("漂移", "Drift")
              : undefined,
        },
        { key: "mine", icon: ScanSearch, visible: builder, badge: pendingCount,
          tabs: admin ? ["mine", "review"] : undefined },
        { key: "review", icon: GitPullRequest, visible: role === "steward", badge: pendingCount },
        { key: "eval", icon: ListChecks, visible: showWorkbench, badge: failures ? tr(`${failures} 未通过`, `${failures} failed`) : undefined,
          tabs: (builder || reviewer) ? ["eval", "scenarios", "playground"] : ["eval", "playground"] },
      ],
    },
    {
      label: tr("配置", "Configure"),
      items: [
        { key: "sources", icon: Database, visible: builder },
        { key: "actions", icon: Workflow, visible: showWorkbench },
        { key: "serving", icon: KeyRound, visible: admin },
      ],
    },
  ];
  const switchWorkspace = (slug: string) => {
    setStatusBanner("");
    setSources([]);
    setChangesets([]);
    setCsDetail(null);
    setActiveCsId("");
    setSelectedItemId(null);
    setOntologies([]);
    setEvalRuns([]);
    setLoadedSpace("");
    setActiveNs(slug);
  };
  const parent = groups.flatMap((g) => g.items)
    .find((item) => item.visible && (item.key === view || item.tabs?.includes(view)));
  const tabs = platform ? platformViews : parent?.tabs;
  const isGovernanceView =
    view === "ontologies" || view === "metrics" || view === "serving" ||
    view === "eval" || view === "scenarios" || view === "settings";
  const needsSpace = !activeNs && view !== "desk" && view !== "mine";
  const tabLabels: Partial<Record<ActiveView, string>> = {
    live: tr("探索器", "Explorer"),
    mine: tr("挖掘与发布", "Mine & Publish"),
    eval: tr("评测结果", "Eval Runs"),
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
                setStatusBanner(tr("凭据无效或服务不可达，请重试", "Invalid credentials or service unreachable."));
              }
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h2>{tr("登录工作台", "Sign in to Studio")}</h2>
              <LanguageSwitcher compact />
            </div>
            <p>{tr("用工作空间密钥或管理员密钥登录，会话有效期为 8 小时。", "Sign in with a workspace grant key or admin token (8-hour session).")}</p>
            <input
              required
              type="password"
              aria-label={tr("登录密钥", "Access key")}
              value={attempt}
              onChange={(e) => setAttempt(e.target.value)}
            />
            <p role="alert">{statusBanner}</p>
            <button className="btn btn-primary">{tr("进入工作台", "Sign In")}</button>
            {oidc && <a href="/api/v1/session/oidc">{tr("企业登录", "Enterprise SSO")}</a>}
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
            title={sidebarCollapsed ? tr("展开导航栏", "Expand sidebar") : tr("折叠导航栏", "Collapse sidebar")}
            aria-label={sidebarCollapsed ? tr("展开导航栏", "Expand sidebar") : tr("折叠导航栏", "Collapse sidebar")}
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen size={16} strokeWidth={1.5} />
            ) : (
              <PanelLeftClose size={16} strokeWidth={1.5} />
            )}
          </button>
        </div>

        {/* Searchable Workspace Switcher */}
        <div className="sidebar-ns">
          {sidebarCollapsed ? (
            <button
              className="btn btn-ghost btn-icon"
              onClick={() => setSidebarCollapsed(false)}
              title={activeNsObj ? `${tr("当前空间：", "Workspace: ")}${activeNsObj.name}` : tr("选择工作空间", "Select workspace")}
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
            <WorkspacePicker
              namespaces={namespaces}
              activeSlug={activeNs}
              canCreate={admin}
              disabled={busy}
              onSelect={switchWorkspace}
              onCreate={handleCreateNamespace}
            />
          )}
        </div>

        <nav className="sidebar-nav" aria-label={tr("主导航", "Main navigation")}>
          {groups.map(({ label, items }, groupIndex) => {
            const visible = items.filter((item) => item.visible);
            if (!visible.length) return null;
            return (
              <div className="sidebar-group" key={label}>
                {groupIndex > 0 && (sidebarCollapsed
                  ? <div className="sidebar-divider" />
                  : <div className="sidebar-group-label">{label}</div>)}
                {visible.map(({ key, icon: Icon, badge }) => {
                  const title = viewLabel(key);
                  const active = parent?.key === key;
                  const isAlertBadge = typeof badge === "string" && (badge.includes("漂移") || badge.includes("Drift") || badge.includes("未通过") || badge.includes("failed"));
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
                      <Icon size={16} strokeWidth={1.6} />
                      <span className="sidebar-item-label">{sidebarCollapsed && key === "serving" ? "Agent" : title}</span>
                      {!sidebarCollapsed && !!badge && (
                        <span className={`sidebar-item-count ${isAlertBadge ? "is-alert" : ""}`}>
                          {badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {/* Theme switcher, language switcher, account, and platform settings */}
        <div className="sidebar-footer">
          <div className="sidebar-footer-prefs">
            <LanguageSwitcher compact={sidebarCollapsed} />
            <button
              type="button"
              className="sidebar-theme-btn"
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              title={
                theme === "dark"
                  ? tr("切换至浅色主题", "Switch to light theme")
                  : tr("切换至深色主题", "Switch to dark theme")
              }
              aria-label={
                theme === "dark"
                  ? tr("切换至浅色主题", "Switch to light theme")
                  : tr("切换至深色主题", "Switch to dark theme")
              }
            >
              {theme === "dark" ? <Sun size={15} strokeWidth={1.6} /> : <Moon size={15} strokeWidth={1.6} />}
            </button>
          </div>
          {identity?.actor !== "local" && (
            <button
              title={tr("退出登录", "Sign out")}
              className="sidebar-item"
              onClick={() => api.logout().then(() => location.reload())}
            >
              <KeyRound size={16} strokeWidth={1.6} />
              {!sidebarCollapsed && tr("退出登录", "Sign out")}
            </button>
          )}
          {showWorkbench && (
            <button
              type="button"
              className={`sidebar-item ${platform ? "active" : ""}`}
              onClick={() => navigate(admin ? "settings" : role === "steward" ? "audit" : "alerts")}
              title={tr("平台设置", "Platform Settings")}
            >
              <Settings size={16} strokeWidth={1.6} />
              {!sidebarCollapsed && <span className="sidebar-item-label">{tr("平台设置", "Platform Settings")}</span>}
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
              {activeNsObj?.name || activeNs || tr("未选择空间", "No workspace")}
            </span>
            <span className="breadcrumb-sep">/</span>
            {currentMeta.group !== "本体" && (
              <>
                <span className="breadcrumb-muted">{viewGroup(view)}</span>
                <span className="breadcrumb-sep">/</span>
              </>
            )}
            <span className="breadcrumb-current">{viewLabel(view)}</span>
          </div>

          <div className="context-actions">
            {activeNs && (
              <button
                type="button"
                className="cmdk-trigger"
                onClick={() => setCmdkOpen(true)}
                title={tr("全局快速检索与跳转 (⌘K / Ctrl+K)", "Quick jump across objects, metrics & views (⌘K / Ctrl+K)")}
              >
                <Search size={13} strokeWidth={1.6} />
                <span className="cmdk-trigger-text">{tr("快速跳转…", "Jump to…")}</span>
                <kbd className="keycap">⌘K</kbd>
              </button>
            )}
            {view === "sources" && (
              <button
                className="btn btn-primary btn-sm"
                disabled={busy || !activeNs}
                onClick={() => setShowAddSource(true)}
              >
                <Plus size={14} strokeWidth={1.6} /> {tr("添加数据源", "Add Source")}
              </button>
            )}
            {activeNs && (
              <button
                className="btn btn-ghost btn-icon"
                disabled={busy}
                onClick={() => void loadWorkspace(activeNs)}
                title={tr("刷新工作区", "Refresh workspace")}
                aria-label={tr("刷新工作区", "Refresh workspace")}
              >
                <RefreshCw size={15} strokeWidth={1.6} />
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
              aria-label={tr("关闭通知", "Dismiss")}
            >
              <X size={14} strokeWidth={1.5} />
            </button>
          </div>
        )}

        {tabs && !needsSpace && (
          <nav className="platform-tabs" aria-label={platform ? tr("平台设置", "Platform Settings") : viewLabel(tabs[0])}>
            {tabs.map((v) => (
              <button key={v} aria-current={view === v ? "page" : undefined} onClick={() => navigate(v)}>
                {tabLabels[v] || viewLabel(v)}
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
            <h2>{tr("先创建工作空间", "Create a Workspace First")}</h2>
            <p>{admin
              ? tr("创建工作空间后，从「本体挖掘」接入数据、核对并发布本体。也可以先用订单示例体验。", "Create a workspace to connect sources, mine and publish an ontology, or try the built-in OMS demo.")
              : tr("请联系管理员分配工作空间。", "Ask an administrator to assign you to a workspace.")}</p>
            {admin && <div className="action-buttons">
              <button className="btn btn-primary" disabled={busy} onClick={handleCreateNamespace}>{tr("创建工作空间", "Create Workspace")}</button>
              <button className="btn" disabled={busy} onClick={handleBootstrapDemo}>{tr("用订单示例体验", "Try OMS Demo")}</button>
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
            openSources={() => navigate("sources")}
            openReview={() => navigate("review")}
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
              initialFocusTarget={graphFocusTarget}
              onClearInitialFocus={() => setGraphFocusTarget(null)}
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
                    <h1 className="page-title">{tr("数据源连接", "Data Sources")}</h1>
                    <p className="page-subtitle">
                      {tr(
                        "按需读取业务数据，定期巡检来源变化。支持关系型数据库、湖仓、代码库、文档、REST API 与外部 MCP",
                        "Keep data in place and monitor upstream changes automatically. Supports RDBMS, lakehouse files, codebases, documents, REST APIs, and external MCP servers.",
                      )}
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    {admin && !sources.length && (
                      <button className="btn" disabled={busy} onClick={handleBootstrapDemo}>
                        {tr("用订单示例体验", "Try OMS Demo")}
                      </button>
                    )}
                    {sources.length > 0 && (
                      <button className="btn" disabled={busy} onClick={() => navigate("mine")}>
                        <ScanSearch size={15} /> {tr("前往本体挖掘", "Go to Mining")}
                      </button>
                    )}
                  </div>
                </div>

                <div className="card" style={{ padding: 0, overflow: "hidden" }}>
                  {sources.length === 0 ? (
                    <div style={{ padding: "36px 24px", textAlign: "center", color: "var(--ink-muted)" }}>
                      {tr(
                        "尚未连接数据源，点击右上角「添加数据源」接入你的数据库、代码库、文档或 API。",
                        "No data sources connected yet. Click 'Add Source' in the top right to connect your database, codebase, documents, or API.",
                      )}
                    </div>
                  ) : (
                    <table className="table-clean">
                      <thead>
                        <tr>
                          <th>{tr("名称", "Name")}</th>
                          <th>{tr("类型", "Kind")}</th>
                          <th>{tr("自动增量巡检", "Auto Drift Sync")}</th>
                          <th>{tr("上次变更", "Last Change")}</th>
                          <th>{tr("状态", "Status")}</th>
                          <th style={{ textAlign: "right" }}>{tr("操作", "Actions")}</th>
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
                                  <option value="5">{tr("每 5 分钟", "Every 5m")}</option>
                                  <option value="15">{tr("每 15 分钟", "Every 15m")}</option>
                                  <option value="30">{tr("每 30 分钟", "Every 30m")}</option>
                                  <option value="60">{tr("每小时", "Hourly")}</option>
                                  <option value="360">{tr("每 6 小时", "Every 6h")}</option>
                                  <option value="1440">{tr("每天", "Daily")}</option>
                                  <option value="0">{tr("仅手动", "Manual")}</option>
                                </select>
                              </td>
                              <td
                                className="tabular"
                                style={{ fontSize: 12, color: "var(--ink-secondary)" }}
                              >
                                {!s.last_synced_at ? (
                                  <span style={{ color: "var(--ink-muted)" }}>{tr("未扫描", "Never")}</span>
                                ) : hasChg ? (
                                  <span className="tag tag-accent mono tabular">
                                    +{added} / ~{mod}
                                    {rem > 0 ? ` / -${rem}` : ""}
                                  </span>
                                ) : (
                                  <span style={{ color: "var(--ink-muted)" }}>{tr("结构无变化", "No drift")}</span>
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
                                          ? tr(
                                              `数据源 ${s.name} 检测到上游变化，已自动生成增量提案。`,
                                              `Upstream drift detected in ${s.name}; incremental proposal created.`,
                                            )
                                          : tr(
                                              `数据源 ${s.name} 扫描完成，结构无变化。`,
                                              `Scan finished for ${s.name} with no schema drift.`,
                                            ),
                                      );
                                    } finally {
                                      setBusy(false);
                                    }
                                  }}
                                >
                                  <RefreshCw size={13} strokeWidth={1.5} /> {tr("立即扫描", "Scan Now")}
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
                        <div className="stat-label">{tr("上游漂移状态", "Upstream Drift")}</div>
                        <div className="stat-value" style={{ fontSize: 18 }}>
                          {driftHasChanges ? tr("检测到变更", "Drift Detected") : tr("结构一致", "In Sync")}
                        </div>
                      </div>
                      <div className="stat-card">
                        <div className="stat-label">{tr("已接入数据源", "Connected Sources")}</div>
                        <div className="stat-value">{sources.length}</div>
                      </div>
                      <div className="stat-card">
                        <div className="stat-label">{tr("漂移条目", "Drift Events")}</div>
                        <div className="stat-value">{driftEvents.length}</div>
                      </div>
                    </div>

                    {driftEvents.length > 0 && (
                      <div className="card">
                        <div className="card-header">
                          <h2 className="card-title">{tr("漂移详情", "Drift Details")}</h2>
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
              onOpenDatasets={builder || reviewer ? () => navigate("scenarios") : undefined}
              onOpenEvalResults={() => navigate("eval")}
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
              const domainSlug = domain?.slug || "enterprise-domain";
              try {
                const runtimes = await api.listRuntimes(activeNs).catch(() => []);
                const onlineRt = runtimes.find((r) => r.status === "online");
                if (onlineRt) {
                  await api.createAgentTask(activeNs, {
                    runtime_id: onlineRt.id,
                    task_type: "mine_ontology",
                    title: `Agent 完整本体挖掘 (L1+L2): ${domain?.name || domainSlug}`,
                    prompt:
                      `目标 ontology_slug 为 ${domainSlug}。请按 onto-mine Skill 先运行 \`ontopulse mine baseline --ontology-slug ${domainSlug} --out baseline.json\` 获取 L1 结构基线，再深度阅读源码/文档/样本补齐状态机规则、指标、算子、Wiki 与 Playbook，以 mining_mode="agent_l1_l2" 提交单一提案。`,
                    context: { ontology_slug: domainSlug, mining_pipeline: "l1_l2" },
                  });
                  setStatusBanner(
                    `扫描完成，已自动派发给本地 Agent (${onlineRt.display_name || onlineRt.provider}) 执行完整本体挖掘（L1+L2）。`,
                  );
                } else {
                  await api.runMining(activeNs, domainSlug, domain?.name);
                  setStatusBanner(
                    "扫描完成，已生成快速结构预扫草案（仅 L1 · 无 Agent）。连接本地 Agent Runtime 可继续深挖状态机、规则、指标与算子。",
                  );
                }
              } catch (e) {
                setStatusBanner("扫描已完成，本体挖掘失败。" + String(e));
              }
            }
            await loadWorkspace(activeNs);
          }}
        />
      )}

      <CommandPalette
        open={cmdkOpen}
        onClose={() => setCmdkOpen(false)}
        namespaceSlug={activeNs}
        namespaces={namespaces}
        onNavigateView={(v) => navigate(v as ActiveView)}
        onSelectWorkspace={switchWorkspace}
        onJumpToOntologyItem={(kind, name) => {
          setGraphFocusTarget({ kind, name });
          navigate("live");
        }}
        onJumpToPlaybook={() => navigate("playbooks")}
      />
    </div>
  );
}
