import { useMemo } from "react";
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
import { AlertTriangle, CheckCircle2, Lock } from "lucide-react";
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

  return (
    <div className={`onto-node ${isSelected ? "selected" : ""}`}>
      <Handle type="target" position={Position.Left} style={{ background: "#475569" }} />
      <div className="onto-node-header">
        <div>
          <div className="onto-node-title">{String(payload.name || "Class")}</div>
          <div style={{ fontSize: 11, color: "#64748b" }}>
            {String(payload.display_name || item.domain_tag)}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
          {isConflict && <AlertTriangle size={14} color="#b91c1c" />}
          {isApproved && <CheckCircle2 size={14} color="#047857" />}
          {isPinned && <Lock size={12} color="#1d4ed8" />}
        </div>
      </div>
      <div className="onto-node-body">
        <div style={{ display: "flex", gap: 4, marginBottom: 6, flexWrap: "wrap" }}>
          <span className="badge badge-blue">{item.domain_tag}</span>
          <span
            className={`badge ${
              isApproved ? "badge-approved" : isConflict ? "badge-p0" : "badge-p1"
            }`}
          >
            {item.decision_status}
          </span>
        </div>
        {props.slice(0, 5).map((p) => (
          <div key={p.name} className="onto-prop-row">
            <span>{p.name}</span>
            <span style={{ color: "#64748b" }}>{p.xsd_type.replace("xsd:", "")}</span>
          </div>
        ))}
        {props.length > 5 && (
          <div style={{ fontSize: 11, color: "#64748b", marginTop: 4 }}>
            +{props.length - 5} more properties
          </div>
        )}
      </div>
      <Handle type="source" position={Position.Right} style={{ background: "#475569" }} />
    </div>
  );
}

const nodeTypes = { ontologyClass: OntologyClassNode };

interface Props {
  items: ChangesetItem[];
  selectedItemId: string | null;
  onSelectItem: (itemId: string) => void;
}

export function OntologyGraphCanvas({ items, selectedItemId, onSelectItem }: Props) {
  const { nodes, edges } = useMemo(() => {
    const classItems = items.filter((i) => i.entity_kind === "class");
    const relItems = items.filter((i) => i.entity_kind === "relation");

    const nameToId = new Map<string, string>();
    const rfNodes: Node<OntoNodeData>[] = classItems.map((it, idx) => {
      const name = String(it.payload_json.name || it.id);
      nameToId.set(name, it.id);
      const col = idx % 3;
      const row = Math.floor(idx / 3);
      return {
        id: it.id,
        type: "ontologyClass",
        position: { x: 60 + col * 320, y: 60 + row * 260 },
        data: { item: it, isSelected: it.id === selectedItemId },
      };
    });

    const rfEdges: Edge[] = [];
    for (const rel of relItems) {
      const srcName = String(rel.payload_json.source_class_name || "");
      const dstName = String(rel.payload_json.target_class_name || "");
      const srcId = nameToId.get(srcName);
      const dstId = nameToId.get(dstName);
      if (srcId && dstId) {
        rfEdges.push({
          id: rel.id,
          source: srcId,
          target: dstId,
          label: `${String(rel.payload_json.name || "linksTo")} (${String(
            rel.payload_json.cardinality || "N:1"
          )})`,
          animated: rel.decision_status === "pending",
          style: {
            stroke: rel.id === selectedItemId ? "#1d4ed8" : "#64748b",
            strokeWidth: rel.id === selectedItemId ? 2.5 : 1.5,
          },
          labelStyle: { fontSize: 11, fontWeight: 600, fill: "#334155" },
          markerEnd: { type: MarkerType.ArrowClosed, color: "#64748b" },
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
        onNodeClick={(_, node) => onSelectItem(node.id)}
        onEdgeClick={(_, edge) => onSelectItem(edge.id)}
      >
        <Background gap={20} size={1} color="#e2e8f0" />
        <Controls />
        <MiniMap zoomable pannable style={{ borderRadius: 8 }} />
      </ReactFlow>
    </div>
  );
}
