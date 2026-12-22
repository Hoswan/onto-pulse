import { useMemo, useState } from "react";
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
import { Lock } from "lucide-react";
import { useI18n } from "../i18n";
import type { ChangesetItem } from "../types";
import { layoutOntologyGraph, type LayoutEdgeSpec, type LayoutNodeSpec } from "../utils/graphLayout";

interface OntoNodeData extends Record<string, unknown> {
  item: ChangesetItem;
  isSelected: boolean;
  isDimmed: boolean;
}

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

function OntologyClassNode({ data }: NodeProps<Node<OntoNodeData>>) {
  const { tr } = useI18n();
  const { item, isSelected, isDimmed } = data;
  const payload = item.payload_json;
  const props = (payload.properties as Array<{ name: string; xsd_type: string }> | undefined) || [];
  const isConflict = item.triage_bucket === "p0_conflict";
  const isApproved = item.decision_status === "approved" || item.decision_status === "amended";
  const isPinned = Boolean(item.decision_dossier?.human_pinned);

  const dotClass = isApproved ? "positive" : isConflict ? "negative" : "warning";
  const displayName = String(payload.display_name || "").trim();
  const className = String(payload.name || "Class");

  return (
    <div
      className={`onto-node ${isSelected ? "selected" : ""}`}
      style={{ opacity: isDimmed ? 0.52 : 1, transition: "opacity 160ms var(--ease-out)" }}
    >
      <FourSideHandles />
      <div className="onto-node-header">
        <div className="onto-node-title-wrap">
          <div className="onto-node-title" title={className}>
            {className}
          </div>
          <div className="onto-node-sub" title={displayName || item.domain_tag}>
            {displayName && displayName !== className ? displayName : item.domain_tag}
          </div>
        </div>
        <div className="onto-node-icons">
          {isPinned && <Lock size={12} strokeWidth={1.5} color="#737373" />}
          <span
            className={`status-dot ${dotClass}`}
            title={
              isApproved
                ? tr("已确认", "Approved")
                : isConflict
                ? tr("存在冲突", "Conflict")
                : tr("待确认", "Pending")
            }
          />
        </div>
      </div>

      <div className="onto-node-body">
        {props.slice(0, 5).map((p) => (
          <div key={p.name} className="onto-prop-row">
            <span className="onto-prop-name">{p.name}</span>
            <span className="onto-prop-type">{p.xsd_type.replace("xsd:", "")}</span>
          </div>
        ))}
        {props.length > 5 && (
          <div className="tabular" style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 4 }}>
            {tr(`其余 ${props.length - 5} 个属性`, `+${props.length - 5} more properties`)}
          </div>
        )}
      </div>
    </div>
  );
}

function MetricProposalNode({ data }: NodeProps<Node<OntoNodeData>>) {
  const { tr } = useI18n();
  const { item, isSelected, isDimmed } = data;
  const payload = item.payload_json;
  const isApproved = item.decision_status === "approved" || item.decision_status === "amended";
  const hasConflict = (item.decision_dossier?.open_questions?.length ?? 0) > 0;
  const dotClass = isApproved ? "positive" : hasConflict ? "negative" : "warning";
  const metricName = String(payload.name || "metric");
  const displayName = String(payload.display_name || metricName);
  const unit = String(payload.unit || "");
  const depClasses = (payload.dependent_classes as string[] | undefined) || [];

  return (
    <div
      className={`onto-node onto-node-metric ${isSelected ? "selected" : ""}`}
      style={{ opacity: isDimmed ? 0.52 : 1, transition: "opacity 160ms var(--ease-out)" }}
    >
      <FourSideHandles />
      <div className="onto-node-header">
        <div className="onto-node-title-wrap">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="tag tag-accent" style={{ height: 18, padding: "0 5px", fontSize: 10.5 }}>
              {tr("指标", "Metric")}
            </span>
            <div className="onto-node-title mono" title={metricName}>
              {metricName}
            </div>
          </div>
          <div className="onto-node-sub" title={displayName}>
            {displayName !== metricName ? displayName : tr(`治理指标 · ${unit || "KPI"}`, `Metric · ${unit || "KPI"}`)}
          </div>
        </div>
        <div className="onto-node-icons">
          <span
            className={`status-dot ${dotClass}`}
            title={
              isApproved
                ? tr("已确认", "Approved")
                : hasConflict
                ? tr("存在口径歧义", "Ambiguous definition")
                : tr("待确认", "Pending")
            }
          />
        </div>
      </div>

      <div className="onto-node-body">
        <div className="onto-prop-row">
          <span className="onto-prop-name">{tr("依赖本体", "Depends on")}</span>
          <span className="onto-prop-type">{depClasses.join(", ") || tr("物理表", "Physical table")}</span>
        </div>
        <div className="onto-prop-row">
          <span className="onto-prop-name">{tr("挖掘来源", "Origin")}</span>
          <span className="onto-prop-type">{unit ? `Agent · ${unit}` : tr("Agent 自动挖掘", "Auto-mined")}</span>
        </div>
      </div>
    </div>
  );
}

const nodeTypes = {
  ontologyClass: OntologyClassNode,
  metricProposal: MetricProposalNode,
};

interface Props {
  items: ChangesetItem[];
  selectedItemId: string | null;
  onSelectItem: (itemId: string) => void;
}

