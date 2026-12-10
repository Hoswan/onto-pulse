import { useMemo } from "react";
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
import type { ChangesetItem } from "../types";

interface OntoNodeData extends Record<string, unknown> {
  item: ChangesetItem;
  isSelected: boolean;
}

function OntologyClassNode({ data }: NodeProps<Node<OntoNodeData>>) {
  const { item, isSelected } = data;
  const payload = item.payload_json;
  const props = (payload.properties as Array<{ name: string; xsd_type: string }> | undefined) || [];
  const isConflict = item.triage_bucket === "p0_conflict";
  const isApproved = item.decision_status === "approved" || item.decision_status === "amended";
  const isPinned = Boolean(item.decision_dossier?.human_pinned);

  const dotClass = isApproved ? "positive" : isConflict ? "negative" : "warning";
  const displayName = String(payload.display_name || "").trim();
  const className = String(payload.name || "Class");

  return (
    <div className={`onto-node ${isSelected ? "selected" : ""}`}>
      <Handle
        type="target"
        position={Position.Left}
        style={{ width: 7, height: 7, background: "#737373", border: "1.5px solid #ffffff" }}
      />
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
            title={isApproved ? "已确认" : isConflict ? "存在冲突" : "待确认"}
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
          <div
            className="tabular"
            style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 4 }}
          >
            其余 {props.length - 5} 个属性
          </div>
        )}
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

function MetricProposalNode({ data }: NodeProps<Node<OntoNodeData>>) {
  const { item, isSelected } = data;
  const payload = item.payload_json;
  const isApproved = item.decision_status === "approved" || item.decision_status === "amended";
  const hasConflict = (item.decision_dossier?.open_questions?.length ?? 0) > 0;
  const dotClass = isApproved ? "positive" : hasConflict ? "negative" : "warning";
  const metricName = String(payload.name || "metric");
  const displayName = String(payload.display_name || metricName);
  const unit = String(payload.unit || "");
  const depClasses = (payload.dependent_classes as string[] | undefined) || [];

  return (
    <div className={`onto-node onto-node-metric ${isSelected ? "selected" : ""}`}>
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
              指标
            </span>
            <div className="onto-node-title mono" title={metricName}>
              {metricName}
            </div>
          </div>
          <div className="onto-node-sub" title={displayName}>
            {displayName !== metricName ? displayName : `Tier 1 · ${unit || "KPI"}`}
          </div>
        </div>
        <div className="onto-node-icons">
          <span
            className={`status-dot ${dotClass}`}
            title={isApproved ? "已确认" : hasConflict ? "存在口径歧义" : "待确认"}
          />
        </div>
      </div>

      <div className="onto-node-body">
        <div className="onto-prop-row">
          <span className="onto-prop-name">依赖本体</span>
          <span className="onto-prop-type">{depClasses.join(", ") || "物理表"}</span>
        </div>
        <div className="onto-prop-row">
          <span className="onto-prop-name">挖掘来源</span>
          <span className="onto-prop-type">{unit ? `Agent · ${unit}` : "Agent 自动挖掘"}</span>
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
  const { nodes, edges } = useMemo(() => {
    const classItems = items.filter((i) => i.entity_kind === "class");
    const metricItems = items.filter((i) => i.entity_kind === "metric");
    const relItems = items.filter((i) => i.entity_kind === "relation");

    const cols = classItems.length <= 3 ? Math.max(classItems.length, 1) : 3;
    const nameToId = new Map<string, string>();
    const rfNodes: Node<OntoNodeData>[] = classItems.map((it, idx) => {
      const name = String(it.payload_json.name || it.id);
      nameToId.set(name, it.id);
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      return {
        id: it.id,
        type: "ontologyClass",
        position: { x: 40 + col * 380, y: 36 + row * 300 },
        data: { item: it, isSelected: it.id === selectedItemId },
      };
    });

    const classRows = Math.max(1, Math.ceil(classItems.length / cols));
    metricItems.forEach((it, idx) => {
      rfNodes.push({
        id: it.id,
        type: "metricProposal",
        position: { x: 80 + idx * 380, y: 96 + classRows * 300 },
        data: { item: it, isSelected: it.id === selectedItemId },
      });
    });

    const rfEdges: Edge[] = [];
    for (const rel of relItems) {
      const srcName = String(rel.payload_json.source_class_name || "");
      const dstName = String(rel.payload_json.target_class_name || "");
      const srcId = nameToId.get(srcName);
      const dstId = nameToId.get(dstName);
      if (srcId && dstId) {
        const isSel = rel.id === selectedItemId;
        const rawRelName = String(rel.payload_json.name || "linksTo");
        const shortRelName =
          rawRelName.length > 18 ? `${rawRelName.slice(0, 17)}…` : rawRelName;
        rfEdges.push({
          id: rel.id,
          source: srcId,
          target: dstId,
          zIndex: 10,
          label: `${shortRelName} · ${String(rel.payload_json.cardinality || "N:1")}`,
          animated: false,
          style: {
            stroke: isSel ? "#2563eb" : "#a3a3a3",
            strokeWidth: isSel ? 2 : 1.5,
          },
          labelStyle: {
            fontSize: 11,
            fontWeight: 500,
            fill: isSel ? "#2563eb" : "#525252",
            fontFamily: "var(--font-mono)",
          },
          labelBgStyle: {
            fill: "#ffffff",
            fillOpacity: 0.96,
            stroke: "rgba(23,23,23,0.08)",
            strokeWidth: 1,
          },
          labelBgPadding: [8, 4],
          labelBgBorderRadius: 6,
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color: isSel ? "#2563eb" : "#a3a3a3",
            width: 16,
            height: 16,
          },
        });
      }
    }

    for (const met of metricItems) {
      const depClasses = (met.payload_json.dependent_classes as string[] | undefined) || [];
      for (const clsName of depClasses) {
        const dstId = nameToId.get(clsName);
        if (!dstId) continue;
        const isSel = met.id === selectedItemId;
        rfEdges.push({
          id: `measures:${met.id}:${dstId}`,
          type: "smoothstep",
          source: met.id,
          sourceHandle: "top",
          target: dstId,
          targetHandle: "bottom",
          zIndex: 8,
          label: "度量聚合",
          style: {
            stroke: "#2563eb",
            strokeWidth: isSel ? 2 : 1.3,
            strokeDasharray: "5 4",
          },
          labelStyle: {
            fontSize: 10.5,
            fontWeight: 500,
            fill: "#2563eb",
            fontFamily: "var(--font-sans)",
          },
          labelBgStyle: {
            fill: "#ffffff",
            fillOpacity: 0.96,
            stroke: "rgba(37,99,235,0.22)",
            strokeWidth: 1,
          },
          labelBgPadding: [6, 3],
          labelBgBorderRadius: 6,
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color: "#2563eb",
            width: 14,
            height: 14,
          },
        });
      }
    }

    return { nodes: rfNodes, edges: rfEdges };
  }, [items, selectedItemId]);

  return (
    <div className="canvas-wrapper">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.28, maxZoom: 1.05 }}
        onNodeClick={(_, node) => onSelectItem(node.id)}
        onEdgeClick={(_, edge) => onSelectItem(edge.id)}
      >
        <Background gap={24} size={1} color="rgba(23, 23, 23, 0.09)" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
