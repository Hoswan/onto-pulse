import { useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, Route, Network, X } from "lucide-react";
import { useI18n } from "../i18n";
import {
  businessClusters,
  businessName,
  connections,
  relationPath,
  type MapLink,
  type MapObject,
} from "../utils/businessViews";
import type { OntologyViewInfo } from "../types";
import { OntologyCanvas } from "./OntologyCanvas";
import "./architecture.css";

export function useMapViews(objects: MapObject[], edges: MapLink[], views: OntologyViewInfo[]) {
  const groups = useMemo(() => businessClusters(objects, views), [objects, views]);
  const { tr } = useI18n();
  const saved = groups.filter((group) => group.view).length;
  const derived = groups.length - saved;
  const summary =
    [
      saved ? tr(`${saved} 个自定义视图`, `${saved} custom ${saved === 1 ? "view" : "views"}`) : "",
      derived ? tr(`${derived} 个领域视图`, `${derived} domain ${derived === 1 ? "view" : "views"}`) : "",
    ]
      .filter(Boolean)
      .join(" · ") || tr("0 个视图", "0 views");
  return { groups, objects, edges, summary };
}

type Props = {
  selection: ReturnType<typeof useMapViews>;
  open: (scope: string) => void;
  focus?: string | null;
  edgeFocus?: string | null;
  scope?: string;
  inspect: (id: string) => void;
  inspectEdge: (id: string) => void;
};

