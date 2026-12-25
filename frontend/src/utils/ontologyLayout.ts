import {
  businessName,
  layoutViews,
  withinView,
  type Cluster,
  type MapLink,
  type MapObject,
} from "./businessViews";

type Point = { x: number; y: number };
export type MapPosition = Point & {
  object: MapObject;
  group: Cluster;
  width: number;
  shared: boolean;
};
export type MapRegion = Point & {
  group: Cluster;
  width: number;
  height: number;
  members: MapPosition[];
};

// Use the same font-independent estimates on the server, in the browser and in previews.
function textWidth(name: string) {
  let width = 0;
  for (const ch of name) width += /[\x20-\x7e]/.test(ch) ? 8 : 14;
  return width;
}

function packRegion(group: Cluster, members: MapPosition[]): MapRegion {
  const count = members.length;
  const columns = Math.min(count, Math.max(2, Math.round(Math.sqrt(count * 0.7))));
  const rows = Math.ceil(count / columns);
  const slot = Math.max(76, ...members.map((m) => m.width)) + 18;
  const width = Math.max(Math.min(300, textWidth(group.title) + 62), columns * slot + 14);
  const height = 42 + rows * 36;
  // The most connected objects get the shortest routes to the other members.
  const slots: Point[] = [];
  for (let row = 0; row < rows; row++) {
    const n = row === Math.floor(rows / 2) ? count - (rows - 1) * columns : columns;
    for (let col = 0; col < n; col++) {
      slots.push({
        x: width / 2 + (col - (n - 1) / 2) * slot,
        y: 49 + row * 36 + (n === 2 ? (col ? 3 : -3) : 0),
      });
    }
  }
  const distance = (p: Point) => Math.hypot((p.x - width / 2) * 0.6, p.y - height / 2 - 16);
  slots.sort((a, b) => distance(a) - distance(b));
  members.forEach((m, i) => Object.assign(m, slots[i]));
  return { group, width, height, members, x: 0, y: 0 };
}

// Distribute islands around the most connected view. Equal margins are shared
// between islands rather than reserving empty cells in an incomplete row.
function arrange(regions: MapRegion[], rowCount: number, weights?: Map<Cluster, Map<Cluster, number>>) {
  const rows: MapRegion[][] = Array.from({ length: rowCount }, () => []);
  const slots: (Point & { row: number })[] = [];
  for (let row = 0; row < rowCount; row++) {
    const n =
      Math.round(((row + 1) * regions.length) / rowCount) - Math.round((row * regions.length) / rowCount);
    for (let i = 0; i < n; i++) slots.push({ row, x: i - (n - 1) / 2, y: row - (rowCount - 1) / 2 });
  }
  slots.sort((a, b) => Math.hypot(a.x, a.y) - Math.hypot(b.x, b.y));
  // Swap slots to bring strongly connected regions together. Limit this extra
  // refinement to modest maps. Large graphs retain the sparse greedy order.
  if (weights && regions.length <= 60) {
    const slotByGroup = new Map(regions.map((r, i) => [r.group, i]));
    function cost(i: number, j: number) {
      let sum = 0;
      for (const [other, weight] of weights!.get(regions[i].group)!) {
        const k = slotByGroup.get(other)!;
        if (k !== j) sum += weight * Math.hypot(slots[j].x - slots[k].x, slots[j].y - slots[k].y);
      }
      return sum;
    }
    for (let pass = 0; pass < 4; pass++) {
      for (let i = 1; i < slots.length; i++)
        for (let j = i + 1; j < slots.length; j++) {
          const distance = Math.hypot(slots[j].x - slots[i].x, slots[j].y - slots[i].y);
          const direct = weights.get(regions[i].group)!.get(regions[j].group) || 0;
          if (cost(i, j) + cost(j, i) + 2 * direct * distance + 0.01 < cost(i, i) + cost(j, j)) {
            [slots[i], slots[j]] = [slots[j], slots[i]];
          }
        }
    }
  }
  regions.forEach((r, i) => {
    r.x = slots[i].x;
    rows[slots[i].row].push(r);
  });
  const widths = rows.map((row) => row.reduce((sum, r) => sum + r.width + 32, 0));
  const width = Math.max(...widths);
  let height = 0;
  rows.forEach((row, i) => {
    const tallest = Math.max(...row.map((r) => r.height));
    const gap = (width - widths[i]) / row.length + 32;
    let left = gap / 2;
    for (const region of row.sort((a, b) => a.x - b.x)) {
      region.x = left;
      region.y = height + 12 + (tallest - region.height) / 2;
      left += region.width + gap;
    }
    height += tallest + 24;
  });
  return { width, height };
}

