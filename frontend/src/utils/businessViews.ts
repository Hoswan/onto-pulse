import type { LivingClassNode as ObjectNode, LivingMetricNode, OntologyViewInfo } from "../types";

export type Cluster = {
  key: string;
  title: string;
  description: string;
  ids: Set<string>;
  view?: OntologyViewInfo;
};

export function businessName(o: { display_name?: string; name: string }) {
  return (
    o.display_name
      ?.replace(/^\d+(?:\.\d+)*[.、]?\s+/, "")
      .replace(/\s*[（(][a-zA-Z_][\w ]*[）)]$/, "")
      .trim() || o.name
  );
}

export function businessClusters(objects: ObjectNode[], views: OntologyViewInfo[]) {
  const assigned = new Set<string>();
  const clusters: Cluster[] = [];
  for (const view of views) {
    const names = new Set(view.class_names);
    const ids = new Set(objects.filter((o) => !names.size || names.has(o.name)).map((o) => o.id));
    ids.forEach((id) => assigned.add(id));
    if (ids.size) clusters.push({ key: view.slug, title: view.name, description: view.description, ids, view });
  }
  // Keep all unassigned objects reachable, even in partially curated workspaces.
  const fallback = new Map<string, Cluster>();
  for (const o of objects)
    if (!assigned.has(o.id)) {
      const title = o.domain_tag || "general";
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
