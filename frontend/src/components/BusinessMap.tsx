import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { useI18n } from "../i18n";
import type { LivingClassNode as ObjectNode, LivingMetricNode, LivingEdge, OntologyViewInfo } from "../types";
import { businessName, inCluster } from "../utils/businessViews";
import { Architecture, useMapViews } from "./Architecture";
import { GraphQueries } from "./GraphQueries";

interface Props {
  workspaceName: string;
  namespaceSlug: string;
  objects: ObjectNode[];
  metrics: LivingMetricNode[];
  edges: LivingEdge[];
  views: OntologyViewInfo[];
  scope: string;
  changeScope: (slug: string) => void;
  select: (id: string) => void;
  selectEdge: (id: string) => void;
  focus?: string | null;
  edgeFocus?: string | null;
}
export function BusinessMap({
  edgeFocus,
  objects,
  metrics,
  edges,
  views,
  scope,
  changeScope,
  select,
  selectEdge,
  focus,
  workspaceName,
  namespaceSlug,
}: Props) {
  const { tr } = useI18n();

  const [query, setQuery] = useState("");

  const selection = useMapViews(objects, edges, views);
  const clusters = selection.groups;
  const current = clusters.find((c) => c.key === scope);
  const open = (s: string) => {
    setQuery("");
    changeScope(s);
  };
  const order = useMemo(() => {
    const counts = new Map<string, number>();
    for (const e of edges) for (const id of [e.source, e.target]) counts.set(id, (counts.get(id) || 0) + 1);
    return [...objects].sort(
      (a, b) => (counts.get(b.id) || 0) - (counts.get(a.id) || 0) || a.name.localeCompare(b.name),
    );
  }, [objects, edges]);
  const search = query.trim().toLocaleLowerCase();
  const viewMatches = search ? clusters.filter((g) => g.title.toLocaleLowerCase().includes(search)) : [];
  const matches = !search
    ? []
    : order.filter((o) =>
        [o.name, o.display_name, ...(o.synonyms || [])].some((s) => s?.toLocaleLowerCase().includes(search)),
      );
  const visibleMetrics = !search
    ? []
    : metrics.filter((m) =>
        [m.name, m.display_name, ...(m.synonyms || [])].some((s) => s?.toLowerCase().includes(search)),
      );
  const inspect = (id: string) => {
    setQuery("");
    if (current && !current.ids.has(id) && !metrics.some((m) => m.id === id && inCluster(m, current)))
      changeScope("");
    select(id);
  };
  const currentNodes = order.filter((o) => current?.ids.has(o.id));
  const totalLinks = selection.edges.filter((e) => e.kind === "relation").length;
  const operators = (current ? currentNodes : objects).flatMap((o) => o.operators || []);
  const [showQueries, setShowQueries] = useState(false);
  return (
    <div className="business-map">
      <div className="atlas-heading">
        <div>
          <h1>{workspaceName}</h1>
          <p>
            {tr(
              `${selection.summary} · ${objects.length} 类对象 · ${totalLinks} 条关系 · ${metrics.length} 项指标`,
              `${selection.summary} · ${objects.length} types · ${totalLinks} relations · ${metrics.length} ${metrics.length === 1 ? "metric" : "metrics"}`,
            )}
          </p>
        </div>
        <div className="atlas-actions">
          <div
            className="atlas-find"
            onKeyDown={(e) => {
              if (e.key === "Escape") setQuery("");
            }}
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget)) setQuery("");
            }}
          >
            <label className="atlas-search">
              <Search size={16} />
              <input
                type="search"
                aria-label={tr("查找视图、对象或指标", "Find views, objects or metrics")}
                placeholder={tr("查找视图、对象或指标", "Find views, objects or metrics")}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            {search && (
              <div className="atlas-list">
                {viewMatches.map((g) => (
                  <button key={g.key} onClick={() => open(g.key)}>
                    {g.title}
                    <small>{tr("视图", "View")}</small>
                  </button>
                ))}
                {matches.map((o) => (
                  <button key={o.id} onClick={() => inspect(o.id)}>
                    {businessName(o)}
                    <small>
                      {o.domain_tag} · {o.name}
                    </small>
                  </button>
                ))}
                {visibleMetrics.map((m) => (
                  <button key={m.id} onClick={() => inspect(m.id)}>
                    {businessName(m)}
                    <small>
                      {tr("指标", "Metric")} · {m.unit}
                    </small>
                  </button>
                ))}
                {!matches.length && !visibleMetrics.length && !viewMatches.length && (
                  <p>{tr("在当前范围内没有匹配项。", "No matches in this scope.")}</p>
                )}
              </div>
            )}
          </div>
          {operators.length > 0 && (
            <button
              className="atlas-primary"
              aria-expanded={showQueries}
              onClick={() => setShowQueries(!showQueries)}
            >
              {tr("只读查询", "Queries")} · {operators.length}
            </button>
          )}
        </div>
      </div>
      {showQueries && operators.length > 0 && (
        <GraphQueries key={namespaceSlug + ":" + scope} ns={namespaceSlug} operators={operators} />
      )}
      {scope && !current && (
        <p role="status">
          {tr(
            "该视图已不可用，已显示全部可见对象。",
            "This view is unavailable. Showing all visible objects.",
          )}
        </p>
      )}
      <Architecture
        selection={selection}
        open={open}
        scope={scope}
        focus={focus}
        edgeFocus={edgeFocus}
        inspect={inspect}
        inspectEdge={selectEdge}
      />
    </div>
  );
}
