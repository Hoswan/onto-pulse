import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Boxes,
  CheckCheck,
  Database,
  GitPullRequest,
  KeyRound,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Settings,
  X,
} from "lucide-react";
import { api } from "./api";
import { AddSourceModal } from "./components/AddSourceModal";
import { CopilotPanel } from "./components/CopilotPanel";
import { GovernanceCenter, type GovernanceSection } from "./components/GovernanceCenter";
import { LivingGraphView } from "./components/LivingGraphView";
import { OntologyGraphCanvas } from "./components/OntologyGraphCanvas";
import { PlaygroundPanel } from "./components/PlaygroundPanel";
import type {
  ChangesetDetail,
  ChangesetItem,
  ChangesetSummary,
  DataSource,
  EvalRun,
  Namespace,
  OntologyInfo,
} from "./types";

type ActiveView =
  | "live"
  | "review"
  | "ontologies"
  | "metrics"
  | "sources"
  | "playground"
  | "serving"
  | "eval"
  | "settings";

const VIEW_META: Record<ActiveView, { group: string; label: string }> = {
  live: { group: "本体建模", label: "活图谱" },
  review: { group: "本体建模", label: "变更评审" },
  ontologies: { group: "本体建模", label: "本体目录" },
  metrics: { group: "本体建模", label: "指标口径" },
  sources: { group: "数据集成", label: "数据源" },
  playground: { group: "服务与消费", label: "检索验证" },
  serving: { group: "服务与消费", label: "MCP 与授权" },
  eval: { group: "服务与消费", label: "质量评测" },
  settings: { group: "平台", label: "系统设置" },
};

