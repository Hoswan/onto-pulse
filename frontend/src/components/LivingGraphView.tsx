import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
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
  Boxes,
  Compass,
  Database,
  GitPullRequest,
  Layers,
  Lock,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { BusinessMap } from "./BusinessMap";
import { businessClusters, inCluster } from "../utils/businessViews";
import type { OntologyViewInfo } from "../types";
import { api } from "../api";
import { useI18n } from "../i18n";
import type {
  KnowledgeDocDetail,
  LivingClassNode,
  LivingEdge,
  LivingGraphResponse,
  LivingMetricNode,
} from "../types";
import { layoutOntologyGraph, type LayoutEdgeSpec, type LayoutNodeSpec } from "../utils/graphLayout";
import { OntologyCatalogView } from "./OntologyCatalogView";
import { OntologyDomainMatrixView } from "./OntologyDomainMatrixView";
import { formatRelationTitle, OntologyInspector, RelatedMetrics } from "./OntologyInspector";
import { OntologyRelationEdge, type OntologyRelationEdgeData } from "./OntologyRelationEdge";

type ExplorerMode = "overview" | "focus_graph" | "catalog_table" | "domain_matrix";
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

const livingEdgeTypes = {
  ontologyRelation: OntologyRelationEdge,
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
  admin: boolean;
  views: OntologyViewInfo[];
  scope: string;
  onScope: (slug: string) => void;
  workspaceName: string;
  loadSample?: () => void;
  initialFocusTarget?: { kind: "object" | "metric" | "operator"; name: string } | null;
  onClearInitialFocus?: () => void;
  onJumpToReview: (changesetId?: string | null) => void;
  onJumpToSources: () => void;
  onJumpToMining: () => void;
  onJumpToPlayground: (prefillQuestion?: string) => void;
  onOpenVersions?: () => void;
  topBarPrefix?: ReactNode;
  onBanner: (msg: string) => void;
}

