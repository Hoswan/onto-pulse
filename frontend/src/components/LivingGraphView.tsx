import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Activity,
  BarChart3,
  BookOpen,
  Boxes,
  Clock,
  Compass,
  Database,
  GitPullRequest,
  Grid2x2,
  Lock,
  Network,
  RefreshCw,
  Search,
  ShieldAlert,
  Table2,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type {
  EvolutionEvent,
  KnowledgeDocDetail,
  LivingClassNode,
  LivingEdge,
  LivingGraphResponse,
  LivingMetricNode,
} from "../types";
import { layoutOntologyGraph, type LayoutEdgeSpec, type LayoutNodeSpec } from "../utils/graphLayout";
import { MarkdownText } from "./MarkdownText";
import { OntologyCatalogView } from "./OntologyCatalogView";
import { OntologyDomainMatrixView } from "./OntologyDomainMatrixView";

type ExplorerMode = "focus_graph" | "catalog_table" | "domain_matrix";
type GraphFilter = "all" | "classes" | "metrics" | "drifted";
type HopDepth = 0 | 1 | 2; // 0 = Full graph, 1 = 1-hop ego, 2 = 2-hop ego

const LARGE_GRAPH_THRESHOLD = 24;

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

const HANDLE_STYLE = {
  width: 6,
  height: 6,
  background: "var(--ink-muted)",
  border: "1.5px solid var(--bg-surface)",
  opacity: 0.6,
};

function FourSideHandles() {
  return (
    <>
      <Handle id="tgt-left" type="target" position={Position.Left} style={HANDLE_STYLE} />
      <Handle id="src-left" type="source" position={Position.Left} style={{ ...HANDLE_STYLE, opacity: 0 }} />
      <Handle id="src-right" type="source" position={Position.Right} style={HANDLE_STYLE} />
      <Handle id="tgt-right" type="target" position={Position.Right} style={{ ...HANDLE_STYLE, opacity: 0 }} />
      <Handle id="tgt-top" type="target" position={Position.Top} style={{ ...HANDLE_STYLE, opacity: 0 }} />
      <Handle id="src-top" type="source" position={Position.Top} style={{ ...HANDLE_STYLE, opacity: 0 }} />
      <Handle id="tgt-bottom" type="target" position={Position.Bottom} style={{ ...HANDLE_STYLE, opacity: 0 }} />
      <Handle id="src-bottom" type="source" position={Position.Bottom} style={{ ...HANDLE_STYLE, opacity: 0 }} />
    </>
  );
}