export function Architecture({ selection, open, inspect, inspectEdge, scope, focus, edgeFocus }: Props) {
  const { groups, objects, edges } = selection;
  const { tr, lang } = useI18n();
  const [pair, setPair] = useState<string[]>([]);
  const [endpoints, setEndpoints] = useState<string[]>([]);
  const [start, end, via] = endpoints;
  const path = useMemo(() => {
    if (!start || !end) return null;
    if (!via) return relationPath(objects, edges, start, end);
    const first = relationPath(objects, edges, start, via);
    const last = relationPath(objects, edges, via, end);
    return first && last ? [...first, ...last] : null;
  }, [objects, edges, start, end, via]);
  const pathIds = new Set(path?.flatMap((s) => [s.from, s.to]) || []);
  const pathOptions = useMemo(
    () =>
      endpoints.length
        ? [...objects].sort((a, b) => businessName(a).localeCompare(businessName(b), lang))
        : [],
    [objects, lang, endpoints.length],
  );

  const nodes = useMemo(() => new Map(objects.map((o) => [o.id, o])), [objects]);
  const a = groups.find((g) => g.key === pair[0]);
  const b = groups.find((g) => g.key === pair[1]);
  const linkName = (e: MapLink) =>
    (lang === "en" ? e.display_name_en : e.display_name) || e.display_name || e.label;
  const name = (id: string) => businessName(nodes.get(id)!);
  const detail = a && b ? connections(a, b, edges, nodes) : null;
  if (!groups.length) return null;
  const canRoute = objects.length > 1 && edges.some((e) => e.kind === "relation");
  return (
    <section className="architecture" aria-label={tr("本体视图", "Ontology views")}>
      {(groups.length > 1 || canRoute) && (
        <div className="arch-routing">
          {canRoute && (
            <button
              className="arch-route-trigger"
              aria-expanded={endpoints.length > 0}
              onClick={() => {
                setPair([]);
                setEndpoints(endpoints.length ? [] : ["", "", ""]);
              }}
            >
              <Route size={16} />
              {tr("查找关系路径", "Find a path")}
            </button>
          )}
          {groups.length > 1 && !endpoints.length && (
            <button
              onClick={() => setPair(detail ? [] : [groups[0].key, groups[1].key])}
              aria-expanded={!!detail}
            >
              <Network size={16} />
              {tr("比较视图", "Compare views")}
            </button>
          )}
          {endpoints.length > 0 && (
            <>
              {[0, 2, 1].map((i) => (
                <select
                  key={i}
                  value={endpoints[i]}
                  aria-label={
                    i === 2
                      ? tr("途经对象", "Via object")
                      : i
                        ? tr("终点对象", "End object")
                        : tr("起点对象", "Start object")
                  }
                  onChange={(e) =>
                    setEndpoints(endpoints.map((value, j) => (j === i ? e.target.value : value)))
                  }
                >
                  <option value="">
                    {i === 2
                      ? tr("途经对象（选填）", "Via (optional)")
                      : i
                        ? tr("选择终点", "Select destination")
                        : tr("选择起点", "Select origin")}
                  </option>
                  {pathOptions.map((o) => (
                    <option
                      key={o.id}
                      disabled={o.id !== endpoints[i] && endpoints.includes(o.id)}
                      value={o.id}
                    >
                      {businessName(o)} · {o.domain_tag}
                    </option>
                  ))}
                </select>
              ))}
              <button onClick={() => setEndpoints([])} aria-label={tr("关闭路径", "Close path")}>
                <X size={16} />
              </button>
            </>
          )}
        </div>
      )}
      {start && end && nodes.has(start) && nodes.has(end) && (
        <div className="arch-route" role="status">
          {path ? (
            <>
              <div className="arch-chain">
                <button onClick={() => inspect(start)}>{name(start)}</button>
                {path.map(({ edge, from, to }, index) => (
                  <span key={edge.id + index}>
                    <button onClick={() => inspectEdge(edge.id)} className="arch-predicate">
                      {edge.target === from && <ArrowLeft size={16} />}
                      {linkName(edge)}
                      {edge.source === from && <ArrowRight size={16} />}
                    </button>
                    <button onClick={() => inspect(to)}>{name(to)}</button>
                  </span>
                ))}
              </div>
              <small>
                {tr(
                  `共 ${path.length} 跳，箭头表示关系定义的方向。类型间可达不代表具体记录有业务关联。`,
                  `${path.length} hops. Arrows show defined direction. A type path does not prove a record-level connection.`,
                )}
              </small>
            </>
          ) : (
            tr("当前可见范围内没有连接这两类对象的路径。", "No path in the visible graph.")
          )}
        </div>
      )}
      {a && b && detail && (
        <div className="arch-detail" role="region" aria-label={tr("视图联系", "View connections")}>
          <div className="arch-select">
            {[a, b].map((group, i) => (
              <select
                key={i}
                value={group.key}
                aria-label={i ? tr("第二个视图", "Second view") : tr("第一个视图", "First view")}
                onChange={(e) => setPair(i ? [a.key, e.target.value] : [e.target.value, b.key])}
              >
                {groups.map((g) => (
                  <option key={g.key} disabled={g === (i ? a : b)} value={g.key}>
                    {g.title}
                  </option>
                ))}
              </select>
            ))}
            <button aria-label={tr("关闭比较", "Close comparison")} onClick={() => setPair([])}>
              <X size={16} />
            </button>
          </div>
          {detail.shared.length > 0 && (
            <div className="arch-detail-row">
              <strong>{tr("共用对象", "Shared")}</strong>
              {detail.shared.map((id) => (
                <button key={id} onClick={() => inspect(id)}>
                  {name(id)}
                </button>
              ))}
            </div>
          )}
          {detail.links.length > 0 && (
            <div className="arch-detail-row">
              <strong>{tr("跨域关系", "Relations")}</strong>
              {detail.links.map((e) => (
                <button key={e.id} onClick={() => inspectEdge(e.id)}>
                  {name(e.source)} <small>{linkName(e)}</small>
                  <ArrowRight size={14} />
                  {name(e.target)}
                </button>
              ))}
            </div>
          )}
          {!detail.links.length && !detail.shared.length && (
            <p>
              {tr(
                "这两个视图没有共用对象或直接关系。",
                "No shared objects or direct links between these views.",
              )}
            </p>
          )}
        </div>
      )}
      <OntologyCanvas
        groups={groups}
        objects={objects}
        edges={edges}
        focus={focus}
        edgeFocus={edgeFocus}
        scope={scope}
        open={(key) => {
          setEndpoints([]);
          setPair([]);
          open(key);
        }}
        inspect={(id) => {
          setEndpoints([]);
          setPair([]);
          inspect(id);
        }}
        inspectEdge={inspectEdge}
        highlight={
          start && end
            ? {
                nodes: path ? [...pathIds] : endpoints.filter(Boolean),
                edges: path?.map((s) => s.edge.id) || [],
              }
            : detail
              ? { nodes: detail.shared, edges: detail.links.map((e) => e.id), groups: pair }
              : undefined
        }
      />
    </section>
  );
}