export function ontologyLayout(groups: Cluster[], objects: MapObject[], links: MapLink[], aspect: number) {
  const byId = new Map(objects.map((o) => [o.id, o]));
  const edges = links
    .filter((e) => e.kind === "relation" && byId.has(e.source) && byId.has(e.target))
    .sort((a, b) => a.label.localeCompare(b.label));
  const { ordered, memberships, degree, weights } = layoutViews(
    groups,
    edges,
    Math.max(1, Math.round(Math.sqrt(groups.length))),
  );
  const positions = new Map<Cluster, Map<string, MapPosition>>();
  const regions = ordered.map((group) => {
    const members = [...group.ids].map((id) => byId.get(id)!);
    const rank = (o: MapObject) => degree.get(o.id) || 0;
    members.sort((a, b) => rank(b) - rank(a) || a.name.localeCompare(b.name));
    const points = members.map((object) => {
      const shared = memberships.get(object.id)!.length > 1;
      const width = Math.max(64, Math.min(182, textWidth(businessName(object)) + 30 + (shared ? 10 : 0)));
      return {
        object,
        group,
        width,
        shared,
        x: 0,
        y: 0,
      };
    });
    positions.set(group, new Map(points.map((m) => [m.object.id, m])));
    return packRegion(group, points);
  });
  if (!regions.length) return { width: 1, height: 1, regions, wires: [] };
  const ideal = Math.sqrt((groups.length * 1.25) / aspect);
  let best = 1,
    scale = 0;
  for (let n = Math.max(1, Math.floor(ideal) - 2); n <= Math.min(groups.length, Math.ceil(ideal) + 2); n++) {
    const size = arrange(regions, n);
    const fit = Math.min(aspect / size.width, 1 / size.height);
    if (fit > scale) {
      scale = fit;
      best = n;
    }
  }
  const size = arrange(regions, best, weights);
  for (const r of regions)
    for (const m of r.members) {
      m.x += r.x;
      m.y += r.y;
    }

  // A shared type has a representation in each of its views, but a relation is
  // drawn only once. Never invent edges between representations of one object.
  const obstacles =
    objects.length <= 250 && edges.length <= 1000
      ? regions.flatMap((r) => [
          ...r.members,
          { x: r.x + r.width / 2, y: r.y + 15, width: Math.min(r.width, textWidth(r.group.title) + 34) },
        ])
      : [];
  const parallel = new Map<string, number[]>();
  const wires = edges.map((edge) => {
    const sources = memberships.get(edge.source)!,
      targets = memberships.get(edge.target)!;
    const common = sources.find((g) => withinView(edge, g));
    const a = common || sources[0],
      b = common || targets.find((t) => t !== a) || targets[0];
    const from = positions.get(a)!.get(edge.source)!,
      to = positions.get(b)!.get(edge.target)!;
    const key = JSON.stringify([edge.source, edge.target].sort());
    const previous = parallel.get(key) || [];
    parallel.set(key, previous);
    return { edge, from, to, internal: a === b, ...curve(from, to, previous, obstacles, size) };
  });
  return { ...size, regions, wires };
}

// A quadratic curve has a linear projection onto the chord. Test offsets
// against the label boxes before choosing a route. The tangent at t=.5 is
// parallel to the chord, so the arrow stays on the curve at any zoom level.
function curve(
  from: MapPosition,
  to: MapPosition,
  previous: number[],
  obstacles: (Point & { width: number })[],
  size: { width: number; height: number },
) {
  const index = previous.length;
  const { x, y } = from;
  const dx = to.x - x,
    dy = to.y - y;
  const distance = Math.hypot(dx, dy);
  if (!distance) {
    previous.push(index);
    const radius = ((from.width / 2 + 12 + index * 6) * 4) / 3;
    return {
      d: `M${x},${y} c${radius},-35 ${radius},35 0,0`,
      arrow: `translate(${x + radius * 0.75},${y}) rotate(90)`,
    };
  }
  const ux = dx / distance,
    uy = dy / distance;
  const base = Math.min(36, distance * 0.065);
  const direction = from.object.id < to.object.id ? 1 : -1;
  const candidates = [base, -base, 0, base * 2, -base * 2, base * 3.5, -base * 3.5];
  if (index) candidates.push(base + index * 14, -base - index * 14);
  const penalties = candidates.map((offset, i) => {
    const cx = x + dx / 2 - uy * offset,
      cy = y + dy / 2 + ux * offset;
    if (previous.some((offsetUsed) => Math.abs(direction * offset - offsetUsed) < 10)) return Infinity;
    return i * 0.1 + (cx < 5 || cy < 5 || cx > size.width - 5 || cy > size.height - 5 ? 1000 : 0);
  });
  for (const other of obstacles) {
    if (other === from || other === to) continue;
    const t = ((other.x - x) * ux + (other.y - y) * uy) / distance;
    if (t <= 0 || t >= 1) continue;
    const perpendicular = (other.y - y) * ux - (other.x - x) * uy;
    const margin = Math.abs(ux) * 16 + Math.abs(uy) * (other.width / 2 + 2);
    for (let i = 0; i < candidates.length; i++) {
      const offset = candidates[i];
      const gap = Math.abs(perpendicular - 4 * t * (1 - t) * offset);
      // Account for the label's projection along the local tangent near endpoints.
      const slope = (4 * (1 - 2 * t) * offset) / distance;
      const clearance = Math.max(
        margin * 0.6,
        Math.abs(ux - uy * slope) * 16 + Math.abs(uy + ux * slope) * (other.width / 2 + 2),
      );
      if (gap < clearance) penalties[i] += 1 + (clearance - gap) / clearance;
    }
  }
  const bend = candidates[penalties.indexOf(Math.min(...penalties))];
  previous.push(bend * direction);
  const mx = x + dx / 2,
    my = y + dy / 2;
  return {
    d: `M${x},${y} Q${mx - 2 * uy * bend},${my + 2 * ux * bend} ${to.x},${to.y}`,
    arrow: `translate(${mx - uy * bend},${my + ux * bend}) rotate(${(Math.atan2(dy, dx) * 180) / Math.PI})`,
  };
}
