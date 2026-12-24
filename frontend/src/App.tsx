import { useCallback, useEffect, useMemo, useState, useRef, Suspense, lazy } from "react";
import {
  Activity,
  AlertCircle,
  BookOpen,
  Database,
  GitPullRequest,
  KeyRound,
  Layers,
  Link2,
  ListChecks,
  Moon,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Radar,
  RefreshCw,
  ScanSearch,
  Search,
  Settings,
  SlidersHorizontal,
  Sun,
  Terminal,
  Trash2,
  Inbox,
} from "lucide-react";
import { CaseInvestigation, CaseReview, CaseWelcome } from "./components/ManufacturingCase";
import { DecisionDesk } from "./components/DecisionDesk";
import { api, workspace, type Identity } from "./api";
import { LanguageSwitcher, useI18n } from "./i18n";
import { approve } from "./components/dialog";
import { ActionInbox } from "./components/ActionInbox";
import { ActionDefinitions } from "./components/ActionDefinitions";
import { AddSourceModal } from "./components/AddSourceModal";
import { SourceEditModal } from "./components/SourceEditModal";
import { WorkspaceManageModal } from "./components/WorkspaceManageModal";
import { ToastHost, type ToastItem } from "./components/ToastHost";
import { CommandPalette } from "./components/CommandPalette";
import { WorkspacePicker } from "./components/WorkspacePicker";
import type { SettingsTab } from "./components/PlatformSettingsView";
import { SlideOverDrawer } from "./components/SlideOverDrawer";
import type { GovernanceSection } from "./components/GovernanceCenter";
import { PlaygroundPanel } from "./components/PlaygroundPanel";
import { buildRoute, normalizeView, parseRoute, type ActiveView } from "./utils/routing";

import type {
  ChangesetDetail,
  ChangesetSummary,
  DataSource,
  EvalRun,
  Namespace,
  OntologyInfo,
  OntologyViewInfo,
} from "./types";

const MiningPage = lazy(() => import("./components/MiningPage").then(m => ({default:m.MiningPage})));
const WorkflowGuideDrawer = lazy(() =>
  import("./components/WorkflowGuideDrawer").then(m => ({default:m.WorkflowGuideDrawer})),
);
const PlatformSettingsView = lazy(() =>
  import("./components/PlatformSettingsView").then((m) => ({ default: m.PlatformSettingsView })),
);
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

const VIEW_META: Record<
  ActiveView,
  { group: string; groupEn: string; label: string; labelEn: string }
> = {
  trace: {group:"本体图谱",groupEn:"Ontology",label:"质量追溯",labelEn:"Traceability"},
  desk: { group: "问答", groupEn: "Ask", label: "问答", labelEn: "Ask" },
  playground: { group: "问答", groupEn: "Ask", label: "问答", labelEn: "Ask" },
  inbox: { group: "待办", groupEn: "Inbox", label: "待办", labelEn: "Inbox" },
  actions: { group: "待办", groupEn: "Inbox", label: "待办", labelEn: "Inbox" },
  live: { group: "本体", groupEn: "Ontology", label: "本体图谱", labelEn: "Graph" },
  metrics: { group: "本体", groupEn: "Ontology", label: "指标", labelEn: "Metrics" },
  playbooks: { group: "本体", groupEn: "Ontology", label: "知识库", labelEn: "Knowledge" },
  ontologies: { group: "本体", groupEn: "Ontology", label: "本体图谱", labelEn: "Explorer" },
  sources: { group: "数据源", groupEn: "Sources", label: "数据源", labelEn: "Sources" },
  mine: {group:"构建与治理",groupEn:"Build",label:"本体挖掘",labelEn:"Mining"},
  review: { group: "变更评审", groupEn: "Review", label: "变更评审", labelEn: "Review" },
  scenarios: { group: "评测", groupEn: "Evaluation", label: "本体评测", labelEn: "Evaluation" },
  eval: { group: "评测", groupEn: "Evaluation", label: "本体评测", labelEn: "Evaluation" },
  access: { group: "设置", groupEn: "Settings", label: "平台设置", labelEn: "Settings" },
  serving: { group: "设置", groupEn: "Settings", label: "平台设置", labelEn: "Settings" },
  settings: { group: "设置", groupEn: "Settings", label: "平台设置", labelEn: "Settings" },
  alerts: { group: "设置", groupEn: "Settings", label: "平台设置", labelEn: "Settings" },
  audit: { group: "设置", groupEn: "Settings", label: "平台设置", labelEn: "Settings" },
};

function inferToastTone(msg: string): "info" | "success" | "error" {
  const lower = msg.toLowerCase();
  if (
    msg.includes("失败") ||
    msg.includes("错误") ||
    msg.includes("无效") ||
    lower.includes("failed") ||
    lower.includes("error") ||
    lower.includes("invalid")
  ) {
    return "error";
  }
  if (
    msg.includes("成功") ||
    msg.includes("已发布") ||
    msg.includes("已保存") ||
    msg.includes("已创建") ||
    msg.includes("已完成") ||
    msg.includes("就绪") ||
    lower.includes("saved") ||
    lower.includes("published") ||
    lower.includes("created") ||
    lower.includes("success")
  ) {
    return "success";
  }
  return "info";
}

