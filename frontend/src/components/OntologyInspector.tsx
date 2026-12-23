import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  Boxes,
  Check,
  Compass,
  Copy,
  Database,
  GitFork,
  Lock,
  Maximize2,
  Minimize2,
  RefreshCw,
  Search,
  ShieldAlert,
  Terminal,
  X,
} from "lucide-react";
import { useI18n } from "../i18n";
import type {
  KnowledgeDocDetail,
  LivingClassNode,
  LivingEdge,
  LivingMetricNode,
} from "../types";
import { MarkdownText } from "./MarkdownText";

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

type ObjectInspectorTab = "overview" | "properties" | "relations" | "ops";
type MetricInspectorTab = "overview" | "lineage";

export function formatRelationTitle(edge: LivingEdge, lang: "zh" | "en"): string {
  if (edge.kind === "measures") {
    return lang === "en" ? "Measures" : edge.label || "度量聚合";
  }
  if (lang === "en") {
    return edge.display_name_en || edge.label;
  }
  return edge.display_name || edge.label;
}

function formatMetricValue(val: unknown, locale: string): string {
  if (val === null || val === undefined) return "—";
  if (typeof val === "number") {
    if (Math.abs(val) >= 1000) {
      return val.toLocaleString(locale, { maximumFractionDigits: 2 });
    }
    return Number.isInteger(val) ? String(val) : val.toFixed(2);
  }
  return String(val);
}

interface ConnectedRelationItem {
  edge: LivingEdge;
  id: string;
  label: string;
  displayTitle: string;
  cardinality: string;
  outgoing: boolean;
  peerId: string;
  peerName: string;
  peerDisplayName: string;
}

interface Props {
  selectedClass: LivingClassNode | null;
  selectedMetric: LivingMetricNode | null;
  selectedEdge: LivingEdge | null;
  classes: LivingClassNode[];
  selectedClassRelations: ConnectedRelationItem[];
  selectedWiki: KnowledgeDocDetail | null;
  wikiLoading: boolean;
  wikiEditing: boolean;
  wikiDraft: string;
  wikiSaving: boolean;
  pulsing: boolean;
  expanded: boolean;
  onToggleExpanded: () => void;
  onSetWikiEditing: (val: boolean | ((prev: boolean) => boolean)) => void;
  onSetWikiDraft: (val: string) => void;
  onSaveInlineWiki: () => void;
  onSelectNode: (nodeId: string) => void;
  onSelectEdge: (edgeId: string) => void;
  onOpenFocusOnNode: (nodeId: string) => void;
  onPulse: () => void;
  onJumpToPlayground: (prefillQuestion?: string) => void;
  onClose?: () => void;
}

