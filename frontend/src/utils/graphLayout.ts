import dagre from "@dagrejs/dagre";

export interface LayoutNodeSpec {
  id: string;
  width: number;
  height: number;
  isMetric?: boolean;
}

export interface LayoutEdgeSpec {
  id: string;
  source: string;
  target: string;
  kind: "relation" | "measures";
}

export interface RoutedEdgeSpec {
  sourceHandle: "src-left" | "src-right" | "src-top" | "src-bottom";
  targetHandle: "tgt-left" | "tgt-right" | "tgt-top" | "tgt-bottom";
  edgeType: "smoothstep" | "default";
}

export interface GraphLayoutResult {
  positions: Map<string, { x: number; y: number }>;
  edgeRoutes: Map<string, RoutedEdgeSpec>;
}

interface Box {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  cx: number;
  cy: number;
}

function horizontalCorridorBlocked(src: Box, dst: Box, allBoxes: Box[]): boolean {
  const minX = Math.min(src.x + src.w, dst.x + dst.w);
  const maxX = Math.max(src.x, dst.x);
  if (maxX - minX < 20) return false;
  const minY = Math.min(src.cy, dst.cy) - 40;
  const maxY = Math.max(src.cy, dst.cy) + 40;
  for (const b of allBoxes) {
    if (b.id === src.id || b.id === dst.id) continue;
    const overlapX = b.x < maxX - 8 && b.x + b.w > minX + 8;
    const overlapY = b.y < maxY && b.y + b.h > minY;
    if (overlapX && overlapY) return true;
  }
  return false;
}

function verticalCorridorBlocked(src: Box, dst: Box, allBoxes: Box[]): boolean {
  const minY = Math.min(src.y + src.h, dst.y + dst.h);
  const maxY = Math.max(src.y, dst.y);
  if (maxY - minY < 20) return false;
  const minX = Math.min(src.cx, dst.cx) - 40;
  const maxX = Math.max(src.cx, dst.cx) + 40;
  for (const b of allBoxes) {
    if (b.id === src.id || b.id === dst.id) continue;
    const overlapX = b.x < maxX && b.x + b.w > minX;
    const overlapY = b.y < maxY - 8 && b.y + b.h > minY + 8;
    if (overlapX && overlapY) return true;
  }
  return false;
}

/**
 * Compute a topological LR Dagre layout for ontology classes + metrics and
 * pick occlusion-free directional handles for every edge.
 */