export function OntologyGraphCanvas({ items, selectedItemId, onSelectItem }: Props) {
  const { tr } = useI18n();
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const { nodes, edges, layoutKey } = useMemo(() => {
    const classItems = items.filter((i) => i.entity_kind === "class");
    const metricItems = items.filter((i) => i.entity_kind === "metric");
    const relItems = items.filter((i) => i.entity_kind === "relation");

    const nameToId = new Map<string, string>();
    const nodeSpecs: LayoutNodeSpec[] = [];

    for (const it of classItems) {
      const name = String(it.payload_json.name || it.id);
      nameToId.set(name, it.id);
      const propsCount = Math.min(
        ((it.payload_json.properties as unknown[] | undefined) || []).length,
        5
      );
      nodeSpecs.push({
        id: it.id,
        width: 248,
        height: 82 + Math.max(propsCount, 1) * 24,
      });
    }
    for (const it of metricItems) {
      nodeSpecs.push({
        id: it.id,
        width: 248,
        height: 132,
        isMetric: true,
      });
    }

    const rawEdges: Array<{
      id: string;
      source: string;
      target: string;
      kind: "relation" | "measures";
      label: string;
    }> = [];

    for (const rel of relItems) {
      const srcId = nameToId.get(String(rel.payload_json.source_class_name || ""));
      const dstId = nameToId.get(String(rel.payload_json.target_class_name || ""));
      if (!srcId || !dstId) continue;
      const rawRelName = String(rel.payload_json.name || "linksTo");
      const shortRelName = rawRelName.length > 22 ? `${rawRelName.slice(0, 21)}…` : rawRelName;
      rawEdges.push({
        id: rel.id,
        source: srcId,
        target: dstId,
        kind: "relation",
        label: `${shortRelName} · ${String(rel.payload_json.cardinality || "N:1")}`,
      });
    }

    for (const met of metricItems) {
      const depClasses = (met.payload_json.dependent_classes as string[] | undefined) || [];
      for (const clsName of depClasses) {
        const dstId = nameToId.get(clsName);
        if (!dstId) continue;
        rawEdges.push({
          id: `measures:${met.id}:${dstId}`,
          source: met.id,
          target: dstId,
          kind: "measures",
          label: tr("度量聚合", "measures"),
        });
      }
    }

    const edgeSpecs: LayoutEdgeSpec[] = rawEdges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      kind: e.kind,
    }));

    const { positions, edgeRoutes } = layoutOntologyGraph(nodeSpecs, edgeSpecs);

    const activeFocusId = hoveredId || (nodeSpecs.some((n) => n.id === selectedItemId) ? selectedItemId : null);
    const isDense = rawEdges.length > 6;
    const neighborIds = new Set<string>();
    if (activeFocusId) {
      neighborIds.add(activeFocusId);
      for (const e of rawEdges) {
        if (e.source === activeFocusId) neighborIds.add(e.target);
        if (e.target === activeFocusId) neighborIds.add(e.source);
      }
    }

    const rfNodes: Node<OntoNodeData>[] = [
      ...classItems.map((it) => ({
        id: it.id,
        type: "ontologyClass",
        position: positions.get(it.id) ?? { x: 40, y: 40 },
        data: {
          item: it,
          isSelected: it.id === selectedItemId,
          isDimmed: Boolean(isDense && activeFocusId && !neighborIds.has(it.id)),
        },
      })),
      ...metricItems.map((it) => ({
        id: it.id,
        type: "metricProposal",
        position: positions.get(it.id) ?? { x: 40, y: 40 },
        data: {
          item: it,
          isSelected: it.id === selectedItemId,
          isDimmed: Boolean(isDense && activeFocusId && !neighborIds.has(it.id)),
        },
      })),
    ];

    const rfEdges: Edge[] = rawEdges.map((e) => {
      const route = edgeRoutes.get(e.id);
      const isMeasures = e.kind === "measures";
      const isFocused =
        e.id === selectedItemId ||
        (activeFocusId !== null && (e.source === activeFocusId || e.target === activeFocusId));
      const dimmed = isDense && activeFocusId !== null && !isFocused;
      const showLabel = !isDense || isFocused;
      const strokeColor = isFocused ? "#2563eb" : isMeasures ? "#60a5fa" : dimmed ? "#d4d4d8" : "#a3a3a3";

      return {
        id: e.id,
        type: route?.edgeType ?? "smoothstep",
        source: e.source,
        sourceHandle: route?.sourceHandle ?? "src-right",
        target: e.target,
        targetHandle: route?.targetHandle ?? "tgt-left",
        pathOptions: { borderRadius: 14, offset: 24 },
        zIndex: isFocused ? 30 : isMeasures ? 10 : 8,
        label: showLabel ? e.label : undefined,
        style: {
          stroke: strokeColor,
          strokeWidth: isFocused ? 2 : isMeasures ? 1.4 : 1.4,
          strokeDasharray: isMeasures ? "5 4" : undefined,
          opacity: dimmed ? 0.38 : 1,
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
          stroke: isFocused || isMeasures ? "rgba(37,99,235,0.25)" : "rgba(23,23,23,0.1)",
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

    const key = `${classItems.length}-${metricItems.length}-${rawEdges.length}`;
    return { nodes: rfNodes, edges: rfEdges, layoutKey: key };
  }, [items, selectedItemId, hoveredId, tr]);

  return (
    <div className="canvas-wrapper">
      <ReactFlow
        key={layoutKey}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        minZoom={0.2}
        fitViewOptions={{ padding: 0.25, maxZoom: 0.92 }}
        onNodeClick={(_, node) => onSelectItem(node.id)}
        onEdgeClick={(_, edge) => onSelectItem(edge.id)}
        onNodeMouseEnter={(_, node) => setHoveredId(node.id)}
        onNodeMouseLeave={() => setHoveredId(null)}
      >
        <Background gap={24} size={1} color="var(--border-hairline)" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
