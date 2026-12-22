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
  BookOpen,
  Boxes,
  Clock,
  Database,
  GitPullRequest,
  Lock,
  RefreshCw,
  Search,
  ShieldAlert,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type {
  EvolutionEvent,
  KnowledgeDocDetail,
  LivingClassNode,
  LivingGraphResponse,
  LivingMetricNode,
} from "../types";
import { layoutOntologyGraph, type LayoutEdgeSpec, type LayoutNodeSpec } from "../utils/graphLayout";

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

const HANDLE_STYLE = {
  width: 6,
  height: 6,
  background: "#a3a3a3",
  border: "1.5px solid #ffffff",
  opacity: 0.55,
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
  isDimmed: boolean;
}

interface LivingMetricFlowData extends Record<string, unknown> {
  node: LivingMetricNode;
  isSelected: boolean;
  isDimmed: boolean;
}

function LivingClassFlowNode({ data }: NodeProps<Node<LivingClassFlowData>>) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const { node, isSelected, isDimmed } = data;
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
      style={{ opacity: isDimmed ? 0.45 : 1, transition: "opacity 160ms var(--ease-out)" }}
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
          {node.human_pinned && <Lock size={12} strokeWidth={1.5} color="#737373" />}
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
        <span>·</span>
        <span>{tr(`引用 ${node.usage_hits}`, `${node.usage_hits} hits`)}</span>
      </div>
    </div>
  );
}

function LivingMetricFlowNode({ data }: NodeProps<Node<LivingMetricFlowData>>) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const { node, isSelected, isDimmed } = data;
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
      style={{ opacity: isDimmed ? 0.45 : 1, transition: "opacity 160ms var(--ease-out)" }}
    >
      <FourSideHandles />
      <div className="onto-node-header">
        <div className="onto-node-title-wrap">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="tag tag-accent" style={{ height: 18, padding: "0 5px", fontSize: 10.5 }}>
              {tr("指标", "Metric")}
            </span>
            <span className="living-source-pill">
              {node.mined_by === "agent" ? tr("自动挖掘", "Auto-mined") : tr("手动补充", "Manual")}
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
            {tr("点击“实时数据核验”查看当前值", 'Click "Verify Live Data" to compute')}
          </div>
        )}
        {node.latency_ms !== null && (
          <div className="tabular" style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
            {tr(`直连计算 · ${node.latency_ms} ms`, `Live query · ${node.latency_ms} ms`)}
          </div>
        )}
      </div>

      <div className="living-node-footer tabular">
        <span>{tr(`聚合 ${node.dependent_classes.length} 本体`, `${node.dependent_classes.length} objects`)}</span>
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

interface Props {
  namespaceSlug: string;
  onJumpToReview: (changesetId?: string | null) => void;
  onJumpToSources: () => void;
  onJumpToMining: () => void;
  onJumpToPlayground: () => void;
  onBanner: (msg: string) => void;
}