export function App() {
  const { lang, tr } = useI18n();
  const viewLabel = (v: ActiveView) => (lang === "en" ? VIEW_META[v].labelEn : VIEW_META[v].label);
  const viewGroup = (v: ActiveView) => (lang === "en" ? VIEW_META[v].groupEn : VIEW_META[v].group);

  const initialRoute = useMemo(() => parseRoute(window.location.pathname, window.location.search), []);
  const [namespaces, setNamespaces] = useState<Namespace[]>([]);
  const [activeNs, setActiveNs] = useState<string>(initialRoute.slug || "");
  const currentSpace = useRef(activeNs);
  currentSpace.current = activeNs;
  const [loadedSpace, setLoadedSpace] = useState("");
  const [view, setView] = useState<ActiveView>(() => {
    const v = initialRoute.view || "desk";
    if (v === "playground") return "desk";
    if (v === "ontologies") return "live";
    if (v === "actions") return "inbox";

    return v;
  });
  const [prefillQuestion, setPrefillQuestion] = useState<string>("");
  const [guideOpen, setGuideOpen] = useState(false);
  const [sqlDrawerOpen, setSqlDrawerOpen] = useState(initialRoute.view === "playground");
  const [versionsDrawerOpen, setVersionsDrawerOpen] = useState(initialRoute.view === "ontologies");
  const [actionsDrawerOpen, setActionsDrawerOpen] = useState(initialRoute.view === "actions");
  const [lens, setLens] = useState(new URLSearchParams(location.search).get("lens") || "");
  const [views, setViews] = useState<OntologyViewInfo[]>([]);
  const [graphKey, setGraphKey] = useState(0);
  const [inspectSample,setInspectSample]=useState(false);
  const selectLens = (slug: string) => {
    const url = new URL(location.href);
    for (const k of ["center", "ref", "edge", "metric", "object", "operator", "lens"]) url.searchParams.delete(k);
    if (slug) url.searchParams.set("lens", slug);
    history.pushState(null, "", url);
    setLens(slug);
  };
  const [activeDocSlug, setActiveDocSlug] = useState<string | null>(
    initialRoute.view === "playbooks" ? initialRoute.resourceId : null,
  );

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
  } | null>(
    initialRoute.focusKind && initialRoute.focusName
      ? { kind: initialRoute.focusKind, name: initialRoute.focusName }
      : null,
  );

  // Floating toast system
  const toastSeq = useRef(1);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);
  const notify = useCallback((msg: string, tone?: "info" | "success" | "error") => {
    const text = msg.trim();
    if (!text) return;
    const id = toastSeq.current++;
    const resolvedTone = tone || inferToastTone(text);
    setToasts((prev) => [...prev.slice(-3), { id, message: text, tone: resolvedTone }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  // Sync browser URL on navigation / workspace / resource changes
  const syncUrl = useCallback(
    (
      slug: string,
      nextView: ActiveView,
      replace = false,
      opts?: {
        resourceId?: string | null;
        focusKind?: "object" | "metric" | "operator" | null;
        focusName?: string | null;
      },
    ) => {
      if (!slug) return;
      const base = new URL(buildRoute(slug, nextView, opts), location.origin);
      const prior = parseRoute(location.pathname, location.search);
      if (slug === prior.slug) {
        const search = new URLSearchParams(location.search);
        for (const key of [
          "center",
          "lens",
          "mode",
          "hops",
          "domain",
          "model",
          "edge",
          "ref",
          "metric",
          "object",
          "operator",
        ]) {
          if (opts?.focusName && key !== "lens") continue;
          const value = search.get(key);
          if (value) base.searchParams.set(key, value);
        }
      }
      const target = base.pathname + base.search;
      const currentFull = `${window.location.pathname}${window.location.search}`;
      if (currentFull !== target) {
        if (replace) {
          window.history.replaceState({ slug, view: nextView }, "", target);
        } else {
          window.history.pushState({ slug, view: nextView }, "", target);
        }
      }
    },
    [],
  );

  useEffect(() => {
    const onPopState = () => {
      const parsed = parseRoute(window.location.pathname, window.location.search);
      if (parsed.slug && parsed.slug !== currentSpace.current) {
        setViews([]);
        setLoadedSpace("");
        setChangesets([]);
        setCsDetail(null);
        setInspectSample(false);
        setActiveNs(parsed.slug);
      }
      if (parsed.view) {
        const v = parsed.view;
        setSqlDrawerOpen(v === "playground");
        setVersionsDrawerOpen(v === "ontologies");
        setActionsDrawerOpen(v === "actions");
        setView(v === "playground" ? "desk" : v === "ontologies" ? "live" : v === "actions" ? "inbox" : v);
        setLens(new URLSearchParams(location.search).get("lens") || "");
        setGraphKey((k) => k + 1);
        setGraphFocusTarget(null);
      }
      if (parsed.view === "playbooks") {
        setActiveDocSlug(parsed.resourceId);
      }
      if (parsed.view === "review" && parsed.resourceId) {
        setActiveCsId(parsed.resourceId);
      }
      if (parsed.focusKind && parsed.focusName) {
        setGraphFocusTarget({ kind: parsed.focusKind, name: parsed.focusName });
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("ontopulse-theme", theme);
    } catch {
      /* ignore storage errors */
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
  const [loginErr, setLoginErr] = useState("");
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

  const navigate = useCallback(
    (next: ActiveView) => {
      const normalized = normalizeView(next) || "desk";
      setSqlDrawerOpen(false);
      setActionsDrawerOpen(false);
      setVersionsDrawerOpen(false);
      if (normalized === "live") {
        const parsed = parseRoute(location.pathname, location.search);
        setGraphFocusTarget(
          parsed.focusKind && parsed.focusName ? { kind: parsed.focusKind, name: parsed.focusName } : null,
        );
      }
      if (normalized === "playground") {
        setView("desk");
        setSqlDrawerOpen(true);
        if (currentSpace.current) syncUrl(currentSpace.current, "playground");
      } else if (normalized === "ontologies") {
        setView("live");
        setVersionsDrawerOpen(true);
        if (currentSpace.current) syncUrl(currentSpace.current, "ontologies");
      } else if (normalized === "actions") {
        setView("inbox");
        setActionsDrawerOpen(true);
        if (currentSpace.current) syncUrl(currentSpace.current, "actions");
      } else {
        setView(normalized);
        if (currentSpace.current) {
          syncUrl(currentSpace.current, normalized);
        }
      }
      if (window.innerWidth <= 760) setSidebarCollapsed(true);
    },
    [syncUrl],
  );

  const [sources, setSources] = useState<DataSource[]>([]);
  const [changesets, setChangesets] = useState<ChangesetSummary[]>([]);
  const [activeCsId, setActiveCsId] = useState<string>(
    initialRoute.view === "review" && initialRoute.resourceId ? initialRoute.resourceId : "",
  );
  const [csDetail, setCsDetail] = useState<ChangesetDetail | null>(null);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);

  const [ontologies, setOntologies] = useState<OntologyInfo[]>([]);
  const [evalRuns, setEvalRuns] = useState<EvalRun[]>([]);
  const [drift, setDrift] = useState<Record<string, unknown> | null>(null);

  const [showAddSource, setShowAddSource] = useState(false);
  const [editingSource, setEditingSource] = useState<DataSource | null>(null);
  const [wsModalMode, setWsModalMode] = useState<"create" | "manage" | null>(null);
  const [probingSourceId, setProbingSourceId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [spacesReady, setSpacesReady] = useState(false);
  const loadNamespaces = useCallback(async () => {
    if (!identity) return;
    const list = await api.listNamespaces();
    setNamespaces(list);
    setSpacesReady(true);
    if (!list.length) {
      setActiveNs("");
      setLoadedSpace("");
      return;
    }
    if (list.length > 0) {
      const current = currentSpace.current;
      const valid = list.some((n) => n.slug === current);
      if (!current || !valid) {
        const fallback = list[0].slug;
        setActiveNs(fallback);
        syncUrl(fallback, view, true);
      }
    }
  }, [identity, syncUrl, view]);

  useEffect(()=>{
    let active=true;
    if(!activeNs||!identity)setViews([]);
    if(activeNs&&identity&&!versionsDrawerOpen)api.listViews(activeNs).then(list=>{if(active)setViews(list)}).catch(()=>{if(active)setViews([])});
    return ()=>{active=false};
  },[activeNs,identity,versionsDrawerOpen,changesets.length]);

  const needsReviewDetail = view === "review" && reviewer;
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

      if (!needsReviewDetail) return;
      if (csList.length > 0) {
        const targetId = csList.some((c) => c.id === activeCsId) ? activeCsId : csList[0].id;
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
    [role, activeCsId, needsReviewDetail],
  );

  useEffect(() => {
    void loadNamespaces().catch((e) => notify(e.message, "error"));
  }, [loadNamespaces, notify]);

  useEffect(() => {
    if (activeNs) {
      void loadWorkspace(activeNs).catch((e) => notify(e.message, "error"));
    }
  }, [activeNs, loadWorkspace, notify]);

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
        /* silent background poll */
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

  const openReviewForChangeset = async (csId?: string | null) => {
    if (csId && activeNs) {
      setActiveCsId(csId);
      await refreshChangeset(csId);
      setInspectSample(false);setView("review");
      syncUrl(activeNs, "review", false, { resourceId: csId });
      return;
    }
    navigate("review");
  };

  const handleBootstrapDemo = async () => {
    setBusy(true);
    notify(tr("正在加载制造集团的人员、供应链和订单…", "Loading AdventureWorks…"), "info");
    try {
      const targetSlug = "adventure-works";
      if (!namespaces.some((n) => n.slug === targetSlug)) {
        await api.createNamespace(targetSlug, "AdventureWorks 制造集团");
      }
      const res = await api.bootstrapDemo(targetSlug);
      if (!res.ok) throw Error(tr("请检查示例数据目录", "Sample files missing"));
      setInspectSample(false);
      if (activeNs !== targetSlug) {
        currentSpace.current = targetSlug;
        setActiveNs(targetSlug);
        setLoadedSpace("");
        setLens("");
        setGraphFocusTarget(null);
      }
      setActiveCsId(res.changeset_id);
      const next = res.status === "published" ? "live" : "review";
      setView(next);
      syncUrl(targetSlug, next, false, { resourceId: res.changeset_id });
      await loadNamespaces();
      await loadWorkspace(targetSlug);
    } catch (e) {
      notify(tr(`初始化失败：${String(e)}`, `Bootstrap failed: ${String(e)}`), "error");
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
      notify(tr(`已批量确认 ${r.approved_count} 项常规映射。`, `Batch approved ${r.approved_count} routine items.`), "success");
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
          trial.unresolved
            ? tr("还有待裁决的口径分歧", "Unresolved conflicts remain")
            : tr("有检查未通过：", "Checks failed: ") + trial.failures.join("、"),
        );
      const totals=Object.values(trial.after).map(item=>[item.label||item.field,item.value?.toLocaleString(),item.unit].join(" ")).join(" · ");
      if (
        !(await approve(
          (totals?totals+"\n":"")+tr(
            `试算通过 ${trial.passed}/${trial.checks} 项检查，含 ${trial.business.length} 项业务样本。确认发布全部未拒绝的变更？`,
            `Simulation passed ${trial.passed}/${trial.checks} checks (${trial.business.length} business samples). Publish all non-rejected changes?`,
          ),
        ))
      )
        return;
      const res = await api.publishChangeset(activeNs, activeCsId, true, trial.digest);
      const metricsPub = Number(res.metrics_published || 0);
      notify(
        tr(
          `本体 v${String(res.published_version)} 已发布：${String(res.classes_published)} 个对象、${String(
            res.relations_published,
          )} 条关系` + (metricsPub > 0 ? `、${metricsPub} 项指标` : ""),
          `Published Ontology v${String(res.published_version)}: ${String(res.classes_published)} objects, ${String(
            res.relations_published,
          )} relations`,
        ),
        "success",
      );
      await loadWorkspace(activeNs);
      navigate("live");
    } catch (e) {
      notify(String(e), "error");
    } finally {
      setBusy(false);
    }
  };

  const handleItemDecision = async (
    itemId: string,
    status: "approved" | "rejected" | "amended",
    choice?: string,
    payloadPatch?: Record<string, unknown>,
  ) => {
    if (!activeNs || !activeCsId) return;
    setBusy(true);
    try {
      await api.updateItemDecision(
        activeNs,
        activeCsId,
        itemId,
        status,
        choice ? `Studio 裁决选择 ${choice}` : `Studio 手动标记 ${status}`,
        choice,
        payloadPatch,
      );
      if (status === "amended") {
        notify(tr("已保存就地修订", "Inline revision saved"), "success");
      }
      await refreshChangeset(activeCsId);
    } catch (e) {
      notify((e as Error).message, "error");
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
  const sampleActive =
    loadedSpace === activeNs &&
    changesets.some((c) => c.summary_json.sample === "adventure-works" && c.status === "published");
  const reviewSample =
    loadedSpace === activeNs &&
    csDetail?.changeset.id === activeCsId &&
    csDetail.changeset.summary_json.sample === "adventure-works" &&
    csDetail.changeset.status === "in_review";
  const showMetric = (name: string) => {
    setGraphFocusTarget({ kind: "metric", name });
    setView("live");
    setGraphKey((k) => k + 1);
    syncUrl(activeNs, "live", false, { focusKind: "metric", focusName: name });
  };
  const lastRun = evalRuns.find((run) => !run.is_preview && run.total_scenarios > 0);
  const failures = lastRun ? lastRun.total_scenarios - lastRun.passed_scenarios : 0;

  // Flat 6-Destination Information Architecture (Zero Level-2 Sub-Tab Bar)
  type NavItem = {
    key: ActiveView;
    label: string;
    icon: typeof Activity;
    group: "daily" | "build";
    visible: boolean;
    badge?: string | number;
    matches?: ActiveView[];
  };

  const navItems: NavItem[] = [
    {
      key: "live",
      label: tr("本体图谱", "Ontology graph"),
      icon: Network,
      group: "daily",
      visible: !!activeNs,
      matches: ["trace","live", "metrics", "playbooks", "ontologies"],
      badge:
        driftHasChanges && ontologies.some((o) => o.kind === "induced" && o.status === "published")
          ? tr("漂移", "Drift")
          : undefined,
    },
    {
      key: "desk",
      label: tr("问答", "Ask"),
      icon: Activity,
      group: "daily",
      visible: true,
      matches: ["desk", "playground"],
    },
    {
      key: "inbox",
      label: tr("我的待办", "Inbox"),
      icon: Inbox,
      group: "daily",
      visible: !!activeNs,
      matches: ["inbox", "actions"],
      badge: (todoCount + (reviewer?pendingCount:0)) || undefined,
    },
    {
      key: "sources",
      label: tr("数据源", "Sources"),
      icon: Database,
      group: "build",
      visible: builder && !!activeNs,
      matches: ["sources"],
    }, {key:"mine",label:tr("本体挖掘","Mining"),icon:ScanSearch,group:"build",visible:builder&&!!activeNs,
    },
    {
      key: "review",
      label: tr("变更评审", "Review"),
      icon: GitPullRequest,
      group: "build",
      visible: reviewer && !!activeNs,
      matches: ["review"],
      badge: pendingCount || undefined,
    },
    {
      key: "eval",
      label: tr("本体评测", "Evaluation"),
      icon: ListChecks,
      group: "build",
      visible: showWorkbench && !!activeNs,
      matches: ["eval", "scenarios"],
      badge: failures ? tr(`${failures} 失败`, `${failures} fail`) : undefined,
    },
  ];

  const switchWorkspace = (slug: string) => {
    setViews([]);
    setLens("");
    setGraphFocusTarget(null);
    setInspectSample(false);
    setPrefillQuestion("");
    setSources([]);
    setChangesets([]);
    setCsDetail(null);
    setActiveCsId("");
    setSelectedItemId(null);
    setOntologies([]);
    setEvalRuns([]);
    setLoadedSpace("");
    setActiveNs(slug);
    syncUrl(slug, view);
  };

  const activeSettingsTab: SettingsTab =
    view === "settings"
      ? "runtimes"
      : view === "alerts"
        ? "alerts"
        : view === "audit"
          ? "audit"
          : "access";

  const isOntologyArea = view === "live" || view === "metrics" || view === "playbooks";
  const needsSpace = identity && spacesReady && !activeNs;

  const ontologySwitcher = (
    <div className="segmented-control" role="tablist" aria-label={tr("本体视图", "Ontology asset view")}>
      {(
        [
          ["live", tr("图谱", "Graph")],
          ["metrics", tr("指标", "Metrics")],
          ["playbooks", tr("知识库", "Knowledge")],
        ] as const
      ).map(([k, label]) => (
        <button
          key={k}
          type="button"
          role="tab"
          aria-selected={view === k}
          className={`seg-btn ${view === k ? "active" : ""}`}
          onClick={() => navigate(k)}
        >
          {label}
        </button>
      ))}
    </div>
  );

  const dailyNav = navItems.filter((i) => i.visible && i.group === "daily");
  const buildNav = navItems.filter((i) => i.visible && i.group === "build");

  const renderNavBtn = ({ key, label, icon: Icon, badge, matches }: NavItem) => {
    const active = matches ? matches.includes(view) : view === key;
    const isAlertBadge =
      typeof badge === "string" &&
      (badge.includes("漂移") || badge.includes("Drift") || badge.includes("失败") || badge.includes("fail"));
    return (
      <button
        key={key}
        type="button"
        className={`sidebar-item${active ? " active" : ""}`}
        aria-label={label}
        aria-current={active ? "page" : undefined}
        title={sidebarCollapsed ? label : undefined}
        onClick={() => navigate(key)}
      >
        <Icon size={16} strokeWidth={1.6} />
        <span className="sidebar-item-label">{label}</span>
        {!sidebarCollapsed && !!badge && (
          <span className={`sidebar-item-count ${isAlertBadge ? "is-alert" : ""}`}>{badge}</span>
        )}
      </button>
    );
  };

  return (
    <div className="app-shell">
      <ToastHost toasts={toasts} onDismiss={dismissToast} />

      {locked && (
        <div className="desk-lock">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setLoginErr("");
              try {
                await api.login(attempt.trim());
                location.reload();
              } catch {
                setLoginErr(tr("凭据无效或服务不可达，请重试", "Invalid credentials or service unreachable."));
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
            {loginErr && <p role="alert">{loginErr}</p>}
            <button className="btn btn-primary">{tr("进入工作台", "Sign In")}</button>
            {oidc && <a href="/api/v1/session/oidc">{tr("企业登录", "Enterprise SSO")}</a>}
          </form>
        </div>
      )}

      {/* ================================================================
          Flat Collapsible Left Navigation Sidebar (Zero Nested Tabs)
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
            {sidebarCollapsed ? <PanelLeftOpen size={16} strokeWidth={1.5} /> : <PanelLeftClose size={16} strokeWidth={1.5} />}
          </button>
        </div>

        {/* Searchable Workspace Switcher + Manage Modal Trigger */}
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
              onCreate={() => setWsModalMode("create")}
              onManage={() => setWsModalMode("manage")}
            />
          )}
        </div>

        <nav className="sidebar-nav" aria-label={tr("主导航", "Main navigation")}>
          <div className="sidebar-group">
            {dailyNav.map(renderNavBtn)}
          </div>
          {buildNav.length > 0 && (
            <div className="sidebar-group sidebar-group-sep">
              {!sidebarCollapsed && (
                <div className="sidebar-group-label">{tr("构建与治理", "Build & Quality")}</div>
              )}
              {buildNav.map(renderNavBtn)}
            </div>
          )}
        </nav>

        {/* Theme, language, account, and 6th workspace: Platform Settings */}
        <div className="sidebar-footer">
          <div className="sidebar-footer-prefs">
            <LanguageSwitcher compact={sidebarCollapsed} />
            <button
              type="button"
              className="sidebar-theme-btn"
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              title={theme === "dark" ? tr("切换至浅色主题", "Switch to light theme") : tr("切换至深色主题", "Switch to dark theme")}
              aria-label={theme === "dark" ? tr("切换至浅色主题", "Switch to light theme") : tr("切换至深色主题", "Switch to dark theme")}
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
              onClick={() => navigate(admin ? "access" : role === "steward" ? "audit" : "alerts")}
              title={tr("平台设置", "Platform Settings")}
            >
              <Settings size={16} strokeWidth={1.6} />
              {!sidebarCollapsed && <span className="sidebar-item-label">{tr("平台设置", "Platform Settings")}</span>}
            </button>
          )}
        </div>
      </aside>

      {/* ================================================================
          Right Main Column: Clean Context Bar + Flat Active Workspace
          ================================================================ */}
      <div className="app-main">
        <header className="context-bar">
          <div className="breadcrumb">
            <span className="breadcrumb-muted" title={activeNsObj?.name || activeNs}>
              {activeNsObj?.name || activeNs || tr("未选择空间", "No workspace")}
            </span>
            <span className="breadcrumb-sep">/</span>
            {currentMeta.group !== currentMeta.label && (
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

            {/* Contextual drawer triggers — secondary tools stay out of the main nav */}
            {activeNs && view === "desk" && builder && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => navigate("playground")}
                title={tr("打开联邦 SQL 调试抽屉", "Open Federated SQL Lab drawer")}
              >
                <Terminal size={13} strokeWidth={1.6} />
                <span>{tr("SQL 调试", "SQL Lab")}</span>
              </button>
            )}
            {activeNs && view === "inbox" && showWorkbench && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => navigate("actions")}
                title={tr("管理业务动作定义、审批规则与试跑", "Manage business actions, approval rules & dry runs")}
              >
                <SlidersHorizontal size={13} strokeWidth={1.6} />
                <span>{tr("动作配置", "Action Rules")}</span>
              </button>
            )}
            {view==="review"&&inspectSample&&reviewSample&&<button className="btn" onClick={()=>setInspectSample(false)}>{tr("回到核查清单","Back to checklist")}</button>}
            {activeNs && view === "review" && builder && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => navigate("mine")}
                title={tr("发起新一轮本体挖掘", "Start a new ontology mining run")}
              >
                <ScanSearch size={13} strokeWidth={1.6} />
                <span>{tr("发起挖掘", "Mine")}</span>
              </button>
            )}
            {view === "sources" && (
              <>
                {sources.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={busy || !activeNs}
                    onClick={() => navigate("mine")}
                  >
                    <ScanSearch size={13} strokeWidth={1.6} /> {tr("发起挖掘", "Start Mining")}
                  </button>
                )}
                <button
                  className="btn btn-primary btn-sm"
                  disabled={busy || !activeNs}
                  onClick={() => setShowAddSource(true)}
                >
                  <Plus size={14} strokeWidth={1.6} /> {tr("添加数据源", "Add Source")}
                </button>
              </>
            )}

            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setGuideOpen(true)}
              title={tr("打开使用指南与 Agent 配置说明", "Open workflow guide & Agent setup docs")}
            >
              <BookOpen size={14} strokeWidth={1.6} />
              <span>{tr("指南", "Guide")}</span>
            </button>
            {activeNs && (
              <button
                type="button"
                className="btn btn-ghost btn-icon"
                onClick={() => {
                  void navigator.clipboard.writeText(window.location.href);
                  notify(tr("已复制当前页面分享链接", "Deep link copied to clipboard"), "info");
                }}
                title={tr("复制当前页面分享链接", "Copy shareable deep link")}
                aria-label={tr("复制当前页面分享链接", "Copy shareable deep link")}
              >
                <Link2 size={14} strokeWidth={1.6} />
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

        {/* Single-row toolbar for Metrics & Playbooks (matches Graph toolbar height & alignment) */}
        {activeNs && isOntologyArea && view !== "live" && (
          <div className="explorer-toolbar">
            <div className="explorer-toolbar-left">{ontologySwitcher}</div>
            <div className="explorer-toolbar-right">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => navigate("ontologies")}
              >
                <Layers size={13} strokeWidth={1.6} />
                {tr("版本与视图", "Versions & Views")}
              </button>
            </div>
          </div>
        )}

        {identity && activeNs && view === "inbox" && (
          <ActionInbox key={activeNs} ns={activeNs} onCount={setTodoCount} reviews={reviewer?pendingChanges:[]} review={openReviewForChangeset}/>
        )}

        {platform && activeNs && (
          <Suspense
            fallback={
              <div style={{ padding: 28, display: "grid", gap: 12 }}>
                <div className="skeleton" style={{ height: 32, width: "36%" }} />
                <div className="skeleton" style={{ height: 180 }} />
              </div>
            }
          >
            <PlatformSettingsView
              namespaceSlug={activeNs}
              activeTab={activeSettingsTab}
              onSelectTab={(tab) => {
                const map: Record<SettingsTab, ActiveView> = {
                  access: "access",
                  runtimes: "settings",
                  alerts: "alerts",
                  audit: "audit",
                };
                navigate(map[tab]);
              }}
              admin={admin}
              builder={builder}
              role={role}
              ontologies={ontologies}
              evalRuns={evalRuns}
              pendingCount={pendingCount}
              onRefresh={() => loadWorkspace(activeNs)}
              onOpenReview={(csId) => void openReviewForChangeset(csId)}
              onNotify={notify}
            />
          </Suspense>
        )}

        {needsSpace && (admin ? (
          <CaseWelcome busy={busy} sample={handleBootstrapDemo} create={() => setWsModalMode("create")} />
        ) : (
          <main className="empty-state">
            <p>{tr("请联系管理员分配工作空间。", "Ask an administrator to assign you to a workspace.")}</p>
          </main>
        ))}

        {identity && view === "desk" && !!activeNs && loadedSpace === activeNs && (
          <DecisionDesk
            role={identity.role}
            mining={false}
            openMining={() => navigate("mine")}
            openSources={() => navigate("sources")}
            openEvaluation={() => navigate("eval")}
            openGraph={() => navigate("live")}
            showMetric={showMetric} views={views} lens={lens} changeLens={selectLens}
            investigate={sampleActive?()=>navigate("trace"):undefined}
            key={activeNs}
            ns={activeNs}
            sources={sources}
            changes={pendingChanges}
            ontologies={ontologies}
            runs={evalRuns}
            busy={busy}
            refresh={() => loadWorkspace(activeNs)}
            demo={handleBootstrapDemo}
            add={() => (activeNs ? setShowAddSource(true) : setWsModalMode("create"))}
            settings={() => navigate("settings")}
            inbox={() => navigate("inbox")}
            prefillQuestion={prefillQuestion}
            onConsumePrefill={() => setPrefillQuestion("")}
            review={async (id) => {
              await openReviewForChangeset(id);
            }}
          />
        )}

        <Suspense
          fallback={
            <div style={{ padding: 28, display: "grid", gap: 12 }}>
              <div className="skeleton" style={{ height: 32, width: "36%" }} />
              <div className="skeleton" style={{ height: 180 }} />
            </div>
          }
        >
          {/* 本体 · 对象图谱 (100% Full-Bleed Canvas + Floating Inspector Drawer) */}
          {view === "trace" &&
            activeNs &&
            (sampleActive ? (
              <CaseInvestigation
                key={activeNs}
                ns={activeNs}
                graph={() => navigate("live")}
                ask={() => {
                  selectLens("05-quality");
                  navigate("desk");
                }}
                showObject={(name) => {
                  selectLens("05-quality");
                  setGraphFocusTarget({ kind: "object", name });
                  setView("live");
                  syncUrl(activeNs, "live", false, { focusKind: "object", focusName: name });
                }}
                inbox={() => navigate("inbox")}
              />
            ) : (
              <div className="task-banner">
                <button className="task-link" onClick={() => navigate("live")}>
                  {tr("查看已发布的本体", "View published ontology")}
                </button>
              </div>
            ))}
          {view === "live" && activeNs && (
            <LivingGraphView
              key={activeNs + graphKey}
              namespaceSlug={activeNs}
              admin={admin}
              views={views}
              scope={lens}
              onScope={selectLens}
              openSample={sampleActive ? () => navigate("trace") : undefined}
              topBarPrefix={ontologySwitcher}
              onOpenVersions={admin ? () => navigate("ontologies") : undefined}
              initialFocusTarget={graphFocusTarget}
              onClearInitialFocus={() => setGraphFocusTarget(null)}
              onJumpToReview={(csId) => void openReviewForChangeset(csId)}
              onJumpToMining={() => navigate("mine")}
              onJumpToSources={() => navigate("sources")}
              onJumpToPlayground={(q) => {
                if (q) setPrefillQuestion(q);
                navigate("desk");
              }}
              onBanner={notify}
            />
          )}

          {/* 本体 · 场景手册与概念 Wiki */}
          {view === "playbooks" && activeNs && (
            <PlaybooksView
              key={`pb-${activeNs}`}
              namespaceSlug={activeNs}
              admin={admin}
              initialSlug={activeDocSlug}
              onSelectSlug={(docSlug) => {
                setActiveDocSlug(docSlug);
                syncUrl(activeNs, "playbooks", true, { resourceId: docSlug });
              }}
              onJumpToReview={(csId) => void openReviewForChangeset(csId)}
              onBanner={notify}
            />
          )}

          {/* 变更评审 (Clean 2-Column Layout + On-Demand AI Probe Drawer) */}
          {view === "review" && reviewSample && reviewer && !!csDetail && !inspectSample && (
            <CaseReview
              detail={csDetail}
              busy={busy}
              confirm={(id) => void handleItemDecision(id, "approved")}
              inspect={() => setInspectSample(true)}
              publish={() => void handlePublish()}
            />
          )}
          {view === "review" && reviewer && activeNs && (!reviewSample||inspectSample) && (
            <ReviewWorkbench
              sources={sources}
              changesets={changesets}
              activeCsId={activeCsId}
              csDetail={csDetail}
              selectedItemId={selectedItemId}
              busy={busy}
              onSelectChangeset={async (csId) => {
                setActiveCsId(csId);
                syncUrl(activeNs, "review", true, { resourceId: csId });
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
              onOpenMining={builder ? () => navigate("mine") : undefined}
            />
          )}

          {/* 构建与评审 · 数据源连接 (Edit / Probe / Delete / Inline Errors / Structured Drift) */}
      {view === "mine" && activeNs && builder && (
        <MiningPage
          proposals={changesets}
          key={activeNs}
          namespaceSlug={activeNs}
          sources={sources}
          ontologies={ontologies}
          pendingCount={pendingCount}

          onRefresh={() => loadWorkspace(activeNs)}
          onOpenSources={() => navigate("sources")}
          onOpenSettings={admin ? () => navigate("settings") : undefined}
          onOpenReview={reviewer ? (csId) => void openReviewForChangeset(csId) : undefined}
          onNotify={notify}
        />
      )}

          {view === "sources" && activeNs && (
            <div className="page-scroll">
              <div className="page-container">
                <div className="page-header">
                  <div>
                    <h1 className="page-title">{tr("数据源连接", "Data Sources")}</h1>
                    <p className="page-subtitle">
                      {tr(
                        "按需零拷贝读取业务数据，支持凭据更新、能力探测、定时巡检与上游结构漂移追踪。",
                        "Zero-copy access to databases, lakehouses, codebases, documents, REST APIs, and MCP servers with live capability probing.",
                      )}
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    {admin && !sources.length && (
                      <button className="btn btn-sm" disabled={busy} onClick={handleBootstrapDemo}>
                        {tr("体验制造集团示例", "Explore AdventureWorks")}
                      </button>
                    )}
                    {sources.length > 0 && (
                      <span className="tabular" style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                        {tr(`共 ${sources.length} 个数据源`, `${sources.length} sources`)}
                      </span>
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
                                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{s.description}</div>
                                )}
                                {s.last_sync_error && (
                                  <div
                                    style={{
                                      marginTop: 6,
                                      padding: "6px 8px",
                                      borderRadius: 6,
                                      background: "rgba(220,38,38,0.08)",
                                      color: "var(--sem-negative)",
                                      fontSize: 12,
                                      display: "flex",
                                      alignItems: "flex-start",
                                      gap: 6,
                                    }}
                                  >
                                    <AlertCircle size={13} style={{ flexShrink: 0, marginTop: 2 }} />
                                    <span style={{ wordBreak: "break-word" }}>{s.last_sync_error}</span>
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
                                      notify(
                                        mins > 0
                                          ? tr(`已将 ${s.name} 自动巡检调整为每 ${mins} 分钟`, `Updated ${s.name} schedule to every ${mins}m`)
                                          : tr(`已将 ${s.name} 设为仅手动扫描`, `Set ${s.name} to manual scan`),
                                        "success",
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
                              <td className="tabular" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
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
                                <div style={{ display: "inline-flex", gap: 6, flexWrap: "nowrap" }}>
                                  <button
                                    type="button"
                                    className="btn btn-sm"
                                    disabled={busy}
                                    onClick={async () => {
                                      setBusy(true);
                                      try {
                                        const res = await api.scanSource(activeNs, s.id);
                                        await loadWorkspace(activeNs);
                                        notify(
                                          res.has_meaningful_changes
                                            ? tr(`数据源 ${s.name} 检测到上游变化，已生成增量提案`, `Drift detected in ${s.name}; proposal created.`)
                                            : tr(`数据源 ${s.name} 扫描完成，结构无变化`, `Scan finished for ${s.name} with no drift.`),
                                          "success",
                                        );
                                      } catch (e) {
                                        notify((e as Error).message, "error");
                                      } finally {
                                        setBusy(false);
                                      }
                                    }}
                                  >
                                    <RefreshCw size={12} strokeWidth={1.5} /> {tr("扫描", "Scan")}
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-sm"
                                    title={tr("能力探测（检测过滤算子、关系与查询契约）", "Probe query capabilities")}
                                    disabled={busy || probingSourceId === s.id}
                                    onClick={async () => {
                                      setProbingSourceId(s.id);
                                      try {
                                        const res = await api.probeSourceCapabilities(activeNs, s.id);
                                        const summary = (res.summary || res) as Record<string, unknown>;
                                        notify(
                                          tr(
                                            `能力探测完成 (${s.name})：健康 ${String(summary.healthy ?? 0)} / 总计 ${String(summary.total ?? 0)}`,
                                            `Capability probe (${s.name}): ${String(summary.healthy ?? 0)} / ${String(summary.total ?? 0)} healthy`,
                                          ),
                                          "success",
                                        );
                                      } catch (e) {
                                        notify((e as Error).message, "error");
                                      } finally {
                                        setProbingSourceId(null);
                                      }
                                    }}
                                  >
                                    <Radar size={12} className={probingSourceId === s.id ? "spin" : ""} />
                                    {tr("探测", "Probe")}
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-sm"
                                    title={tr("编辑连接与密码", "Edit connection & credentials")}
                                    disabled={busy}
                                    onClick={() => setEditingSource(s)}
                                  >
                                    <Pencil size={12} /> {tr("编辑", "Edit")}
                                  </button>
                                  <button
                                    type="button"
                                    className="btn btn-sm btn-ghost"
                                    title={tr("删除数据源", "Delete source")}
                                    disabled={busy}
                                    onClick={async () => {
                                      if (
                                        !(await approve(
                                          tr(`删除数据源「${s.name}」`, `Delete data source "${s.name}"`),
                                          tr(
                                            "将删除该连接及其扫描缓存资产。已发布的本体映射不会自动移除，可后续重新挖掘更新。",
                                            "Removes this connection and its cached assets. Published ontology classes remain until re-mined.",
                                          ),
                                          tr("确认删除", "Delete"),
                                        ))
                                      ) {
                                        return;
                                      }
                                      setBusy(true);
                                      try {
                                        await api.deleteSource(activeNs, s.id);
                                        await loadWorkspace(activeNs);
                                        notify(tr(`已删除数据源「${s.name}」`, `Deleted source "${s.name}"`), "info");
                                      } catch (e) {
                                        notify((e as Error).message, "error");
                                      } finally {
                                        setBusy(false);
                                      }
                                    }}
                                  >
                                    <Trash2 size={13} color="var(--sem-negative)" />
                                  </button>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>

                {driftEvents.length > 0 && (
                  <div className="card" style={{ padding: 0, overflow: "hidden", marginTop: 18 }}>
                    <div style={{ padding: "12px 16px", borderBottom: "1px solid var(--border-subtle)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <h2 className="card-title" style={{ margin: 0 }}>
                        {tr(`来源变更与待映射资产 (${driftEvents.length})`, `Upstream Schema Drift (${driftEvents.length})`)}
                      </h2>
                      <button type="button" className="btn btn-sm btn-primary" onClick={() => navigate("mine")}>
                        {tr("发起挖掘对齐 →", "Align via Mining →")}
                      </button>
                    </div>
                    <table className="table-clean">
                      <thead>
                        <tr>
                          <th style={{ width: 150 }}>{tr("变更类型", "Change Kind")}</th>
                          <th>{tr("涉及资产", "Affected Asset")}</th>
                          <th>{tr("说明", "Details")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {driftEvents.map((ev, idx) => (
                          <tr key={idx}>
                            <td>
                              <span className="tag tag-warning mono">{({ungrounded_new_asset:tr("待映射","Unmapped"),broken_grounding:tr("映射失效","Broken mapping"),source_semantic_change:tr("来源变更","Source changed")} as Record<string,string>)[String(ev.type)]||String(ev.type||ev.kind||"drift")}</span>
                            </td>
                            <td className="mono" style={{ fontSize: 12.5 }}>
                              {String(ev.name || ev.asset_name || ev.target || ev.source || "—")}
                            </td>
                            <td style={{ fontSize: 12.5, color: "var(--ink-secondary)" }}>
                              {String(ev.source_anchor || ev.summary || ev.detail || ev.message || "—")}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 本体 · 指标口径 & 统一评测页 */}
          {(view === "metrics" || view === "eval" || view === "scenarios") && activeNs && (
            <GovernanceCenter
              key={activeNs + ":" + view}
              showMetric={showMetric}
              builder={builder}
              admin={admin}
              onMining={() => navigate("mine")}
              onDesk={() => navigate("desk")}
              onOpenReview={(csId) => void openReviewForChangeset(csId)}
              pendingCount={pendingCount}
              section={view as GovernanceSection}
              namespaceSlug={activeNs}
              ontologies={ontologies}
              evalRuns={evalRuns}
              onRefresh={() => loadWorkspace(activeNs)}
              onBanner={notify}
            />
          )}
        </Suspense>
      </div>

      {/* ================================================================
          On-Demand Slide-Over Drawers (Keep Main Screens Calm & Focused)
          ================================================================ */}
      {activeNs && builder && (
        <SlideOverDrawer
          open={sqlDrawerOpen}
          title={tr("联邦 SQL 调试", "Federated SQL Lab")}
          subtitle={tr("直接编写并验证跨源只读 SQL，不影响业务问答台", "Run ad-hoc read-only federated SQL without leaving Ask")}
          size="xl"
          noPadding
          onClose={() => navigate("desk")}
        >
          <PlaygroundPanel namespaceSlug={activeNs} />
        </SlideOverDrawer>
      )}

      {activeNs && (
        <SlideOverDrawer
          open={versionsDrawerOpen}
          title={tr("版本管理、语义视图与导出", "Versions, Semantic Views & Export")}
          subtitle={tr("管理已发布本体版本回滚、语义视图、W3C OWL/R2RML 导出与 BYOO 导入", "Manage published versions, rollbacks, views, W3C export, and BYOO import")}
          size="xl"
          onClose={() => navigate("live")}
        >
          <Suspense fallback={<div className="skeleton" style={{ height: 180 }} />}>
            <GovernanceCenter
              key={`ver-${activeNs}`}
              section="ontologies"
              openView={slug=>{selectLens(slug);navigate("live");setGraphKey(k=>k+1)}}
              embedded
              builder={builder}
              admin={admin}
              onMining={() => {
                setVersionsDrawerOpen(false);
                navigate("mine");
              }}
              onDesk={() => {
                setVersionsDrawerOpen(false);
                navigate("desk");
              }}
              onOpenReview={(csId) => {
                setVersionsDrawerOpen(false);
                void openReviewForChangeset(csId);
              }}
              pendingCount={pendingCount}
              namespaceSlug={activeNs}
              ontologies={ontologies}
              evalRuns={evalRuns}
              onRefresh={() => loadWorkspace(activeNs)}
              onBanner={notify}
            />
          </Suspense>
        </SlideOverDrawer>
      )}

      {showWorkbench && activeNs && (
        <SlideOverDrawer
          open={actionsDrawerOpen}
          title={tr("业务动作配置与试跑", "Business Action Rules & Dry Run")}
          subtitle={tr("配置受控写动作的参数校验、审批层级与试跑验证", "Configure governed write actions, approval policies, and dry runs")}
          size="xl"
          noPadding
          onClose={() => navigate("inbox")}
        >
          <ActionDefinitions
            key={activeNs}
            ns={activeNs}
            admin={admin}
            adminOrBuilder={builder}
            sources={sources}
            ontologies={ontologies}
            refresh={() => loadWorkspace(activeNs)}
            inbox={() => setActionsDrawerOpen(false)}
            openSources={() => {
              setActionsDrawerOpen(false);
              navigate("sources");
            }}
            openReview={() => {
              setActionsDrawerOpen(false);
              navigate("review");
            }}
          />
        </SlideOverDrawer>
      )}

      {showAddSource && activeNs && (
        <AddSourceModal
          namespaceSlug={activeNs}
          onClose={() => setShowAddSource(false)}
          onCreated={async (mine) => {
            notify(tr("数据源扫描完成。", "Source scan completed."), "success");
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
                    prompt: tr(
                      `目标 ontology_slug 为 ${domainSlug}。请按 onto-mine Skill 先运行 \`ontopulse mine baseline --ontology-slug ${domainSlug} --out baseline.json\` 获取 L1 结构基线，再深度阅读源码/文档/样本补齐状态机规则、指标、算子、Wiki 与 Playbook，以 mining_mode="agent_l1_l2" 提交单一提案。`,
                      `Target ontology_slug is ${domainSlug}. Follow the onto-mine Skill: run \`ontopulse mine baseline --ontology-slug ${domainSlug} --out baseline.json\`, enrich state machines, rules, metrics, operators, Wikis, and Playbooks, and submit one unified proposal with mining_mode="agent_l1_l2".`,
                    ),
                    context: { ontology_slug: domainSlug, mining_pipeline: "l1_l2" },
                  });
                  notify(
                    tr(
                      `已自动派发给本地 Agent (${onlineRt.display_name || onlineRt.provider}) 执行 L1+L2 挖掘`,
                      `Dispatched L1+L2 mining task to local Agent (${onlineRt.display_name || onlineRt.provider})`,
                    ),
                    "success",
                  );
                } else {
                  await api.runMining(activeNs, domainSlug, domain?.name);
                  notify(
                    tr(
                      "已生成 L1 结构预扫草案。挂载本机 Coding Agent 可继续深挖状态机、指标与算子。",
                      "Generated L1 structural baseline. Pair a local Coding Agent for deep L2 mining.",
                    ),
                    "info",
                  );
                }
              } catch (e) {
                notify(tr(`扫描已完成，本体挖掘失败：${String(e)}`, `Mining failed: ${String(e)}`), "error");
              }
            }
            await loadWorkspace(activeNs);
          }}
        />
      )}

      {editingSource && activeNs && (
        <SourceEditModal
          namespaceSlug={activeNs}
          source={editingSource}
          onClose={() => setEditingSource(null)}
          onSaved={async (updated) => {
            notify(tr(`已更新数据源「${updated.name}」`, `Updated source "${updated.name}"`), "success");
            await loadWorkspace(activeNs);
          }}
        />
      )}

      {wsModalMode && (
        <WorkspaceManageModal
          activeNamespace={activeNsObj}
          mode={wsModalMode}
          onClose={() => setWsModalMode(null)}
          onNotify={notify}
          onCreated={async (created) => {
            await loadNamespaces();
            setActiveNs(created.slug);
            navigate("sources");
          }}
          onUpdated={async () => {
            await loadNamespaces();
            if (activeNs) await loadWorkspace(activeNs);
          }}
          onDeleted={async (deletedSlug) => {
            const list = await api.listNamespaces();
            setNamespaces(list);
            const next = list.find((n) => n.slug !== deletedSlug)?.slug || "";
            setActiveNs(next);
            if (next) {
              syncUrl(next, "desk", true);
            } else {
              window.history.replaceState({}, "", "/");
            }
          }}
        />
      )}

      {guideOpen && <Suspense fallback={null}><WorkflowGuideDrawer
        sample={admin&&!busy?()=>{setGuideOpen(false);void handleBootstrapDemo()}:undefined}
        open={guideOpen}
        activeView={view}
        namespaceSlug={activeNs}
        onClose={() => setGuideOpen(false)}
        onNavigate={(v) => navigate(v)}
      /></Suspense>}

      <CommandPalette
        open={cmdkOpen}
        onClose={() => setCmdkOpen(false)}
        namespaceSlug={activeNs}
        namespaces={namespaces}
        role={role}
        onNavigateView={(v) => navigate(v as ActiveView)}
        onSelectWorkspace={switchWorkspace}
        onJumpToOntologyItem={(kind, name) => {
          setGraphFocusTarget({ kind, name });
          setView("live");
          if (activeNs) syncUrl(activeNs, "live", false, { focusKind: kind, focusName: name });
        }}
        onJumpToPlaybook={(docSlug) => {
          setActiveDocSlug(docSlug);
          setView("playbooks");
          if (activeNs) syncUrl(activeNs, "playbooks", false, { resourceId: docSlug });
        }}
      />
    </div>
  );
}
