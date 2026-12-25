import type { LivingClassNode, LivingEdge, LivingMetricNode, OntologyViewInfo } from "../types";

export type MapObject = Pick<LivingClassNode, "id" | "name" | "display_name" | "domain_tag" | "drift_status">;
export type MapLink = Pick<
  LivingEdge,
  "id" | "kind" | "source" | "target" | "label" | "display_name" | "display_name_en"
>;

export type Cluster = {
  key: string;
  title: string;
  description: string;
  ids: Set<string>;
  view?: OntologyViewInfo;
};

export function businessName(o: { display_name?: string; name: string }) {
  return o.display_name?.trim() || o.name;
}

export function businessClusters(objects: MapObject[], views: OntologyViewInfo[]) {
  const assigned = new Set<string>();
  const clusters: Cluster[] = [];
  for (const view of views) {
    const names = new Set(view.class_names);
    const ids = new Set(objects.filter((o) => !names.size || names.has(o.name)).map((o) => o.id));
    ids.forEach((id) => assigned.add(id));
    if (ids.size)
      clusters.push({ key: view.slug, title: view.name, description: view.description, ids, view });
  }
  // Keep all unassigned objects reachable, even in partially curated workspaces.
  const fallback = new Map<string, Cluster>();
  for (const o of objects)
    if (!assigned.has(o.id)) {
      const title = o.domain_tag?.trim() || "general";
      const group = fallback.get(title) || {
        key: "domain:" + title,
        title,
        description: "",
        ids: new Set<string>(),
      };
      group.ids.add(o.id);
      fallback.set(title, group);
    }
  return [...clusters, ...fallback.values()];
}

export function inCluster(m: LivingMetricNode, c: Cluster) {
  if (!c.view) return m.dependent_class_ids.some((id) => c.ids.has(id));
  return c.view.metric_names?.includes(m.name) || !(c.view.class_names.length || c.view.metric_names?.length);
}

export function withinView(link: MapLink, group: Cluster) {
  return (
    link.kind === "relation" &&
    group.ids.has(link.source) &&
    group.ids.has(link.target) &&
    (!group.view?.relation_names?.length || group.view.relation_names.includes(link.label))
  );
}

// An overlap is not a relationship. A link between two views must either
// reference the same node ID or cross between two distinct sets of nodes.
export function connections(a: Cluster, b: Cluster, edges: MapLink[], nodes?: Map<string, MapObject>) {
  const shared = [...a.ids].filter((id) => b.ids.has(id));
  // When a primary domain is explicitly known, a cross-domain link does not
  // disappear just because a view also includes the destination for context.
  const crosses = (from: string, to: string) =>
    a.ids.has(from) &&
    b.ids.has(to) &&
    ((!b.ids.has(from) && !a.ids.has(to)) ||
      (a.title !== b.title &&
        nodes?.get(from)?.domain_tag === a.title &&
        nodes?.get(to)?.domain_tag === b.title));
  const links = edges.filter(
    (e) => e.kind === "relation" && (crosses(e.source, e.target) || crosses(e.target, e.source)),
  );
  return { shared, links };
}

// Traverse in either direction, retaining the original edge and its direction.
// No inference from matching names, shared membership, or metric lineage.
export function relationPath(objects: MapObject[], edges: MapLink[], start: string, end: string) {
  const neighbors = new Map(objects.map((o) => [o.id, [] as MapLink[]]));
  if (!neighbors.has(start) || !neighbors.has(end)) return null;
  for (const e of edges) {
    if (e.kind !== "relation" || !neighbors.has(e.source) || !neighbors.has(e.target)) continue;
    neighbors.get(e.source)!.push(e);
    neighbors.get(e.target)!.push(e);
  }
  const queue = [start];
  const previous = new Map<string, { id: string; edge: MapLink }>();
  for (let i = 0; i < queue.length; i++) {
    const id = queue[i];
    if (id === end) {
      const path = [];
      for (let cursor = end; cursor !== start;) {
        const step = previous.get(cursor)!;
        path.push({ from: step.id, to: cursor, edge: step.edge });
        cursor = step.id;
      }
      return path.reverse();
    }
    for (const edge of neighbors.get(id)!.sort((a, b) => a.label.localeCompare(b.label))) {
      const next = edge.source === id ? edge.target : edge.source;
      if (next === start || previous.has(next)) continue;
      previous.set(next, { id, edge });
      queue.push(next);
    }
  }
  return null;
}

// Preserve non-Latin domain names without mapping every Chinese domain to "general".
// Reserve existing slugs, including curated views that must never be overwritten.
export function availableViewSlug(domain: string, used: Set<string>) {
  const ascii = domain
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  const base = (ascii || "domain-" + [...domain].map((c) => c.codePointAt(0)!.toString(16)).join("-")).slice(
    0,
    112,
  );
  let slug = base;
  for (let i = 2; used.has(slug); i++) slug = base + "-" + i;
  used.add(slug);
  return slug;
}

// Keep related views close on the canvas without assigning a meaning to their position.
// Only shared object IDs and edges in the authorized graph contribute to proximity.
export function layoutViews(groups: Cluster[], edges: MapLink[], columns: number) {
  const memberships = new Map<string, Cluster[]>();
  const weights = new Map<Cluster, Map<Cluster, number>>();
  const degree = new Map<string, number>();
  for (const group of groups) {
    weights.set(group, new Map());
    for (const id of group.ids) {
      if (!memberships.has(id)) memberships.set(id, []);
      memberships.get(id)!.push(group);
    }
  }
  const connect = (from: Cluster, to: Cluster, weight: number) => {
    if (from === to) return;
    const neighbors = weights.get(from)!;
    neighbors.set(to, (neighbors.get(to) || 0) + weight);
  };
  for (const list of memberships.values()) {
    // Common objects shared by many views are weak layout signals.
    for (const a of list) for (const b of list) connect(a, b, 1 / list.length);
  }
  for (const e of edges) {
    if (e.kind !== "relation") continue;
    const from = memberships.get(e.source),
      to = memberships.get(e.target);
    if (!from || !to) continue;
    for (const id of [e.source, e.target]) degree.set(id, (degree.get(id) || 0) + 1);
    const weight = 1 / (from.length * to.length);
    for (const a of from)
      for (const b of to) {
        connect(a, b, weight);
        connect(b, a, weight);
      }
  }
  const remaining = new Set(
    [...groups].sort(
      (a, b) =>
        weights.get(b)!.size - weights.get(a)!.size ||
        a.title.localeCompare(b.title) ||
        a.key.localeCompare(b.key),
    ),
  );
  const ordered: Cluster[] = [];
  while (remaining.size) {
    const index = ordered.length;
    const left = index % columns ? ordered[index - 1] : undefined;
    const above = ordered[index - columns];
    const first = remaining.values().next().value!;
    let best = first,
      high = 0;
    const candidates = new Set<Cluster>();
    for (const neighbor of [left, above]) {
      if (neighbor)
        for (const group of weights.get(neighbor)!.keys()) {
          if (remaining.has(group)) candidates.add(group);
        }
    }
    for (const item of candidates) {
      const neighbors = weights.get(item)!;
      const score = (left ? neighbors.get(left) || 0 : 0) + (above ? neighbors.get(above) || 0 : 0);
      if (score > high || (score === high && item.key.localeCompare(best.key) < 0)) {
        high = score;
        best = item;
      }
    }
    ordered.push(best);
    remaining.delete(best);
  }
  return { ordered, degree, memberships, weights };
}