export function LivingGraphView({
  namespaceSlug,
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
  // Keep measured sizes when a refresh or hover recreates the controlled nodes.
  // React Flow otherwise hides unchanged nodes waiting for a resize that may never fire.
  const [measured, setMeasured] = useState(() => new Map<string, Node["measured"]>());
  const [graph, setGraph] = useState<LivingGraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [showBuiltin, setShowBuiltin] = useState(false);
  const [pulsing, setPulsing] = useState(false);
  const [filter, setFilter] = useState<GraphFilter>("all");
  const [ontologyScope, setOntologyScope] = useState<string>("__default__");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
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

  const loadGraph = useCallback(async (signal?: AbortSignal) => {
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
      if (!signal?.aborted) onBanner(tr(`图谱加载失败：${String(e)}`, `Failed to load ontology graph: ${String(e)}`));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [namespaceSlug, onBanner, pickDefaultOntologySlug, tr]);

  useEffect(() => {
    const controller = new AbortController();
    setOntologyScope("__default__");
    setMeasured(new Map());
    void loadGraph(controller.signal);
    return () => controller.abort();
  }, [loadGraph]);

  const handlePulse = async () => {
    if (!namespaceSlug) return;
    setPulsing(true);
    try {
      const data = await api.pulseLivingGraph(namespaceSlug);
      setGraph(data);
      onBanner(
        tr(
          `实时数据核验完成：已直连刷新 ${data.metrics.length} 项治理指标与 ${data.classes.length} 个本体类的实时统计。`,
          `Live verification complete: refreshed ${data.metrics.length} governed metrics and ${data.classes.length} objects.`,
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

  const { nodes, edges, layoutKey } = useMemo(() => {
    if (!graph) return { nodes: [] as Node[], edges: [] as Edge[], layoutKey: "empty" };

    const scopedClasses = graph.classes.filter((c) => {
      if (activeScopeSlug !== "__all__" && c.ontology_slug && c.ontology_slug !== activeScopeSlug) {
        return false;
      }
      if (filter === "drifted") return c.drift_status !== "healthy";
      return true;
    });

    const scopedClassIds = new Set(scopedClasses.map((c) => c.id));
    const scopedMetrics = graph.metrics.filter((m) => {
      if (filter === "classes") return false;
      if (filter === "drifted") return m.drift_status !== "healthy";
      if (activeScopeSlug !== "__all__" && m.dependent_class_ids.length > 0) {
        return m.dependent_class_ids.some((cid) => scopedClassIds.has(cid));
      }
      return true;
    });

    const visibleIdSet = new Set<string>([
      ...scopedClasses.map((c) => c.id),
      ...scopedMetrics.map((m) => m.id),
    ]);

    const visibleEdges = graph.edges.filter(
      (e) => visibleIdSet.has(e.source) && visibleIdSet.has(e.target)
    );

    const nodeSpecs: LayoutNodeSpec[] = [
      ...scopedClasses.map((cls) => ({
        id: cls.id,
        width: 264,
        height: 118 + Math.min(cls.properties.length, 4) * 24 + (cls.source_kinds.length > 0 ? 28 : 0),
      })),
      ...scopedMetrics.map((met) => ({
        id: met.id,
        width: 248,
        height: 162,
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
    const isDense = visibleEdges.length > 6;
    const neighborIds = new Set<string>();
    if (focusId) {
      neighborIds.add(focusId);
      for (const e of visibleEdges) {
        if (e.source === focusId) neighborIds.add(e.target);
        if (e.target === focusId) neighborIds.add(e.source);
      }
    }

    const rfNodes: Node[] = [
      ...scopedClasses.map((cls) => ({
        id: cls.id,
        type: "livingClass",
        measured: measured.get(cls.id) ?? {},
        position: positions.get(cls.id) ?? { x: 40, y: 40 },
        data: {
          node: cls,
          isSelected: cls.id === selectedNodeId,
          isDimmed: Boolean(isDense && focusId && !neighborIds.has(cls.id)),
        },
      })),
      ...scopedMetrics.map((met) => ({
        id: met.id,
        type: "livingMetric",
        measured: measured.get(met.id) ?? {},
        position: positions.get(met.id) ?? { x: 40, y: 40 },
        data: {
          node: met,
          isSelected: met.id === selectedNodeId,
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
      const shortLabel =
        isMeasures
          ? e.label
          : `${e.label.length > 22 ? `${e.label.slice(0, 21)}…` : e.label} · ${e.cardinality}`;
      const strokeColor = isFocused
        ? "#2563eb"
        : isMeasures
        ? "#60a5fa"
        : dimmed
        ? "#d4d4d8"
        : "#a3a3a3";

      return {
        id: e.id,
        type: route?.edgeType ?? "smoothstep",
        source: e.source,
        sourceHandle: route?.sourceHandle ?? "src-right",
        target: e.target,
        targetHandle: route?.targetHandle ?? "tgt-left",
        pathOptions: { borderRadius: 14, offset: 24 },
        zIndex: isFocused ? 30 : isMeasures ? 10 : 8,
        label: showLabel ? shortLabel : undefined,
        style: {
          stroke: strokeColor,
          strokeWidth: isFocused ? 2 : 1.4,
          strokeDasharray: isMeasures ? "5 4" : undefined,
          opacity: dimmed ? 0.35 : 1,
        },
        labelStyle: {
          fontSize: 11,
          fontWeight: 500,
          fill: isFocused || isMeasures ? "#2563eb" : "#525252",
          fontFamily: isMeasures ? "var(--font-sans)" : "var(--font-mono)",
        },
        labelBgStyle: {
          fill: "#ffffff",
          fillOpacity: 0.96,
          stroke: isFocused || isMeasures ? "rgba(37,99,235,0.24)" : "rgba(23,23,23,0.1)",
          strokeWidth: 1,
        },
        labelBgPadding: [8, 4],
        labelBgBorderRadius: 6,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: strokeColor,
          width: 15,
          height: 15,
        },
      };
    });

    const key = `${portrait}-${namespaceSlug}-${activeScopeSlug}-${filter}-${scopedClasses.length}-${scopedMetrics.length}-${visibleEdges.length}`;
    return { nodes: rfNodes, edges: rfEdges, layoutKey: key };
  }, [graph, activeScopeSlug, filter, selectedNodeId, hoveredNodeId, namespaceSlug, portrait, measured]);

  const selectedClass = useMemo(
    () => graph?.classes.find((c) => c.id === selectedNodeId) || null,
    [graph, selectedNodeId]
  );
  const selectedMetric = useMemo(
    () => graph?.metrics.find((m) => m.id === selectedNodeId) || null,
    [graph, selectedNodeId]
  );

  const [selectedWiki, setSelectedWiki] = useState<KnowledgeDocDetail | null>(null);
  const [wikiLoading, setWikiLoading] = useState(false);
  const [wikiEditing, setWikiEditing] = useState(false);
  const [wikiDraft, setWikiDraft] = useState("");
  const [wikiSaving, setWikiSaving] = useState(false);

  const wikiTargetKind = selectedClass ? "object" : selectedMetric ? "metric" : null;
  const wikiTargetName = selectedClass ? selectedClass.name : selectedMetric ? selectedMetric.name : null;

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
          summary: tr(`${wikiTargetName} 人工维护概念说明`, `Manually maintained Concept Wiki for ${wikiTargetName}`),
          content_markdown: wikiDraft,
          bindings: [{ target_kind: wikiTargetKind, target_name: wikiTargetName, binding_role: "primary_wiki" }],
          human_pinned: true,
        });
        setSelectedWiki(res.doc);
      }
      setWikiEditing(false);
      onBanner?.(tr(`已保存并锁定「${wikiTargetName}」概念 Wiki`, `Saved and pinned Concept Wiki for "${wikiTargetName}"`));
    } catch (err) {
      onBanner?.(err instanceof Error ? err.message : tr("保存 Wiki 失败", "Failed to save Wiki"));
    } finally {
      setWikiSaving(false);
    }
  };

  if (loading && !graph) {
    return (
      <div className="empty-state">
        <RefreshCw size={22} strokeWidth={1.5} color="var(--ink-muted)" />
        <p style={{ margin: 0, color: "var(--ink-secondary)" }}>{tr("正在加载本体图谱与血缘拓扑…", "Loading ontology graph and lineage…")}</p>
      </div>
    );
  }

  const isEmpty = !graph || (graph.classes.length === 0 && graph.metrics.length === 0);

  const builtinOnly = graph && !graph.metrics.length && graph.ontologies.length > 0 &&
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
                "已有待确认的变更。核对分歧、试算并发布后，这里会展示业务对象、关系和指标。",
                "Pending changesets are awaiting review. Resolve conflicts, preview, and publish to populate objects, relations, operators, and metrics here.",
              )
            : tr(
                "在「本体挖掘」中接入数据、核对并发布候选方案后，这里会展示业务对象、关系和指标。",
                "Connect sources and publish a mined ontology in Mining to view your objects, relations, operators, and metrics here.",
              )}
        </p>
        <div className="action-buttons">
          <button className="btn btn-primary" onClick={onJumpToMining}>
            <GitPullRequest size={15} strokeWidth={1.5} /> {tr("前往本体挖掘", "Go to Mining")}
          </button>
          {builtinOnly ? (
            <button className="btn" onClick={() => setShowBuiltin(true)}>{tr("浏览内置本体", "View Built-in Ontologies")}</button>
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

  return (
    <div className="living-workspace">
      {/* Top Telemetry Strip */}
      <div className="living-top-strip">
        <div className="living-stat-grid">
          <div className="living-stat-card">
            <div className="living-stat-label">
              <Boxes size={14} strokeWidth={1.5} /> {tr("已发布本体类", "Published Objects")}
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
              <BarChart3 size={14} strokeWidth={1.5} /> {tr("治理指标", "Governed Metrics")}
            </div>
            <div className="living-stat-val tabular">
              {stats.published_metrics}
              <span className="living-stat-meta">{tr(`${stats.lineage_edges} 条血缘关系`, `${stats.lineage_edges} lineage edges`)}</span>
            </div>
          </div>

          <div className="living-stat-card">
            <div className="living-stat-label">
              <Activity size={14} strokeWidth={1.5} /> {tr("下游 Agent 调用", "Agent Calls")}
            </div>
            <div className="living-stat-val tabular">
              {stats.total_agent_hits}
              <span className="living-stat-meta">{tr(`${stats.active_auto_sync_sources} 个自动巡检源`, `${stats.active_auto_sync_sources} auto-sync sources`)}</span>
            </div>
          </div>

          <button
            className={`living-stat-card living-stat-btn ${hasAttention ? "is-attention" : ""}`}
            onClick={() => onJumpToReview(graph.drift_summary.pending_changeset_id)}
            title={tr("点击前往本体挖掘处理待审提案", "Open Review Workbench for pending proposals")}
          >
            <div className="living-stat-label">
              <AlertTriangle size={14} strokeWidth={1.5} /> {tr("变更与漂移状态", "Drift & Proposals")}
            </div>
            <div className="living-stat-val tabular">
              {hasAttention ? (
                <>
                  <span>{attentionText}</span>
                  <span className="living-stat-meta" style={{ color: "var(--accent)" }}>
                    {tr("去评审", "Review")} <ArrowRight size={12} strokeWidth={1.5} style={{ verticalAlign: "-2px" }} />
                  </span>
                </>
              ) : (
                <>
                  <span style={{ color: "var(--sem-positive)" }}>{tr("全部正常", "Healthy")}</span>
                  <span className="living-stat-meta">{tr("直连只读", "Live read-only")}</span>
                </>
              )}
            </div>
          </button>
        </div>

        <div className="living-controls-row">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div className="segmented-control" role="tablist" aria-label={tr("图谱过滤", "Graph filter")}>
              {(
                [
                  ["all", tr("全部", "All")],
                  ["classes", tr("仅本体类", "Objects")],
                  ["metrics", tr("含衍生指标", "Metrics")],
                  ["drifted", tr("漂移告警", "Drifted")],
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

            {graph.ontologies.length > 1 && (
              <select
                className="ns-select"
                style={{ width: "auto", minWidth: 168, height: 32 }}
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
                  {tr(`全部本体 (${graph.ontologies.length})`, `All ontologies (${graph.ontologies.length})`)}
                </option>
              </select>
            )}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {graph.pulsed_at && (
              <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                {tr(`核验于 ${formatShortTime(graph.pulsed_at, lang)}`, `Verified ${formatShortTime(graph.pulsed_at, lang)}`)}
              </span>
            )}
            <button
              className="btn btn-sm"
              disabled={loading || pulsing}
              onClick={() => void loadGraph()}
              title={tr("刷新图谱元数据", "Refresh graph metadata")}
            >
              <RefreshCw size={14} strokeWidth={1.5} /> {tr("刷新", "Refresh")}
            </button>
            <button
              className="btn btn-primary btn-sm"
              disabled={pulsing}
              onClick={() => void handlePulse()}
            >
              <Activity size={14} strokeWidth={1.5} />
              {pulsing ? tr("实时核验中…", "Verifying…") : tr("实时数据核验", "Verify Live Data")}
            </button>
          </div>
        </div>
      </div>

      {/* Main Split: Ontology Graph Canvas + Right Inspector */}
      <div className="living-main-split">
        <div className="living-canvas-pane">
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
            minZoom={0.12}
            fitViewOptions={{ padding: 0.12, maxZoom: 0.96 }}
            onNodeClick={(_, n) => setSelectedNodeId(n.id)}
            onNodeMouseEnter={(_, n) => setHoveredNodeId(n.id)}
            onNodeMouseLeave={() => setHoveredNodeId(null)}
          >
            <Background gap={24} size={1} color="rgba(23, 23, 23, 0.08)" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>

        {/* Right Inspector Drawer */}
        <aside className="living-inspector">
          {selectedMetric ? (
            <div className="inspector-scroll">
              <div className="inspector-head">
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <span className="tag tag-accent">{tr("治理指标", "Governed Metric")}</span>
                  <span className="tag">
                    {selectedMetric.mined_by === "agent" ? tr("Agent 自动挖掘", "Auto-mined") : tr("手动补充", "Manual")}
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
                    {tr("当前实时值（直连只读计算）", "Live value (direct read-only query)")}
                  </span>
                  <button
                    className="btn btn-ghost btn-sm"
                    style={{ height: 24, padding: "0 6px" }}
                    disabled={pulsing}
                    onClick={() => void handlePulse()}
                  >
                    <RefreshCw size={12} strokeWidth={1.5} /> {tr("刷新", "Refresh")}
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
                <p className="inspector-desc">
                  {selectedMetric.description || tr("已发布的治理指标口径。", "Published governed metric definition.")}
                </p>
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
                <div className="inspector-sec-label">{tr("依赖本体类（血缘关系）", "Dependent Objects (Lineage)")}</div>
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
                  <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                    {tr("基于底层物理表聚合", "Aggregated directly from physical tables")}
                  </div>
                )}
              </div>

              <div className="inspector-section">
                <div className="inspector-sec-label">
                  {tr("只读 SQL 表达式（已通过只读校验）", "Read-Only SQL Expression (Verified)")}
                </div>
                <pre className="code-block" style={{ fontSize: 11.5, whiteSpace: "pre-wrap" }}>
                  {selectedMetric.sql_expression}
                </pre>
              </div>

              {selectedMetric.groundings.length > 0 && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">{tr("来源与物理映射", "Physical Grounding")}</div>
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
                    {selectedWiki?.is_stale && (
                      <span className="tag" style={{ fontSize: 10.5, color: "#b45309" }}>{tr("待复核", "Stale")}</span>
                    )}
                  </div>
                  <button
                    className="btn btn-ghost"
                    style={{ fontSize: 11.5, padding: "2px 8px", height: 24 }}
                    onClick={() => {
                      if (!wikiEditing) {
                        setWikiDraft(
                          selectedWiki?.content_markdown ||
                            tr(
                              `# ${selectedMetric.name} 指标口径说明\n\n${selectedMetric.description || ""}\n`,
                              `# ${selectedMetric.name} Metric Wiki\n\n${selectedMetric.description || ""}\n`,
                            ),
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
                      className="btn btn-primary"
                      disabled={wikiSaving}
                      onClick={() => void handleSaveInlineWiki()}
                    >
                      {tr("保存并人工锁定", "Save & Pin")}
                    </button>
                  </div>
                ) : wikiLoading ? (
                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{tr("正在加载概念 Wiki…", "Loading Concept Wiki…")}</div>
                ) : selectedWiki ? (
                  <pre
                    className="code-block"
                    style={{
                      fontSize: 12,
                      whiteSpace: "pre-wrap",
                      fontFamily: "var(--font-sans)",
                      lineHeight: 1.55,
                      maxHeight: 220,
                      overflowY: "auto",
                    }}
                  >
                    {selectedWiki.content_markdown}
                  </pre>
                ) : (
                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    {tr(
                      "暂无概念 Wiki，点击右上角「补充 Wiki」或重新触发挖掘即可自动生成。",
                      'No Concept Wiki yet. Click "Add Wiki" or run Mining to synthesize one automatically.',
                    )}
                  </div>
                )}
              </div>

              <div className="inspector-footer">
                <button className="btn btn-primary" style={{ width: "100%" }} onClick={onJumpToPlayground}>
                  <Search size={14} strokeWidth={1.5} /> {tr("在检索验证中测试此指标", "Test Metric in Query Lab")}
                </button>
              </div>
            </div>
          ) : selectedClass ? (
            <div className="inspector-scroll">
              <div className="inspector-head">
                <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <span className="tag">{tr("本体类", "Object")} · {selectedClass.domain_tag}</span>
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
                  <span className="inspector-mini-k">{tr("当前记录数", "Records")}</span>
                  <strong className="inspector-mini-v">
                    {selectedClass.row_count !== null
                      ? selectedClass.row_count.toLocaleString(locale)
                      : tr("联邦", "Federated")}
                  </strong>
                </div>
                <div>
                  <span className="inspector-mini-k">{tr("Agent 引用", "Agent Hits")}</span>
                  <strong className="inspector-mini-v">{tr(`${selectedClass.usage_hits} 次`, `${selectedClass.usage_hits}`)}</strong>
                </div>
                <div>
                  <span className="inspector-mini-k">{tr("自动巡检", "Auto-Sync")}</span>
                  <strong className="inspector-mini-v">
                    {selectedClass.auto_sync_interval_minutes
                      ? tr(`${selectedClass.auto_sync_interval_minutes} 分钟`, `${selectedClass.auto_sync_interval_minutes} min`)
                      : tr("按需", "On-demand")}
                  </strong>
                </div>
              </div>

              {selectedClass.description && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">{tr("业务定义", "Business Definition")}</div>
                  <p className="inspector-desc">{selectedClass.description}</p>
                </div>
              )}

              {/* Concept Wiki (Human + Agent Readable Full Reference) */}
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
                    {selectedWiki?.human_pinned && <span className="tag" style={{ fontSize: 10.5 }}>{tr("已锁定", "Pinned")}</span>}
                    {selectedWiki?.is_stale && (
                      <span className="tag" style={{ fontSize: 10.5, color: "#b45309" }}>{tr("待复核", "Stale")}</span>
                    )}
                  </div>
                  <button
                    className="btn btn-ghost"
                    style={{ fontSize: 11.5, padding: "2px 8px", height: 24 }}
                    onClick={() => {
                      if (!wikiEditing) {
                        setWikiDraft(
                          selectedWiki?.content_markdown ||
                            tr(
                              `# ${selectedClass.display_name || selectedClass.name} 概念说明\n\n${selectedClass.description || ""}\n`,
                              `# ${selectedClass.display_name || selectedClass.name} Concept Wiki\n\n${selectedClass.description || ""}\n`,
                            ),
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
                      className="btn btn-primary"
                      disabled={wikiSaving}
                      onClick={() => void handleSaveInlineWiki()}
                    >
                      {tr("保存并人工锁定", "Save & Pin")}
                    </button>
                  </div>
                ) : wikiLoading ? (
                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{tr("正在加载概念 Wiki…", "Loading Concept Wiki…")}</div>
                ) : selectedWiki ? (
                  <pre
                    className="code-block"
                    style={{
                      fontSize: 12,
                      whiteSpace: "pre-wrap",
                      fontFamily: "var(--font-sans)",
                      lineHeight: 1.55,
                      maxHeight: 240,
                      overflowY: "auto",
                    }}
                  >
                    {selectedWiki.content_markdown}
                  </pre>
                ) : (
                  <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    {tr(
                      "暂无概念 Wiki，点击右上角「补充 Wiki」或重新触发挖掘即可自动生成。",
                      'No Concept Wiki yet. Click "Add Wiki" or run Mining to synthesize one automatically.',
                    )}
                  </div>
                )}
              </div>

              {/* Impact Analysis: Downstream Governed Metrics */}
              <div className="inspector-section">
                <div className="inspector-sec-label">
                  {tr(
                    `下游受影响指标（影响面 · ${selectedClass.dependent_metrics.length}）`,
                    `Downstream Metrics (${selectedClass.dependent_metrics.length})`,
                  )}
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
                            ? `${formatMetricValue(dm.live_value, locale)} ${dm.unit}`.trim()
                            : dm.unit || tr("查看", "View")}
                        </span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                    {tr("当前无下游聚合指标依赖此本体类。", "No downstream governed metrics depend on this object.")}
                  </div>
                )}
              </div>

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
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                            width: "100%",
                            justifyContent: "space-between",
                          }}
                        >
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
                            {tr("必填参数：", "Required inputs: ")}
                            {op.required_inputs.join(", ")}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Attributes */}
              <div className="inspector-section">
                <div className="inspector-sec-label">
                  {tr(`属性定义（${selectedClass.properties.length}）`, `Properties (${selectedClass.properties.length})`)}
                </div>
                <div style={{ display: "grid", gap: 6 }}>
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
                  <div className="inspector-sec-label">{tr("物理数据源映射", "Physical Data Groundings")}</div>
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
                  <Search size={14} strokeWidth={1.5} /> {tr("在检索验证中测试此本体", "Test Object in Query Lab")}
                </button>
              </div>
            </div>
          ) : (
            <div style={{ padding: 24, color: "var(--ink-muted)", fontSize: 13 }}>
              {tr(
                "点击画布中的任意本体类或指标节点查看血缘关系、实时数据与影响面分析。",
                "Click any object or metric node on the canvas to inspect lineage, live values, operators, and its Concept Wiki.",
              )}
            </div>
          )}
        </aside>
      </div>

      {/* Bottom Compact Evolution Timeline */}
      <div className="living-timeline-bar">
        <div className="timeline-label">
          <Clock size={14} strokeWidth={1.5} />
          <span>{tr("变更动态", "Activity")}</span>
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
