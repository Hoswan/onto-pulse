import { useMemo } from "react";
import { Boxes, Compass, GitFork, Layers } from "lucide-react";
import { useI18n } from "../i18n";
import type { LivingClassNode, LivingEdge } from "../types";

interface Props {
  classes: LivingClassNode[];
  edges: LivingEdge[];
  selectedNodeId: string | null;
  onSelectNode: (nodeId: string) => void;
  onOpenFocusGraph: (nodeId: string) => void;
  onFilterDomainInCatalog: (domain: string) => void;
}

export function OntologyDomainMatrixView({
  classes,
  edges,
  selectedNodeId,
  onSelectNode,
  onOpenFocusGraph,
  onFilterDomainInCatalog,
}: Props) {
  const { tr } = useI18n();

  const relEdges = useMemo(() => edges.filter((e) => e.kind === "relation"), [edges]);

  const classById = useMemo(() => new Map(classes.map((c) => [c.id, c])), [classes]);

  const degreeMap = useMemo(() => {
    const m = new Map<string, number>();
    for (const e of relEdges) {
      m.set(e.source, (m.get(e.source) ?? 0) + 1);
      m.set(e.target, (m.get(e.target) ?? 0) + 1);
    }
    return m;
  }, [relEdges]);

  const domainClusters = useMemo(() => {
    const map = new Map<
      string,
      {
        domain: string;
        objects: LivingClassNode[];
        internalEdges: number;
        crossEdges: number;
      }
    >();
    for (const c of classes) {
      const dom = c.domain_tag || "general";
      if (!map.has(dom)) {
        map.set(dom, { domain: dom, objects: [], internalEdges: 0, crossEdges: 0 });
      }
      map.get(dom)!.objects.push(c);
    }
    for (const e of relEdges) {
      const s = classById.get(e.source);
      const t = classById.get(e.target);
      if (!s || !t) continue;
      const sd = s.domain_tag || "general";
      const td = t.domain_tag || "general";
      if (sd === td) {
        map.get(sd)!.internalEdges += 1;
      } else {
        map.get(sd)!.crossEdges += 1;
        map.get(td)!.crossEdges += 1;
      }
    }
    return Array.from(map.values())
      .map((cluster) => ({
        ...cluster,
        hubs: [...cluster.objects]
          .sort((a, b) => (degreeMap.get(b.id) ?? 0) - (degreeMap.get(a.id) ?? 0))
          .slice(0, 4),
      }))
      .sort((a, b) => b.objects.length - a.objects.length);
  }, [classes, relEdges, classById, degreeMap]);

  // Top 20 highest-degree objects for crisp adjacency matrix overview
  const matrixObjects = useMemo(() => {
    return [...classes]
      .sort((a, b) => (degreeMap.get(b.id) ?? 0) - (degreeMap.get(a.id) ?? 0) || a.name.localeCompare(b.name))
      .slice(0, 20);
  }, [classes, degreeMap]);

  const cellMap = useMemo(() => {
    const m = new Map<string, LivingEdge[]>();
    for (const e of relEdges) {
      const key = `${e.source}::${e.target}`;
      const arr = m.get(key) ?? [];
      arr.push(e);
      m.set(key, arr);
    }
    return m;
  }, [relEdges]);

  const maxCellCount = useMemo(() => {
    let max = 1;
    for (const arr of cellMap.values()) {
      if (arr.length > max) max = arr.length;
    }
    return max;
  }, [cellMap]);

  return (
    <div className="matrix-view-scroll">
      {/* Section 1: Domain Cluster Overview */}
      <section className="matrix-section">
        <div className="matrix-section-head">
          <div>
            <h3>
              <Layers size={15} strokeWidth={1.6} />{" "}
              {tr(`业务域聚合视图（${domainClusters.length} 个域）`, `Domain Clusters (${domainClusters.length})`)}
            </h3>
            <p>
              {tr(
                "按业务域鸟瞰核心枢纽对象与跨域依赖，点击任意域下钻目录，或点击枢纽对象打开 1 跳焦点子图。",
                "Bird's-eye overview of domain boundaries and hub objects. Click a domain to inspect its catalog, or a hub object to open its 1-hop Focus Graph.",
              )}
            </p>
          </div>
        </div>

        <div className="domain-cluster-grid">
          {domainClusters.map((cluster) => (
            <div key={cluster.domain} className="domain-cluster-card">
              <div className="domain-cluster-top">
                <div>
                  <div className="domain-cluster-title">{cluster.domain}</div>
                  <div className="domain-cluster-meta tabular">
                    <span>
                      <Boxes size={12} strokeWidth={1.6} />{" "}
                      {tr(
                        `${cluster.objects.length} 对象`,
                        `${cluster.objects.length} ${cluster.objects.length === 1 ? "object" : "objects"}`,
                      )}
                    </span>
                    <span>·</span>
                    <span>
                      <GitFork size={12} strokeWidth={1.6} />{" "}
                      {tr(`域内 ${cluster.internalEdges} / 跨域 ${cluster.crossEdges}`, `${cluster.internalEdges} internal / ${cluster.crossEdges} cross`)}
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => onFilterDomainInCatalog(cluster.domain)}
                >
                  {tr("查看目录", "Catalog")}
                </button>
              </div>
              <div className="domain-hub-list">
                {cluster.hubs.map((hub) => {
                  const deg = degreeMap.get(hub.id) ?? 0;
                  return (
                    <button
                      key={hub.id}
                      type="button"
                      className={`domain-hub-chip ${hub.id === selectedNodeId ? "is-selected" : ""}`}
                      onClick={() => onSelectNode(hub.id)}
                      onDoubleClick={() => onOpenFocusGraph(hub.id)}
                      title={tr("单击查看详情，双击打开 1 跳焦点子图", "Click to inspect, double-click to open 1-hop Focus Graph")}
                    >
                      <span className="mono">{hub.name}</span>
                      <span className="domain-hub-deg tabular mono">{deg}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Section 2: Interactive Object x Object Relation Adjacency Matrix */}
      <section className="matrix-section">
        <div className="matrix-section-head">
          <div>
            <h3>
              <GitFork size={15} strokeWidth={1.6} />{" "}
              {tr(
                `对象关系邻接矩阵（按关联度展示 Top ${matrixObjects.length} 对象）`,
                `Relation Adjacency Matrix (Top ${matrixObjects.length} Objects by Degree)`,
              )}
            </h3>
            <p>
              {tr(
                "行 = 起点对象，列 = 终点对象，数字表示两点间的关系边数量（如多角色外键）。点击任意非空格子立即打开焦点子图。",
                "Rows = source object, columns = target object, cell value = relation count between them. Click any populated cell to jump to its Focus Graph.",
              )}
            </p>
          </div>
        </div>

        {matrixObjects.length === 0 ? (
          <div className="catalog-empty">{tr("暂无可展示的对象关系。", "No relations to display.")}</div>
        ) : (
          <div className="adj-matrix-wrap">
            <table className="adj-matrix">
              <thead>
                <tr>
                  <th className="adj-corner">{tr("起点 \\ 终点", "Source \\ Target")}</th>
                  {matrixObjects.map((col) => (
                    <th key={col.id} className="adj-col-head" title={`${col.name} (${col.display_name})`}>
                      <button
                        type="button"
                        className="adj-head-btn mono"
                        onClick={() => onSelectNode(col.id)}
                      >
                        {col.name}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrixObjects.map((row) => (
                  <tr key={row.id} className={row.id === selectedNodeId ? "is-row-selected" : ""}>
                    <th className="adj-row-head">
                      <button
                        type="button"
                        className="adj-row-btn"
                        onClick={() => onSelectNode(row.id)}
                        onDoubleClick={() => onOpenFocusGraph(row.id)}
                      >
                        <span className="mono">{row.name}</span>
                        <Compass size={11} strokeWidth={1.6} className="adj-row-jump" />
                      </button>
                    </th>
                    {matrixObjects.map((col) => {
                      const pair = cellMap.get(`${row.id}::${col.id}`) || [];
                      const isSelf = row.id === col.id;
                      const intensity = pair.length > 0 ? Math.max(0.18, pair.length / maxCellCount) : 0;
                      const tip =
                        pair.length > 0
                          ? `${row.name} → ${col.name} (${pair.length}):\n` +
                            pair.map((e) => `• ${e.label} (${e.cardinality})`).join("\n")
                          : `${row.name} → ${col.name}: 0`;
                      return (
                        <td
                          key={col.id}
                          className={`adj-cell ${isSelf ? "is-self" : ""} ${pair.length > 0 ? "has-rel" : ""}`}
                          title={tip}
                          style={
                            pair.length > 0
                              ? {
                                  backgroundColor: `rgba(37, 99, 235, ${Math.min(0.85, 0.12 + intensity * 0.65).toFixed(2)})`,
                                  color: intensity > 0.55 ? "#ffffff" : "var(--ink-primary)",
                                }
                              : undefined
                          }
                          onClick={() => {
                            if (pair.length > 0) {
                              onOpenFocusGraph(row.id);
                            } else {
                              onSelectNode(row.id);
                            }
                          }}
                        >
                          {pair.length > 0 ? (
                            <span className="tabular mono">{pair.length}</span>
                          ) : isSelf ? (
                            <span className="adj-self-dot" />
                          ) : null}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