export function LivingGraphView({
  namespaceSlug,
  initialFocusTarget, admin,views,scope,onScope,workspaceName,loadSample,
  onClearInitialFocus,
  onJumpToReview,
  onJumpToSources,
  onJumpToMining,
  onJumpToPlayground,
  onOpenVersions,
  topBarPrefix,
  onBanner,
}: Props) {
  const { tr, lang } = useI18n();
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

  const params = new URLSearchParams(window.location.search);
  const [explorerMode, setExplorerMode] = useState<ExplorerMode>(() => {
    const mode = params.get("mode");
    if (!admin) return "overview";
    return mode === "catalog_table" || mode === "domain_matrix" || mode === "focus_graph" ? mode : "overview";
  });
  const [hopDepth, setHopDepth] = useState<HopDepth>(() =>
    params.get("hops") === "2" ? 2 : params.get("hops") === "1" ? 1 : 0,
  );
  const [filter, setFilter] = useState<GraphFilter>("all");
  const [domainFilter, setDomainFilter] = useState<string>("__all__");
  const [ontologyScope, setOntologyScope] = useState<string>("__all__");
  const [businessCenter, setBusinessCenter] = useState(params.get("center"));
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [inspectorExpanded, setInspectorExpanded] = useState(false);
  const [focusCenterId, setFocusCenterId] = useState<string | null>(null);
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  function track(values: Record<string, string | null>, replace = false) {
    const url = new URL(window.location.href);
    for (const [key, value] of Object.entries(values)) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    if (url.href !== location.href) window.history[replace ? "replaceState" : "pushState"](null, "", url);
  }
  const nodeURL = (nodeId: string) => {
    const node = graph?.classes.find((c) => c.id === nodeId);
    const metric = graph?.metrics.find((m) => m.id === nodeId);
    return { object: node?.name || null, metric: metric?.name || null, operator: null, edge: null, ref: nodeId };
  };
  const handleSelectNode = useCallback(
    (nodeId: string) => {
      setSelectedEdgeId(null);
      setSelectedNodeId(nodeId);
      track(nodeURL(nodeId));
    },
    [graph],
  );

  const handleSelectEdge = useCallback((edgeId: string) => {
    setSelectedNodeId(null);
    setSelectedEdgeId(edgeId);
    track({ edge: edgeId, object: null, metric: null, ref: null });
  }, []);

  const handleCloseInspector = useCallback(() => {
    setSelectedNodeId(null);
    setSelectedEdgeId(null);
    setInspectorExpanded(false);
    setBusinessCenter(null);
    track({ center: null, object: null, metric: null, operator: null, edge: null, ref: null });
  }, []);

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
        const data = await (
          admin && params.get("mode") && params.get("mode") !== "overview"
            ? api.getLivingGraph
            : api.getGraphOverview
        )(namespaceSlug, signal);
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
        // Keep inspector closed by default so the canvas starts completely clean;
        // preserve selection only if the user already opened a valid node.
        setSelectedNodeId((prev) => {
          if (prev && (data.classes.some((c) => c.id === prev) || data.metrics.some((m) => m.id === prev))) {
            return prev;
          }
          return null;
        });
        setFocusCenterId((prev) => {
          if (prev && (data.classes.some((c) => c.id === prev) || data.metrics.some((m) => m.id === prev))) {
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
    [namespaceSlug, admin, onBanner, pickDefaultOntologySlug, pickHubNodeId, tr],
  );

  useEffect(() => {
    const controller = new AbortController();
    setOntologyScope(params.get("model") || "__all__");
    setDomainFilter(params.get("domain") || "__all__");
    setMeasured(new Map());
    void loadGraph(controller.signal);
    return () => controller.abort();
  }, [loadGraph]);

  // The overview carries business names and edges only. Fetch technical details on demand.
  const detailRequested =
    admin && graph?.compact && (explorerMode !== "overview" || !!selectedNodeId || !!selectedEdgeId);
  useEffect(() => {
    if (!detailRequested) return;
    const controller = new AbortController();
    api
      .getLivingGraph(namespaceSlug, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setGraph(data);
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        setExplorerMode("overview");
        handleCloseInspector();
        onBanner(String(error));
      });
    return () => controller.abort();
  }, [detailRequested, namespaceSlug, onBanner, handleCloseInspector]);

  // Honor external quick-jump from Cmd+K Command Palette
  useEffect(() => {
    if (!graph) return;
    const edge = params.get("edge");
    if (edge && graph.edges.some((e) => e.id === edge)) setSelectedEdgeId(edge);
    if (!initialFocusTarget) return;
    let foundId: string | null = null;
    if (initialFocusTarget.kind === "metric") {
      foundId = graph.metrics.find((m) => m.name === initialFocusTarget.name)?.id || null;
    } else {
      foundId = graph.classes.find((c) => c.name === initialFocusTarget.name)?.id || null;
    }
    const stable = params.get("ref");
    if (
      stable &&
      [...graph.classes, ...graph.metrics].some((n) => n.id === stable && n.name === initialFocusTarget.name)
    )
      foundId = stable;
    if (foundId) {
      setSelectedNodeId(foundId);
      setFocusCenterId(foundId);
      if (explorerMode === "focus_graph" && graph.classes.length > LARGE_GRAPH_THRESHOLD) {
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

  const lens = useMemo(
    () => businessClusters(graph?.classes || [], views).find((c) => c.key === scope),
    [graph, scope, views],
  );
  const { scopedClasses, scopedMetrics, scopedEdges } = useMemo(() => {
    if (!graph) {
      return {
        scopedClasses: [] as LivingClassNode[],
        scopedMetrics: [] as LivingMetricNode[],
        scopedEdges: [] as LivingEdge[],
      };
    }
    const limit = explorerMode === "overview" ? undefined : lens;
    const clsList = graph.classes.filter((c) => {
      if (limit && !limit.ids.has(c.id)) return false;
      if (activeScopeSlug !== "__all__" && c.ontology_slug && c.ontology_slug !== activeScopeSlug) {
        return false;
      }
      if (filter === "drifted") return c.drift_status !== "healthy";
      return true;
    });
    const clsIdSet = new Set(clsList.map((c) => c.id));
    const metList = graph.metrics.filter((m) => {
      if (limit && !inCluster(m, limit)) return false;
      if (filter === "classes") return false;
      if (filter === "drifted") return m.drift_status !== "healthy";
      if (activeScopeSlug !== "__all__" && m.dependent_class_ids.length > 0) {
        return m.dependent_class_ids.some((cid) => clsIdSet.has(cid));
      }
      return true;
    });
    const allIds = new Set<string>([...clsList.map((c) => c.id), ...metList.map((m) => m.id)]);
    const edgesList = graph.edges.filter(
      (e) =>
        allIds.has(e.source) &&
        allIds.has(e.target) &&
        (!limit?.view?.relation_names?.length ||
          e.kind !== "relation" ||
          limit.view.relation_names.includes(e.label)),
    );
    return { scopedClasses: clsList, scopedMetrics: metList, scopedEdges: edgesList };
  }, [graph, activeScopeSlug, filter, lens, explorerMode]);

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
    if (!graph || graph.compact || explorerMode!=="focus_graph") {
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

    // Group parallel edges between the same unordered node pair so multi-edges separate cleanly
    const pairBuckets = new Map<string, string[]>();
    for (const e of visibleEdges) {
      const pk = e.source < e.target ? `${e.source}::${e.target}` : `${e.target}::${e.source}`;
      const list = pairBuckets.get(pk) ?? [];
      list.push(e.id);
      pairBuckets.set(pk, list);
    }

    const rfEdges: Edge<OntologyRelationEdgeData>[] = visibleEdges.map((e) => {
      const route = edgeRoutes.get(e.id);
      const isMeasures = e.kind === "measures";
      const isSelected = e.id === selectedEdgeId;
      const isFocused =
        isSelected || (focusId !== null && (e.source === focusId || e.target === focusId));
      const dimmed = isDense && !isSelected && focusId !== null && !isFocused;
      const showLabel = !isDense || isFocused || isSelected;
      const pk = e.source < e.target ? `${e.source}::${e.target}` : `${e.target}::${e.source}`;
      const bucket = pairBuckets.get(pk) ?? [e.id];
      const parallelIndex = Math.max(0, bucket.indexOf(e.id));
      const parallelCount = bucket.length;

      const strokeColor = isSelected
        ? "#2563eb"
        : isFocused
        ? "#2563eb"
        : isMeasures
        ? "#60a5fa"
        : dimmed
        ? "var(--border-strong)"
        : "var(--ink-muted)";

      return {
        id: e.id,
        type: "ontologyRelation",
        source: e.source,
        sourceHandle: route?.sourceHandle ?? "src-right",
        target: e.target,
        targetHandle: route?.targetHandle ?? "tgt-left",
        zIndex: isSelected ? 40 : isFocused ? 30 : isMeasures ? 10 : 8,
        data: {
          displayLabel: formatRelationTitle(e, lang),
          rawName: e.label,
          cardinality: e.cardinality,
          description: e.description,
          isMeasures,
          isSelected,
          isFocused,
          isDimmed: dimmed,
          showLabel,
          edgeStyleKind: route?.edgeType ?? "smoothstep",
          parallelIndex,
          parallelCount,
          onSelectEdge: handleSelectEdge,
        },
        style: {
          stroke: strokeColor,
          strokeWidth: isSelected ? 2.4 : isFocused ? 2 : 1.35,
          strokeDasharray: isMeasures ? "5 4" : undefined,
          opacity: dimmed ? 0.32 : 0.92,
          cursor: "pointer",
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isSelected || isFocused ? "#2563eb" : isMeasures ? "#60a5fa" : "#8b92a1",
          width: 14,
          height: 14,
        },
      };
    });

    const key = `${portrait}-${inspectorExpanded}-${namespaceSlug}-${activeScopeSlug}-${filter}-${hopDepth}-${effectiveCenterId || ""}-${visibleClasses.length}-${visibleMetrics.length}-${visibleEdges.length}`;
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
    selectedNodeId,explorerMode,
    selectedEdgeId,
    hoveredNodeId,
    namespaceSlug,
    portrait,
    inspectorExpanded,
    measured,
    lang,
    handleSelectEdge,
  ]);

  const selectedEdge = useMemo(
    () => (selectedEdgeId ? graph?.edges.find((e) => e.id === selectedEdgeId) || null : null),
    [graph, selectedEdgeId],
  );
  const selectedClass = useMemo(
    () => (selectedEdge ? null : graph?.classes.find((c) => c.id === selectedNodeId) || null),
    [graph, selectedNodeId, selectedEdge],
  );
  const selectedMetric = useMemo(
    () => (selectedEdge ? null : graph?.metrics.find((m) => m.id === selectedNodeId) || null),
    [graph, selectedNodeId, selectedEdge],
  );

  const relatedMetrics = useMemo(
    () => selectedClass && graph ? graph.metrics.filter((m) => m.dependent_class_ids.includes(selectedClass.id)) : [],
    [selectedClass, graph],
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
          edge: e,
          id: e.id,
          label: e.label,
          displayTitle: formatRelationTitle(e, lang),
          cardinality: e.cardinality,
          outgoing,
          peerId,
          peerName: peer?.name || peerId,
          peerDisplayName: peer?.display_name || peer?.name || peerId,
        };
      });
  }, [selectedClass, graph, lang]);

  const [selectedWiki, setSelectedWiki] = useState<KnowledgeDocDetail | null>(null);
  const [wikiLoading, setWikiLoading] = useState(false);
  const [wikiEditing, setWikiEditing] = useState(false);
  const [wikiDraft, setWikiDraft] = useState("");
  const [wikiSaving, setWikiSaving] = useState(false);

  const wikiTargetKind = selectedEdge
    ? selectedEdge.kind === "relation"
      ? "relation"
      : null
    : selectedClass
    ? "object"
    : selectedMetric
    ? "metric"
    : null;
  const wikiTargetName = selectedEdge
    ? selectedEdge.kind === "relation"
      ? selectedEdge.label
      : null
    : selectedClass
    ? selectedClass.name
    : selectedMetric
    ? selectedMetric.name
    : null;

  useEffect(() => {
    setWikiEditing(false);
    if (!admin || !namespaceSlug || !wikiTargetKind || !wikiTargetName) {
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
    setSelectedEdgeId(null);
    setSelectedNodeId(nodeId);
    setFocusCenterId(nodeId);
    track({...nodeURL(nodeId),mode:"focus_graph",hops:"1"});
    setExplorerMode("focus_graph");
    setHopDepth((prev) => (prev === 0 ? 1 : prev));
  }, [graph]);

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
        <h2>{workspaceName}</h2>
        <p>{tr("当前空间尚未发布业务本体", "No published ontology in this workspace yet")}</p>
        <p>
          {graph?.stats.pending_changesets
            ? tr(
                "已有待确认的变更。核对分歧、试算并发布后，这里会展示业务对象、关系、算子和指标。",
                "Pending changesets are awaiting review. Resolve conflicts, preview, and publish to populate objects, relations, operators, and metrics here.",
              )
            : tr(
                "接入数据源并在「本体挖掘」生成提案。通过评审后，业务对象和关系就会出现在这里。",
                "Connect sources and publish a mined ontology in Mining to explore your objects, relations, operators, and metrics here.",
              )}
        </p>
        {onOpenVersions && <div className="action-buttons">
          <button className="btn btn-primary" onClick={onJumpToMining}>
            <GitPullRequest size={15} strokeWidth={1.5} /> {tr("前往本体挖掘", "Go to Mining")}
          </button>
          {loadSample && <button className="btn" onClick={loadSample}>
            {tr("打开示例空间", "Open sample workspace")}
          </button>}
          {builtinOnly ? (
            <button className="btn" onClick={() => setShowBuiltin(true)}>
              {tr("浏览内置本体", "View Built-in Ontologies")}
            </button>
          ) : (
            <button className="btn" onClick={onJumpToSources}>
              <Database size={15} strokeWidth={1.5} /> {tr("接入数据源", "Connect Data Sources")}
            </button>
          )}
        </div>}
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

  const inspectorOpen = Boolean(selectedClass || selectedMetric || selectedEdge);

  return (
    <div className="living-workspace">
      {/* Clean Single-Row Architectural Toolbar */}
      <div className="explorer-toolbar">
        <div className="explorer-toolbar-left">
          {topBarPrefix}

          {admin && <select
            className="ns-select"
            style={{ width: "auto", minWidth: 112, height: 30, fontSize: 12.5 }}
            value={explorerMode}
            onChange={(e) => {setExplorerMode(e.target.value as ExplorerMode);setFilter("all");track({mode:e.target.value})}}
            aria-label={tr("展示形式", "View mode")}
          >
            <option value="overview">{tr("全景图","Overview")}</option>
            <option value="focus_graph">{tr("对象关系图", "Object graph")}</option>
            <option value="catalog_table">{tr("对象目录", "Object Catalog")}</option>
            <option value="domain_matrix">{tr("域与矩阵", "Domain Matrix")}</option>
          </select>}

          {scope && explorerMode!=="overview" && <button className="btn btn-sm" onClick={()=>onScope("")}>{lens?.title || scope} ×</button>}
          {explorerMode === "focus_graph" && (
            <select
              className="ns-select"
              style={{ width: "auto", minWidth: 90, height: 30, fontSize: 12.5 }}
              value={String(hopDepth)}
              onChange={(e) => {setHopDepth(Number(e.target.value) as HopDepth);track({hops:e.target.value})}}
              aria-label={tr("子图跳数", "Graph depth")}
            >
              <option value="0">{tr("全图", "Full Graph")}</option>
              <option value="1">{tr("1 跳焦点", "1-Hop Focus")}</option>
              <option value="2">{tr("2 跳焦点", "2-Hop Focus")}</option>
            </select>
          )}

          {explorerMode === "focus_graph" && (stats.drifted_nodes > 0 || filter !== "all") && (
            <select
              className="ns-select"
              style={{ width: "auto", minWidth: 92, height: 30, fontSize: 12.5 }}
              value={filter}
              onChange={(e) => setFilter(e.target.value as GraphFilter)}
              aria-label={tr("节点过滤", "Node filter")}
            >
              <option value="all">{tr("全部节点", "All Nodes")}</option>
              <option value="classes">{tr("仅对象", "Objects Only")}</option>
              <option value="drifted">{tr("仅漂移", "Drifted Only")}</option>
            </select>
          )}

          {graph.ontologies.length > 1 && (
            <select
              className="ns-select"
              style={{ width: "auto", minWidth: 140, height: 30, fontSize: 12.5 }}
              value={activeScopeSlug}
              onChange={(e) => {setOntologyScope(e.target.value);track({model:e.target.value})}}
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
          <div className="explorer-telemetry tabular">
            {explorerMode!=="overview" && <>
            <span className="telemetry-item">
              <strong className="mono">{scopedClasses.length}</strong> {tr("对象", "objects")}
            </span>
            <span className="telemetry-sep">·</span>
            <span className="telemetry-item">
              <strong className="mono">{scopedEdges.filter((e) => e.kind === "relation").length}</strong>{" "}
              {tr("关系", "rels")}
            </span>
            </>}
            {latestOnto && (
              <>
                {explorerMode!=="overview" && <span className="telemetry-sep">·</span>}
                <span className="telemetry-item mono">v{latestOnto.version}</span>
              </>
            )}
            {admin && hasAttention && (
              <>
                <span className="telemetry-sep">·</span>
                <button
                  type="button"
                  className="telemetry-status-btn is-attention"
                  onClick={() => onJumpToReview(graph.drift_summary.pending_changeset_id)}
                  title={tr("查看变更与漂移状态", "Inspect drift and pending proposals")}
                >
                  <span className="status-dot warning" />
                  <span>{attentionText}</span>
                </button>
              </>
            )}
          </div>

          {onOpenVersions && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onOpenVersions}
              title={tr("管理本体版本、语义视图、W3C 导出与导入", "Manage versions, views, W3C export & import")}
            >
              <Layers size={13} strokeWidth={1.6} />
              {tr("版本与视图", "Versions & Views")}
            </button>
          )}

          {admin && <button
            className="btn btn-primary btn-sm"
            disabled={pulsing}
            onClick={() => void handlePulse()}
          >
            <Activity size={13} strokeWidth={1.6} />
            {pulsing ? tr("核验中…", "Verifying…") : tr("实时核验", "Verify Live")}
          </button>}
        </div>
      </div>

      {/* Full-Bleed Canvas + On-Demand Floating Slide-Over Inspector Drawer */}
      <div className={`living-main-split ${explorerMode !== "focus_graph" ? "is-catalog-mode" : ""}`}>
        <div className="living-canvas-pane">
          {explorerMode === "overview" && (
            <BusinessMap
              objects={scopedClasses}
              edges={scopedEdges}
              metrics={scopedMetrics}
              views={views}
              scope={scope}
              changeScope={(s) => {
                onScope(s);
                setBusinessCenter(null);
                setSelectedNodeId(null);
                setSelectedEdgeId(null);
              }}
              select={handleSelectNode}
              selectEdge={handleSelectEdge}
              focus={selectedNodeId || businessCenter}
              edgeFocus={selectedEdgeId}
              workspaceName={workspaceName}
              namespaceSlug={namespaceSlug}
            />
          )}
          {!graph.compact && explorerMode === "focus_graph" && (
            <>
              {(hopDepth > 0 || scopedClasses.length > LARGE_GRAPH_THRESHOLD) && (
                <div className="graph-focus-banner">
                  <Compass size={13} strokeWidth={1.6} />
                  {hopDepth > 0 ? (
                    <span>
                      {tr(
                        `焦点中心：${centerNodeName}（${hopDepth} 跳邻居 · 隐藏 ${hiddenByEgoCount} 个远端节点 · 双击切换中心）`,
                        `Centered on ${centerNodeName} (${hopDepth}-hop · ${hiddenByEgoCount} hidden · double-click to re-center)`,
                      )}
                    </span>
                  ) : (
                    <span>
                      {tr(
                        `全量 ${scopedClasses.length} 个对象，复杂本体可切换「1 跳焦点」或「对象目录」`,
                        `Showing all ${scopedClasses.length} objects — try 1-Hop Focus or Object Catalog`,
                      )}
                    </span>
                  )}
                </div>
              )}

              {!inspectorOpen && (
                <div className="graph-canvas-hint">
                  {tr("点击任意对象或关系连线，右侧滑出详情抽屉", "Click any object or relation edge to open details")}
                </div>
              )}

              <ReactFlow
                key={layoutKey}
                nodes={nodes}
                edges={edges}
                nodeTypes={livingNodeTypes}
                edgeTypes={livingEdgeTypes}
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
                fitViewOptions={{ padding: 0.22, maxZoom: 1.05 }}
                onPaneClick={handleCloseInspector}
                onNodeClick={(_, n) => handleSelectNode(n.id)}
                onEdgeClick={(_, e) => handleSelectEdge(e.id)}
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

          {!graph.compact && explorerMode === "catalog_table" && (
            <OntologyCatalogView
              classes={scopedClasses}
              metrics={scopedMetrics}
              edges={scopedEdges}
              selectedNodeId={selectedNodeId}
              domainFilter={domainFilter}
              onDomainFilterChange={d=>{setDomainFilter(d);track({domain:d})}}
              onSelectNode={handleSelectNode}
              onOpenFocusGraph={openFocusOnNode}
            />
          )}

          {!graph.compact && explorerMode === "domain_matrix" && (
            <OntologyDomainMatrixView
              classes={scopedClasses}
              edges={scopedEdges}
              selectedNodeId={selectedNodeId}
              onSelectNode={handleSelectNode}
              onOpenFocusGraph={openFocusOnNode}
              onFilterDomainInCatalog={(dom) => {
                setDomainFilter(dom);track({mode:"catalog_table",domain:dom});
                setExplorerMode("catalog_table");
              }}
            />
          )}
        </div>

        {/* Floating Slide-Over Inspector Drawer (Only rendered when user clicks a node or edge) */}
        {graph.compact && inspectorOpen && (
          <aside className="business-inspector">
            <button className="task-link" onClick={handleCloseInspector}>
              {tr("关闭", "Close")} ×
            </button>
            {admin ? (
              <p role="status">{tr("加载详情…", "Loading details…")}</p>
            ) : (
              <>
                <h2>
                  {selectedEdge?.display_name ||
                    selectedClass?.display_name ||
                    selectedMetric?.display_name ||
                    selectedEdge?.label}
                </h2>
                <p>{selectedClass?.description || selectedMetric?.description}</p>
                {selectedClass?.rules.map((rule) => (
                  <details key={rule.name}>
                    <summary>{tr("规则 · ", "Rule · ")}{rule.description || rule.name}</summary>
                    <code>{rule.expression}</code>
                  </details>
                ))}
                {selectedEdge && (
                  <p>
                    {selectedEdge.source_display_name} → {selectedEdge.target_display_name}
                  </p>
                )}
                <RelatedMetrics metrics={relatedMetrics} onSelect={handleSelectNode} />
                {selectedClassRelations.map((r) => (
                  <button key={r.id} className="task-link" onClick={() => handleSelectNode(r.peerId)}>
                    {r.displayTitle} · {r.peerDisplayName}
                  </button>
                ))}
                {selectedMetric && (
                  <button
                    className="btn"
                    onClick={() => onJumpToPlayground(tr("查询指标 ", "Query metric ") + selectedMetric.name)}
                  >
                    {tr("去问答", "Ask")}
                  </button>
                )}
              </>
            )}
          </aside>
        )}
        {!graph.compact && <OntologyInspector
          selectedClass={selectedClass}
          selectedMetric={selectedMetric}
          selectedEdge={selectedEdge}
          classes={graph.classes}
          selectedClassRelations={selectedClassRelations}
          relatedMetrics={relatedMetrics}
          selectedWiki={selectedWiki}
          wikiLoading={wikiLoading}
          wikiEditing={wikiEditing}
          wikiDraft={wikiDraft}
          wikiSaving={wikiSaving}
          pulsing={pulsing}
          expanded={inspectorExpanded}
          onToggleExpanded={() => setInspectorExpanded((v) => !v)}
          onSetWikiEditing={setWikiEditing}
          onSetWikiDraft={setWikiDraft}
          onSaveInlineWiki={() => void handleSaveInlineWiki()}
          onSelectNode={handleSelectNode}
          onSelectEdge={handleSelectEdge}
          onOpenFocusOnNode={openFocusOnNode}
          onPulse={() => void handlePulse()}
          onJumpToPlayground={onJumpToPlayground}
          onClose={handleCloseInspector}
        />}
      </div>
    </div>
  );
}
