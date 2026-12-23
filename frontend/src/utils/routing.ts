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

export function normalizeView(raw: string | null | undefined): ActiveView | null {
  if (!raw) return null;
  const trimmed = raw.trim().toLowerCase() as ActiveView;
  if (trimmed === "serving") return "access";
  return VALID_VIEWS.has(trimmed) ? trimmed : null;
}

export function parseRoute(pathname: string): { slug: string | null; view: ActiveView | null } {
  const parts = pathname.split("/").filter(Boolean);
  if (parts[0] === "w" && parts[1]) {
    const slug = decodeURIComponent(parts[1]);
    const view = normalizeView(parts[2]) || "desk";
    return { slug, view };
  }
  return { slug: null, view: null };
}

export function buildRoute(slug: string, view: ActiveView): string {
  const cleanView = view === "serving" ? "access" : view;
  if (!slug) return "/";
  return `/w/${encodeURIComponent(slug)}/${cleanView}`;
}
