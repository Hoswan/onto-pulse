import { useMemo, useState } from "react";
import {
  ArrowUpDown,
  BarChart3,
  Boxes,
  Compass,
  GitFork,
  Layers,
  Lock,
  Search,
  ShieldAlert,
  Terminal,
} from "lucide-react";
import { useI18n } from "../i18n";
import type { LivingClassNode, LivingEdge, LivingMetricNode } from "../types";

type SortKey = "name" | "degree" | "rows" | "hits" | "props";

const SOURCE_BADGE_MAP: Record<string, string> = {
  postgres: "PG",
  mysql: "MySQL",
  sqlite: "SQLite",
  duckdb: "DuckDB",
  codebase: "Code",
  documents: "Docs",
  rest_api: "REST",
  mcp_server: "MCP",
};

interface Props {
  classes: LivingClassNode[];
  metrics: LivingMetricNode[];
  edges: LivingEdge[];
  selectedNodeId: string | null;
  domainFilter: string;
  onDomainFilterChange: (domain: string) => void;
  onSelectNode: (nodeId: string) => void;
  onOpenFocusGraph: (nodeId: string) => void;
}

export function OntologyCatalogView({
  classes,
  metrics,
  edges,
  selectedNodeId,
  domainFilter,
  onDomainFilterChange,
  onSelectNode,
  onOpenFocusGraph,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const [search, setSearch] = useState("");
  const [kindTab, setKindTab] = useState<"objects" | "metrics">("objects");
  const [sortBy, setSortBy] = useState<SortKey>("degree");
  const [sortAsc, setSortAsc] = useState(false);

  const degreeMap = useMemo(() => {
    const m = new Map<string, number>();
    for (const e of edges) {
      if (e.kind !== "relation") continue;
      m.set(e.source, (m.get(e.source) ?? 0) + 1);
      m.set(e.target, (m.get(e.target) ?? 0) + 1);
    }
    return m;
  }, [edges]);

  const domains = useMemo(() => {
    const counts = new Map<string, number>();
    for (const c of classes) {
      const d = c.domain_tag || "general";
      counts.set(d, (counts.get(d) ?? 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [classes]);

  const filteredClasses = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = classes.filter((c) => {
      if (domainFilter !== "__all__" && (c.domain_tag || "general") !== domainFilter) {
        return false;
      }
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        (c.display_name || "").toLowerCase().includes(q) ||
        (c.primary_table || "").toLowerCase().includes(q) ||
        (c.description || "").toLowerCase().includes(q) ||
        c.properties.some((p) => p.name.toLowerCase().includes(q))
      );
    });
    const dir = sortAsc ? 1 : -1;
    return [...list].sort((a, b) => {
      if (sortBy === "name") return a.name.localeCompare(b.name) * dir;
      if (sortBy === "degree") return ((degreeMap.get(a.id) ?? 0) - (degreeMap.get(b.id) ?? 0)) * dir;
      if (sortBy === "rows") return ((a.row_count ?? -1) - (b.row_count ?? -1)) * dir;
      if (sortBy === "hits") return (a.usage_hits - b.usage_hits) * dir;
      return (a.properties.length - b.properties.length) * dir;
    });
  }, [classes, domainFilter, search, sortBy, sortAsc, degreeMap]);

  const filteredMetrics = useMemo(() => {
    const q = search.trim().toLowerCase();
    return metrics.filter((m) => {
      if (!q) return true;
      return (
        m.name.toLowerCase().includes(q) ||
        (m.display_name || "").toLowerCase().includes(q) ||
        (m.description || "").toLowerCase().includes(q)
      );
    });
  }, [metrics, search]);

  const toggleSort = (key: SortKey) => {
    if (sortBy === key) {
      setSortAsc((v) => !v);
    } else {
      setSortBy(key);
      setSortAsc(key === "name");
    }
  };

  return (
    <div className="catalog-explorer">
      {/* Left Domain Facet Rail */}
      <aside className="catalog-facet-rail">
        <div className="catalog-facet-head">
          <Layers size={13} strokeWidth={1.6} />
          <span>{tr("业务域分组", "Domains")}</span>
        </div>
        <button
          type="button"
          className={`catalog-facet-item ${domainFilter === "__all__" ? "is-active" : ""}`}
          onClick={() => onDomainFilterChange("__all__")}
        >
          <span>{tr("全部业务域", "All Domains")}</span>
          <span className="tabular mono">{classes.length}</span>
        </button>
        {domains.map(([dom, count]) => (
          <button
            key={dom}
            type="button"
            className={`catalog-facet-item ${domainFilter === dom ? "is-active" : ""}`}
            onClick={() => onDomainFilterChange(dom)}
          >
            <span className="catalog-facet-name" title={dom}>
              {dom}
            </span>
            <span className="tabular mono">{count}</span>
          </button>
        ))}
      </aside>

      {/* Center High-Density Directory Table */}
      <div className="catalog-main">
        <div className="catalog-toolbar">
          <div className="catalog-search-box">
            <Search size={14} strokeWidth={1.6} />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={tr(
                "搜索对象名、中文名、属性名或物理表…",
                "Filter objects, properties, physical tables, or metrics…",
              )}
            />
          </div>
          <div className="segmented-control" role="tablist">
            <button
              type="button"
              className={`seg-btn ${kindTab === "objects" ? "active" : ""}`}
              onClick={() => setKindTab("objects")}
            >
              <Boxes size={12} strokeWidth={1.6} style={{ marginRight: 4, verticalAlign: "-1px" }} />
              {tr(`业务对象 (${filteredClasses.length})`, `Objects (${filteredClasses.length})`)}
            </button>
            <button
              type="button"
              className={`seg-btn ${kindTab === "metrics" ? "active" : ""}`}
              onClick={() => setKindTab("metrics")}
            >
              <BarChart3 size={12} strokeWidth={1.6} style={{ marginRight: 4, verticalAlign: "-1px" }} />
              {tr(`治理指标 (${filteredMetrics.length})`, `Metrics (${filteredMetrics.length})`)}
            </button>
          </div>
        </div>

        <div className="catalog-table-scroll">
          {kindTab === "objects" ? (
            filteredClasses.length === 0 ? (
              <div className="catalog-empty">
                {tr("当前筛选条件下暂无匹配的业务对象。", "No objects match the current filter.")}
              </div>
            ) : (
              <table className="catalog-table">
                <thead>
                  <tr>
                    <th>
                      <button type="button" className="catalog-sort-btn" onClick={() => toggleSort("name")}>
                        {tr("对象", "Object")} <ArrowUpDown size={11} />
                      </button>
                    </th>
                    <th>{tr("物理来源", "Source")}</th>
                    <th className="num">
                      <button type="button" className="catalog-sort-btn" onClick={() => toggleSort("props")}>
                        {tr("属性", "Props")} <ArrowUpDown size={11} />
                      </button>
                    </th>
                    <th className="num">
                      <button type="button" className="catalog-sort-btn" onClick={() => toggleSort("degree")}>
                        {tr("关系", "Rels")} <ArrowUpDown size={11} />
                      </button>
                    </th>
                    <th className="num">{tr("算子", "Ops")}</th>
                    <th className="num">
                      <button type="button" className="catalog-sort-btn" onClick={() => toggleSort("rows")}>
                        {tr("行数", "Rows")} <ArrowUpDown size={11} />
                      </button>
                    </th>
                    <th style={{ width: 76, textAlign: "right" }}>{tr("图谱", "Graph")}</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredClasses.map((c) => {
                    const isSelected = c.id === selectedNodeId;
                    const piiCount = c.properties.filter((p) => p.is_pii).length;
                    const relDegree = degreeMap.get(c.id) ?? 0;
                    const opsCount = c.operators?.length ?? 0;
                    const dotClass =
                      c.drift_status === "drifted"
                        ? "negative"
                        : c.drift_status === "pending_review"
                        ? "warning"
                        : "positive";
                    return (
                      <tr
                        key={c.id}
                        className={isSelected ? "is-selected" : ""}
                        onClick={() => onSelectNode(c.id)}
                      >
                        <td>
                          <div className="catalog-obj-cell">
                            <span className={`status-dot ${dotClass}`} />
                            <div className="catalog-obj-names">
                              <div className="catalog-obj-primary">
                                <span className="mono">{c.name}</span>
                                {c.human_pinned && <Lock size={11} strokeWidth={1.6} color="var(--ink-muted)" />}
                              </div>
                              <div className="catalog-obj-sub">
                                {c.display_name !== c.name ? c.display_name : c.domain_tag}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td>
                          <div className="catalog-src-cell">
                            <div className="catalog-src-badges">
                              {c.source_kinds.slice(0, 2).map((sk) => (
                                <span key={sk} className="living-source-pill">
                                  {SOURCE_BADGE_MAP[sk] || sk}
                                </span>
                              ))}
                            </div>
                            {c.primary_table && (
                              <span className="mono catalog-table-name" title={c.primary_table}>
                                {c.primary_table}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="num tabular mono">
                          <span>{c.properties.length}</span>
                          {piiCount > 0 && (
                            <span className="pii-mini" title={tr(`${piiCount} 个敏感字段`, `${piiCount} PII fields`)}>
                              <ShieldAlert size={9} strokeWidth={1.8} /> {piiCount}
                            </span>
                          )}
                        </td>
                        <td className="num tabular mono">
                          <span className="catalog-inline-stat">
                            <GitFork size={11} strokeWidth={1.6} /> {relDegree}
                          </span>
                        </td>
                        <td className="num tabular mono">
                          <span className="catalog-inline-stat" title={tr("算子 / 指标", "Operators / Metrics")}>
                            <Terminal size={11} strokeWidth={1.6} /> {opsCount} · {c.dependent_metrics.length}
                          </span>
                        </td>
                        <td className="num tabular mono">
                          {c.row_count !== null ? c.row_count.toLocaleString(locale) : "—"}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm catalog-focus-btn"
                            title={tr("以此对象为中心打开焦点子图", "Open 1-hop Focus Graph centered on this object")}
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenFocusGraph(c.id);
                            }}
                          >
                            <Compass size={13} strokeWidth={1.6} /> {tr("子图", "Focus")}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )
          ) : filteredMetrics.length === 0 ? (
            <div className="catalog-empty">
              {tr("当前空间尚未发布治理指标。", "No published governed metrics match.")}
            </div>
          ) : (
            <table className="catalog-table">
              <thead>
                <tr>
                  <th>{tr("治理指标", "Metric")}</th>
                  <th>{tr("依赖对象", "Dependent Objects")}</th>
                  <th className="num">{tr("实时值", "Live Value")}</th>
                  <th className="num">{tr("调用次数", "Hits")}</th>
                  <th style={{ width: 92, textAlign: "right" }}>{tr("血缘", "Lineage")}</th>
                </tr>
              </thead>
              <tbody>
                {filteredMetrics.map((m) => {
                  const isSelected = m.id === selectedNodeId;
                  return (
                    <tr
                      key={m.id}
                      className={isSelected ? "is-selected" : ""}
                      onClick={() => onSelectNode(m.id)}
                    >
                      <td>
                        <div className="catalog-obj-cell">
                          <span className="status-dot positive" />
                          <div className="catalog-obj-names">
                            <div className="catalog-obj-primary mono">{m.name}</div>
                            {m.display_name !== m.name && (
                              <div className="catalog-obj-sub">{m.display_name}</div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="catalog-src-cell">
                          {m.dependent_classes.slice(0, 3).map((cls) => (
                            <span key={cls} className="living-source-pill mono">
                              {cls}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="num tabular mono" style={{ fontWeight: 600 }}>
                        {m.live_value !== null && m.live_value !== undefined
                          ? `${m.live_value} ${m.unit || ""}`.trim()
                          : "—"}
                      </td>
                      <td className="num tabular mono">{m.usage_hits}</td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm catalog-focus-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenFocusGraph(m.id);
                          }}
                        >
                          <Compass size={13} strokeWidth={1.6} /> {tr("子图", "Focus")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