export function layoutOntologyGraph(
  nodeSpecs: LayoutNodeSpec[],
  edgeSpecs: LayoutEdgeSpec[],
  direction: "LR" | "TB" = "LR"
): GraphLayoutResult {
  const positions = new Map<string, { x: number; y: number }>();
  const edgeRoutes = new Map<string, RoutedEdgeSpec>();

  if (nodeSpecs.length === 0) {
    return { positions, edgeRoutes };
  }

  const nodeById = new Map(nodeSpecs.map((n) => [n.id, n]));
  const connectedIds = new Set<string>();
  const validEdges = edgeSpecs.filter((e) => {
    if (!nodeById.has(e.source) || !nodeById.has(e.target)) return false;
    if (e.source === e.target) {
      // Self-loop edge: route cleanly around the top-right corner outside the node card
      edgeRoutes.set(e.id, {
        sourceHandle: "src-top",
        targetHandle: "tgt-right",
        edgeType: "smoothstep",
      });
      return false;
    }
    connectedIds.add(e.source);
    connectedIds.add(e.target);
    return true;
  });

  const connectedNodes = nodeSpecs.filter((n) => connectedIds.has(n.id));
  const isolatedNodes = nodeSpecs.filter((n) => !connectedIds.has(n.id));

  let maxConnectedBottom = 0;

  if (connectedNodes.length > 0) {
    const g = new dagre.graphlib.Graph({ multigraph: true });
    const isCompact = connectedNodes.length <= 6;
    const isSmall = connectedNodes.length <= 10;
    g.setGraph({
      rankdir: direction,
      ranker: "network-simplex",
      nodesep: isCompact ? 58 : isSmall ? 64 : 74,
      ranksep: direction === "TB" ? 88 : isCompact ? 168 : isSmall ? 186 : 210,
      edgesep: 34,
      marginx: 28,
      marginy: 28,
    });
    g.setDefaultEdgeLabel(() => ({}));

    for (const n of connectedNodes) {
      g.setNode(n.id, { width: n.width, height: n.height });
    }
    for (const e of validEdges) {
      g.setEdge(e.source, e.target, { weight: e.kind === "relation" ? 2 : 1 }, e.id);
    }

    dagre.layout(g);

    for (const n of connectedNodes) {
      const laid = g.node(n.id);
      if (!laid) continue;
      const x = Math.round(laid.x - n.width / 2);
      const y = Math.round(laid.y - n.height / 2);
      positions.set(n.id, { x, y });
      maxConnectedBottom = Math.max(maxConnectedBottom, y + n.height);
    }
  }

  // Place isolated nodes neatly in a dedicated horizontal row below connected components
  if (isolatedNodes.length > 0) {
    const startY = connectedNodes.length > 0 ? maxConnectedBottom + 96 : 40;
    const cols = Math.min(isolatedNodes.length, direction === "TB" ? 2 : 4);
    let cursorX = 40;
    let cursorY = startY;
    let rowMaxH = 0;

    isolatedNodes.forEach((n, idx) => {
      if (idx > 0 && idx % cols === 0) {
        cursorX = 40;
        cursorY += rowMaxH + 56;
        rowMaxH = 0;
      }
      positions.set(n.id, { x: cursorX, y: cursorY });
      cursorX += n.width + 72;
      rowMaxH = Math.max(rowMaxH, n.height);
    });
  }

  // Build bounding boxes for occlusion-aware directional handle selection
  const boxes: Box[] = [];
  const boxById = new Map<string, Box>();
  for (const n of nodeSpecs) {
    const pos = positions.get(n.id) ?? { x: 40, y: 40 };
    const box: Box = {
      id: n.id,
      x: pos.x,
      y: pos.y,
      w: n.width,
      h: n.height,
      cx: pos.x + n.width / 2,
      cy: pos.y + n.height / 2,
    };
    boxes.push(box);
    boxById.set(n.id, box);
  }

  // Compute global vertical midpoint so skip-rank edges route cleanly outside the main band
  const allCy = boxes.map((b) => b.cy);
  const midY = (Math.min(...allCy) + Math.max(...allCy)) / 2;

  for (const e of validEdges) {
    const src = boxById.get(e.source);
    const dst = boxById.get(e.target);
    if (!src || !dst) continue;

    const dx = dst.cx - src.cx;
    const dy = dst.cy - src.cy;

    // 1. Primarily horizontal flow (Left -> Right or Right -> Left)
    if (Math.abs(dx) >= Math.abs(dy) * 0.65) {
      const blocked = horizontalCorridorBlocked(src, dst, boxes);
      if (!blocked) {
        if (dx >= 0) {
          edgeRoutes.set(e.id, {
            sourceHandle: "src-right",
            targetHandle: "tgt-left",
            edgeType: "smoothstep",
          });
        } else {
          // Cycle / back-edge: connect cleanly left->right instead of looping over card
          edgeRoutes.set(e.id, {
            sourceHandle: "src-left",
            targetHandle: "tgt-right",
            edgeType: "smoothstep",
          });
        }
      } else {
        // Skip-rank edge with an intermediate card in between: route cleanly above or below
        const routeTop = (src.cy + dst.cy) / 2 < midY;
        edgeRoutes.set(e.id, {
          sourceHandle: routeTop ? "src-top" : "src-bottom",
          targetHandle: routeTop ? "tgt-top" : "tgt-bottom",
          edgeType: "smoothstep",
        });
      }
    } else {
      // 2. Primarily vertical flow (same rank column)
      const blocked = verticalCorridorBlocked(src, dst, boxes);
      if (!blocked) {
        if (dy >= 0) {
          edgeRoutes.set(e.id, {
            sourceHandle: "src-bottom",
            targetHandle: "tgt-top",
            edgeType: "smoothstep",
          });
        } else {
          edgeRoutes.set(e.id, {
            sourceHandle: "src-top",
            targetHandle: "tgt-bottom",
            edgeType: "smoothstep",
          });
        }
      } else {
        edgeRoutes.set(e.id, {
          sourceHandle: "src-right",
          targetHandle: "tgt-right",
          edgeType: "smoothstep",
        });
      }
    }
  }

  return { positions, edgeRoutes };
}