export function App() {
  const [namespaces, setNamespaces] = useState<Namespace[]>([]);
  const [activeNs, setActiveNs] = useState<string>("");
  const [view, setView] = useState<ActiveView>("live");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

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
    const list = await api.listNamespaces();
    setNamespaces(list);
    if (list.length > 0 && !activeNs) {
      setActiveNs(list[0].slug);
    }
  }, [activeNs]);

  const loadWorkspace = useCallback(async (slug: string) => {
    if (!slug) return;
    const [srcList, csList, ontoList, runList, driftRes] = await Promise.all([
      api.listSources(slug),
      api.listChangesets(slug),
      api.listOntologies(slug),
      api.listEvalRuns(slug),
      api.getDrift(slug),
    ]);
    setSources(srcList);
    setChangesets(csList);
    setOntologies(ontoList);
    setEvalRuns(runList);
    setDrift(driftRes);

    if (csList.length > 0) {
      const targetId = csList[0].id;
      setActiveCsId(targetId);
      const detail = await api.getChangesetDetail(slug, targetId);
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
  }, []);

  useEffect(() => {
    void loadNamespaces();
  }, [loadNamespaces]);

  useEffect(() => {
    if (activeNs) {
      void loadWorkspace(activeNs);
    }
  }, [activeNs, loadWorkspace]);

  // Gently poll sources & changesets every 30s so background worker auto-drift drafts appear live
  useEffect(() => {
    if (!activeNs) return;
    const timer = window.setInterval(async () => {
      if (document.visibilityState !== "visible" || busy) return;
      try {
        const [srcList, csList, driftRes] = await Promise.all([
          api.listSources(activeNs),
          api.listChangesets(activeNs),
          api.getDrift(activeNs),
        ]);
        setSources(srcList);
        setChangesets(csList);
        setDrift(driftRes);
      } catch {
        // silent background poll
      }
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [activeNs, busy]);

  const refreshChangeset = async (csId = activeCsId) => {
    if (!activeNs || !csId) return;
    const detail = await api.getChangesetDetail(activeNs, csId);
    setCsDetail(detail);
    setOntologies(await api.listOntologies(activeNs));
  };

  const handleCreateNamespace = async () => {
    const rawSlug = window.prompt("输入新工作空间 Slug（小写字母、数字或短横线，如 erp-prod）：");
    if (!rawSlug || !rawSlug.trim()) return;
    const slug = rawSlug.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "-");
    const name = window.prompt("输入工作空间显示名称：", slug) || slug;
    setBusy(true);
    try {
      await api.createNamespace(slug, name);
      await loadNamespaces();
      setActiveNs(slug);
      setStatusBanner(`已创建空间 ${name}（${slug}），并初始化内置系统本体。`);
    } catch (e) {
      setStatusBanner(`创建失败：${String(e)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleBootstrapDemo = async () => {
    setBusy(true);
    setStatusBanner("正在接入 OMS 示例（DuckDB 湖仓、代码库与 PRD 文档）并执行多 Agent 挖掘…");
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
      setStatusBanner(`OMS 示例已就绪，已生成提案 ${res.changeset_id.slice(0, 8)}。`);
      await loadWorkspace(targetSlug);
      setView("review");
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
      const res = await api.publishChangeset(activeNs, activeCsId, true);
      const metricsPub = Number(res.metrics_published || 0);
      setStatusBanner(
        `本体 v${String(res.published_version)} 已发布：${String(res.classes_published)} 个类、${String(
          res.relations_published
        )} 条关系` +
          (metricsPub > 0 ? `、${metricsPub} 项一等公民指标` : "") +
          `，W3C 校验${res.w3c_valid ? "通过" : "发现问题"}。`
      );
      await loadWorkspace(activeNs);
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

  const selectedItem: ChangesetItem | null = useMemo(() => {
    if (!csDetail || !selectedItemId) return null;
    return csDetail.items.find((i) => i.id === selectedItemId) || null;
  }, [csDetail, selectedItemId]);

  const activeNsObj = useMemo(
    () => namespaces.find((n) => n.slug === activeNs) || null,
    [namespaces, activeNs]
  );

  const p2Pending = csDetail?.agenda.buckets.p2_batch?.pending ?? 0;
  const isPublished = csDetail?.changeset.status === "published";
  const openAutoDrafts = useMemo(
    () =>
      changesets.filter((c) => c.origin === "drift_reinduce" && c.status !== "published").length,
    [changesets]
  );

  const driftEvents = (drift?.drifts as Array<Record<string, unknown>> | undefined) || [];
  const driftHasChanges = Boolean(drift?.has_drift) || driftEvents.length > 0;
  const currentMeta = VIEW_META[view];

  const navGroups: Array<{
    label: string;
    items: Array<{
      key: ActiveView;
      label: string;
      icon: typeof GitPullRequest;
      badge?: string;
      badgeAccent?: boolean;
    }>;
  }> = [
    {
      label: "本体建模",
      items: [
        {
          key: "live",
          label: "活图谱",
          icon: Radio,
          badge: driftHasChanges ? "漂移" : undefined,
          badgeAccent: driftHasChanges,
        },
        {
          key: "review",
          label: "变更评审",
          icon: GitPullRequest,
          badge: openAutoDrafts > 0 ? `+${openAutoDrafts}` : undefined,
          badgeAccent: openAutoDrafts > 0,
        },
        {
          key: "ontologies",
          label: "本体目录",
          icon: Boxes,
          badge: ontologies.length > 0 ? String(ontologies.length) : undefined,
        },
        { key: "metrics", label: "指标口径", icon: BarChart3 },
      ],
    },
    {
      label: "数据集成",
      items: [
        {
          key: "sources",
          label: "数据源",
          icon: Database,
          badge: String(sources.length),
        },
      ],
    },
    {
      label: "服务与消费",
      items: [
        { key: "playground", label: "检索验证", icon: Search },
        { key: "serving", label: "MCP 与授权", icon: KeyRound },
        { key: "eval", label: "质量评测", icon: Activity },
      ],
    },
  ];

  const isGovernanceView =
    view === "ontologies" ||
    view === "metrics" ||
    view === "serving" ||
    view === "eval" ||
    view === "settings";

  return (
    <div className="app-shell">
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
              <span className="brand-mark" style={{ background: "var(--bg-surface)", color: "var(--ink-primary)", border: "1px solid var(--border-strong)" }}>
                {(activeNsObj?.name || "O").slice(0, 1).toUpperCase()}
              </span>
            </button>
          ) : (
            <>
              {namespaces.length > 0 && (
                <select
                  className="ns-select"
                  aria-label="切换工作空间"
                  value={activeNs}
                  onChange={(e) => setActiveNs(e.target.value)}
                >
                  {namespaces.map((ns) => (
                    <option key={ns.id} value={ns.slug}>
                      {ns.name} · {ns.slug}
                    </option>
                  ))}
                </select>
              )}
              <button
                className="btn btn-ghost btn-icon"
                style={{ flexShrink: 0 }}
                disabled={busy}
                onClick={handleCreateNamespace}
                title="新建工作空间"
                aria-label="新建工作空间"
              >
                <Plus size={16} strokeWidth={1.5} />
              </button>
            </>
          )}
        </div>

        {/* Grouped Lifecycle Navigation */}
        <nav className="sidebar-nav" aria-label="主导航">
          {navGroups.map((group, gi) => (
            <div key={group.label} className="sidebar-group">
              {sidebarCollapsed ? (
                gi > 0 && <div className="sidebar-divider" />
              ) : (
                <div className="sidebar-group-label">{group.label}</div>
              )}
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.key}
                    type="button"
                    className={`sidebar-item ${view === item.key ? "active" : ""}`}
                    onClick={() => setView(item.key)}
                    title={sidebarCollapsed ? `${group.label} · ${item.label}` : undefined}
                  >
                    <Icon size={16} strokeWidth={1.5} style={{ flexShrink: 0 }} />
                    {!sidebarCollapsed && (
                      <>
                        <span className="sidebar-item-label">{item.label}</span>
                        {item.badge &&
                          (item.badgeAccent ? (
                            <span
                              className="tag tag-accent mono tabular"
                              style={{ padding: "0 5px", fontSize: 11 }}
                              title="检测到上游漂移，已自动生成待审增量提案"
                            >
                              {item.badge}
                            </span>
                          ) : (
                            <span className="sidebar-item-count">{item.badge}</span>
                          ))}
                      </>
                    )}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Pinned Bottom System Settings */}
        <div className="sidebar-footer">
          <button
            type="button"
            className={`sidebar-item ${view === "settings" ? "active" : ""}`}
            onClick={() => setView("settings")}
            title={sidebarCollapsed ? "系统设置" : undefined}
          >
            <Settings size={16} strokeWidth={1.5} style={{ flexShrink: 0 }} />
            {!sidebarCollapsed && <span className="sidebar-item-label">系统设置</span>}
          </button>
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
            <span className="breadcrumb-muted">{currentMeta.group}</span>
            <span className="breadcrumb-sep">/</span>
            <span className="breadcrumb-current">{currentMeta.label}</span>
          </div>

          <div className="context-actions">
            {view === "review" && csDetail && (
              isPublished ? (
                <span className="tag tag-positive">
                  <span className="status-dot positive" /> 已发布
                </span>
              ) : (
                <button className="btn btn-primary" disabled={busy} onClick={handlePublish}>
                  发布本体
                </button>
              )
            )}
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

        {/* View 0: 活图谱 (Living Ontology Graph & Live Pulse Explorer) */}
        {view === "live" && activeNs && (
          <LivingGraphView
            namespaceSlug={activeNs}
            onJumpToReview={async (csId) => {
              if (csId) {
                setActiveCsId(csId);
                await refreshChangeset(csId);
              }
              setView("review");
            }}
            onJumpToSources={() => setView("sources")}
            onJumpToPlayground={() => setView("playground")}
            onBanner={setStatusBanner}
          />
        )}

        {/* View 1: 变更评审 (Co-Curation Studio Workbench) */}
        {view === "review" && (
          <div className="studio-body">
            {!csDetail ? (
              <div className="page-scroll">
                <div className="empty-state">
                  <h1>开始跨源本体挖掘与协同确认</h1>
                  <p>
                    接入你的关系型数据库、分析湖仓、代码库、业务文档或 API / MCP，
                    也可以一键加载内置 OMS 示例体验完整的冲突检测、实时探查与发布闭环。
                  </p>
                  <div style={{ display: "flex", justifyContent: "center", gap: 10 }}>
                    <button className="btn btn-primary" disabled={busy} onClick={handleBootstrapDemo}>
                      加载 OMS 示例并挖掘
                    </button>
                    {activeNs && (
                      <button className="btn" disabled={busy} onClick={() => setShowAddSource(true)}>
                        <Plus size={15} strokeWidth={1.5} /> 添加数据源
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ) : (
              <>
                <aside className="left-rail" style={{ width: 248 }}>
                  <div className="rail-top">
                    <div className="rail-top-row">
                      <span>审阅提案 (Changeset)</span>
                      <span className="tabular">{changesets.length} 个</span>
                    </div>
                    <select
                      className="ns-select"
                      value={activeCsId}
                      onChange={async (e) => {
                        setActiveCsId(e.target.value);
                        await refreshChangeset(e.target.value);
                      }}
                    >
                      {changesets.map((cs) => (
                        <option key={cs.id} value={cs.id}>
                          {cs.title.replace(/^本体挖掘提案[:：]\s*/, "")}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="rail-scroll">
                    {(["p0_conflict", "p1_core", "p2_batch"] as const).map((bucket) => {
                      const bucketItems = csDetail.items.filter((i) => i.triage_bucket === bucket);
                      if (bucketItems.length === 0) return null;
                      const label =
                        bucket === "p0_conflict"
                          ? "P0 跨源冲突"
                          : bucket === "p1_core"
                          ? "P1 核心本体与指标"
                          : "P2 常规映射";
                      return (
                        <div key={bucket} className="rail-group">
                          <div className="rail-group-title">
                            <span>{label}</span>
                            <span className="mono tabular">{bucketItems.length}</span>
                          </div>
                          {bucketItems.map((it) => {
                            const title = String(
                              it.payload_json.name || it.payload_json.title || it.entity_kind
                            );
                            const isDone = it.decision_status !== "pending";
                            const dotClass = isDone
                              ? "positive"
                              : bucket === "p0_conflict"
                              ? "negative"
                              : "warning";
                            return (
                              <button
                                key={it.id}
                                className={`triage-item ${selectedItemId === it.id ? "selected" : ""}`}
                                onClick={() => setSelectedItemId(it.id)}
                                title={title}
                              >
                                <span
                                  className={`status-dot ${dotClass}`}
                                  style={{ marginTop: 6 }}
                                />
                                <div className="triage-item-body">
                                  <div className="triage-title">{title}</div>
                                  <div className="triage-meta">
                                    <span>{it.entity_kind}</span>
                                    <span>·</span>
                                    <span>{it.domain_tag}</span>
                                    <span className="triage-conf">
                                      {Math.round((it.decision_dossier?.confidence ?? 0.8) * 100)}%
                                    </span>
                                  </div>
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      );
                    })}
                  </div>

                  {p2Pending > 0 && (
                    <div className="rail-footer">
                      <button
                        className="btn"
                        style={{ width: "100%" }}
                        disabled={busy}
                        onClick={handleBatchApproveP2}
                      >
                        <CheckCheck size={15} strokeWidth={1.5} />
                        <span>批量确认 P2（{p2Pending}）</span>
                      </button>
                    </div>
                  )}
                </aside>

                <main className="center-stage">
                  <OntologyGraphCanvas
                    items={csDetail.items}
                    selectedItemId={selectedItemId}
                    onSelectItem={setSelectedItemId}
                  />

                  {selectedItem && (
                    <section className="dossier-drawer">
                      <div className="dossier-header">
                        <div className="dossier-title-group">
                          <span className="dossier-title">
                            {String(selectedItem.payload_json.name || selectedItem.payload_json.title)}
                          </span>
                          <span className="tag mono">{selectedItem.entity_kind}</span>
                          <span
                            className={`tag ${
                              selectedItem.decision_status === "approved" ||
                              selectedItem.decision_status === "amended"
                                ? "tag-positive"
                                : selectedItem.decision_status === "rejected"
                                ? "tag-negative"
                                : "tag-warning"
                            }`}
                          >
                            {selectedItem.decision_status}
                          </span>
                        </div>

                        <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                          <button
                            className="btn btn-sm btn-primary"
                            disabled={busy}
                            onClick={() => handleItemDecision(selectedItem.id, "approved")}
                          >
                            确认通过
                          </button>
                          <button
                            className="btn btn-sm"
                            disabled={busy}
                            onClick={() => handleItemDecision(selectedItem.id, "rejected")}
                          >
                            拒绝
                          </button>
                        </div>
                      </div>

                      <div className="dossier-grid">
                        <div>
                          <div className="dossier-block">
                            <strong>建模依据：</strong>
                            {selectedItem.decision_dossier?.rationale}
                          </div>

                          {selectedItem.entity_kind === "metric" &&
                            Boolean(selectedItem.payload_json.sql_expression) && (
                              <div className="dossier-block">
                                <strong>自动挖掘 SQL 口径：</strong>
                                <pre
                                  className="code-block"
                                  style={{ marginTop: 4, fontSize: 11.5, padding: "8px 10px" }}
                                >
                                  {String(selectedItem.payload_json.sql_expression)}
                                </pre>
                              </div>
                            )}

                          {(selectedItem.decision_dossier?.open_questions?.length ?? 0) > 0 && (
                            <div className="dossier-alert">
                              待确认：{selectedItem.decision_dossier.open_questions.join("；")}
                            </div>
                          )}

                          {(selectedItem.decision_dossier?.alternatives_rejected?.length ?? 0) > 0 && (
                            <div className="dossier-block" style={{ marginBottom: 0 }}>
                              <strong>已排除备选方案：</strong>
                              {selectedItem.decision_dossier.alternatives_rejected.map((alt, i) => (
                                <div key={i} style={{ marginTop: 2 }}>
                                  · {alt.option}（{alt.reason}）
                                </div>
                              ))}
                            </div>
                          )}
                        </div>

                        <div>
                          <div className="field-label" style={{ marginBottom: 8 }}>
                            证据锚点（{selectedItem.decision_dossier?.evidences?.length ?? 0}）
                          </div>
                          <div className="evidence-list">
                            {(selectedItem.decision_dossier?.evidences || []).map((ev, i) => (
                              <div key={i} className="evidence-card">
                                <div className="evidence-card-top">
                                  <span className="tag mono">{ev.type}</span>
                                  <span className="evidence-anchor" title={ev.ref}>
                                    {ev.ref}
                                  </span>
                                </div>
                                <div style={{ color: "var(--ink-secondary)" }}>{ev.summary}</div>
                              </div>
                            ))}
                          </div>
                        </div>
                      </div>
                    </section>
                  )}
                </main>

                <CopilotPanel
                  detail={csDetail}
                  selectedItem={selectedItem}
                  busy={busy}
                  onSendChat={handleSendChat}
                />
              </>
            )}
          </div>
        )}

        {/* View 2: 数据源 (Keep Data In Place + Zero-Config Auto Sync) */}
        {view === "sources" && (
          <div className="page-scroll">
            <div className="page-container">
              <div className="page-header">
                <div>
                  <h1 className="page-title">数据源连接</h1>
                  <p className="page-subtitle">
                    Keep Data In Place · 零数据搬运，接入即默认开启自动增量巡检，支持关系型数据库、湖仓、代码库、文档、REST API 与外部 MCP
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button className="btn" disabled={busy} onClick={handleBootstrapDemo}>
                    加载 OMS 示例
                  </button>
                  <button
                    className="btn btn-primary"
                    disabled={busy || !activeNs || sources.length === 0}
                    onClick={async () => {
                      setBusy(true);
                      try {
                        await api.runMining(activeNs);
                        await loadWorkspace(activeNs);
                        setView("review");
                      } finally {
                        setBusy(false);
                      }
                    }}
                  >
                    <Play size={14} strokeWidth={1.5} /> 运行本体挖掘
                  </button>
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
                                        : `已将 ${s.name} 设为仅手动扫描。`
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
                            <td className="tabular" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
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
                                        : `数据源 ${s.name} 扫描完成，结构无变化。`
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

        {/* Views 4-8: 本体目录 / 指标口径 / MCP 与授权 / 质量评测 / 系统设置 */}
        {isGovernanceView && activeNs && (
          <GovernanceCenter
            section={view as GovernanceSection}
            namespaceSlug={activeNs}
            ontologies={ontologies}
            evalRuns={evalRuns}
            onRefresh={() => loadWorkspace(activeNs)}
            onBanner={setStatusBanner}
          />
        )}
      </div>

      {showAddSource && activeNs && (
        <AddSourceModal
          namespaceSlug={activeNs}
          onClose={() => setShowAddSource(false)}
          onCreated={async () => {
            setStatusBanner("数据源已添加并完成零拷贝扫描。");
            await loadWorkspace(activeNs);
          }}
        />
      )}
    </div>
  );
}
