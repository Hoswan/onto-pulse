import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Boxes,
  Clock,
  Database,
  GitPullRequest,
  Lock,
  Radio,
  RefreshCw,
  Search,
  ShieldAlert,
} from "lucide-react";
import { api } from "../api";
import type {
  EvolutionEvent,
  LivingClassNode,
  LivingGraphResponse,
  LivingMetricNode,
} from "../types";

type GraphFilter = "all" | "classes" | "metrics" | "drifted";

const SOURCE_BADGE_MAP: Record<string, string> = {
  postgres: "PG",
  mysql: "MySQL",
  sqlite: "SQLite",
  duckdb: "DuckDB",
  codebase: "Code",
  documents: "Docs",
  rest_api: "REST",
  mcp_server: "MCP",
};

function formatMetricValue(val: unknown): string {
  if (val === null || val === undefined) return "—";
  if (typeof val === "number") {
    return Number.isInteger(val)
      ? val.toLocaleString("zh-CN")
      : val.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  const n = Number(val);
  if (!Number.isNaN(n) && String(val).trim() !== "") {
    return Number.isInteger(n)
      ? n.toLocaleString("zh-CN")
      : n.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  return String(val);
}

function formatShortTime(iso: string | null | undefined): string {
  if (!iso) return "未同步";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

interface LivingClassFlowData extends Record<string, unknown> {
  node: LivingClassNode;
  isSelected: boolean;
}

interface LivingMetricFlowData extends Record<string, unknown> {
  node: LivingMetricNode;
  isSelected: boolean;
}

function LivingClassFlowNode({ data }: NodeProps<Node<LivingClassFlowData>>) {
  const { node, isSelected } = data;
  const dotClass =
    node.drift_status === "drifted"
      ? "negative"
      : node.drift_status === "pending_review"
      ? "warning"
      : "positive";

  return (
    <div
      className={`onto-node living-class-node ${isSelected ? "selected" : ""} ${
        node.drift_status === "drifted" ? "is-drifted" : ""
      }`}
    >
      <Handle
        type="target"
        position={Position.Left}
        style={{ width: 7, height: 7, background: "#737373", border: "1.5px solid #ffffff" }}
      />
      <div className="onto-node-header">
        <div className="onto-node-title-wrap">
          <div className="onto-node-title" title={node.name}>
            {node.name}
          </div>
          <div className="onto-node-sub" title={node.display_name}>
            {node.display_name !== node.name ? node.display_name : node.domain_tag}
          </div>
        </div>
        <div className="onto-node-icons">
          {node.human_pinned && <Lock size={12} strokeWidth={1.5} color="#737373" />}
          <span
            className={`status-dot ${dotClass}`}
            title={
              node.drift_status === "drifted"
                ? "上游存在漂移"
                : node.drift_status === "pending_review"
                ? "存在待审演进提案"
                : "已发布且健康"
            }
          />
        </div>
      </div>

      {node.source_kinds.length > 0 && (
        <div className="living-node-badges">
          {node.source_kinds.map((sk) => (
            <span key={sk} className="living-source-pill">
              {SOURCE_BADGE_MAP[sk] || sk}
            </span>
          ))}
          {node.primary_table && <span className="living-table-pill mono">{node.primary_table}</span>}
        </div>
      )}

      <div className="onto-node-body">
        {node.properties.slice(0, 4).map((p) => (
          <div key={p.name} className="onto-prop-row">
            <span className="onto-prop-name">
              {p.name}
              {p.is_pii && <span className="pii-mini">PII</span>}
            </span>
            <span className="onto-prop-type">{p.xsd_type.replace("xsd:", "")}</span>
          </div>
        ))}
        {node.properties.length > 4 && (
          <div className="tabular" style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 4 }}>
            其余 {node.properties.length - 4} 个属性
          </div>
        )}
      </div>

      <div className="living-node-footer tabular">
        <span>{node.row_count !== null ? `${node.row_count.toLocaleString("zh-CN")} 行` : "联邦实体"}</span>
        <span>·</span>
        <span>{node.dependent_metrics.length} 指标</span>
        <span>·</span>
        <span>引用 {node.usage_hits}</span>
      </div>

      <Handle
        type="target"
        id="bottom"
        position={Position.Bottom}
        style={{ width: 7, height: 7, background: "#2563eb", border: "1.5px solid #ffffff" }}
      />
      <Handle
        type="source"
        position={Position.Right}
        style={{ width: 7, height: 7, background: "#737373", border: "1.5px solid #ffffff" }}
      />
    </div>
  );
}

function LivingMetricFlowNode({ data }: NodeProps<Node<LivingMetricFlowData>>) {
  const { node, isSelected } = data;
  const dotClass =
    node.drift_status === "drifted"
      ? "negative"
      : node.drift_status === "pending_review"
      ? "warning"
      : "positive";
  const hasValue = node.live_value !== null && node.live_value !== undefined;

  return (
    <div
      className={`onto-node onto-node-metric living-metric-node ${isSelected ? "selected" : ""} ${
        node.drift_status === "drifted" ? "is-drifted" : ""
      }`}
    >
      <Handle
        type="source"
        id="top"
        position={Position.Top}
        style={{ width: 7, height: 7, background: "#2563eb", border: "1.5px solid #ffffff" }}
      />
      <div className="onto-node-header">
        <div className="onto-node-title-wrap">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="tag tag-accent" style={{ height: 18, padding: "0 5px", fontSize: 10.5 }}>
              Tier 1 指标
            </span>
            <span className="living-source-pill">
              {node.mined_by === "agent" ? "Agent 挖掘" : "手动补充"}
            </span>
          </div>
          <div className="onto-node-title mono" style={{ marginTop: 4 }} title={node.name}>
            {node.name}
          </div>
        </div>
        <div className="onto-node-icons">
          <span className={`status-dot ${dotClass}`} />
        </div>
      </div>

      <div className="living-metric-readout">
        {hasValue ? (
          <div className="living-metric-value tabular">
            <span>{formatMetricValue(node.live_value)}</span>
            {node.unit && <span className="living-metric-unit">{node.unit}</span>}
          </div>
        ) : node.live_error ? (
          <div style={{ fontSize: 11.5, color: "var(--sem-negative)" }}>探查失败</div>
        ) : (
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>待脉冲探查实时值</div>
        )}
        {node.latency_ms !== null && (
          <div className="tabular" style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
            原位直连 · {node.latency_ms} ms
          </div>
        )}
      </div>

      <div className="living-node-footer tabular">
        <span>聚合 {node.dependent_classes.length} 本体</span>
        <span>·</span>
        <span>引用 {node.usage_hits}</span>
      </div>
    </div>
  );
}

const livingNodeTypes = {
  livingClass: LivingClassFlowNode,
  livingMetric: LivingMetricFlowNode,
};

interface Props {
  namespaceSlug: string;
  onJumpToReview: (changesetId?: string | null) => void;
  onJumpToSources: () => void;
  onJumpToPlayground: () => void;
  onBanner: (msg: string) => void;
}

export function LivingGraphView({
  namespaceSlug,
  onJumpToReview,
  onJumpToSources,
  onJumpToPlayground,
  onBanner,
}: Props) {
  const [graph, setGraph] = useState<LivingGraphResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [pulsing, setPulsing] = useState(false);
  const [filter, setFilter] = useState<GraphFilter>("all");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const loadGraph = useCallback(async () => {
    if (!namespaceSlug) return;
    setLoading(true);
    try {
      const data = await api.getLivingGraph(namespaceSlug);
      setGraph(data);
      setSelectedNodeId((prev) => {
        if (
          prev &&
          (data.classes.some((c) => c.id === prev) || data.metrics.some((m) => m.id === prev))
        ) {
          return prev;
        }
        return data.metrics[0]?.id || data.classes[0]?.id || null;
      });
    } catch (e) {
      onBanner(`活图谱加载失败：${String(e)}`);
    } finally {
      setLoading(false);
    }
  }, [namespaceSlug, onBanner]);

  useEffect(() => {
    void loadGraph();
  }, [loadGraph]);

  const handlePulse = async () => {
    if (!namespaceSlug) return;
    setPulsing(true);
    try {
      const data = await api.pulseLivingGraph(namespaceSlug);
      setGraph(data);
      onBanner(
        `实时脉冲探查完成（Keep-Data-In-Place 只读下推）：已刷新 ${data.metrics.length} 项指标与 ${data.classes.length} 个本体类实时状态。`
      );
    } catch (e) {
      onBanner(`脉冲探查失败：${String(e)}`);
    } finally {
      setPulsing(false);
    }
  };

  const { nodes, edges } = useMemo(() => {
    if (!graph) return { nodes: [] as Node[], edges: [] as Edge[] };

    const visibleClasses = graph.classes.filter((c) => {
      if (filter === "metrics") return true; // keep classes present when inspecting metric lineage
      if (filter === "drifted") return c.drift_status !== "healthy";
      return true;
    });
    const visibleMetrics = graph.metrics.filter((m) => {
      if (filter === "classes") return false;
      if (filter === "drifted") return m.drift_status !== "healthy";
      return true;
    });

    const cols = visibleClasses.length <= 3 ? Math.max(visibleClasses.length, 1) : 3;
    const rfNodes: Node[] = [];
    const visibleIdSet = new Set<string>();

    visibleClasses.forEach((cls, idx) => {
      visibleIdSet.add(cls.id);
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      rfNodes.push({
        id: cls.id,
        type: "livingClass",
        position: { x: 40 + col * 380, y: 32 + row * 310 },
        data: { node: cls, isSelected: cls.id === selectedNodeId },
      });
    });

    const classRows = Math.max(1, Math.ceil(visibleClasses.length / cols));
    const metricY = 96 + classRows * 310;
    visibleMetrics.forEach((met, idx) => {
      visibleIdSet.add(met.id);
      rfNodes.push({
        id: met.id,
        type: "livingMetric",
        position: { x: 100 + idx * 380, y: metricY },
        data: { node: met, isSelected: met.id === selectedNodeId },
      });
    });

    const rfEdges: Edge[] = [];
    for (const e of graph.edges) {
      if (!visibleIdSet.has(e.source) || !visibleIdSet.has(e.target)) continue;
      const isMeasures = e.kind === "measures";
      const isConnectedToSel = e.source === selectedNodeId || e.target === selectedNodeId;
      rfEdges.push({
        id: e.id,
        type: isMeasures ? "smoothstep" : "default",
        source: e.source,
        sourceHandle: isMeasures ? "top" : undefined,
        target: e.target,
        targetHandle: isMeasures ? "bottom" : undefined,
        zIndex: isMeasures ? 9 : 10,
        label: isMeasures ? e.label : `${e.label} · ${e.cardinality}`,
        style: isMeasures
          ? {
              stroke: "#2563eb",
              strokeWidth: isConnectedToSel ? 2 : 1.35,
              strokeDasharray: "5 4",
            }
          : {
              stroke: isConnectedToSel ? "#2563eb" : "#a3a3a3",
              strokeWidth: isConnectedToSel ? 2 : 1.5,
            },
        labelStyle: {
          fontSize: 11,
          fontWeight: 500,
          fill: isMeasures || isConnectedToSel ? "#2563eb" : "#525252",
          fontFamily: isMeasures ? "var(--font-sans)" : "var(--font-mono)",
        },
        labelBgStyle: {
          fill: "#ffffff",
          fillOpacity: 0.96,
          stroke: isMeasures ? "rgba(37,99,235,0.22)" : "rgba(23,23,23,0.08)",
          strokeWidth: 1,
        },
        labelBgPadding: [8, 4],
        labelBgBorderRadius: 6,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isMeasures || isConnectedToSel ? "#2563eb" : "#a3a3a3",
          width: 15,
          height: 15,
        },
      });
    }

    return { nodes: rfNodes, edges: rfEdges };
  }, [graph, filter, selectedNodeId]);

  const selectedClass = useMemo(
    () => graph?.classes.find((c) => c.id === selectedNodeId) || null,
    [graph, selectedNodeId]
  );
  const selectedMetric = useMemo(
    () => graph?.metrics.find((m) => m.id === selectedNodeId) || null,
    [graph, selectedNodeId]
  );

  if (loading && !graph) {
    return (
      <div className="empty-state">
        <RefreshCw size={22} strokeWidth={1.5} color="var(--ink-muted)" />
        <p style={{ margin: 0, color: "var(--ink-secondary)" }}>正在加载活图谱与血缘拓扑…</p>
      </div>
    );
  }

  const isEmpty = !graph || (graph.classes.length === 0 && graph.metrics.length === 0);

  if (isEmpty) {
    return (
      <div className="empty-state">
        <div className="empty-icon">
          <Radio size={22} strokeWidth={1.5} />
        </div>
        <h2>当前空间尚未发布活图谱</h2>
        <p>
          活图谱实时映射已发布的本体类、Agent 自动挖掘的一等公民指标、底层联邦数据源连接与持续漂移演进状态。请先在「数据源」接入业务资产或在「变更评审」中发布本体。
        </p>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-primary" onClick={() => onJumpToReview(null)}>
            <GitPullRequest size={15} strokeWidth={1.5} /> 前往变更评审
          </button>
          <button className="btn" onClick={onJumpToSources}>
            <Database size={15} strokeWidth={1.5} /> 接入数据源
          </button>
        </div>
      </div>
    );
  }

  const stats = graph.stats;
  const latestOnto = graph.ontologies[0];
  const hasAttention =
    stats.drifted_nodes > 0 || stats.pending_evolution_changesets > 0 || graph.drift_summary.has_drift;

  return (
    <div className="living-workspace">
      {/* Top Live Telemetry Strip */}
      <div className="living-top-strip">
        <div className="living-stat-grid">
          <div className="living-stat-card">
            <div className="living-stat-label">
              <Boxes size={14} strokeWidth={1.5} /> 已发布本体类
            </div>
            <div className="living-stat-val tabular">
              {stats.published_classes}
              {latestOnto && (
                <span className="living-stat-meta mono">v{latestOnto.version}</span>
              )}
            </div>
          </div>

          <div className="living-stat-card">
            <div className="living-stat-label">
              <BarChart3 size={14} strokeWidth={1.5} /> 一等公民指标
            </div>
            <div className="living-stat-val tabular">
              {stats.published_metrics}
              <span className="living-stat-meta">{stats.lineage_edges} 条血缘边</span>
            </div>
          </div>

          <div className="living-stat-card">
            <div className="living-stat-label">
              <Activity size={14} strokeWidth={1.5} /> 下游 Agent 调用
            </div>
            <div className="living-stat-val tabular">
              {stats.total_agent_hits}
              <span className="living-stat-meta">{stats.active_auto_sync_sources} 自动巡检源</span>
            </div>
          </div>

          <button
            className={`living-stat-card living-stat-btn ${hasAttention ? "is-attention" : ""}`}
            onClick={() => onJumpToReview(graph.drift_summary.pending_changeset_id)}
            title="点击前往变更评审处理演进提案"
          >
            <div className="living-stat-label">
              <AlertTriangle size={14} strokeWidth={1.5} /> 演进与漂移雷达
            </div>
            <div className="living-stat-val tabular">
              {hasAttention ? (
                <>
                  <span>
                    {stats.pending_evolution_changesets > 0
                      ? `${stats.pending_evolution_changesets} 待审`
                      : `${stats.drifted_nodes} 漂移`}
                  </span>
                  <span className="living-stat-meta" style={{ color: "var(--accent)" }}>
                    去评审 <ArrowRight size={12} strokeWidth={1.5} style={{ verticalAlign: "-2px" }} />
                  </span>
                </>
              ) : (
                <>
                  <span style={{ color: "var(--sem-positive)" }}>全部健康</span>
                  <span className="living-stat-meta">Keep Data In Place</span>
                </>
              )}
            </div>
          </button>
        </div>

        <div className="living-controls-row">
          <div className="segmented-control" role="tablist" aria-label="图谱过滤">
            {(
              [
                ["all", "全部"],
                ["classes", "仅本体类"],
                ["metrics", "含派生指标"],
                ["drifted", "漂移告警"],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                className={`seg-btn ${filter === k ? "active" : ""}`}
                onClick={() => setFilter(k)}
              >
                {label}
              </button>
            ))}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {graph.pulsed_at && (
              <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                脉冲于 {formatShortTime(graph.pulsed_at)}
              </span>
            )}
            <button
              className="btn btn-sm"
              disabled={loading || pulsing}
              onClick={() => void loadGraph()}
              title="刷新图谱元数据"
            >
              <RefreshCw size={14} strokeWidth={1.5} /> 刷新
            </button>
            <button
              className="btn btn-primary btn-sm"
              disabled={pulsing}
              onClick={() => void handlePulse()}
            >
              <Radio size={14} strokeWidth={1.5} />
              {pulsing ? "原位探查中…" : "实时脉冲探查"}
            </button>
          </div>
        </div>
      </div>

      {/* Main Split: Living Graph Canvas + Right Live Inspector */}
      <div className="living-main-split">
        <div className="living-canvas-pane">
          <ReactFlow
            key={`${namespaceSlug}-${filter}-${graph.classes.length}-${graph.metrics.length}`}
            nodes={nodes}
            edges={edges}
            nodeTypes={livingNodeTypes}
            fitView
            fitViewOptions={{ padding: 0.22, maxZoom: 0.92 }}
            onNodeClick={(_, n) => setSelectedNodeId(n.id)}
          >
            <Background gap={24} size={1} color="rgba(23, 23, 23, 0.08)" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>

        {/* Right Live Inspector Drawer */}
        <aside className="living-inspector">
          {selectedMetric ? (
            <div className="inspector-scroll">
              <div className="inspector-head">
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <span className="tag tag-accent">一等公民指标 · Tier 1</span>
                  <span className="tag">
                    {selectedMetric.mined_by === "agent" ? "Agent 自动挖掘" : "手动补充"}
                  </span>
                </div>
                <h2 className="inspector-title mono">{selectedMetric.name}</h2>
                {selectedMetric.display_name !== selectedMetric.name && (
                  <p className="inspector-sub">{selectedMetric.display_name}</p>
                )}
              </div>

              {/* Live Value Card */}
              <div className="inspector-live-box">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    Keep-Data-In-Place 实时计算值
                  </span>
                  <button
                    className="btn btn-ghost btn-sm"
                    style={{ height: 24, padding: "0 6px" }}
                    disabled={pulsing}
                    onClick={() => void handlePulse()}
                  >
                    <Radio size={12} strokeWidth={1.5} /> 探查
                  </button>
                </div>
                <div className="inspector-live-num tabular">
                  {selectedMetric.live_value !== null && selectedMetric.live_value !== undefined
                    ? formatMetricValue(selectedMetric.live_value)
                    : "未探查"}
                  {selectedMetric.unit && (
                    <span className="inspector-live-unit">{selectedMetric.unit}</span>
                  )}
                </div>
                {selectedMetric.execution_mode && (
                  <div className="tabular" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                    执行引擎：{selectedMetric.execution_mode} · {selectedMetric.latency_ms} ms
                  </div>
                )}
                {selectedMetric.live_error && (
                  <div style={{ fontSize: 12, color: "var(--sem-negative)", marginTop: 4 }}>
                    {selectedMetric.live_error}
                  </div>
                )}
              </div>

              <div className="inspector-section">
                <div className="inspector-sec-label">业务语义与同义词</div>
                <p className="inspector-desc">{selectedMetric.description || "已发布的治理指标口径。"}</p>
                {selectedMetric.synonyms.length > 0 && (
                  <div className="inspector-chips">
                    {selectedMetric.synonyms.map((syn) => (
                      <span key={syn} className="tag">
                        {syn}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="inspector-section">
                <div className="inspector-sec-label">依赖本体类（语义血缘）</div>
                {selectedMetric.dependent_class_ids.length > 0 ? (
                  <div className="inspector-chips">
                    {selectedMetric.dependent_class_ids.map((cid, i) => (
                      <button
                        key={cid}
                        className="btn btn-sm"
                        onClick={() => setSelectedNodeId(cid)}
                      >
                        <Boxes size={13} strokeWidth={1.5} />
                        {selectedMetric.dependent_classes[i] || cid}
                      </button>
                    ))}
                  </div>
                ) : (
                  <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>基于底层物理表聚合</div>
                )}
              </div>

              <div className="inspector-section">
                <div className="inspector-sec-label">治理 SQL 表达式（AST 防火墙已校验）</div>
                <pre className="code-block" style={{ fontSize: 11.5, whiteSpace: "pre-wrap" }}>
                  {selectedMetric.sql_expression}
                </pre>
              </div>

              {selectedMetric.groundings.length > 0 && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">物理锚点与证据</div>
                  <div style={{ display: "grid", gap: 6 }}>
                    {selectedMetric.groundings.map((g, i) => (
                      <div key={i} className="inspector-anchor-row">
                        <span className="tag">{g.link_type}</span>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                          {g.source_anchor || g.asset_name}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="inspector-footer">
                <button className="btn btn-primary" style={{ width: "100%" }} onClick={onJumpToPlayground}>
                  <Search size={14} strokeWidth={1.5} /> 在检索验证中调用此指标
                </button>
              </div>
            </div>
          ) : selectedClass ? (
            <div className="inspector-scroll">
              <div className="inspector-head">
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <span className="tag">本体类 · {selectedClass.domain_tag}</span>
                  <span className="tag mono">v{selectedClass.ontology_version}</span>
                  {selectedClass.human_pinned && <span className="tag">人工锁定</span>}
                </div>
                <h2 className="inspector-title">{selectedClass.name}</h2>
                {selectedClass.display_name !== selectedClass.name && (
                  <p className="inspector-sub">{selectedClass.display_name}</p>
                )}
              </div>

              <div className="inspector-kpi-strip tabular">
                <div>
                  <span className="inspector-mini-k">原位记录数</span>
                  <strong className="inspector-mini-v">
                    {selectedClass.row_count !== null
                      ? selectedClass.row_count.toLocaleString("zh-CN")
                      : "联邦"}
                  </strong>
                </div>
                <div>
                  <span className="inspector-mini-k">Agent 引用</span>
                  <strong className="inspector-mini-v">{selectedClass.usage_hits} 次</strong>
                </div>
                <div>
                  <span className="inspector-mini-k">自动巡检</span>
                  <strong className="inspector-mini-v">
                    {selectedClass.auto_sync_interval_minutes
                      ? `${selectedClass.auto_sync_interval_minutes} 分钟`
                      : "按需"}
                  </strong>
                </div>
              </div>

              {selectedClass.description && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">领域语义</div>
                  <p className="inspector-desc">{selectedClass.description}</p>
                </div>
              )}

              {/* Impact Analysis: Downstream Governed Metrics */}
              <div className="inspector-section">
                <div className="inspector-sec-label">
                  下游受影响指标（影响面分析 · {selectedClass.dependent_metrics.length}）
                </div>
                {selectedClass.dependent_metrics.length > 0 ? (
                  <div style={{ display: "grid", gap: 6 }}>
                    {selectedClass.dependent_metrics.map((dm) => (
                      <button
                        key={dm.metric_id}
                        className="inspector-impact-card"
                        onClick={() => setSelectedNodeId(dm.node_id)}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          <BarChart3 size={14} strokeWidth={1.5} color="var(--accent)" />
                          <span className="mono" style={{ fontWeight: 500 }}>
                            {dm.name}
                          </span>
                        </div>
                        <span className="tabular mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {dm.live_value !== null && dm.live_value !== undefined
                            ? `${formatMetricValue(dm.live_value)} ${dm.unit}`.trim()
                            : dm.unit || "查看"}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                    当前无下游聚合指标依赖此本体类。
                  </div>
                )}
              </div>

              {/* Attributes */}
              <div className="inspector-section">
                <div className="inspector-sec-label">
                  属性定义（{selectedClass.properties.length}）
                </div>
                <div style={{ display: "grid", gap: 6 }}>
                  {selectedClass.properties.map((pr) => (
                    <div key={pr.name} className="inspector-prop-item">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                        <span className="mono" style={{ fontSize: 12.5, fontWeight: 500 }}>
                          {pr.name}
                          {pr.is_pii && (
                            <span className="pii-mini" title="敏感 PII 字段">
                              <ShieldAlert size={10} strokeWidth={1.8} /> PII
                            </span>
                          )}
                        </span>
                        <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                          {pr.xsd_type.replace("xsd:", "")}
                        </span>
                      </div>
                      {pr.description && (
                        <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 2 }}>
                          {pr.description}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Groundings */}
              {selectedClass.groundings.length > 0 && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">物理映射锚点 (Keep Data In Place)</div>
                  <div style={{ display: "grid", gap: 6 }}>
                    {selectedClass.groundings.map((g, i) => (
                      <div key={i} className="inspector-anchor-row">
                        <span className="living-source-pill">
                          {SOURCE_BADGE_MAP[g.source_kind] || g.link_type}
                        </span>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                          {g.source_anchor || g.asset_name}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="inspector-footer">
                <button className="btn btn-primary" style={{ width: "100%" }} onClick={onJumpToPlayground}>
                  <Search size={14} strokeWidth={1.5} /> 在检索验证中试问此本体
                </button>
              </div>
            </div>
          ) : (
            <div style={{ padding: 24, color: "var(--ink-muted)", fontSize: 13 }}>
              点击画布中的任意本体类或指标节点查看实时血缘、原位记录与影响面分析。
            </div>
          )}
        </aside>
      </div>

      {/* Bottom Compact Evolution Timeline */}
      <div className="living-timeline-bar">
        <div className="timeline-label">
          <Clock size={14} strokeWidth={1.5} />
          <span>活图谱演进时间线</span>
        </div>
        <div className="timeline-items">
          {graph.timeline.length === 0 ? (
            <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>暂无近期自动巡检或发布事件</span>
          ) : (
            graph.timeline.slice(0, 8).map((ev: EvolutionEvent) => {
              const dot =
                ev.status === "drifted"
                  ? "negative"
                  : ev.status === "pending" || ev.status === "feedback"
                  ? "warning"
                  : "positive";
              const clickable = Boolean(ev.changeset_id);
              return (
                <button
                  key={ev.id}
                  type="button"
                  className={`timeline-chip ${clickable ? "is-clickable" : ""}`}
                  onClick={() => {
                    if (ev.changeset_id) onJumpToReview(ev.changeset_id);
                  }}
                  title={ev.detail}
                >
                  <span className={`status-dot ${dot}`} />
                  <span className="timeline-chip-title">{ev.title}</span>
                  <span className="timeline-chip-time tabular">{formatShortTime(ev.timestamp)}</span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