export function OntologyInspector({
  selectedClass,
  selectedMetric,
  selectedEdge,
  classes,
  selectedClassRelations,
  selectedWiki,
  wikiLoading,
  wikiEditing,
  wikiDraft,
  wikiSaving,
  pulsing,
  expanded,
  onToggleExpanded,
  onSetWikiEditing,
  onSetWikiDraft,
  onSaveInlineWiki,
  onSelectNode,
  onSelectEdge,
  onOpenFocusOnNode,
  onPulse,
  onJumpToPlayground,
  onClose,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";

  const [objTab, setObjTab] = useState<ObjectInspectorTab>("overview");
  const [metTab, setMetTab] = useState<MetricInspectorTab>("overview");
  const [propQuery, setPropQuery] = useState("");
  const [piiOnly, setPiiOnly] = useState(false);
  const [copiedCli, setCopiedCli] = useState(false);

  const isOpen = Boolean(selectedClass || selectedMetric || selectedEdge);
  useEffect(() => {
    if (!isOpen || !onClose) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, onClose]);

  // Reset per-object search filters when switching selected object
  useEffect(() => {
    setPropQuery("");
    setPiiOnly(false);
  }, [selectedClass?.id]);

  // If ops tab has nothing for the newly selected object, bounce back to overview
  useEffect(() => {
    if (!selectedClass) return;
    const opsTotal =
      (selectedClass.operators?.length ?? 0) +
      selectedClass.rules.length +
      selectedClass.groundings.length;
    if (objTab === "ops" && opsTotal === 0) {
      setObjTab("overview");
    }
  }, [selectedClass, objTab]);

  const classById = useMemo(() => new Map(classes.map((c) => [c.id, c])), [classes]);

  const filteredProps = useMemo(() => {
    if (!selectedClass) return [];
    const q = propQuery.trim().toLowerCase();
    return selectedClass.properties.filter((pr) => {
      if (piiOnly && !pr.is_pii) return false;
      if (!q) return true;
      return (
        pr.name.toLowerCase().includes(q) ||
        (pr.description || "").toLowerCase().includes(q) ||
        pr.xsd_type.toLowerCase().includes(q)
      );
    });
  }, [selectedClass, propQuery, piiOnly]);

  const piiCount = useMemo(
    () => (selectedClass ? selectedClass.properties.filter((p) => p.is_pii).length : 0),
    [selectedClass],
  );

  const renderWikiBlock = (defaultTitle: string, defaultDesc: string) => (
    <div className="inspector-section">
      <div className="inspector-sec-head-row">
        <div className="inspector-sec-label" style={{ margin: 0, display: "flex", alignItems: "center", gap: 5 }}>
          <BookOpen size={13} strokeWidth={1.6} /> {tr("概念 Wiki", "Concept Wiki")}
          {selectedWiki && (
            <span className="tag" style={{ fontSize: 10.5 }}>
              {selectedWiki.origin === "extracted"
                ? tr("文档提炼", "Extracted")
                : selectedWiki.origin === "synthesized"
                ? tr("自动生成", "Synthesized")
                : tr("人工维护", "Manual")}
            </span>
          )}
          {selectedWiki?.human_pinned && (
            <span className="tag" style={{ fontSize: 10.5 }}>{tr("已锁定", "Pinned")}</span>
          )}
          {selectedWiki?.is_stale && (
            <span className="tag tag-warning" style={{ fontSize: 10.5 }}>{tr("待复核", "Stale")}</span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          style={{ fontSize: 11.5, padding: "2px 8px", height: 24 }}
          onClick={() => {
            if (!wikiEditing) {
              onSetWikiDraft(
                selectedWiki?.content_markdown || `# ${defaultTitle}\n\n${defaultDesc || ""}\n`,
              );
            }
            onSetWikiEditing((v) => !v);
          }}
        >
          {wikiEditing ? tr("取消", "Cancel") : selectedWiki ? tr("编辑", "Edit") : tr("补充 Wiki", "Add Wiki")}
        </button>
      </div>
      {wikiEditing ? (
        <div style={{ display: "grid", gap: 6 }}>
          <textarea
            className="textarea mono"
            rows={8}
            style={{ minHeight: 200, fontSize: 12.5, lineHeight: 1.55 }}
            value={wikiDraft}
            onChange={(e) => onSetWikiDraft(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={wikiSaving}
            onClick={onSaveInlineWiki}
          >
            {tr("保存并人工锁定", "Save & Pin")}
          </button>
        </div>
      ) : wikiLoading ? (
        <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
          {tr("正在加载概念 Wiki…", "Loading Concept Wiki…")}
        </div>
      ) : selectedWiki ? (
        <div className="wiki-rendered-box">
          <MarkdownText content={selectedWiki.content_markdown} compact />
        </div>
      ) : (
        <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>
          {tr(
            "暂无概念 Wiki，点击「补充 Wiki」或运行 L1+L2 挖掘即可生成。",
            'No Concept Wiki yet. Click "Add Wiki" or run L1+L2 Mining to synthesize one.',
          )}
        </div>
      )}
    </div>
  );

  const expandBtn = (
    <div style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
      <button
        type="button"
        className="btn btn-ghost btn-icon inspector-expand-btn"
        title={expanded ? tr("收窄抽屉", "Narrow drawer") : tr("加宽抽屉", "Widen drawer")}
        aria-label={expanded ? tr("收窄抽屉", "Narrow drawer") : tr("加宽抽屉", "Widen drawer")}
        onClick={onToggleExpanded}
      >
        {expanded ? <Minimize2 size={14} strokeWidth={1.6} /> : <Maximize2 size={14} strokeWidth={1.6} />}
      </button>
      {onClose && (
        <button
          type="button"
          className="btn btn-ghost btn-icon"
          title={tr("关闭详情抽屉 (Esc)", "Close inspector drawer (Esc)")}
          aria-label={tr("关闭详情抽屉", "Close inspector drawer")}
          onClick={onClose}
        >
          <X size={15} strokeWidth={1.6} />
        </button>
      )}
    </div>
  );

  // 1. Relation Edge Detail Inspector
  if (selectedEdge) {
    const srcNode = classById.get(selectedEdge.source);
    const dstNode = classById.get(selectedEdge.target);
    const srcName = selectedEdge.source_class_name || srcNode?.name || selectedEdge.source;
    const srcDisplay = selectedEdge.source_display_name || srcNode?.display_name || srcName;
    const dstName = selectedEdge.target_class_name || dstNode?.name || selectedEdge.target;
    const dstDisplay = selectedEdge.target_display_name || dstNode?.display_name || dstName;
    const relTitle = formatRelationTitle(selectedEdge, lang);
    const isMeasures = selectedEdge.kind === "measures";
    const resSpec = selectedEdge.resolution_spec || {};
    const strategy = typeof resSpec.strategy === "string" ? resSpec.strategy : null;
    const sourceKey = typeof resSpec.source_key === "string" ? resSpec.source_key : null;
    const targetKey = typeof resSpec.target_key === "string" ? resSpec.target_key : null;
    const bridgeClass = typeof resSpec.bridge_class === "string" ? resSpec.bridge_class : null;
    const cliSnippet = `ontopulse query relation ${srcName} ${selectedEdge.label} --id <id>`;

    const handleCopyCli = () => {
      void navigator.clipboard?.writeText(cliSnippet);
      setCopiedCli(true);
      window.setTimeout(() => setCopiedCli(false), 1800);
    };

    return (
      <aside className={`living-inspector ${expanded ? "is-expanded" : ""}`}>
        <div className="inspector-scroll">
          <div className="inspector-head">
            <div className="inspector-head-top">
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <span className="tag tag-accent">
                  <GitFork size={11} strokeWidth={1.7} />{" "}
                  {isMeasures ? tr("指标血缘", "Metric Lineage") : tr("业务关系", "Relation")}
                </span>
                {!isMeasures && selectedEdge.cardinality && (
                  <span className="tag mono">{selectedEdge.cardinality}</span>
                )}
                {selectedEdge.human_pinned && (
                  <span className="tag">
                    <Lock size={10} strokeWidth={1.6} /> {tr("人工锁定", "Pinned")}
                  </span>
                )}
              </div>
              {expandBtn}
            </div>
            <h2 className="inspector-title">{relTitle}</h2>
            <div className="inspector-tech-sub">
              <span className="mono">{selectedEdge.label}</span>
              {selectedEdge.inverse_name && (
                <span className="mono" style={{ color: "var(--ink-muted)" }}>
                  · {tr("反向", "Inverse")}: {selectedEdge.inverse_name}
                </span>
              )}
            </div>
          </div>

          {/* Visual Endpoint Flow Card */}
          <div className="inspector-rel-flow">
            <button
              type="button"
              className="inspector-rel-endpoint"
              onClick={() => onSelectNode(selectedEdge.source)}
              title={tr("点击查看起点对象详情", "Click to inspect source object")}
            >
              <span className="inspector-rel-role">{tr("起点对象", "Source")}</span>
              <strong className="mono">{srcName}</strong>
              {srcDisplay !== srcName && <span className="inspector-rel-ep-sub">{srcDisplay}</span>}
            </button>
            <div className="inspector-rel-arrow">
              <ArrowRight size={15} strokeWidth={1.8} />
              {selectedEdge.cardinality && (
                <span className="mono">{selectedEdge.cardinality}</span>
              )}
            </div>
            <button
              type="button"
              className="inspector-rel-endpoint"
              onClick={() => onSelectNode(selectedEdge.target)}
              title={tr("点击查看终点对象详情", "Click to inspect target object")}
            >
              <span className="inspector-rel-role">{tr("终点对象", "Target")}</span>
              <strong className="mono">{dstName}</strong>
              {dstDisplay !== dstName && <span className="inspector-rel-ep-sub">{dstDisplay}</span>}
            </button>
          </div>

          {/* Business Semantics */}
          <div className="inspector-section">
            <div className="inspector-sec-label">{tr("关系业务说明", "Business Semantics")}</div>
            <MarkdownText
              content={
                selectedEdge.description ||
                tr(
                  `定义从 \`${srcName}\` 指向 \`${dstName}\` 的语义关系（基数 ${selectedEdge.cardinality || "N:1"}）。`,
                  `Directed semantic relationship from \`${srcName}\` to \`${dstName}\` (${selectedEdge.cardinality || "N:1"}).`,
                )
              }
              compact
            />
            {selectedEdge.aliases && selectedEdge.aliases.length > 0 && (
              <div className="inspector-chips" style={{ marginTop: 8 }}>
                {selectedEdge.aliases.map((al) => (
                  <span key={al} className="tag mono">
                    {al}
                  </span>
                ))}
              </div>
            )}
          </div>

          {/* Join & Runtime Resolution */}
          {!isMeasures && (
            <div className="inspector-section">
              <div className="inspector-sec-label">{tr("关联条件与运行态解析", "Join & Runtime Resolution")}</div>
              {selectedEdge.join_hint ? (
                <pre className="code-block" style={{ fontSize: 12, whiteSpace: "pre-wrap", margin: "0 0 8px" }}>
                  {selectedEdge.join_hint}
                </pre>
              ) : (
                <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
                  {tr("未声明显式 SQL Join 条件。", "No explicit SQL join hint declared.")}
                </div>
              )}

              {(strategy || sourceKey || targetKey || bridgeClass) && (
                <div className="inspector-kv-grid">
                  {strategy && (
                    <div className="inspector-kv-row">
                      <span>{tr("解析策略", "Strategy")}</span>
                      <span className="tag mono">{strategy}</span>
                    </div>
                  )}
                  {(sourceKey || targetKey) && (
                    <div className="inspector-kv-row">
                      <span>{tr("键值映射", "Key Mapping")}</span>
                      <span className="mono" style={{ fontSize: 11.5 }}>
                        {sourceKey || "?"} → {targetKey || "?"}
                      </span>
                    </div>
                  )}
                  {bridgeClass && (
                    <div className="inspector-kv-row">
                      <span>{tr("桥接对象", "Bridge Object")}</span>
                      <span className="mono" style={{ fontSize: 11.5 }}>{bridgeClass}</span>
                    </div>
                  )}
                </div>
              )}

              <div className="inspector-cli-snippet">
                <div className="inspector-cli-head">
                  <span>{tr("CLI 关系遍历示例", "CLI Relation Traversal")}</span>
                  <button type="button" className="btn btn-ghost btn-sm" style={{ height: 22, padding: "0 6px" }} onClick={handleCopyCli}>
                    {copiedCli ? <Check size={12} /> : <Copy size={12} />}
                    {copiedCli ? tr("已复制", "Copied") : tr("复制", "Copy")}
                  </button>
                </div>
                <code className="mono">{cliSnippet}</code>
              </div>
            </div>
          )}

          {/* Relation Concept Wiki */}
          {!isMeasures && renderWikiBlock(relTitle, selectedEdge.description || "")}
        </div>

        <div className="inspector-sticky-footer">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => onOpenFocusOnNode(selectedEdge.source)}
          >
            <Compass size={13} strokeWidth={1.6} /> {tr("聚焦起点", "Focus Source")}
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            style={{ flex: 1 }}
            onClick={() =>
              onJumpToPlayground(
                tr(
                  `查询 ${selectedEdge.source_display_name || selectedEdge.source_class_name || ""} 通过「${relTitle}」关联的 ${selectedEdge.target_display_name || selectedEdge.target_class_name || ""}`,
                  `Query ${selectedEdge.source_class_name || ""} linked via ${relTitle} to ${selectedEdge.target_class_name || ""}`,
                ),
              )
            }
          >
            <Search size={13} strokeWidth={1.6} /> {tr("在问答台试查", "Test in Query Desk")}
          </button>
        </div>
      </aside>
    );
  }

  // 2. Governed Metric Inspector
  if (selectedMetric) {
    return (
      <aside className={`living-inspector ${expanded ? "is-expanded" : ""}`}>
        <div className="inspector-head-sticky">
          <div className="inspector-head-top">
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span className="tag tag-accent">{tr("治理指标", "Governed Metric")}</span>
              <span className="tag">
                {selectedMetric.mined_by === "agent" ? tr("自动挖掘", "Auto-mined") : tr("手动补充", "Manual")}
              </span>
            </div>
            {expandBtn}
          </div>
          <h2 className="inspector-title">
            {selectedMetric.display_name || selectedMetric.name}
          </h2>
          {selectedMetric.display_name && selectedMetric.display_name !== selectedMetric.name && (
            <div className="inspector-tech-sub mono">{selectedMetric.name}</div>
          )}

          <div className="inspector-subtabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={metTab === "overview"}
              className={`inspector-subtab ${metTab === "overview" ? "is-active" : ""}`}
              onClick={() => setMetTab("overview")}
            >
              {tr("口径与 Wiki", "Overview & Wiki")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={metTab === "lineage"}
              className={`inspector-subtab ${metTab === "lineage" ? "is-active" : ""}`}
              onClick={() => setMetTab("lineage")}
            >
              {tr("SQL 与血缘", "SQL & Lineage")}
            </button>
          </div>
        </div>

        <div className="inspector-scroll">
          {metTab === "overview" ? (
            <>
              <div className="inspector-live-box">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                    {tr("当前实时值（直连只读）", "Live value (direct read-only)")}
                  </span>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    style={{ height: 24, padding: "0 6px" }}
                    disabled={pulsing}
                    onClick={onPulse}
                  >
                    <RefreshCw size={12} strokeWidth={1.6} /> {tr("刷新", "Refresh")}
                  </button>
                </div>
                <div className="inspector-live-num tabular">
                  {selectedMetric.live_value !== null && selectedMetric.live_value !== undefined
                    ? formatMetricValue(selectedMetric.live_value, locale)
                    : tr("未核验", "Not verified")}
                  {selectedMetric.unit && (
                    <span className="inspector-live-unit">{selectedMetric.unit}</span>
                  )}
                </div>
                {selectedMetric.execution_mode && (
                  <div className="tabular" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                    {tr(
                      `执行引擎：${selectedMetric.execution_mode} · ${selectedMetric.latency_ms} ms`,
                      `Engine: ${selectedMetric.execution_mode} · ${selectedMetric.latency_ms} ms`,
                    )}
                  </div>
                )}
                {selectedMetric.live_error && (
                  <div style={{ fontSize: 12, color: "var(--sem-negative)", marginTop: 4 }}>
                    {selectedMetric.live_error}
                  </div>
                )}
              </div>

              <div className="inspector-section">
                <div className="inspector-sec-label">{tr("业务语义与同义词", "Definition & Synonyms")}</div>
                <MarkdownText
                  content={
                    selectedMetric.description ||
                    tr("已发布的治理指标口径。", "Published governed metric definition.")
                  }
                  compact
                />
                {selectedMetric.synonyms.length > 0 && (
                  <div className="inspector-chips" style={{ marginTop: 8 }}>
                    {selectedMetric.synonyms.map((syn) => (
                      <span key={syn} className="tag">
                        {syn}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {renderWikiBlock(selectedMetric.display_name || selectedMetric.name, selectedMetric.description || "")}
            </>
          ) : (
            <>
              <div className="inspector-section">
                <div className="inspector-sec-label">{tr("依赖对象（血缘）", "Dependent Objects")}</div>
                {selectedMetric.dependent_class_ids.length > 0 ? (
                  <div className="inspector-chips">
                    {selectedMetric.dependent_class_ids.map((cid, i) => (
                      <button
                        type="button"
                        key={cid}
                        className="btn btn-sm"
                        onClick={() => onSelectNode(cid)}
                      >
                        <Boxes size={13} strokeWidth={1.6} />
                        {selectedMetric.dependent_classes[i] || cid}
                      </button>
                    ))}
                  </div>
                ) : (
                  <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                    {tr("基于底层物理表聚合", "Aggregated directly from physical tables")}
                  </div>
                )}
              </div>

              <div className="inspector-section">
                <div className="inspector-sec-label">
                  {tr("只读 SQL 表达式", "Read-Only SQL Expression")}
                </div>
                <pre className="code-block" style={{ fontSize: 12, whiteSpace: "pre-wrap" }}>
                  {selectedMetric.sql_expression}
                </pre>
              </div>
            </>
          )}
        </div>

        <div className="inspector-sticky-footer">
          <button type="button" className="btn btn-sm" onClick={() => onOpenFocusOnNode(selectedMetric.id)}>
            <Compass size={13} strokeWidth={1.6} /> {tr("1 跳血缘", "1-Hop Focus")}
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            style={{ flex: 1 }}
            onClick={() =>
              onJumpToPlayground(
                tr(
                  `查询指标 ${selectedMetric.display_name || selectedMetric.name}`,
                  `Query metric ${selectedMetric.display_name || selectedMetric.name}`,
                ),
              )
            }
          >
            <Search size={13} strokeWidth={1.6} /> {tr("在问答台试查", "Test in Query Desk")}
          </button>
        </div>
      </aside>
    );
  }

  // 3. Domain Object Inspector (Tabbed & Wide)
  if (selectedClass) {
    const opsCount = (selectedClass.operators?.length ?? 0) + selectedClass.rules.length;
    const opsAndLineageCount = opsCount + selectedClass.groundings.length;
    const primaryTitle =
      selectedClass.display_name && selectedClass.display_name !== selectedClass.name
        ? selectedClass.display_name
        : selectedClass.name;

    const outgoingRels = selectedClassRelations.filter((r) => r.outgoing);
    const incomingRels = selectedClassRelations.filter((r) => !r.outgoing);

    return (
      <aside className={`living-inspector ${expanded ? "is-expanded" : ""}`}>
        {/* Clean Pinned Header + Internal Sub-Tabs */}
        <div className="inspector-head-sticky">
          <div className="inspector-head-top">
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span className="tag">{tr("业务对象", "Object")} · {selectedClass.domain_tag}</span>
              <span className="tag mono">v{selectedClass.ontology_version}</span>
              {selectedClass.human_pinned && (
                <span className="tag">
                  <Lock size={10} strokeWidth={1.6} /> {tr("已锁定", "Pinned")}
                </span>
              )}
            </div>
            {expandBtn}
          </div>

          <h2 className="inspector-title">{primaryTitle}</h2>
          <div className="inspector-tech-sub">
            <span className="mono">{selectedClass.name}</span>
            {selectedClass.primary_table && (
              <>
                <span>·</span>
                <span className="mono" title={tr("物理表", "Physical table")}>
                  {selectedClass.primary_table}
                </span>
              </>
            )}
          </div>

          {/* Compact 1-line inline metadata strip (replaces noisy 3-box block) */}
          <div className="inspector-meta-line tabular">
            <span>
              <strong>
                {selectedClass.row_count !== null
                  ? selectedClass.row_count.toLocaleString(locale)
                  : tr("联邦", "Fed")}
              </strong>{" "}
              {tr("行", "rows")}
            </span>
            <span className="telemetry-sep">·</span>
            <span>
              <strong>{selectedClass.properties.length}</strong> {tr("属性", "props")}
            </span>
            <span className="telemetry-sep">·</span>
            <span>
              <strong>{selectedClassRelations.length}</strong> {tr("关系", "rels")}
            </span>
            {selectedClass.auto_sync_interval_minutes && (
              <>
                <span className="telemetry-sep">·</span>
                <span>
                  {tr(`每 ${selectedClass.auto_sync_interval_minutes}m 巡检`, `${selectedClass.auto_sync_interval_minutes}m sync`)}
                </span>
              </>
            )}
          </div>

          {/* 4 Focused Inspector Sub-Tabs */}
          <div className="inspector-subtabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={objTab === "overview"}
              className={`inspector-subtab ${objTab === "overview" ? "is-active" : ""}`}
              onClick={() => setObjTab("overview")}
            >
              {tr("概览", "Overview")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={objTab === "properties"}
              className={`inspector-subtab ${objTab === "properties" ? "is-active" : ""}`}
              onClick={() => setObjTab("properties")}
            >
              {tr("属性", "Props")}
              <span className="inspector-subtab-cnt tabular">{selectedClass.properties.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={objTab === "relations"}
              className={`inspector-subtab ${objTab === "relations" ? "is-active" : ""}`}
              onClick={() => setObjTab("relations")}
            >
              {tr("关系", "Rels")}
              <span className="inspector-subtab-cnt tabular">{selectedClassRelations.length}</span>
            </button>
            {opsAndLineageCount > 0 && (
              <button
                type="button"
                role="tab"
                aria-selected={objTab === "ops"}
                className={`inspector-subtab ${objTab === "ops" ? "is-active" : ""}`}
                onClick={() => setObjTab("ops")}
              >
                {tr("算子与溯源", "Ops & Sources")}
                <span className="inspector-subtab-cnt tabular">{opsAndLineageCount}</span>
              </button>
            )}
          </div>
        </div>

        {/* Focused Tab Body */}
        <div className="inspector-scroll">
          {objTab === "overview" && (
            <>
              {selectedClass.description && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">{tr("业务定义", "Business Definition")}</div>
                  <MarkdownText content={selectedClass.description} compact />
                </div>
              )}

              {renderWikiBlock(primaryTitle, selectedClass.description || "")}

              {selectedClass.dependent_metrics.length > 0 && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">
                    {tr(
                      `下游治理指标（${selectedClass.dependent_metrics.length}）`,
                      `Downstream Metrics (${selectedClass.dependent_metrics.length})`,
                    )}
                  </div>
                  <div style={{ display: "grid", gap: 6 }}>
                    {selectedClass.dependent_metrics.map((dm) => (
                      <button
                        type="button"
                        key={dm.metric_id}
                        className="inspector-impact-card"
                        onClick={() => onSelectNode(dm.node_id)}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          <BarChart3 size={14} strokeWidth={1.6} color="var(--accent)" />
                          <span className="mono" style={{ fontWeight: 500 }}>
                            {dm.name}
                          </span>
                        </div>
                        <span className="tabular mono" style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                          {dm.live_value !== null && dm.live_value !== undefined
                            ? `${formatMetricValue(dm.live_value, locale)} ${dm.unit}`.trim()
                            : dm.unit || tr("查看", "View")}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {selectedClass.source_kinds.length > 0 && (
                <div className="inspector-section">
                  <div className="inspector-sec-label">{tr("数据来源", "Data Sources")}</div>
                  <div className="inspector-chips">
                    {selectedClass.source_kinds.map((sk) => (
                      <span key={sk} className="living-source-pill">
                        {SOURCE_BADGE_MAP[sk] || sk}
                      </span>
                    ))}
                    {selectedClass.primary_table && (
                      <span className="tag mono">
                        <Database size={11} strokeWidth={1.6} /> {selectedClass.primary_table}
                      </span>
                    )}
                  </div>
                </div>
              )}
            </>
          )}

          {objTab === "properties" && (
            <div className="inspector-section" style={{ paddingTop: 0 }}>
              <div className="inspector-prop-toolbar">
                <div className="inspector-prop-search">
                  <Search size={13} strokeWidth={1.6} />
                  <input
                    type="text"
                    value={propQuery}
                    onChange={(e) => setPropQuery(e.target.value)}
                    placeholder={tr("搜索字段名、类型或说明…", "Filter properties…")}
                  />
                </div>
                {piiCount > 0 && (
                  <button
                    type="button"
                    className={`btn btn-sm ${piiOnly ? "btn-primary" : ""}`}
                    style={{ height: 30, padding: "0 10px", fontSize: 11.5 }}
                    onClick={() => setPiiOnly((v) => !v)}
                  >
                    <ShieldAlert size={12} strokeWidth={1.7} /> PII ({piiCount})
                  </button>
                )}
              </div>

              {filteredProps.length === 0 ? (
                <div style={{ fontSize: 12.5, color: "var(--ink-muted)", padding: "16px 0", textAlign: "center" }}>
                  {tr("没有匹配的属性字段。", "No matching properties.")}
                </div>
              ) : (
                <div style={{ display: "grid", gap: 6 }}>
                  {filteredProps.map((pr) => (
                    <div key={pr.name} className="inspector-prop-item">
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                        <span className="mono" style={{ fontSize: 12.5, fontWeight: 500, display: "inline-flex", alignItems: "center", gap: 5, minWidth: 0 }}>
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{pr.name}</span>
                          {pr.is_required && (
                            <span className="tag" style={{ fontSize: 10, height: 17, padding: "0 4px" }}>
                              {tr("必填", "REQ")}
                            </span>
                          )}
                          {pr.is_pii && (
                            <span className="pii-mini" title={tr("敏感 PII 字段", "Sensitive PII field")}>
                              <ShieldAlert size={10} strokeWidth={1.8} /> PII
                            </span>
                          )}
                        </span>
                        <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)", flexShrink: 0 }}>
                          {pr.xsd_type.replace("xsd:", "")}
                        </span>
                      </div>
                      {pr.description && (
                        <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 3 }}>
                          <MarkdownText content={pr.description} compact />
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {objTab === "relations" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {selectedClassRelations.length === 0 ? (
                <div style={{ fontSize: 12.5, color: "var(--ink-muted)", padding: "16px 0", textAlign: "center" }}>
                  {tr("该对象暂无已发布关联关系。", "No published relations for this object.")}
                </div>
              ) : (
                <>
                  {outgoingRels.length > 0 && (
                    <div className="inspector-section" style={{ paddingTop: 0 }}>
                      <div className="inspector-sec-label">
                        {tr(`出向关系（${outgoingRels.length}）`, `Outgoing (${outgoingRels.length})`)}
                      </div>
                      <div style={{ display: "grid", gap: 6 }}>
                        {outgoingRels.map((rel) => (
                          <div key={rel.id} className="inspector-rel-card">
                            <button
                              type="button"
                              className="inspector-rel-card-main"
                              onClick={() => onSelectEdge(rel.id)}
                              title={tr("点击查看关系详情", "Click to inspect relation details")}
                            >
                              <div className="inspector-rel-card-top">
                                <span className="inspector-rel-dir">→</span>
                                <span className="inspector-rel-title">{rel.displayTitle}</span>
                                <span className="tag mono" style={{ fontSize: 10, height: 18, padding: "0 5px" }}>
                                  {rel.cardinality}
                                </span>
                              </div>
                              <div className="inspector-rel-card-sub">
                                <span className="mono">{rel.label}</span>
                                <span>→</span>
                                <span className="mono" style={{ color: "var(--ink-primary)", fontWeight: 500 }}>
                                  {rel.peerName}
                                </span>
                              </div>
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon inspector-rel-jump-btn"
                              title={tr(`跳转到 ${rel.peerName}`, `Jump to ${rel.peerName}`)}
                              onClick={() => onOpenFocusOnNode(rel.peerId)}
                            >
                              <Compass size={13} strokeWidth={1.6} />
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {incomingRels.length > 0 && (
                    <div className="inspector-section" style={{ paddingTop: 0 }}>
                      <div className="inspector-sec-label">
                        {tr(`入向关系（${incomingRels.length}）`, `Incoming (${incomingRels.length})`)}
                      </div>
                      <div style={{ display: "grid", gap: 6 }}>
                        {incomingRels.map((rel) => (
                          <div key={rel.id} className="inspector-rel-card">
                            <button
                              type="button"
                              className="inspector-rel-card-main"
                              onClick={() => onSelectEdge(rel.id)}
                              title={tr("点击查看关系详情", "Click to inspect relation details")}
                            >
                              <div className="inspector-rel-card-top">
                                <span className="inspector-rel-dir">←</span>
                                <span className="inspector-rel-title">{rel.displayTitle}</span>
                                <span className="tag mono" style={{ fontSize: 10, height: 18, padding: "0 5px" }}>
                                  {rel.cardinality}
                                </span>
                              </div>
                              <div className="inspector-rel-card-sub">
                                <span className="mono" style={{ color: "var(--ink-primary)", fontWeight: 500 }}>
                                  {rel.peerName}
                                </span>
                                <span>→</span>
                                <span className="mono">{rel.label}</span>
                              </div>
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon inspector-rel-jump-btn"
                              title={tr(`跳转到 ${rel.peerName}`, `Jump to ${rel.peerName}`)}
                              onClick={() => onOpenFocusOnNode(rel.peerId)}
                            >
                              <Compass size={13} strokeWidth={1.6} />
                            </button>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {objTab === "ops" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {(selectedClass.operators?.length ?? 0) > 0 && (
                <div className="inspector-section" style={{ paddingTop: 0 }}>
                  <div className="inspector-sec-label">
                    {tr(
                      `只读查询算子（${selectedClass.operators?.length}）`,
                      `Read-Only Query Operators (${selectedClass.operators?.length})`,
                    )}
                  </div>
                  <div style={{ display: "grid", gap: 6 }}>
                    {selectedClass.operators?.map((op) => (
                      <div
                        key={op.id}
                        className="inspector-anchor-row"
                        style={{ flexDirection: "column", alignItems: "flex-start", gap: 4 }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 6, width: "100%", justifyContent: "space-between" }}>
                          <span className="mono" style={{ fontWeight: 500, fontSize: 12.5, display: "inline-flex", alignItems: "center", gap: 5 }}>
                            <Terminal size={12} strokeWidth={1.6} color="var(--accent)" />
                            {op.qualified_name}
                          </span>
                          <span className="tag">{op.binding_kind}</span>
                        </div>
                        {op.description && (
                          <div style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                            {op.description}
                          </div>
                        )}
                        {op.required_inputs.length > 0 && (
                          <div className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                            {tr("必填参数：", "Required: ")}
                            {op.required_inputs.join(", ")}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {selectedClass.rules.length > 0 && (
                <div className="inspector-section" style={{ paddingTop: 0 }}>
                  <div className="inspector-sec-label">
                    {tr(`业务规则（${selectedClass.rules.length}）`, `Business Rules (${selectedClass.rules.length})`)}
                  </div>
                  <div style={{ display: "grid", gap: 6 }}>
                    {selectedClass.rules.map((r) => (
                      <div key={r.name} className="inspector-prop-item">
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <span style={{ fontWeight: 500, fontSize: 12.5 }}>{r.name}</span>
                          <span className="tag mono">{r.rule_type}</span>
                        </div>
                        {r.description && (
                          <div style={{ fontSize: 12, color: "var(--ink-secondary)", marginTop: 3 }}>
                            <MarkdownText content={r.description} compact />
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {selectedClass.groundings.length > 0 && (
                <div className="inspector-section" style={{ paddingTop: 0 }}>
                  <div className="inspector-sec-label">
                    {tr(`底层物理溯源（${selectedClass.groundings.length}）`, `Physical Groundings (${selectedClass.groundings.length})`)}
                  </div>
                  <div style={{ display: "grid", gap: 5 }}>
                    {selectedClass.groundings.map((g, i) => (
                      <div key={i} className="inspector-anchor-row">
                        <span className="living-source-pill">
                          {SOURCE_BADGE_MAP[g.source_kind] || g.source_kind}
                        </span>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)", overflow: "hidden", textOverflow: "ellipsis" }}>
                          {g.source_anchor || g.asset_name}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="inspector-sticky-footer">
          <button type="button" className="btn btn-sm" onClick={() => onOpenFocusOnNode(selectedClass.id)}>
            <Compass size={13} strokeWidth={1.6} /> {tr("1 跳焦点子图", "Focus 1-Hop")}
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            style={{ flex: 1 }}
            onClick={() =>
              onJumpToPlayground(
                tr(
                  `查询 ${selectedClass.display_name || selectedClass.name} 的最新记录`,
                  `Show latest ${selectedClass.display_name || selectedClass.name} records`,
                ),
              )
            }
          >
            <Search size={13} strokeWidth={1.6} /> {tr("在问答台试查", "Test in Query Desk")}
          </button>
        </div>
      </aside>
    );
  }

  return null;
}
