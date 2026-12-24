import { useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, ArrowUpRight, Search, ChevronLeft, ChevronRight, Network } from "lucide-react";
import { useI18n } from "../i18n";
import type { LivingClassNode as ObjectNode, LivingMetricNode, LivingEdge, OntologyViewInfo } from "../types";
import { businessClusters, businessName, inCluster, type Cluster } from "../utils/businessViews";
import "./business.css";

interface Props {
  objects: ObjectNode[];
  metrics: LivingMetricNode[];
  edges: LivingEdge[];
  views: OntologyViewInfo[];
  scope: string;
  changeScope: (slug: string) => void;
  select: (id: string) => void;
  selectEdge: (id: string) => void;
  ask: (question?: string) => void;
  focus?: string | null;
  moveCenter: (id: string) => void;
  openSample?: () => void;
}
export function BusinessMap({
  moveCenter,
  objects,
  metrics,
  edges,
  views,
  scope,
  changeScope,
  select,
  selectEdge,
  ask,
  focus,
  openSample,
}: Props) {
  const { tr, lang } = useI18n();
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");
  const move = moveCenter;
  const [highlight, setHighlight] = useState("");
  const clusters = useMemo(() => businessClusters(objects, views), [objects, views]);
  const current = clusters.find((c) => c.key === scope);
  const open = (s: string) => {
    setQuery("");
    setHighlight("");
    changeScope(s);
  };
  const objectsById = new Map(objects.map((o) => [o.id, o]));
  const counts = new Map<string, number>();
  for (const e of edges) for (const id of [e.source, e.target]) counts.set(id, (counts.get(id) || 0) + 1);
  const order = [...objects].sort(
    (a, b) => (counts.get(b.id) || 0) - (counts.get(a.id) || 0) || a.name.localeCompare(b.name),
  );
  const search = query.trim().toLocaleLowerCase();
  const matches = order.filter(
    (o) =>
      (!current || current.ids.has(o.id)) &&
      [o.name, o.display_name, ...(o.synonyms || [])].some((s) => s.toLocaleLowerCase().includes(search)),
  );
  const viewMetrics = metrics.filter((m) => !current || inCluster(m, current));
  const visibleMetrics = viewMetrics.filter(
    (m) => !search || [m.name, m.display_name, ...m.synonyms].some((s) => s.toLowerCase().includes(search)),
  );
  const currentNodes = order.filter((o) => current?.ids.has(o.id));
  const center = currentNodes.find((o) => o.id === focus) || currentNodes[0];
  const relations = edges.filter(
    (e) =>
      e.kind === "relation" &&
      (e.source === center?.id || e.target === center?.id) &&
      current?.ids.has(e.source) &&
      current.ids.has(e.target) &&
      (!current.view?.relation_names?.length || current.view.relation_names.includes(e.label)),
  );
  const pageCount = Math.ceil(clusters.length / 6);
  const index = Math.min(page, Math.max(0, pageCount - 1));
  const groups = clusters.slice(index * 6, index * 6 + 6);
  const shared = order
    .map((o) => ({ o, links: groups.filter((g) => g.ids.has(o.id)) }))
    .filter((a) => a.links.length >= 2)
    .sort((a, b) => b.links.length - a.links.length);
  const sharedIds = new Set(shared.map((s) => s.o.id));
  const visibleCount = Math.min(5, shared.length);
  const height = Math.max(372, Math.ceil(groups.length / 2) * 154 + 16, visibleCount * 72 + 36);
  const pos = groups.map((g, i) => {
    const side = i % 2;
    const rows = Math.ceil((groups.length - side) / 2);
    return { g, x: groups.length === 1 ? 500 : side ? 819 : 181, y: (height * (Math.floor(i / 2) + 0.5)) / rows };
  });
  const meanY = (links: Cluster[]) =>
    links.reduce((sum, l) => sum + pos.find((p) => p.g === l)!.y, 0) / links.length;
  const bridges = shared.slice(0, visibleCount).sort((a, b) => meanY(a.links) - meanY(b.links));
  const members = (c: Cluster) => order.filter((o) => c.ids.has(o.id));
  const cross = new Map<string, { a: number; b: number; edges: LivingEdge[] }>();
  if (!shared.length) {
    const locations = new Map<string, number>();
    groups.forEach((g, i) => g.ids.forEach((id) => locations.set(id, i)));
    for (const e of edges) {
      const a = locations.get(e.source),
        b = locations.get(e.target);
      if (a === undefined || b === undefined || a === b) continue;
      const key = [a, b].sort().join("-");
      const connection = cross.get(key) || { a, b, edges: [] };
      connection.edges.push(e);
      cross.set(key, connection);
    }
  }
  return (
    <div className="business-map">
      <div className="atlas-heading">
        <div>
          <div className="atlas-kicker">
            {current ? (
              <button onClick={() => open("")}>
                <ArrowLeft size={14} />
                {tr("公司全景", "Company overview")}
              </button>
            ) : (
              tr("业务视图", "Business views")
            )}
          </div>
          <h1>{current?.title || tr("公司全景", "Company overview")}</h1>
          <p>
            {current?.description ||
              (current
                ? tr("选择对象，沿关系查看业务依据。", "Select an object and follow its connections.")
                : tr(
                    `${clusters.length} 个业务分组，覆盖 ${objects.length} 类对象 · ${metrics.length} 项指标`,
                    `${clusters.length} groups · ${objects.length} object types · ${metrics.length} metrics`,
                  ))}
          </p>
        </div>
        <div className="atlas-actions">
          <label className="atlas-search">
            <Search size={16} />
            <input
              type="search"
              aria-label={tr("查找业务对象或指标", "Find objects or metrics")}
              placeholder={tr("查找业务对象或指标", "Find objects or metrics")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          {openSample && (
            <button className="atlas-primary" onClick={openSample}>
              {tr("沿零件追溯到客户", "Trace parts to customers")} <ArrowRight size={16} />
            </button>
          )}
        </div>
      </div>
      {scope && !current && (
        <p role="status">
          {tr("该视图已不可用，已显示全部可见对象。", "This view is unavailable. Showing all visible objects.")}
        </p>
      )}
      <div className="atlas-tabs">
        <button aria-pressed={!current} onClick={() => open("")}>
          {tr("全部", "All")}
        </button>
        {clusters.map((c) => (
          <button key={c.key} aria-pressed={c === current} onClick={() => open(c.key)}>
            {c.title}
          </button>
        ))}
      </div>
      {search ? (
        <div className="atlas-list">
          {matches.map((o) => (
            <button key={o.id} onClick={() => select(o.id)}>
              {businessName(o)}
              <small>
                {o.domain_tag} · {o.name}
              </small>
            </button>
          ))}
          {visibleMetrics.map((m) => (
            <button key={m.id} onClick={() => select(m.id)}>
              {businessName(m)}
              <small>
                {tr("指标", "Metric")} · {m.unit}
              </small>
            </button>
          ))}
          {!matches.length && !visibleMetrics.length && (
            <p>{tr("在当前范围内没有匹配项。", "No matches in this scope.")}</p>
          )}
        </div>
      ) : !current ? (
        <>
          <div className="atlas-scroll">
            <div className="atlas-field" style={{ height }}>
              <svg viewBox={`0 0 1000 ${height}`} preserveAspectRatio="none" aria-hidden="true">
                {bridges.map(({ o, links }, i) =>
                  links.map((g) => {
                    const p = pos.find((v) => v.g === g)!;
                    const y = height / 2 + (i - (bridges.length - 1) / 2) * 72;
                    return (
                      <path
                        key={o.id + g.key}
                        className={
                          highlight
                            ? highlight !== o.id && highlight !== g.key
                              ? "is-muted"
                              : "is-active"
                            : "member-link"
                        }
                        d={`M ${p.x} ${p.y} C ${p.x < 500 ? 425 : 575} ${p.y}, ${p.x < 500 ? 370 : 630} ${y}, 500 ${y}`}
                      />
                    );
                  }),
                )}
                {[...cross.values()].map(({ a, b }) => (
                  <path
                    key={a + "-" + b}
                    className="cross-link"
                    d={`M ${pos[a].x} ${pos[a].y} L ${pos[b].x} ${pos[b].y}`}
                  />
                ))}
              </svg>
              {pos.map(({ g, x, y }) => {
                const list = members(g);
                const internal = edges.filter(
                  (e) =>
                    e.kind === "relation" &&
                    g.ids.has(e.source) &&
                    g.ids.has(e.target) &&
                    (!g.view?.relation_names?.length || g.view.relation_names.includes(e.label)),
                );
                const anchor =
                  list.find(
                    (o) => !sharedIds.has(o.id) && internal.some((e) => e.source === o.id || e.target === o.id),
                  ) || list[0];
                const neighbors = new Set(
                  internal.flatMap((e) =>
                    e.source === anchor.id ? [e.target] : e.target === anchor.id ? [e.source] : [],
                  ),
                );
                const examples = [
                  anchor,
                  ...list.filter((o) => o !== anchor && neighbors.has(o.id)),
                  ...list.filter((o) => o !== anchor && !neighbors.has(o.id)),
                ].slice(0, 3);
                const drift = list.filter((o) => o.drift_status !== "healthy").length;
                return (
                  <div
                    key={g.key}
                    className={
                      "atlas-cluster" +
                      (highlight && !g.ids.has(highlight) && highlight !== g.key ? " quiet" : "")
                    }
                    style={{ left: x / 10 + "%", top: y }}
                    onMouseEnter={() => setHighlight(g.key)}
                    onMouseLeave={() => setHighlight("")}
                  >
                    <button className="cluster-title" onClick={() => open(g.key)}>
                      <strong>{g.title}</strong>
                      <small>{tr(`${list.length} 类`, `${list.length} types`)}</small>
                      <ArrowUpRight size={15} />
                    </button>
                    <div className="cluster-topology">
                      <svg viewBox="0 0 300 64" preserveAspectRatio="none" aria-hidden="true">
                        {examples
                          .slice(1)
                          .map(
                            (n, i) =>
                              neighbors.has(n.id) && (
                                <path
                                  key={n.id}
                                  className="cluster-edge"
                                  d={`M150 12 L${i === 0 ? 69 : 231} 49`}
                                />
                              ),
                          )}
                      </svg>
                      {examples.map((o, i) => (
                        <button
                          className={`cluster-object slot-${i}`}
                          title={businessName(o)}
                          onClick={() => {
                            open(g.key);
                            move(o.id);
                          }}
                          key={o.id}
                        >
                          {businessName(o)}
                        </button>
                      ))}
                    </div>
                    {drift > 0 && <b>{tr(`${drift} 项待核验`, `${drift} to verify`)}</b>}
                  </div>
                );
              })}
              {bridges.map(({ o, links }, i) => (
                <button
                  className={
                    "atlas-shared" +
                    (highlight === o.id || links.some((g) => g.key === highlight) ? " active" : "")
                  }
                  key={o.id}
                  onMouseEnter={() => setHighlight(o.id)}
                  onMouseLeave={() => setHighlight("")}
                  onFocus={() => setHighlight(o.id)}
                  onBlur={() => setHighlight("")}
                  onClick={() => select(o.id)}
                  style={{ top: height / 2 + (i - (bridges.length - 1) / 2) * 72 }}
                >
                  {businessName(o)}
                  <small>{tr(`${links.length} 个分组共用`, `Across ${links.length} groups`)}</small>
                </button>
              ))}
              {groups.length > 1 && !shared.length && (
                <div className="atlas-cross">
                  {[...cross.values()].slice(0, 4).map(({ edges: [e] }) => (
                    <button key={e.id} onClick={() => selectEdge(e.id)}>
                      {e.source_display_name} → {e.target_display_name}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div className="atlas-legend">
            <Network size={16} />
            {shared.length
              ? tr(
                  "共用对象连接多个业务视图。打开分组查看实际业务关系。",
                  "Shared objects connect business views. Open a group to follow its relationships.",
                )
              : tr("打开业务分组查看对象、指标及关系", "Open a group to explore objects and their relationships")}
            {pageCount > 1 && (
              <span>
                <button disabled={!index} onClick={() => setPage(index - 1)} aria-label="Previous">
                  <ChevronLeft size={16} />
                </button>
                {index + 1} / {pageCount}
                <button disabled={index + 1 >= pageCount} onClick={() => setPage(index + 1)} aria-label="Next">
                  <ChevronRight size={16} />
                </button>
              </span>
            )}
          </div>
          {shared.length > visibleCount && (
            <details className="atlas-more">
              <summary>{tr(`全部共用对象 · ${shared.length}`, `All shared objects · ${shared.length}`)}</summary>
              <div className="atlas-picker">
                {shared.map(({ o }) => (
                  <button key={o.id} onClick={() => select(o.id)}>
                    {businessName(o)}
                  </button>
                ))}
              </div>
            </details>
          )}
        </>
      ) : (
        <div className="atlas-explore">
          <div className="atlas-picker">
            {currentNodes.map((o) => (
              <button key={o.id} aria-pressed={center === o} onClick={() => move(o.id)}>
                {businessName(o)}
              </button>
            ))}
          </div>
          {center && (
            <div className="atlas-neighbors">
              <div className="atlas-center">
                <button onClick={() => select(center.id)}>
                  {businessName(center)}
                  <ArrowUpRight size={17} />
                </button>
                <p>{center.description}</p>
                {center.rules.map((r) => (
                  <details key={r.name}>
                    <summary>
                      {tr("规则 · ", "Rule · ")}
                      {r.description || r.name}
                    </summary>
                    <code>{r.expression}</code>
                  </details>
                ))}
              </div>
              <div className="atlas-branches">
                {relations.map((e) => {
                  const out = e.source === center.id;
                  const n = objectsById.get(out ? e.target : e.source)!;
                  return (
                    <div className="atlas-branch" key={e.id}>
                      <button className="atlas-verb" onClick={() => selectEdge(e.id)}>
                        {!out && <ArrowLeft size={16} />}
                        {lang === "en" ? e.display_name_en || e.label : e.display_name || e.label}
                        {out && <ArrowRight size={16} />}
                      </button>
                      <button onClick={() => move(n.id)}>{businessName(n)}</button>
                    </div>
                  );
                })}
                {!relations.length && (
                  <p>{tr("当前范围内尚无已发布的邻接关系。", "No published connections in this scope.")}</p>
                )}
              </div>
            </div>
          )}
        </div>
      )}
      {!search && (
        <div className="atlas-footer">
          {viewMetrics.map((m) => (
            <button key={m.id} onClick={() => select(m.id)}>
              {businessName(m)} <small>{m.unit}</small>
            </button>
          ))}
          <button onClick={() => ask()}>
            {tr("去问答", "Ask a question")} <ArrowUpRight size={15} />
          </button>
        </div>
      )}
    </div>
  );
}
