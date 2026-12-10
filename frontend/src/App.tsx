import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileCode2,
  GitBranch,
  Layers,
  Play,
  RefreshCw,
  Search,
  Sparkles,
} from "lucide-react";
import { api } from "./api";
import { CopilotPanel } from "./components/CopilotPanel";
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
  W3CExport,
} from "./types";

type ActiveTab = "studio" | "sources" | "playground" | "governance";

export function App() {
  const [namespaces, setNamespaces] = useState<Namespace[]>([]);
  const [activeNs, setActiveNs] = useState<string>("");
  const [tab, setTab] = useState<ActiveTab>("studio");

  const [sources, setSources] = useState<DataSource[]>([]);
  const [changesets, setChangesets] = useState<ChangesetSummary[]>([]);
  const [activeCsId, setActiveCsId] = useState<string>("");
  const [csDetail, setCsDetail] = useState<ChangesetDetail | null>(null);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);

  const [ontologies, setOntologies] = useState<OntologyInfo[]>([]);
  const [w3cExport, setW3CExport] = useState<W3CExport | null>(null);
  const [evalRuns, setEvalRuns] = useState<EvalRun[]>([]);
  const [drift, setDrift] = useState<Record<string, unknown> | null>(null);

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

  const refreshChangeset = async (csId = activeCsId) => {
    if (!activeNs || !csId) return;
    const detail = await api.getChangesetDetail(activeNs, csId);
    setCsDetail(detail);
    setOntologies(await api.listOntologies(activeNs));
  };

  const handleBootstrapDemo = async () => {
    setBusy(true);
    setStatusBanner("正在初始化企业级 OMS 示例（DuckDB 湖仓 + 代码库 AST + PRD 文档）并运行多 Agent 挖掘...");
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
      setStatusBanner(`OMS 示例加载完成：已扫描 3 类异构数据源并生成 Changeset ${res.changeset_id.slice(0, 8)}。`);
      await loadWorkspace(targetSlug);
      setTab("studio");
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
      setStatusBanner(`已一键批量确认 ${r.approved_count} 项 P2 高置信度映射。`);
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
      setStatusBanner(
        `本体发布成功（v${String(res.published_version)}）：发布 ${String(res.classes_published)} 个类、${String(
          res.relations_published
        )} 条关系，W3C pyoxigraph 校验通过=${String(res.w3c_valid)}。`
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

  const handleExportW3C = async (ontoSlug: string) => {
    if (!activeNs) return;
    setBusy(true);
    try {
      setW3CExport(await api.exportW3C(activeNs, ontoSlug));
    } finally {
      setBusy(false);
    }
  };

  const handleRunEval = async () => {
    if (!activeNs) return;
    setBusy(true);
    try {
      await api.runEvaluation(activeNs);
      setEvalRuns(await api.listEvalRuns(activeNs));
    } finally {
      setBusy(false);
    }
  };

  const selectedItem: ChangesetItem | null = useMemo(() => {
    if (!csDetail || !selectedItemId) return null;
    return csDetail.items.find((i) => i.id === selectedItemId) || null;
  }, [csDetail, selectedItemId]);

  return (
    <div className="studio-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">OP</span>
          <span>onto-pulse</span>
          <span style={{ fontSize: 12, fontWeight: 500, color: "#64748b" }}>
            Co-Curation Studio
          </span>
        </div>

        <nav className="nav-tabs" aria-label="Primary Workspace Views">
          <button
            className={`nav-tab ${tab === "studio" ? "active" : ""}`}
            onClick={() => setTab("studio")}
          >
            <Layers size={14} /> 协同审阅工作台
          </button>
          <button
            className={`nav-tab ${tab === "sources" ? "active" : ""}`}
            onClick={() => setTab("sources")}
          >
            <Database size={14} /> 数据源 ({sources.length})
          </button>
          <button
            className={`nav-tab ${tab === "playground" ? "active" : ""}`}
            onClick={() => setTab("playground")}
          >
            <Search size={14} /> 三层检索与 SQL
          </button>
          <button
            className={`nav-tab ${tab === "governance" ? "active" : ""}`}
            onClick={() => setTab("governance")}
          >
            <FileCode2 size={14} /> W3C 标准与测评
          </button>
        </nav>

        <div className="topbar-actions">
          {namespaces.length > 0 && (
            <select
              className="ns-select"
              value={activeNs}
              onChange={(e) => setActiveNs(e.target.value)}
            >
              {namespaces.map((ns) => (
                <option key={ns.id} value={ns.slug}>
                  {ns.name} ({ns.slug})
                </option>
              ))}
            </select>
          )}
          <button className="btn btn-primary" disabled={busy} onClick={handleBootstrapDemo}>
            <Sparkles size={14} /> 一键加载 OMS 示例并挖掘
          </button>
        </div>
      </header>

      {statusBanner && (
        <div
          style={{
            padding: "7px 20px",
            background: "#eff6ff",
            borderBottom: "1px solid #bfdbfe",
            fontSize: 12.5,
            color: "#1e3a8a",
            display: "flex",
            justifyContent: "space-between",
          }}
        >
          <span>{statusBanner}</span>
          <button
            style={{ border: "none", background: "transparent", cursor: "pointer", color: "#1d4ed8" }}
            onClick={() => setStatusBanner("")}
          >
            关闭
          </button>
        </div>
      )}

      {tab === "studio" && (
        <div className="studio-body">
          {!csDetail ? (
            <div className="page-scroll">
              <div className="empty-state">
                <h1>开启有据可循的 Agent 本体挖掘与协同确认</h1>
                <p>
                  点击下方按钮，系统将自动接入内置的 OMS 示例（DuckDB 订单湖仓 + Python/SQL
                  代码库 + PRD 业务文档），完成零拷贝扫描、跨源冲突检测与多 Agent 建模，并生成可交互问答审阅的
                  Changeset。
                </p>
                <button className="btn btn-primary" disabled={busy} onClick={handleBootstrapDemo}>
                  <Sparkles size={15} /> 立即运行 OMS 全流程演示
                </button>
              </div>
            </div>
          ) : (
            <>
              {/* Left Triage Rail */}
              <aside className="left-rail">
                <div className="rail-section">
                  <div className="rail-heading">
                    <span>Changeset 提案</span>
                    <GitBranch size={12} />
                  </div>
                  <select
                    className="ns-select"
                    style={{ width: "100%" }}
                    value={activeCsId}
                    onChange={async (e) => {
                      setActiveCsId(e.target.value);
                      await refreshChangeset(e.target.value);
                    }}
                  >
                    {changesets.map((cs) => (
                      <option key={cs.id} value={cs.id}>
                        {cs.title} [{cs.status}]
                      </option>
                    ))}
                  </select>
                </div>

                {(["p0_conflict", "p1_core", "p2_batch"] as const).map((bucket) => {
                  const bucketItems = csDetail.items.filter((i) => i.triage_bucket === bucket);
                  if (bucketItems.length === 0) return null;
                  const label =
                    bucket === "p0_conflict"
                      ? "P0 跨源冲突与歧义"
                      : bucket === "p1_core"
                      ? "P1 核心本体与规则"
                      : "P2 高置信度批过";
                  return (
                    <div key={bucket} className="rail-section">
                      <div className="rail-heading">
                        <span>{label}</span>
                        <span>{bucketItems.length}</span>
                      </div>
                      {bucketItems.map((it) => {
                        const title = String(it.payload_json.name || it.payload_json.title || it.entity_kind);
                        const done = it.decision_status !== "pending";
                        return (
                          <button
                            key={it.id}
                            className={`triage-item ${selectedItemId === it.id ? "selected" : ""}`}
                            onClick={() => setSelectedItemId(it.id)}
                          >
                            <div className="triage-title">
                              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {title}
                              </span>
                              {done ? (
                                <CheckCircle2 size={13} color="#047857" />
                              ) : bucket === "p0_conflict" ? (
                                <AlertTriangle size={13} color="#b91c1c" />
                              ) : null}
                            </div>
                            <div className="triage-meta">
                              <span>{it.entity_kind}</span>
                              <span>·</span>
                              <span>{it.domain_tag}</span>
                              <span>·</span>
                              <span>{Math.round((it.decision_dossier?.confidence ?? 0.8) * 100)}%</span>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  );
                })}
              </aside>

              {/* Center Interactive ReactFlow Canvas + Evidence Dossier Drawer */}
              <main className="center-stage">
                <OntologyGraphCanvas
                  items={csDetail.items}
                  selectedItemId={selectedItemId}
                  onSelectItem={setSelectedItemId}
                />

                {selectedItem && (
                  <section className="dossier-drawer">
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        marginBottom: 10,
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <strong style={{ fontSize: 14 }}>
                          Decision Dossier ·{" "}
                          {String(selectedItem.payload_json.name || selectedItem.payload_json.title)}
                        </strong>
                        <span className="badge badge-blue">{selectedItem.entity_kind}</span>
                        <span
                          className={`badge ${
                            selectedItem.decision_status === "approved" ||
                            selectedItem.decision_status === "amended"
                              ? "badge-approved"
                              : "badge-p1"
                          }`}
                        >
                          {selectedItem.decision_status}
                        </span>
                      </div>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          className="btn btn-sm btn-emerald"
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
                        <div style={{ fontSize: 12.5, color: "#334155", marginBottom: 8 }}>
                          <strong>建模依据：</strong>
                          {selectedItem.decision_dossier?.rationale}
                        </div>
                        {(selectedItem.decision_dossier?.open_questions?.length ?? 0) > 0 && (
                          <div style={{ fontSize: 12, color: "#b91c1c", marginBottom: 8 }}>
                            <strong>待人类确认：</strong>
                            {selectedItem.decision_dossier.open_questions.join("；")}
                          </div>
                        )}
                        {(selectedItem.decision_dossier?.alternatives_rejected?.length ?? 0) > 0 && (
                          <div style={{ fontSize: 12, color: "#475569" }}>
                            <strong>已放弃备选方案：</strong>
                            {selectedItem.decision_dossier.alternatives_rejected.map((alt, i) => (
                              <div key={i}>
                                · {alt.option}（原因：{alt.reason}）
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <div>
                        <div style={{ fontSize: 11, fontWeight: 600, color: "#64748b", marginBottom: 6 }}>
                          硬证据锚点（DB / Code AST / Document）
                        </div>
                        {(selectedItem.decision_dossier?.evidences || []).map((ev, i) => (
                          <div key={i} className="evidence-card">
                            <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                              <span className="badge badge-p2">{ev.type}</span>
                              <span className="evidence-anchor">{ev.ref}</span>
                            </div>
                            <div style={{ marginTop: 4, color: "#334155" }}>{ev.summary}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  </section>
                )}
              </main>

              {/* Right Docked Co-pilot Panel */}
              <CopilotPanel
                detail={csDetail}
                selectedItem={selectedItem}
                busy={busy}
                onSendChat={handleSendChat}
                onBatchApproveP2={handleBatchApproveP2}
                onPublish={handlePublish}
              />
            </>
          )}
        </div>
      )}

      {tab === "sources" && (
        <div className="page-scroll">
          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h2 style={{ margin: 0 }}>已连接零拷贝数据源</h2>
              <button
                className="btn btn-primary btn-sm"
                disabled={busy || !activeNs}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api.runMining(activeNs);
                    await loadWorkspace(activeNs);
                    setTab("studio");
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <Sparkles size={13} /> 重新触发全源本体挖掘
              </button>
            </div>
            <table className="table-clean">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>类型</th>
                  <th>说明</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.id}>
                    <td><strong>{s.name}</strong></td>
                    <td><span className="badge badge-blue">{s.kind}</span></td>
                    <td>{s.description}</td>
                    <td><span className="badge badge-approved">{s.sync_status}</span></td>
                    <td>
                      <button
                        className="btn btn-sm"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          try {
                            await api.scanSource(activeNs, s.id);
                            await loadWorkspace(activeNs);
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        <RefreshCw size={12} /> 增量扫描
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {drift && (
            <div className="card">
              <h2>上游数据与代码漂移监测（Drift Detection）</h2>
              <pre className="code-block">{JSON.stringify(drift, null, 2)}</pre>
            </div>
          )}
        </div>
      )}

      {tab === "playground" && activeNs && <PlaygroundPanel namespaceSlug={activeNs} />}

      {tab === "governance" && (
        <div className="page-scroll">
          <div className="card">
            <h2>已发布本体 & W3C 标准导出（OWL 2 Turtle / R2RML / SHACL）</h2>
            <table className="table-clean">
              <thead>
                <tr>
                  <th>Slug</th>
                  <th>名称</th>
                  <th>类型</th>
                  <th>状态</th>
                  <th>版本</th>
                  <th>导出</th>
                </tr>
              </thead>
              <tbody>
                {ontologies.map((o) => (
                  <tr key={o.id}>
                    <td style={{ fontFamily: "var(--font-mono)" }}>{o.slug}</td>
                    <td>{o.name}</td>
                    <td><span className="badge badge-p2">{o.kind}</span></td>
                    <td>
                      <span className={`badge ${o.status === "published" ? "badge-approved" : "badge-p1"}`}>
                        {o.status}
                      </span>
                    </td>
                    <td>v{o.version}</td>
                    <td>
                      <button className="btn btn-sm" onClick={() => handleExportW3C(o.slug)}>
                        导出 W3C Turtle / R2RML
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {w3cExport && (
              <div style={{ marginTop: 14 }}>
                <div style={{ marginBottom: 8, fontSize: 13 }}>
                  <strong>pyoxigraph 语法校验：</strong>{" "}
                  {w3cExport.validation.valid ? "✅ 通过" : "❌ 发现错误"}
                </div>
                <pre className="code-block">{w3cExport.owl_turtle}</pre>
                {w3cExport.r2rml_turtle.includes("TriplesMap") && (
                  <>
                    <h3 style={{ fontSize: 13, marginTop: 12 }}>R2RML 虚拟知识图谱映射</h3>
                    <pre className="code-block">{w3cExport.r2rml_turtle}</pre>
                  </>
                )}
              </div>
            )}
          </div>

          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
              <h2 style={{ margin: 0 }}>断言式质量回归测评（Evaluation Gate）</h2>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  className="btn btn-sm"
                  disabled={busy || !activeNs}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const res = await api.mineTraces(activeNs);
                      setStatusBanner(`Trace 反馈挖掘结果: ${JSON.stringify(res)}`);
                      await loadWorkspace(activeNs);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  运行 Trace 自学习挖掘
                </button>
                <button className="btn btn-primary btn-sm" disabled={busy || !activeNs} onClick={handleRunEval}>
                  <Play size={13} /> 运行回归测评
                </button>
              </div>
            </div>
            {evalRuns.length === 0 ? (
              <p style={{ fontSize: 13, color: "#64748b" }}>暂无测评记录，点击「运行回归测评」建立基线。</p>
            ) : (
              <table className="table-clean">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>通过 / 总场景</th>
                    <th>得分</th>
                    <th>较基线变化 (Delta)</th>
                  </tr>
                </thead>
                <tbody>
                  {evalRuns.map((r) => (
                    <tr key={r.id}>
                      <td>{new Date(r.created_at).toLocaleString()}</td>
                      <td>
                        {r.passed_scenarios} / {r.total_scenarios}
                      </td>
                      <td>
                        <span className="badge badge-approved">{Math.round(r.score * 100)}%</span>
                      </td>
                      <td>{r.delta_score === null ? "Baseline" : `${r.delta_score >= 0 ? "+" : ""}${Math.round(r.delta_score * 100)}%`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
