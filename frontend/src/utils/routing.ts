export type ActiveView =
  | "inbox"
  | "actions"
  | "access"
  | "alerts"
  | "audit"
  | "desk"
  | "mine"
  | "scenarios"
  | "live"
  | "review"
  | "ontologies"
  | "metrics"
  | "playbooks"
  | "sources"
  | "playground"
  | "serving"
  | "eval"
  | "settings";

export const VALID_VIEWS = new Set<ActiveView>([
  "inbox",
  "actions",
  "access",
  "alerts",
  "audit",
  "desk",
  "mine",
  "scenarios",
  "live",
  "review",
  "ontologies",
  "metrics",
  "playbooks",
  "sources",
  "playground",
  "serving",
  "eval",
  "settings",
]);

export interface ParsedRoute {
  slug: string | null;
  view: ActiveView | null;
  resourceId: string | null;
  focusKind: "object" | "metric" | "operator" | null;
  focusName: string | null;
}

export function normalizeView(raw: string | null | undefined): ActiveView | null {
  if (!raw) return null;
  // Old bookmarks now use the same graph and operator catalog as every workspace.
  if (["receivables", "trace"].includes(raw.trim().toLowerCase())) return "live";
  const trimmed = raw.trim().toLowerCase() as ActiveView;
  if (trimmed === "serving") return "access";
  return VALID_VIEWS.has(trimmed) ? trimmed : null;
}

export function parseRoute(pathname: string, search = ""): ParsedRoute {
  const parts = pathname.split("/").filter(Boolean);
  const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);

  let focusKind: "object" | "metric" | "operator" | null = null;
  let focusName: string | null = null;
  if (params.get("object")) {
    focusKind = "object";
    focusName = params.get("object");
  } else if (params.get("metric")) {
    focusKind = "metric";
    focusName = params.get("metric");
  } else if (params.get("operator")) {
    focusKind = "operator";
    focusName = params.get("operator");
  }

  if (parts[0] === "w" && parts[1]) {
    const slug = decodeURIComponent(parts[1]);
    const view = normalizeView(parts[2]) || "desk";
    const resourceId = parts[3] ? decodeURIComponent(parts[3]) : null;
    return { slug, view, resourceId, focusKind, focusName };
  }
  return { slug: null, view: null, resourceId: null, focusKind, focusName };
}

export function buildRoute(
  slug: string,
  view: ActiveView,
  opts?: { resourceId?: string | null; focusKind?: "object" | "metric" | "operator" | null; focusName?: string | null },
): string {
  const cleanView = view === "serving" ? "access" : view;
  if (!slug) return "/";
  let path = `/w/${encodeURIComponent(slug)}/${cleanView}`;
  if (opts?.resourceId && (cleanView === "review" || cleanView === "playbooks")) {
    path += `/${encodeURIComponent(opts.resourceId)}`;
  }
  if (cleanView === "live" && opts?.focusKind && opts?.focusName) {
    const qs = new URLSearchParams();
    qs.set(opts.focusKind, opts.focusName);
    path += `?${qs.toString()}`;
  }
  return path;
}