function formatMetricValue(val: unknown, locale = "zh-CN"): string {
  if (val === null || val === undefined) return "—";
  if (typeof val === "number") {
    return Number.isInteger(val)
      ? val.toLocaleString(locale)
      : val.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  const n = Number(val);
  if (!Number.isNaN(n) && String(val).trim() !== "") {
    return Number.isInteger(n)
      ? n.toLocaleString(locale)
      : n.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  return String(val);
}

function formatShortTime(iso: string | null | undefined, lang: "zh" | "en" = "zh"): string {
  if (!iso) return lang === "en" ? "Not synced" : "未同步";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString(lang === "en" ? "en-US" : "zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

interface LivingClassFlowData extends Record<string, unknown> {
  node: LivingClassNode;
  isSelected: boolean;
  isCenter: boolean;
  isDimmed: boolean;
}

interface LivingMetricFlowData extends Record<string, unknown> {
  node: LivingMetricNode;
  isSelected: boolean;
  isCenter: boolean;
  isDimmed: boolean;
}

function LivingClassFlowNode({ data }: NodeProps<Node<LivingClassFlowData>>) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const { node, isSelected, isCenter, isDimmed } = data;
  const dotClass =
    node.drift_status === "drifted"
      ? "negative"
      : node.drift_status === "pending_review"
      ? "warning"
      : "positive";

  return (
    <div
      className={`onto-node living-class-node ${isSelected ? "selected" : ""} ${
        isCenter ? "is-center" : ""
      } ${node.drift_status === "drifted" ? "is-drifted" : ""}`}
      style={{ opacity: isDimmed ? 0.42 : 1, transition: "opacity 160ms var(--ease-out)" }}
    >
      <FourSideHandles />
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
          {node.human_pinned && <Lock size={12} strokeWidth={1.6} color="var(--ink-muted)" />}
          <span
            className={`status-dot ${dotClass}`}
            title={
              node.drift_status === "drifted"
                ? tr("上游存在漂移", "Upstream drift detected")
                : node.drift_status === "pending_review"
                ? tr("存在待审变更提案", "Pending proposal in review")
                : tr("已发布且正常", "Published & healthy")
            }
          />
        </div>
      </div>

      {node.source_kinds.length > 0 && (
        <div className="living-node-badges">
          {node.source_kinds.slice(0, 2).map((sk) => (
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
            {tr(`其余 ${node.properties.length - 4} 个属性`, `+${node.properties.length - 4} more properties`)}
          </div>
        )}
      </div>

      <div className="living-node-footer tabular">
        <span>
          {node.row_count !== null
            ? tr(`${node.row_count.toLocaleString(locale)} 行`, `${node.row_count.toLocaleString(locale)} rows`)
            : tr("联邦实体", "Federated")}
        </span>
        <span>·</span>
        <span>{tr(`${node.dependent_metrics.length} 指标`, `${node.dependent_metrics.length} metrics`)}</span>
        {(node.operators?.length ?? 0) > 0 && (
          <>
            <span>·</span>
            <span>{tr(`${node.operators?.length} 算子`, `${node.operators?.length} ops`)}</span>
          </>
        )}
      </div>
    </div>
  );
}

function LivingMetricFlowNode({ data }: NodeProps<Node<LivingMetricFlowData>>) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const { node, isSelected, isCenter, isDimmed } = data;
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
        isCenter ? "is-center" : ""
      } ${node.drift_status === "drifted" ? "is-drifted" : ""}`}
      style={{ opacity: isDimmed ? 0.42 : 1, transition: "opacity 160ms var(--ease-out)" }}
    >
      <FourSideHandles />
      <div className="onto-node-header">
        <div className="onto-node-title-wrap">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="tag tag-accent" style={{ height: 18, padding: "0 6px", fontSize: 10.5 }}>
              {tr("指标", "Metric")}
            </span>
            <span className="living-source-pill">
              {node.mined_by === "agent" ? tr("自动挖掘", "Auto-mined") : tr("手动", "Manual")}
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
            <span>{formatMetricValue(node.live_value, locale)}</span>
            {node.unit && <span className="living-metric-unit">{node.unit}</span>}
          </div>
        ) : node.live_error ? (
          <div style={{ fontSize: 11.5, color: "var(--sem-negative)" }}>{tr("查询失败", "Query failed")}</div>
        ) : (
          <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            {tr("点击“实时核验”刷新当前值", 'Click "Verify Live" to compute')}
          </div>
        )}
        {node.latency_ms !== null && (
          <div className="tabular" style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
            {tr(`直连计算 · ${node.latency_ms} ms`, `Live query · ${node.latency_ms} ms`)}
          </div>
        )}
      </div>

      <div className="living-node-footer tabular">
        <span>{tr(`聚合 ${node.dependent_classes.length} 对象`, `${node.dependent_classes.length} objects`)}</span>
        <span>·</span>
        <span>{tr(`引用 ${node.usage_hits}`, `${node.usage_hits} hits`)}</span>
      </div>
    </div>
  );
}

const livingNodeTypes = {
  livingClass: LivingClassFlowNode,
  livingMetric: LivingMetricFlowNode,
};

function computeEgoSubgraphIds(
  centerId: string,
  allEdges: LivingEdge[],
  hops: 1 | 2,
): Set<string> {
  const visited = new Set<string>([centerId]);
  let frontier = new Set<string>([centerId]);
  for (let step = 0; step < hops; step += 1) {
    const next = new Set<string>();
    for (const e of allEdges) {
      if (frontier.has(e.source) && !visited.has(e.target)) {
        visited.add(e.target);
        next.add(e.target);
      }
      if (frontier.has(e.target) && !visited.has(e.source)) {
        visited.add(e.source);
        next.add(e.source);
      }
    }
    frontier = next;
    if (frontier.size === 0) break;
  }
  return visited;
}

interface Props {
  namespaceSlug: string;
  initialFocusTarget?: { kind: "object" | "metric" | "operator"; name: string } | null;
  onClearInitialFocus?: () => void;
  onJumpToReview: (changesetId?: string | null) => void;
  onJumpToSources: () => void;
  onJumpToMining: () => void;
  onJumpToPlayground: () => void;
  onBanner: (msg: string) => void;
}

export function LivingGraphView({
  namespaceSlug,
  initialFocusTarget,
  onClearInitialFocus,
  onJumpToReview,
  onJumpToSources,
  onJumpToMining,
  onJumpToPlayground,
  onBanner,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const [portrait, setPortrait] = useState(() => window.matchMedia("(max-width: 600px)").matches);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 600px)");
    const update = () => setPortrait(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  const [measured, setMeasured] = useState(() => new Map<string, Node["measured"]>());
  const [graph, setGraph] = useState<LivingGraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [showBuiltin, setShowBuiltin] = useState(false);
  const [pulsing, setPulsing] = useState(false);

  const [explorerMode, setExplorerMode] = useState<ExplorerMode>("focus_graph");
  const [hopDepth, setHopDepth] = useState<HopDepth>(0);
  const [filter, setFilter] = useState<GraphFilter>("all");
  const [domainFilter, setDomainFilter] = useState<string>("__all__");
  const [ontologyScope, setOntologyScope] = useState<string>("__default__");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [focusCenterId, setFocusCenterId] = useState<string | null>(null);
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  const pickDefaultOntologySlug = useCallback((data: LivingGraphResponse | null): string => {
    if (!data || data.ontologies.length === 0) return "__all__";
    const counts = new Map<string, number>();
    for (const c of data.classes) {
      if (c.ontology_slug) {
        counts.set(c.ontology_slug, (counts.get(c.ontology_slug) ?? 0) + 1);
      }
    }
    let bestSlug: string | null = null;
    let bestCount = 0;
    for (const o of data.ontologies) {
      const cnt = counts.get(o.slug) ?? 0;
      if (cnt > bestCount) {
        bestCount = cnt;
        bestSlug = o.slug;
      }
    }
    return bestSlug ?? "__all__";
  }, []);

  const pickHubNodeId = useCallback((data: LivingGraphResponse): string | null => {
    if (data.classes.length === 0) return data.metrics[0]?.id || null;
    const deg = new Map<string, number>();
    for (const e of data.edges) {
      deg.set(e.source, (deg.get(e.source) ?? 0) + 1);
      deg.set(e.target, (deg.get(e.target) ?? 0) + 1);
    }
    let best = data.classes[0].id;
    let bestDeg = -1;
    for (const c of data.classes) {
      const d = deg.get(c.id) ?? 0;
      if (d > bestDeg) {
        bestDeg = d;
        best = c.id;
      }
    }
    return best;
  }, []);

  const loadGraph = useCallback(
    async (signal?: AbortSignal) => {
      if (!namespaceSlug) return;
      setLoading(true);
      try {
        const data = await api.getLivingGraph(namespaceSlug, signal);
        if (signal?.aborted) return;
        setGraph(data);
        const defaultOnto = pickDefaultOntologySlug(data);
        setOntologyScope((prev) => {
          if (prev === "__all__") return prev;
          if (
            prev !== "__default__" &&
            data.ontologies.some((o) => o.slug === prev) &&
            (data.classes.length === 0 || data.classes.some((c) => c.ontology_slug === prev))
          ) {
            return prev;
          }
          return defaultOnto;
        });

        const hubId = pickHubNodeId(data);
        setSelectedNodeId((prev) => {
          if (
            prev &&
            (data.classes.some((c) => c.id === prev) || data.metrics.some((m) => m.id === prev))
          ) {
            return prev;
          }
          return hubId || data.metrics[0]?.id || data.classes[0]?.id || null;
        });
        setFocusCenterId((prev) => {
          if (
            prev &&
            (data.classes.some((c) => c.id === prev) || data.metrics.some((m) => m.id === prev))
          ) {
            return prev;
          }
          return hubId;
        });

        // Auto-protect large enterprise ontologies (>24 objects) from canvas freeze / hairball
        if (data.classes.length > LARGE_GRAPH_THRESHOLD) {
          setHopDepth((prev) => (prev === 0 ? 1 : prev));
        }
      } catch (e) {
        if (!signal?.aborted) {
          onBanner(tr(`图谱加载失败：${String(e)}`, `Failed to load ontology explorer: ${String(e)}`));
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [namespaceSlug, onBanner, pickDefaultOntologySlug, pickHubNodeId, tr],
  );

  useEffect(() => {
    const controller = new AbortController();
    setOntologyScope("__default__");
    setDomainFilter("__all__");
    setMeasured(new Map());
    void loadGraph(controller.signal);
    return () => controller.abort();
  }, [loadGraph]);

  // Honor external quick-jump from Cmd+K Command Palette
  useEffect(() => {
    if (!initialFocusTarget || !graph) return;
    let foundId: string | null = null;
    if (initialFocusTarget.kind === "metric") {
      foundId = graph.metrics.find((m) => m.name === initialFocusTarget.name)?.id || null;
    } else {
      foundId = graph.classes.find((c) => c.name === initialFocusTarget.name)?.id || null;
    }
    if (foundId) {
      setSelectedNodeId(foundId);
      setFocusCenterId(foundId);
      setExplorerMode("focus_graph");
      if (graph.classes.length > LARGE_GRAPH_THRESHOLD) {
        setHopDepth(1);
      }
    }
    onClearInitialFocus?.();
  }, [initialFocusTarget, graph, onClearInitialFocus]);

  const handlePulse = async () => {
    if (!namespaceSlug) return;
    setPulsing(true);
    try {
      const data = await api.pulseLivingGraph(namespaceSlug);
      setGraph(data);
      onBanner(
        tr(
          `实时数据核验完成：已直连刷新 ${data.metrics.length} 项治理指标与 ${data.classes.length} 个业务对象。`,
          `Live verification complete: refreshed ${data.metrics.length} metrics and ${data.classes.length} objects.`,
        ),
      );
    } catch (e) {
      onBanner(tr(`实时数据核验失败：${String(e)}`, `Live verification failed: ${String(e)}`));
    } finally {
      setPulsing(false);
    }
  };

  const activeScopeSlug =
    ontologyScope === "__default__" ? pickDefaultOntologySlug(graph) : ontologyScope;

  const { scopedClasses, scopedMetrics, scopedEdges } = useMemo(() => {
    if (!graph) {
      return {
        scopedClasses: [] as LivingClassNode[],
        scopedMetrics: [] as LivingMetricNode[],
        scopedEdges: [] as LivingEdge[],
      };
    }
    const clsList = graph.classes.filter((c) => {
      if (activeScopeSlug !== "__all__" && c.ontology_slug && c.ontology_slug !== activeScopeSlug) {
        return false;
      }
      if (filter === "drifted") return c.drift_status !== "healthy";
      return true;
    });
    const clsIdSet = new Set(clsList.map((c) => c.id));
    const metList = graph.metrics.filter((m) => {
      if (filter === "classes") return false;
      if (filter === "drifted") return m.drift_status !== "healthy";
      if (activeScopeSlug !== "__all__" && m.dependent_class_ids.length > 0) {
        return m.dependent_class_ids.some((cid) => clsIdSet.has(cid));
      }
      return true;
    });
    const allIds = new Set<string>([...clsList.map((c) => c.id), ...metList.map((m) => m.id)]);
    const edgesList = graph.edges.filter((e) => allIds.has(e.source) && allIds.has(e.target));
    return { scopedClasses: clsList, scopedMetrics: metList, scopedEdges: edgesList };
  }, [graph, activeScopeSlug, filter]);

  const effectiveCenterId = useMemo(() => {
    if (
      focusCenterId &&
      (scopedClasses.some((c) => c.id === focusCenterId) ||
        scopedMetrics.some((m) => m.id === focusCenterId))
    ) {
      return focusCenterId;
    }
    if (
      selectedNodeId &&
      (scopedClasses.some((c) => c.id === selectedNodeId) ||
        scopedMetrics.some((m) => m.id === selectedNodeId))
    ) {
      return selectedNodeId;
    }
    return scopedClasses[0]?.id || scopedMetrics[0]?.id || null;
  }, [focusCenterId, selectedNodeId, scopedClasses, scopedMetrics]);

  const { nodes, edges, layoutKey, hiddenByEgoCount } = useMemo(() => {
    if (!graph) {
      return { nodes: [] as Node[], edges: [] as Edge[], layoutKey: "empty", hiddenByEgoCount: 0 };
    }

    let visibleClasses = scopedClasses;
    let visibleMetrics = scopedMetrics;

    if ((hopDepth === 1 || hopDepth === 2) && effectiveCenterId) {
      const egoIds = computeEgoSubgraphIds(effectiveCenterId, scopedEdges, hopDepth);
      visibleClasses = scopedClasses.filter((c) => egoIds.has(c.id));
      visibleMetrics = scopedMetrics.filter((m) => egoIds.has(m.id));
    }

    const hiddenCount =
      scopedClasses.length + scopedMetrics.length - (visibleClasses.length + visibleMetrics.length);

    const visibleIdSet = new Set<string>([
      ...visibleClasses.map((c) => c.id),
      ...visibleMetrics.map((m) => m.id),
    ]);
    const visibleEdges = scopedEdges.filter(
      (e) => visibleIdSet.has(e.source) && visibleIdSet.has(e.target),
    );

    const nodeSpecs: LayoutNodeSpec[] = [
      ...visibleClasses.map((cls) => ({
        id: cls.id,
        width: 256,
        height: 112 + Math.min(cls.properties.length, 4) * 23 + (cls.source_kinds.length > 0 ? 26 : 0),
      })),
      ...visibleMetrics.map((met) => ({
        id: met.id,
        width: 244,
        height: 154,
        isMetric: true,
      })),
    ];

    const edgeSpecs: LayoutEdgeSpec[] = visibleEdges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      kind: e.kind,
    }));

    const { positions, edgeRoutes } = layoutOntologyGraph(nodeSpecs, edgeSpecs, portrait ? "TB" : "LR");

    const focusId = hoveredNodeId || (visibleIdSet.has(selectedNodeId || "") ? selectedNodeId : null);
    const isDense = visibleEdges.length > 8;
    const neighborIds = new Set<string>();
    if (focusId) {
      neighborIds.add(focusId);
      for (const e of visibleEdges) {
        if (e.source === focusId) neighborIds.add(e.target);
        if (e.target === focusId) neighborIds.add(e.source);
      }
    }

    const rfNodes: Node[] = [
      ...visibleClasses.map((cls) => ({
        id: cls.id,
        type: "livingClass",
        measured: measured.get(cls.id) ?? {},
        position: positions.get(cls.id) ?? { x: 40, y: 40 },
        data: {
          node: cls,
          isSelected: cls.id === selectedNodeId,
          isCenter: hopDepth > 0 && cls.id === effectiveCenterId,
          isDimmed: Boolean(isDense && focusId && !neighborIds.has(cls.id)),
        },
      })),
      ...visibleMetrics.map((met) => ({
        id: met.id,
        type: "livingMetric",
        measured: measured.get(met.id) ?? {},
        position: positions.get(met.id) ?? { x: 40, y: 40 },
        data: {
          node: met,
          isSelected: met.id === selectedNodeId,
          isCenter: hopDepth > 0 && met.id === effectiveCenterId,
          isDimmed: Boolean(isDense && focusId && !neighborIds.has(met.id)),
        },
      })),
    ];

    const rfEdges: Edge[] = visibleEdges.map((e) => {
      const route = edgeRoutes.get(e.id);
      const isMeasures = e.kind === "measures";
      const isFocused = focusId !== null && (e.source === focusId || e.target === focusId);
      const dimmed = isDense && focusId !== null && !isFocused;
      const showLabel = !isDense || isFocused;
      const shortLabel = isMeasures
        ? e.label
        : `${e.label.length > 22 ? `${e.label.slice(0, 21)}…` : e.label} · ${e.cardinality}`;
      const strokeColor = isFocused
        ? "#2563eb"
        : isMeasures
        ? "#60a5fa"
        : dimmed
        ? "var(--border-strong)"
        : "var(--ink-muted)";

      return {
        id: e.id,
        type: route?.edgeType ?? "smoothstep",
        source: e.source,
        sourceHandle: route?.sourceHandle ?? "src-right",
        target: e.target,
        targetHandle: route?.targetHandle ?? "tgt-left",
        pathOptions: { borderRadius: 12, offset: 20 },
        zIndex: isFocused ? 30 : isMeasures ? 10 : 8,
        label: showLabel ? shortLabel : undefined,
        style: {
          stroke: strokeColor,
          strokeWidth: isFocused ? 2 : 1.35,
          strokeDasharray: isMeasures ? "5 4" : undefined,
          opacity: dimmed ? 0.32 : 0.9,
        },
        labelStyle: {
          fontSize: 11,
          fontWeight: 500,
          fill: isFocused || isMeasures ? "var(--accent)" : "var(--ink-secondary)",
          fontFamily: isMeasures ? "var(--font-sans)" : "var(--font-mono)",
        },
        labelBgStyle: {
          fill: "var(--bg-surface)",
          fillOpacity: 0.96,
          stroke: isFocused || isMeasures ? "rgba(37,99,235,0.28)" : "var(--border-strong)",
          strokeWidth: 1,
        },
        labelBgPadding: [7, 3],
        labelBgBorderRadius: 6,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isFocused ? "#2563eb" : isMeasures ? "#60a5fa" : "#8b92a1",
          width: 14,
          height: 14,
        },
      };
    });

    const key = `${portrait}-${namespaceSlug}-${activeScopeSlug}-${filter}-${hopDepth}-${effectiveCenterId || ""}-${visibleClasses.length}-${visibleMetrics.length}-${visibleEdges.length}`;
    return { nodes: rfNodes, edges: rfEdges, layoutKey: key, hiddenByEgoCount: hiddenCount };
  }, [
    graph,
    scopedClasses,
    scopedMetrics,
    scopedEdges,
    hopDepth,
    effectiveCenterId,
    activeScopeSlug,
    filter,
    selectedNodeId,
    hoveredNodeId,
    namespaceSlug,
    portrait,
    measured,
  ]);

  const selectedClass = useMemo(
    () => graph?.classes.find((c) => c.id === selectedNodeId) || null,
    [graph, selectedNodeId],
  );
  const selectedMetric = useMemo(
    () => graph?.metrics.find((m) => m.id === selectedNodeId) || null,
    [graph, selectedNodeId],
  );

  const selectedClassRelations = useMemo(() => {
    if (!selectedClass || !graph) return [];
    const byId = new Map(graph.classes.map((c) => [c.id, c]));
    return graph.edges
      .filter(
        (e) =>
          e.kind === "relation" &&
          (e.source === selectedClass.id || e.target === selectedClass.id),
      )
      .map((e) => {
        const outgoing = e.source === selectedClass.id;
        const peerId = outgoing ? e.target : e.source;
        const peer = byId.get(peerId);
        return {
          id: e.id,
          label: e.label,
          cardinality: e.cardinality,
          outgoing,
          peerId,
          peerName: peer?.name || peerId,
        };
      });
  }, [selectedClass, graph]);

  const [selectedWiki, setSelectedWiki] = useState<KnowledgeDocDetail | null>(null);
  const [wikiLoading, setWikiLoading] = useState(false);
  const [wikiEditing, setWikiEditing] = useState(false);
  const [wikiDraft, setWikiDraft] = useState("");
  const [wikiSaving, setWikiSaving] = useState(false);

  const wikiTargetKind = selectedClass ? "object" : selectedMetric ? "metric" : null;
  const wikiTargetName = selectedClass
    ? selectedClass.name
    : selectedMetric
    ? selectedMetric.name
    : null;

  useEffect(() => {
    setWikiEditing(false);
    if (!namespaceSlug || !wikiTargetKind || !wikiTargetName) {
      setSelectedWiki(null);
      return;
    }
    let alive = true;
    setWikiLoading(true);
    void api
      .getTargetWiki(namespaceSlug, wikiTargetName, wikiTargetKind)
      .then((res) => {
        if (!alive) return;
        setSelectedWiki(res.primary_wiki || null);
        setWikiDraft(res.primary_wiki?.content_markdown || "");
      })
      .catch(() => {
        if (alive) setSelectedWiki(null);
      })
      .finally(() => {
        if (alive) setWikiLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [namespaceSlug, wikiTargetKind, wikiTargetName]);

  const handleSaveInlineWiki = async () => {
    if (!wikiTargetKind || !wikiTargetName || !wikiDraft.trim()) return;
    setWikiSaving(true);
    try {
      if (selectedWiki) {
        const res = await api.patchKnowledgeDoc(namespaceSlug, selectedWiki.slug, {
          content_markdown: wikiDraft,
          human_pinned: true,
        });
        setSelectedWiki(res.doc);
      } else {
        const res = await api.saveKnowledgeDoc(namespaceSlug, {
          kind: "wiki",
          title: tr(`${wikiTargetName} 概念说明`, `${wikiTargetName} Concept Wiki`),
          summary: tr(
            `${wikiTargetName} 人工维护概念说明`,
            `Manually maintained Concept Wiki for ${wikiTargetName}`,
          ),
          content_markdown: wikiDraft,
          bindings: [
            { target_kind: wikiTargetKind, target_name: wikiTargetName, binding_role: "primary_wiki" },
          ],
          human_pinned: true,
        });
        setSelectedWiki(res.doc);
      }
      setWikiEditing(false);
      onBanner?.(
        tr(`已保存并锁定「${wikiTargetName}」概念 Wiki`, `Saved and pinned Concept Wiki for "${wikiTargetName}"`),
      );
    } catch (err) {
      onBanner?.(err instanceof Error ? err.message : tr("保存 Wiki 失败", "Failed to save Wiki"));
    } finally {
      setWikiSaving(false);
    }
  };

  const openFocusOnNode = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId);
    setFocusCenterId(nodeId);
    setExplorerMode("focus_graph");
    setHopDepth((prev) => (prev === 0 ? 1 : prev));
  }, []);

  if (loading && !graph) {
    return (
      <div className="empty-state">
        <RefreshCw size={20} strokeWidth={1.5} color="var(--ink-muted)" />
        <p style={{ margin: 0, color: "var(--ink-secondary)" }}>
          {tr("正在加载本体图谱与资产目录…", "Loading ontology explorer and catalog…")}
        </p>
      </div>
    );
  }

  const isEmpty = !graph || (graph.classes.length === 0 && graph.metrics.length === 0);
  const builtinOnly =
    graph &&
    !graph.metrics.length &&
    graph.ontologies.length > 0 &&
    graph.ontologies.every((ontology) => ontology.kind === "builtin");

  if (isEmpty || (builtinOnly && !showBuiltin)) {
    return (
      <div className="empty-state">
        <div className="empty-icon">
          <Boxes size={22} strokeWidth={1.5} />
        </div>
        <h2>{tr("当前空间尚未发布业务本体", "No Published Domain Ontology Yet")}</h2>
        <p>
          {graph?.stats.pending_changesets
            ? tr(
                "已有待确认的变更。核对分歧、试算并发布后，这里会展示业务对象、关系、算子和指标。",
                "Pending changesets are awaiting review. Resolve conflicts, preview, and publish to populate objects, relations, operators, and metrics here.",
              )
            : tr(
                "在「本体挖掘」中接入数据并运行 L1+L2 挖掘、发布候选方案后，这里会展示完整本体资产。",
                "Connect sources and publish a mined ontology in Mining to explore your objects, relations, operators, and metrics here.",
              )}
        </p>
        <div className="action-buttons">
          <button className="btn btn-primary" onClick={onJumpToMining}>
            <GitPullRequest size={15} strokeWidth={1.5} /> {tr("前往本体挖掘", "Go to Mining")}
          </button>
          {builtinOnly ? (
            <button className="btn" onClick={() => setShowBuiltin(true)}>
              {tr("浏览内置本体", "View Built-in Ontologies")}
            </button>
          ) : (
            <button className="btn" onClick={onJumpToSources}>
              <Database size={15} strokeWidth={1.5} /> {tr("接入数据源", "Connect Data Sources")}
            </button>
          )}
        </div>
      </div>
    );
  }

  const stats = graph.stats;
  const latestOnto =
    graph.ontologies.find((o) => o.slug === activeScopeSlug) || graph.ontologies[0];
  const ungroundedNew = graph.drift_summary.ungrounded_new_assets_count || 0;
  const attentionText =
    stats.pending_evolution_changesets > 0
      ? tr(`${stats.pending_evolution_changesets} 项待审`, `${stats.pending_evolution_changesets} pending`)
      : stats.drifted_nodes > 0
      ? tr(`${stats.drifted_nodes} 处漂移`, `${stats.drifted_nodes} drifted`)
      : ungroundedNew > 0
      ? tr(`${ungroundedNew} 项待映射`, `${ungroundedNew} unmapped`)
      : null;
  const hasAttention = attentionText !== null;
  const centerNodeName =
    scopedClasses.find((c) => c.id === effectiveCenterId)?.name ||
    scopedMetrics.find((m) => m.id === effectiveCenterId)?.name ||
    "";

  return (
    <div className="living-workspace">
      {/* Compact Architectural Toolbar + Inline Telemetry Strip */}
      <div className="explorer-toolbar">
        <div className="explorer-toolbar-left">
          {/* Primary 3-View Switcher */}
          <div className="segmented-control" role="tablist" aria-label={tr("本体承载视图", "Ontology view mode")}>
            <button
              type="button"
              role="tab"
              aria-selected={explorerMode === "focus_graph"}
              className={`seg-btn ${explorerMode === "focus_graph" ? "active" : ""}`}
              onClick={() => setExplorerMode("focus_graph")}
            >
              <Network size={13} strokeWidth={1.6} style={{ marginRight: 5, verticalAlign: "-2px" }} />
              {tr("焦点子图", "Focus Graph")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={explorerMode === "catalog_table"}
              className={`seg-btn ${explorerMode === "catalog_table" ? "active" : ""}`}
              onClick={() => setExplorerMode("catalog_table")}
            >
              <Table2 size={13} strokeWidth={1.6} style={{ marginRight: 5, verticalAlign: "-2px" }} />
              {tr("对象目录", "Catalog")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={explorerMode === "domain_matrix"}
              className={`seg-btn ${explorerMode === "domain_matrix" ? "active" : ""}`}
              onClick={() => setExplorerMode("domain_matrix")}
            >
              <Grid2x2 size={13} strokeWidth={1.6} style={{ marginRight: 5, verticalAlign: "-2px" }} />
              {tr("域与矩阵", "Matrix")}
            </button>
          </div>

          {/* Hop selector when in Focus Graph */}
          {explorerMode === "focus_graph" && (
            <div className="segmented-control" role="group" aria-label={tr("子图跳数", "Graph depth")}>
              {(
                [
                  [1, tr("1 跳", "1-Hop")],
                  [2, tr("2 跳", "2-Hop")],
                  [0, tr("全图", "Full")],
                ] as const
              ).map(([depth, label]) => (
                <button
                  key={depth}
                  type="button"
                  className={`seg-btn ${hopDepth === depth ? "active" : ""}`}
                  onClick={() => setHopDepth(depth)}
                >
                  {label}
                </button>
              ))}
            </div>
          )}

          {/* Filter pills */}
          {explorerMode === "focus_graph" && (
            <div className="segmented-control" role="group" aria-label={tr("节点过滤", "Node filter")}>
              {(
                [
                  ["all", tr("全部", "All")],
                  ["classes", tr("对象", "Objects")],
                  ["drifted", tr("漂移", "Drifted")],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  className={`seg-btn ${filter === k ? "active" : ""}`}
                  onClick={() => setFilter(k)}
                >
                  {label}
                </button>
              ))}
            </div>
          )}

          {graph.ontologies.length > 1 && (
            <select
              className="ns-select"
              style={{ width: "auto", minWidth: 150, height: 30, fontSize: 12.5 }}
              value={activeScopeSlug}
              onChange={(e) => setOntologyScope(e.target.value)}
              aria-label={tr("筛选本体", "Filter ontology")}
            >
              {graph.ontologies.map((o) => (
                <option key={o.slug} value={o.slug}>
                  {o.name} (v{o.version})
                </option>
              ))}
              <option value="__all__">
                {tr(`全部本体 (${graph.ontologies.length})`, `All (${graph.ontologies.length})`)}
              </option>
            </select>
          )}
        </div>

        <div className="explorer-toolbar-right">
          {/* Compact inline telemetry pills */}
          <div className="explorer-telemetry tabular">
            <span className="telemetry-item">
              <strong className="mono">{stats.published_classes}</strong> {tr("对象", "objects")}
            </span>
            <span className="telemetry-sep">·</span>
            <span className="telemetry-item">
              <strong className="mono">{stats.published_metrics}</strong> {tr("指标", "metrics")}
            </span>
            <span className="telemetry-sep">·</span>
            <span className="telemetry-item">
              <strong className="mono">{scopedEdges.filter((e) => e.kind === "relation").length}</strong>{" "}
              {tr("关系", "rels")}
            </span>
            {latestOnto && (
              <>
                <span className="telemetry-sep">·</span>
                <span className="telemetry-item mono">v{latestOnto.version}</span>
              </>
            )}
            <span className="telemetry-sep">·</span>
            <button
              type="button"
              className={`telemetry-status-btn ${hasAttention ? "is-attention" : "is-healthy"}`}
              onClick={() => onJumpToReview(graph.drift_summary.pending_changeset_id)}
              title={tr("查看变更与漂移状态", "Inspect drift and pending proposals")}
            >
              <span className={`status-dot ${hasAttention ? "warning" : "positive"}`} />
              <span>{hasAttention ? attentionText : tr("正常", "Healthy")}</span>
            </button>
          </div>

          <button
            className="btn btn-sm"
            disabled={loading || pulsing}
            onClick={() => void loadGraph()}
            title={tr("刷新图谱元数据", "Refresh metadata")}
          >
            <RefreshCw size={13} strokeWidth={1.6} />
          </button>
          <button
            className="btn btn-primary btn-sm"
            disabled={pulsing}
            onClick={() => void handlePulse()}
          >
            <Activity size={13} strokeWidth={1.6} />
            {pulsing ? tr("核验中…", "Verifying…") : tr("实时核验", "Verify Live")}
          </button>
        </div>
      </div>

      {/* Main Split: Active Explorer View + Right Inspector */}
      <div className="living-main-split">
        <div className="living-canvas-pane">
          {explorerMode === "focus_graph" && (
            <>
              {/* Subtle floating focus context pill */}
              {(hopDepth > 0 || scopedClasses.length > LARGE_GRAPH_THRESHOLD) && (
                <div className="graph-focus-banner">
                  <Compass size={13} strokeWidth={1.6} />
                  {hopDepth > 0 ? (
                    <span>
                      {tr(
                        `焦点中心：${centerNodeName}（${hopDepth} 跳邻居 · 隐藏其余 ${hiddenByEgoCount} 个远端节点；双击任意节点切换中心）`,
                        `Centered on ${centerNodeName} (${hopDepth}-hop · ${hiddenByEgoCount} distant nodes hidden · double-click any node to re-center)`,
                      )}
                    </span>
                  ) : (
                    <span>
                      {tr(
                        `当前展示全量 ${scopedClasses.length} 个对象，复杂本体建议切换「1 跳」或「对象目录」`,
                        `Showing all ${scopedClasses.length} objects — switch to 1-Hop or Catalog for faster exploration`,
                      )}
                    </span>
                  )}
                </div>
              )}

              <ReactFlow
                key={layoutKey}
                nodes={nodes}
                edges={edges}
                nodeTypes={livingNodeTypes}
                onNodesChange={(changes) => {
                  const sizes = changes.filter((change) => change.type === "dimensions");
                  if (!sizes.length) return;
                  setMeasured((prev) => {
                    const next = new Map(prev);
                    for (const { id, dimensions } of sizes) next.set(id, dimensions);
                    return next;
                  });
                }}
                fitView
                minZoom={0.18}
                maxZoom={1.5}
                fitViewOptions={{ padding: 0.2, maxZoom: 1.05 }}
                onNodeClick={(_, n) => setSelectedNodeId(n.id)}
                onNodeDoubleClick={(_, n) => openFocusOnNode(n.id)}
                onNodeMouseEnter={(_, n) => setHoveredNodeId(n.id)}
                onNodeMouseLeave={() => setHoveredNodeId(null)}
              >
                <Background gap={24} size={1} color="var(--border-hairline)" />
                <Controls showInteractive={false} />
                <MiniMap
                  pannable
                  zoomable
                  nodeColor={(n) =>
                    n.id === selectedNodeId
                      ? "#2563eb"
                      : n.type === "livingMetric"
                      ? "#60a5fa"
                      : "var(--border-strong)"
                  }
                  maskColor="rgba(0, 0, 0, 0.04)"
                />
              </ReactFlow>
            </>
          )}

          {explorerMode === "catalog_table" && (
            <OntologyCatalogView
              classes={scopedClasses}
              metrics={scopedMetrics}
              edges={scopedEdges}
              selectedNodeId={selectedNodeId}
              domainFilter={domainFilter}
              onDomainFilterChange={setDomainFilter}
              onSelectNode={setSelectedNodeId}
              onOpenFocusGraph={openFocusOnNode}
            />
          )}

          {explorerMode === "domain_matrix" && (
            <OntologyDomainMatrixView
              classes={scopedClasses}
              edges={scopedEdges}
              selectedNodeId={selectedNodeId}
              onSelectNode={setSelectedNodeId}
              onOpenFocusGraph={openFocusOnNode}
              onFilterDomainInCatalog={(dom) => {
                setDomainFilter(dom);
                setExplorerMode("catalog_table");
              }}
            />
          )}
        </div>

        {/* Right Inspector Drawer with Sticky Footer */}
        <aside className="living-inspector">
          {selectedMetric ? (
            <>
              <div className="inspector-scroll">
                <div className="inspector-head">
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <span className="tag tag-accent">{tr("治理指标", "Governed Metric")}</span>
                    <span className="tag">
                      {selectedMetric.mined_by === "agent" ? tr("自动挖掘", "Auto-mined") : tr("手动补充", "Manual")}
                    </span>
                  </div>
                  <h2 className="inspector-title mono">{selectedMetric.name}</h2>
                  {selectedMetric.display_name !== selectedMetric.name && (
                    <p className="inspector-sub">{selectedMetric.display_name}</p>
                  )}
                </div>

                <div className="inspector-live-box">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                      {tr("当前实时值（直连只读）", "Live value (direct read-only)")}
                    </span>
                    <button
                      className="btn btn-ghost btn-sm"
                      style={{ height: 24, padding: "0 6px" }}
                      disabled={pulsing}
                      onClick={() => void handlePulse()}
                    >
                      <RefreshCw size={12} strokeWidth={1.6} /> {tr("刷新", "Refresh")}
                    </button>
                  </div>
                  <div className="inspector-live-num tabular">
                    {selectedMetric.live_value !== null && selectedMetric.live_value !== undefined
                      ? formatMetricValue(selectedMetric.live_value, locale)
                      : tr("未核验", "Not verified")}
                    {selectedMetric.unit && (
                      <span className="inspector-live-unit">{selectedMetric.unit}</span>
                    )}
                  </div>
                  {selectedMetric.execution_mode && (
                    <div className="tabular" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                      {tr(
                        `执行引擎：${selectedMetric.execution_mode} · ${selectedMetric.latency_ms} ms`,
                        `Engine: ${selectedMetric.execution_mode} · ${selectedMetric.latency_ms} ms`,
                      )}
                    </div>
                  )}
                  {selectedMetric.live_error && (
                    <div style={{ fontSize: 12, color: "var(--sem-negative)", marginTop: 4 }}>
                      {selectedMetric.live_error}
                    </div>
                  )}
                </div>

                <div className="inspector-section">
                  <div className="inspector-sec-label">{tr("业务语义与同义词", "Definition & Synonyms")}</div>
                  <MarkdownText
                    content={
                      selectedMetric.description ||
                      tr("已发布的治理指标口径。", "Published governed metric definition.")
                    }
                    compact
                  />
                  {selectedMetric.synonyms.length > 0 && (
                    <div className="inspector-chips" style={{ marginTop: 8 }}>
                      {selectedMetric.synonyms.map((syn) => (
                        <span key={syn} className="tag">
                          {syn}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                <div className="inspector-section">
                  <div className="inspector-sec-label">{tr("依赖对象（血缘）", "Dependent Objects")}</div>
                  {selectedMetric.dependent_class_ids.length > 0 ? (
                    <div className="inspector-chips">
                      {selectedMetric.dependent_class_ids.map((cid, i) => (
                        <button
                          key={cid}
                          className="btn btn-sm"
                          onClick={() => setSelectedNodeId(cid)}
                        >
                          <Boxes size={13} strokeWidth={1.6} />
                          {selectedMetric.dependent_classes[i] || cid}
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                      {tr("基于底层物理表聚合", "Aggregated directly from physical tables")}
                    </div>
                  )}
                </div>

                <div className="inspector-section">
                  <div className="inspector-sec-label">
                    {tr("只读 SQL 表达式", "Read-Only SQL Expression")}
                  </div>
                  <pre className="code-block" style={{ fontSize: 11.5, whiteSpace: "pre-wrap" }}>
                    {selectedMetric.sql_expression}
                  </pre>
                </div>

                <div className="inspector-section">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                    <div className="inspector-sec-label" style={{ margin: 0, display: "flex", alignItems: "center", gap: 5 }}>
                      <BookOpen size={13} /> {tr("概念 Wiki", "Concept Wiki")}
                      {selectedWiki && (
                        <span className="tag" style={{ fontSize: 10.5 }}>
                          {selectedWiki.origin === "extracted"
                            ? tr("文档提炼", "Extracted")
                            : selectedWiki.origin === "synthesized"
                            ? tr("自动生成", "Synthesized")
                            : tr("人工维护", "Manual")}
                        </span>
                      )}
                    </div>
                    <button
                      className="btn btn-ghost"
                      style={{ fontSize: 11.5, padding: "2px 8px", height: 24 }}
                      onClick={() => {
                        if (!wikiEditing) {
                          setWikiDraft(
                            selectedWiki?.content_markdown ||
                              `# ${selectedMetric.name}\n\n${selectedMetric.description || ""}\n`,
                          );
                        }
                        setWikiEditing((v) => !v);
                      }}
                    >
                      {wikiEditing ? tr("取消", "Cancel") : selectedWiki ? tr("编辑", "Edit") : tr("补充 Wiki", "Add Wiki")}
                    </button>
                  </div>
                  {wikiEditing ? (
                    <div style={{ display: "grid", gap: 6 }}>
                      <textarea
                        className="input mono"
                        style={{ minHeight: 150, fontSize: 12, lineHeight: 1.5 }}
                        value={wikiDraft}
                        onChange={(e) => setWikiDraft(e.target.value)}
                      />
                      <button
                        className="btn btn-primary btn-sm"
                        disabled={wikiSaving}
                        onClick={() => void handleSaveInlineWiki()}
                      >
                        {tr("保存并锁定", "Save & Pin")}
                      </button>
                    </div>
                  ) : wikiLoading ? (
                    <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{tr("正在加载概念 Wiki…", "Loading Concept Wiki…")}</div>
                  ) : selectedWiki ? (
                    <div className="wiki-rendered-box">
                      <MarkdownText content={selectedWiki.content_markdown} compact />
                    </div>
                  ) : (
                    <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                      {tr("暂无概念 Wiki。", "No Concept Wiki yet.")}
                    </div>
                  )}
                </div>
              </div>

              <div className="inspector-sticky-footer">
                <button className="btn btn-sm" onClick={() => openFocusOnNode(selectedMetric.id)}>
                  <Compass size={13} strokeWidth={1.6} /> {tr("1 跳血缘", "1-Hop Focus")}
                </button>
                <button className="btn btn-primary btn-sm" style={{ flex: 1 }} onClick={onJumpToPlayground}>
                  <Search size={13} strokeWidth={1.6} /> {tr("在检索验证测试", "Test in Query Lab")}
                </button>
              </div>
            </>
          ) : selectedClass ? (
            <>
              <div className="inspector-scroll">
                <div className="inspector-head">
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <span className="tag">{tr("业务对象", "Object")} · {selectedClass.domain_tag}</span>
                    <span className="tag mono">v{selectedClass.ontology_version}</span>
                    {selectedClass.human_pinned && <span className="tag">{tr("人工锁定", "Pinned")}</span>}
                  </div>
                  <h2 className="inspector-title">{selectedClass.name}</h2>
                  {selectedClass.display_name !== selectedClass.name && (
                    <p className="inspector-sub">{selectedClass.display_name}</p>
                  )}
                </div>

                <div className="inspector-kpi-strip tabular">
                  <div>
                    <span className="inspector-mini-k">{tr("记录数", "Records")}</span>
                    <strong className="inspector-mini-v">
                      {selectedClass.row_count !== null
                        ? selectedClass.row_count.toLocaleString(locale)
                        : tr("联邦", "Federated")}
                    </strong>
                  </div>
                  <div>
                    <span className="inspector-mini-k">{tr("关系数", "Relations")}</span>
                    <strong className="inspector-mini-v">{selectedClassRelations.length}</strong>
                  </div>
                  <div>
                    <span className="inspector-mini-k">{tr("自动巡检", "Auto-Sync")}</span>
                    <strong className="inspector-mini-v">
                      {selectedClass.auto_sync_interval_minutes
                        ? tr(`${selectedClass.auto_sync_interval_minutes} 分`, `${selectedClass.auto_sync_interval_minutes}m`)
                        : tr("按需", "On-demand")}
                    </strong>
                  </div>
                </div>

                {selectedClass.description && (
                  <div className="inspector-section">
                    <div className="inspector-sec-label">{tr("业务定义", "Business Definition")}</div>
                    <MarkdownText content={selectedClass.description} compact />
                  </div>
                )}

                {/* Connected Relations (1-click hop navigation) */}
                {selectedClassRelations.length > 0 && (
                  <div className="inspector-section">
                    <div className="inspector-sec-label">
                      {tr(`关联关系（${selectedClassRelations.length}）`, `Relations (${selectedClassRelations.length})`)}
                    </div>
                    <div style={{ display: "grid", gap: 5 }}>
                      {selectedClassRelations.slice(0, 12).map((rel) => (
                        <button
                          key={rel.id}
                          type="button"
                          className="inspector-rel-row"
                          onClick={() => openFocusOnNode(rel.peerId)}
                          title={tr("点击切换焦点到目标对象", "Click to focus on related object")}
                        >
                          <span className="inspector-rel-dir">
                            {rel.outgoing ? "→" : "←"}
                          </span>
                          <span className="mono inspector-rel-name">{rel.label}</span>
                          <span className="mono inspector-rel-peer">{rel.peerName}</span>
                          <span className="tag mono" style={{ fontSize: 10, height: 18, padding: "0 5px" }}>
                            {rel.cardinality}
                          </span>
                        </button>
                      ))}
                      {selectedClassRelations.length > 12 && (
                        <div style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                          {tr(
                            `其余 ${selectedClassRelations.length - 12} 条关系可在「域与矩阵」查看`,
                            `+${selectedClassRelations.length - 12} more relations in Matrix view`,
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Concept Wiki (Rendered Markdown) */}
                <div className="inspector-section">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                    <div className="inspector-sec-label" style={{ margin: 0, display: "flex", alignItems: "center", gap: 5 }}>
                      <BookOpen size={13} /> {tr("概念 Wiki", "Concept Wiki")}
                      {selectedWiki && (
                        <span className="tag" style={{ fontSize: 10.5 }}>
                          {selectedWiki.origin === "extracted"
                            ? tr("文档提炼", "Extracted")
                            : selectedWiki.origin === "synthesized"
                            ? tr("自动生成", "Synthesized")
                            : tr("人工维护", "Manual")}
                        </span>
                      )}
                      {selectedWiki?.human_pinned && (
                        <span className="tag" style={{ fontSize: 10.5 }}>{tr("已锁定", "Pinned")}</span>
                      )}
                      {selectedWiki?.is_stale && (
                        <span className="tag tag-warning" style={{ fontSize: 10.5 }}>{tr("待复核", "Stale")}</span>
                      )}
                    </div>
                    <button
                      className="btn btn-ghost"
                      style={{ fontSize: 11.5, padding: "2px 8px", height: 24 }}
                      onClick={() => {
                        if (!wikiEditing) {
                          setWikiDraft(
                            selectedWiki?.content_markdown ||
                              `# ${selectedClass.display_name || selectedClass.name}\n\n${selectedClass.description || ""}\n`,
                          );
                        }
                        setWikiEditing((v) => !v);
                      }}
                    >
                      {wikiEditing ? tr("取消", "Cancel") : selectedWiki ? tr("编辑", "Edit") : tr("补充 Wiki", "Add Wiki")}
                    </button>
                  </div>
                  {wikiEditing ? (
                    <div style={{ display: "grid", gap: 6 }}>
                      <textarea
                        className="input mono"
                        style={{ minHeight: 160, fontSize: 12, lineHeight: 1.5 }}
                        value={wikiDraft}
                        onChange={(e) => setWikiDraft(e.target.value)}
                      />
                      <button
                        className="btn btn-primary btn-sm"
                        disabled={wikiSaving}
                        onClick={() => void handleSaveInlineWiki()}
                      >
                        {tr("保存并人工锁定", "Save & Pin")}
                      </button>
                    </div>
                  ) : wikiLoading ? (
                    <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{tr("正在加载概念 Wiki…", "Loading Concept Wiki…")}</div>
                  ) : selectedWiki ? (
                    <div className="wiki-rendered-box">
                      <MarkdownText content={selectedWiki.content_markdown} compact />
                    </div>
                  ) : (
                    <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                      {tr("暂无概念 Wiki，点击「补充 Wiki」或运行挖掘即可生成。", 'No Concept Wiki yet. Click "Add Wiki" or run Mining to synthesize one.')}
                    </div>
                  )}
                </div>

                {/* Downstream Governed Metrics */}
                {selectedClass.dependent_metrics.length > 0 && (
                  <div className="inspector-section">
                    <div className="inspector-sec-label">
                      {tr(
                        `下游治理指标（${selectedClass.dependent_metrics.length}）`,
                        `Downstream Metrics (${selectedClass.dependent_metrics.length})`,
                      )}
                    </div>
                    <div style={{ display: "grid", gap: 6 }}>
                      {selectedClass.dependent_metrics.map((dm) => (
                        <button
                          key={dm.metric_id}
                          className="inspector-impact-card"
                          onClick={() => setSelectedNodeId(dm.node_id)}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <BarChart3 size={14} strokeWidth={1.6} color="var(--accent)" />
                            <span className="mono" style={{ fontWeight: 500 }}>
                              {dm.name}
                            </span>
                          </div>
                          <span className="tabular mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                            {dm.live_value !== null && dm.live_value !== undefined
                              ? `${formatMetricValue(dm.live_value, locale)} ${dm.unit}`.trim()
                              : dm.unit || tr("查看", "View")}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Bound Read-Only Query Operators */}
                {(selectedClass.operators?.length ?? 0) > 0 && (
                  <div className="inspector-section">
                    <div className="inspector-sec-label">
                      {tr(
                        `只读查询算子（${selectedClass.operators?.length}）`,
                        `Read-Only Query Operators (${selectedClass.operators?.length})`,
                      )}
                    </div>
                    <div style={{ display: "grid", gap: 6 }}>
                      {selectedClass.operators?.map((op) => (
                        <div
                          key={op.id}
                          className="inspector-anchor-row"
                          style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: 6, width: "100%", justifyContent: "space-between" }}>
                            <span className="mono" style={{ fontWeight: 500, fontSize: 12.5 }}>
                              {op.qualified_name}
                            </span>
                            <span className="tag">{op.binding_kind}</span>
                          </div>
                          {op.description && (
                            <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                              {op.description}
                            </div>
                          )}
                          {op.required_inputs.length > 0 && (
                            <div className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                              {tr("必填参数：", "Required: ")}
                              {op.required_inputs.join(", ")}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Properties */}
                <div className="inspector-section">
                  <div className="inspector-sec-label">
                    {tr(`属性定义（${selectedClass.properties.length}）`, `Properties (${selectedClass.properties.length})`)}
                  </div>
                  <div style={{ display: "grid", gap: 5 }}>
                    {selectedClass.properties.map((pr) => (
                      <div key={pr.name} className="inspector-prop-item">
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <span className="mono" style={{ fontSize: 12.5, fontWeight: 500 }}>
                            {pr.name}
                            {pr.is_pii && (
                              <span className="pii-mini" title={tr("敏感 PII 字段", "Sensitive PII field")}>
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
                            <MarkdownText content={pr.description} compact />
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>

                {/* Physical Groundings */}
                {selectedClass.groundings.length > 0 && (
                  <div className="inspector-section">
                    <div className="inspector-sec-label">{tr("物理数据源映射", "Physical Data Groundings")}</div>
                    <div style={{ display: "grid", gap: 5 }}>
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
              </div>

              <div className="inspector-sticky-footer">
                <button className="btn btn-sm" onClick={() => openFocusOnNode(selectedClass.id)}>
                  <Compass size={13} strokeWidth={1.6} /> {tr("设为焦点中心", "Focus 1-Hop")}
                </button>
                <button className="btn btn-primary btn-sm" style={{ flex: 1 }} onClick={onJumpToPlayground}>
                  <Search size={13} strokeWidth={1.6} /> {tr("在检索验证测试", "Test in Query Lab")}
                </button>
              </div>
            </>
          ) : (
            <div style={{ padding: 24, color: "var(--ink-muted)", fontSize: 13 }}>
              {tr(
                "选择任意业务对象或指标查看属性、关联关系、只读算子与概念 Wiki。",
                "Select any object or metric to inspect properties, relations, operators, and its Concept Wiki.",
              )}
            </div>
          )}
        </aside>
      </div>

      {/* Bottom Compact Activity Strip */}
      <div className="living-timeline-bar">
        <div className="timeline-label">
          <Clock size={13} strokeWidth={1.6} />
          <span>{tr("动态", "Activity")}</span>
        </div>
        <div className="timeline-items">
          {graph.timeline.length === 0 ? (
            <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              {tr("暂无近期自动巡检或发布事件", "No recent sync or publish events")}
            </span>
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
                  <span className="timeline-chip-time tabular">{formatShortTime(ev.timestamp, lang)}</span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
