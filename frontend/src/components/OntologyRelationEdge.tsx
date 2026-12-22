import { memo } from "react";
import {
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
  getSmoothStepPath,
  type EdgeProps,
} from "@xyflow/react";

export interface OntologyRelationEdgeData {
  displayLabel: string;
  rawName: string;
  cardinality: string;
  description?: string;
  isMeasures: boolean;
  isSelected: boolean;
  isFocused: boolean;
  isDimmed: boolean;
  showLabel: boolean;
  edgeStyleKind: "smoothstep" | "default";
  parallelIndex: number;
  parallelCount: number;
  onSelectEdge: (edgeId: string) => void;
  [key: string]: unknown;
}

export const OntologyRelationEdge = memo(function OntologyRelationEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  markerEnd,
  style,
  data,
}: EdgeProps) {
  const edgeData = data as OntologyRelationEdgeData | undefined;
  const parallelIndex = edgeData?.parallelIndex ?? 0;
  const parallelCount = edgeData?.parallelCount ?? 1;
  const isMeasures = edgeData?.isMeasures ?? false;
  const isSelected = edgeData?.isSelected ?? false;
  const isFocused = edgeData?.isFocused ?? false;
  const isDimmed = edgeData?.isDimmed ?? false;
  const showLabel = edgeData?.showLabel ?? true;

  // Offset parallel edges between the same node pair so lines and labels never collide
  const centerOffset = parallelCount > 1 ? (parallelIndex - (parallelCount - 1) / 2) * 32 : 0;
  const isHorizontal = Math.abs(targetX - sourceX) >= Math.abs(targetY - sourceY);

  let edgePath = "";
  let labelX = 0;
  let labelY = 0;

  if (parallelCount > 1) {
    // Use curved bezier paths with distinct curvature for parallel multi-edges
    const curvature = 0.22 + (parallelIndex - (parallelCount - 1) / 2) * 0.22;
    const [path, lx, ly] = getBezierPath({
      sourceX,
      sourceY: isHorizontal ? sourceY + centerOffset * 0.35 : sourceY,
      sourcePosition,
      targetX,
      targetY: isHorizontal ? targetY + centerOffset * 0.35 : targetY,
      targetPosition,
      curvature,
    });
    edgePath = path;
    labelX = isHorizontal ? lx : lx + centerOffset * 0.7;
    labelY = isHorizontal ? ly + centerOffset * 0.75 : ly;
  } else if (edgeData?.edgeStyleKind === "default") {
    const [path, lx, ly] = getBezierPath({
      sourceX,
      sourceY,
      sourcePosition,
      targetX,
      targetY,
      targetPosition,
      curvature: 0.25,
    });
    edgePath = path;
    labelX = lx;
    labelY = ly;
  } else {
    const [path, lx, ly] = getSmoothStepPath({
      sourceX,
      sourceY,
      sourcePosition,
      targetX,
      targetY,
      targetPosition,
      borderRadius: 12,
      offset: 18,
    });
    edgePath = path;
    labelX = lx;
    labelY = ly;
  }

  const displayLabel = edgeData?.displayLabel || "";
  const rawName = edgeData?.rawName || "";
  const cardinality = edgeData?.cardinality || "";
  const tooltipParts = [
    displayLabel && rawName && displayLabel !== rawName
      ? `${displayLabel} (${rawName})`
      : displayLabel || rawName,
    cardinality ? `[${cardinality}]` : "",
    edgeData?.description ? `\n${edgeData.description}` : "",
  ].filter(Boolean);

  return (
    <>
      <BaseEdge
        id={id}
        path={edgePath}
        markerEnd={markerEnd}
        interactionWidth={22}
        style={style}
      />
      {showLabel && displayLabel && (
        <EdgeLabelRenderer>
          <div
            className="nodrag nopan onto-edge-label-wrap"
            style={{
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
              zIndex: isSelected ? 40 : isFocused ? 30 : 12,
              opacity: isDimmed ? 0.3 : 1,
            }}
          >
            <button
              type="button"
              className={`onto-edge-pill ${isMeasures ? "is-measures" : ""} ${
                isSelected ? "is-selected" : ""
              } ${isFocused ? "is-focused" : ""}`}
              title={tooltipParts.join(" ")}
              onClick={(ev) => {
                ev.stopPropagation();
                edgeData?.onSelectEdge(id);
              }}
            >
              <span className="onto-edge-pill-text">{displayLabel}</span>
              {!isMeasures && cardinality && (
                <span className="onto-edge-pill-card mono">{cardinality}</span>
              )}
            </button>
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
});
