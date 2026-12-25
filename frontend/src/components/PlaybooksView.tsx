import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Check,
  Lock,
  Plus,
  Search,
  Trash2,
  Unlock,
} from "lucide-react";
import { api, workspace } from "../api";
import { useI18n } from "../i18n";
import type { KnowledgeDocDetail } from "../types";
import { articleText, MarkdownText } from "./MarkdownText";
import { approve } from "./dialog";

interface Props {
  admin:boolean;
  namespaceSlug: string;
  initialSlug?: string | null;
  onSelectSlug: (docSlug: string) => void;
  onJumpToReview: (changesetId?: string) => void;
  onBanner: (msg: string) => void;
}

const ORIGIN_LABEL: Record<string, { zh: string; en: string }> = {
  extracted: { zh: "文档提炼", en: "Extracted" },
  synthesized: { zh: "自动生成", en: "Synthesized" },
  trace_mined: { zh: "轨迹沉淀", en: "Trace Distilled" },
  manual: { zh: "人工维护", en: "Manual" },
};

const TARGET_KIND_LABEL: Record<string, { zh: string; en: string }> = {
  object: { zh: "对象", en: "Object" },
  relation: { zh: "关系", en: "Relation" },
  operator: { zh: "算子", en: "Operator" },
  metric: { zh: "指标", en: "Metric" },
  action: { zh: "动作", en: "Action" },
};

type DocumentTab = "playbook" | "wiki";

// Resolve deep links against both lists before choosing the first item in a tab.
export function documentTab(
  slug: string | null | undefined,
  playbooks: { slug: string }[],
  wikis: { slug: string }[],
  fallback: DocumentTab | null,
): DocumentTab {
  if (slug && playbooks.some((doc) => doc.slug === slug)) return "playbook";
  if (slug && wikis.some((doc) => doc.slug === slug)) return "wiki";
  return fallback ?? (!playbooks.length && wikis.length ? "wiki" : "playbook");
}

export function PlaybooksView({ admin,namespaceSlug, initialSlug, onSelectSlug, onJumpToReview, onBanner }: Props) {
  const { lang, tr } = useI18n();
  const originText = (origin: string) => {
    const entry = ORIGIN_LABEL[origin] || ORIGIN_LABEL.manual;
    return lang === "en" ? entry.en : entry.zh;
  };
  const targetKindText = (tk: string) => {
    const entry = TARGET_KIND_LABEL[tk];
    return entry ? (lang === "en" ? entry.en : entry.zh) : tk;
  };
  const [tab, setTab] = useState<DocumentTab | null>(null);
  const [playbooks, setPlaybooks] = useState<KnowledgeDocDetail[]>([]);
  const [wikis, setWikis] = useState<KnowledgeDocDetail[]>([]);
  const selectedSlug = initialSlug ?? "";
  const mode = documentTab(selectedSlug, playbooks, wikis, tab);
  const [detail, setDetail] = useState<KnowledgeDocDetail | null>(null);

  const switchTab = (next: DocumentTab) => {
    if (next !== mode) onSelectSlug("");
    setTab(next);
    setCreating(false);
    setEditing(false);
  };
  const [searchQuery, setSearchQuery] = useState("");
  const [originFilter, setOriginFilter] = useState("");
  const [staleOnly, setStaleOnly] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  // Published targets for zero-typo Wiki binding picker
  const [bindingOptions, setBindingOptions] = useState<
    Record<"object" | "relation" | "operator" | "metric" | "action", Array<{ name: string; label: string }>>
  >({ object: [], relation: [], operator: [], metric: [], action: [] });

  // Create / Edit state
  const [editing, setEditing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [draftTitle, setDraftTitle] = useState("");
  const [draftSummary, setDraftSummary] = useState("");
  const [draftWhen, setDraftWhen] = useState("");
  const [draftTriggers, setDraftTriggers] = useState("");
  const [draftMarkdown, setDraftMarkdown] = useState("");
  const [draftTargetKind, setDraftTargetKind] = useState<"object" | "relation" | "operator" | "metric" | "action">("object");
  const [draftTargetName, setDraftTargetName] = useState("");

  const loadData = useCallback(async () => {
    if (!namespaceSlug) return;
    setLoading(true);
    try {
      const [pbRes, wikiRes, lgRes, actRes] = await Promise.all([
        api.listPlaybooks(namespaceSlug, { include_drafts: admin }),
        api.listWikis(namespaceSlug, {
          origin: originFilter || undefined,
          stale_only: staleOnly || undefined,
          search: searchQuery.trim() || undefined,
        }),
        (admin?api.getLivingGraph:api.getGraphOverview)(namespaceSlug).catch(() => null),
        !admin ? Promise.resolve([]) : workspace<Array<{ name: string; display_name?: string; status?: string }>>(namespaceSlug, "actions").catch(() => []),
      ]);
      setPlaybooks(pbRes.playbooks);
      setWikis(wikiRes.wikis);

      const objs = (lgRes?.classes || []).map((c) => ({
        name: c.name,
        label: c.display_name && c.display_name !== c.name ? `${c.name} · ${c.display_name}` : c.name,
      }));
      const relSeen = new Set<string>();
      const rels: Array<{ name: string; label: string }> = [];
      for (const e of lgRes?.edges || []) {
        if (e.kind !== "relation" || relSeen.has(e.label)) continue;
        relSeen.add(e.label);
        rels.push({
          name: e.label,
          label: e.display_name ? `${e.label} · ${e.display_name}` : e.label,
        });
      }
      const ops: Array<{ name: string; label: string }> = [];
      for (const c of lgRes?.classes || []) {
        for (const op of c.operators || []) {
          ops.push({
            name: op.qualified_name,
            label: op.display_name ? `${op.qualified_name} · ${op.display_name}` : op.qualified_name,
          });
        }
      }
      const mets = (lgRes?.metrics || []).map((m) => ({
        name: m.name,
        label: m.display_name && m.display_name !== m.name ? `${m.name} · ${m.display_name}` : m.name,
      }));
      const acts = (Array.isArray(actRes) ? actRes : [])
        .filter((a) => a.status === "published")
        .map((a) => ({
          name: a.name,
          label: a.display_name && a.display_name !== a.name ? `${a.name} · ${a.display_name}` : a.name,
        }));
      setBindingOptions({ object: objs, relation: rels, operator: ops, metric: mets, action: acts });
    } catch (err) {
      onBanner(err instanceof Error ? err.message : tr("加载场景手册失败", "Failed to load playbooks"));
    } finally {
      setLoading(false);
    }
  }, [namespaceSlug, originFilter, staleOnly, searchQuery, onBanner, tr,admin]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const activeList = (mode === "playbook" ? playbooks : wikis).filter((item) => {
    if (mode === "playbook") {
      if (originFilter && item.origin !== originFilter) return false;
      if (staleOnly && !item.is_stale) return false;
      if (searchQuery.trim()) {
        const q = searchQuery.trim().toLowerCase();
        const hay = `${item.title} ${item.slug} ${item.summary} ${item.when_to_use} ${item.triggers.join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
    }
    return true;
  });

  const next = activeList.find((doc) => doc.slug === selectedSlug) ?? activeList[0];
  useEffect(() => {
    if (!creating && next && next.slug !== selectedSlug) onSelectSlug(next.slug);
  }, [creating, next, selectedSlug, onSelectSlug]);

  useEffect(() => {
    if (creating) return;
    if (!next) {
      setDetail(null);
      return;
    }
    setTab(mode);
    if (mode === "wiki") {
      setDetail(next);
      return;
    }
    // Playbook list entries lack a body. Never render or edit them as full documents.
    setDetail(null);
    let current = true;
    void api.getPlaybook(namespaceSlug, next.slug)
      .then(({ playbook }) => {
        if (!current) return;
        if (playbook) setDetail(playbook);
        else onBanner(tr("找不到这份手册", "Playbook not found"));
      })
      .catch(() => {
        if (current) onBanner(tr("加载手册正文失败", "Failed to load playbook"));
      });
    return () => { current = false; };
  }, [next, mode, namespaceSlug, creating, onBanner, tr]);

  const startEdit = (doc: KnowledgeDocDetail) => {
    setCreating(false);
    setEditing(true);
    setDraftTitle(doc.title);
    setDraftSummary(doc.summary);
    setDraftWhen(doc.when_to_use || "");
    setDraftTriggers((doc.triggers || []).join(", "));
    setDraftMarkdown(doc.content_markdown || "");
  };

  const startCreate = () => {
    setCreating(true);
    setEditing(true);
    setDetail(null);
    setDraftTitle("");
    setDraftSummary("");
    setDraftWhen("");
    setDraftTriggers("");
    setDraftTargetKind("object");
    setDraftTargetName("");
    setDraftMarkdown(
      mode === "playbook"
        ? tr(
            "# 场景手册标题\n\n## 1. 适用场景\n描述遇到什么业务现象或告警时启用本手册。\n\n## 2. 执行步骤\n1. 先查核心对象确认锚点\n2. 沿关系或查询算子拉取实时证据\n3. 核对前置护栏后再发起受控动作\n",
            "# Playbook Title\n\n## 1. When to Use\nDescribe the business workflow or alert symptom that triggers this playbook.\n\n## 2. Steps\n1. Query the anchor business object\n2. Traverse relations and run read-only query operators to gather evidence\n3. Preview guardrails with `exec plan` before submitting any write action\n",
          )
        : tr(
            "# 概念说明\n\n## 1. 业务定位\n说明该对象/指标/算子在业务中的准确定义。\n\n## 2. 口径边界与注意事项\n列出状态枚举、排除条件与常见误区。\n",
            "# Concept Wiki\n\n## 1. Definition & Scope\nExplain the exact business meaning of this object, relation, operator, metric, or action.\n\n## 2. Edge Cases & Semantics\nDocument status enums, exclusion rules, and common pitfalls.\n",
          ),
    );
  };

  const handleSave = async () => {
    if (!draftTitle.trim() || !draftMarkdown.trim()) {
      onBanner(tr("请填写标题与正文内容", "Please enter both a title and markdown content"));
      return;
    }
    setBusy(true);
    try {
      const triggers = draftTriggers
        .split(/[,，\n]/)
        .map((s) => s.trim())
        .filter(Boolean);
      if (creating) {
        const bindings =
          mode === "wiki" && draftTargetName.trim()
            ? [{ target_kind: draftTargetKind, target_name: draftTargetName.trim(), binding_role: "primary_wiki" }]
            : [];
        const res = await api.saveKnowledgeDoc(namespaceSlug, {
          kind: mode,
          title: draftTitle.trim(),
          summary: draftSummary.trim(),
          content_markdown: draftMarkdown,
          when_to_use: draftWhen.trim(),
          triggers,
          bindings,
          human_pinned: true,
        });
        await loadData();
        setCreating(false);
        setEditing(false);
        onSelectSlug(res.doc.slug);
        setDetail(res.doc);
        onBanner(tr(`已保存「${res.doc.title}」`, `Saved "${res.doc.title}"`));
      } else if (detail) {
        const res = await api.patchKnowledgeDoc(namespaceSlug, detail.slug, {
          title: draftTitle.trim(),
          summary: draftSummary.trim(),
          content_markdown: draftMarkdown,
          when_to_use: draftWhen.trim(),
          triggers,
        });
        setEditing(false);
        setDetail(res.doc);
        onBanner(tr(`已更新「${res.doc.title}」`, `Updated "${res.doc.title}"`));
      }
      if (!creating) await loadData();
    } catch (err) {
      onBanner(err instanceof Error ? err.message : tr("保存失败", "Save failed"));
    } finally {
      setBusy(false);
    }
  };

  const handleTogglePin = async (doc: KnowledgeDocDetail) => {
    setBusy(true);
    try {
      const res = await api.patchKnowledgeDoc(namespaceSlug, doc.slug, {
        human_pinned: !doc.human_pinned,
      });
      setDetail(res.doc);
      onBanner(
        res.doc.human_pinned
          ? tr("已人工锁定，后续重新挖掘不会覆盖此内容", "Pinned — future mining runs will not overwrite this document")
          : tr("已解除人工锁定", "Unpinned"),
      );
      await loadData();
    } catch (err) {
      onBanner(err instanceof Error ? err.message : tr("操作失败", "Operation failed"));
    } finally {
      setBusy(false);
    }
  };

  const handleClearStale = async (doc: KnowledgeDocDetail) => {
    setBusy(true);
    try {
      const res = await api.patchKnowledgeDoc(namespaceSlug, doc.slug, { clear_stale: true });
      setDetail(res.doc);
      onBanner(tr("已确认复核并清除过期标记", "Marked as reviewed and cleared stale flag"));
      await loadData();
    } catch (err) {
      onBanner(err instanceof Error ? err.message : tr("操作失败", "Operation failed"));
    } finally {
      setBusy(false);
    }
  };

  const handleDistill = async () => {
    setBusy(true);
    try {
      const res = await api.distillPlaybooks(namespaceSlug, 2);
      if (res.changeset_id) {
        onBanner(
          tr(
            `已从 ${res.eligible_traces} 条成功轨迹提炼出 ${res.playbooks_proposed} 份 Playbook 草案，正前往评审`,
            `Distilled ${res.playbooks_proposed} playbook draft(s) from ${res.eligible_traces} verified traces — opening review`,
          ),
        );
        onJumpToReview(res.changeset_id);
      } else {
        onBanner(res.message || tr("暂未发现新的多步成功轨迹可供提炼 Playbook", "No new verified multi-step traces ready to distill"));
      }
    } catch (err) {
      onBanner(err instanceof Error ? err.message : tr("轨迹提炼失败", "Playbook distillation failed"));
    } finally {
      setBusy(false);
    }
  };

  const article = detail ? articleText(detail.title, detail.summary, detail.content_markdown) : null;

  return (
    <div className="kb-shell">
      {/* Left Quiet Document Navigation Rail */}
      <aside className="kb-sidebar">
        <div className="kb-sidebar-head">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <div className="segmented-control" style={{ flex: 1 }}>
              <button
                type="button"
                className={`seg-btn ${mode === "playbook" ? "active" : ""}`}
                style={{ flex: 1 }}
                onClick={() => switchTab("playbook")}
              >
                {tr(`操作手册 (${playbooks.length})`, `Playbooks (${playbooks.length})`)}
              </button>
              <button
                type="button"
                className={`seg-btn ${mode === "wiki" ? "active" : ""}`}
                style={{ flex: 1 }}
                onClick={() => switchTab("wiki")}
              >
                {tr(`概念词典 (${wikis.length})`, `Wikis (${wikis.length})`)}
              </button>
            </div>
            {admin && <button
              type="button"
              className="btn btn-primary btn-icon"
              disabled={busy}
              onClick={startCreate}
              title={mode === "playbook" ? tr("新建操作手册", "New playbook") : tr("新建概念词典", "New wiki")}
              aria-label={tr("新建文档", "New document")}
            >
              <Plus size={15} strokeWidth={1.7} />
            </button>}
          </div>

          <div className="kb-search-box">
            <Search size={14} strokeWidth={1.5} />
            <input
              placeholder={tr("搜索标题或内容", "Search documents")}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>

          <div className="kb-filter-row">
            <select
              className="ns-select"
              style={{ height: 28, fontSize: 12, flex: 1 }}
              value={originFilter}
              onChange={(e) => setOriginFilter(e.target.value)}
              aria-label={tr("按来源筛选", "Filter by origin")}
            >
              <option value="">{tr("全部来源", "All origins")}</option>
              <option value="extracted">{tr("文档提炼", "Extracted")}</option>
              <option value="synthesized">{tr("自动生成", "Synthesized")}</option>
              <option value="trace_mined">{tr("轨迹沉淀", "Trace distilled")}</option>
              <option value="manual">{tr("人工维护", "Manual")}</option>
            </select>
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                fontSize: 12,
                color: "var(--ink-muted)",
                cursor: "pointer",
                whiteSpace: "nowrap",
              }}
            >
              <input type="checkbox" checked={staleOnly} onChange={(e) => setStaleOnly(e.target.checked)} />
              {tr("仅待复核", "Stale")}
            </label>
          </div>
        </div>

        <div className="kb-list">
          {loading && activeList.length === 0 ? (
            <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
              {tr("加载中…", "Loading…")}
            </div>
          ) : activeList.length === 0 ? (
            <div style={{ padding: "28px 16px", textAlign: "center", color: "var(--ink-muted)", fontSize: 13, lineHeight: 1.65 }}>
              {mode === "playbook"
                ? tr("暂无操作手册。可接入文档运行挖掘，或点击右上角 + 新建。", "No playbooks yet. Connect docs and mine, or click + above.")
                : tr("暂无概念词典。本体挖掘后会自动为对象、关系与指标生成说明。", "No concept wikis yet. Run ontology mining to synthesize them.")}
            </div>
          ) : (
            activeList.map((item) => {
              const active = !creating && item.slug === selectedSlug;
              const boundPreview = item.bindings
                .slice(0, 2)
                .map((b) => b.target_name)
                .join(", ");
              return (
                <button
                  key={item.slug}
                  type="button"
                  className={`kb-item ${active ? "is-active" : ""}`}
                  onClick={() => {
                    setCreating(false);
                    setEditing(false);
                    onSelectSlug(item.slug);
                  }}
                >
                  <div className="kb-item-title">
                    <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {item.title}
                    </span>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 5, flexShrink: 0 }}>
                      {item.is_stale && <span className="status-dot warning" title={tr("待复核", "Stale")} />}
                      {item.human_pinned && <Lock size={12} color="var(--ink-muted)" />}
                    </span>
                  </div>
                  <div className="kb-item-meta">
                    <span>{originText(item.origin)}</span>
                    {boundPreview && (
                      <>
                        <span>·</span>
                        <span className="mono">{boundPreview}</span>
                      </>
                    )}
                  </div>
                </button>
              );
            })
          )}
        </div>

        <div
          style={{
            padding: "10px 12px",
            borderTop: "1px solid var(--border-hairline)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 8,
          }}
        >
          {admin && <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ width: "100%", justifyContent: "center" }}
            disabled={busy}
            onClick={handleDistill}
          >
            {tr("从成功轨迹提炼手册", "Distill from verified traces")}
          </button>}
        </div>
      </aside>

      {/* Right Full-Height Editorial Reading & Editing Canvas */}
      <main className="kb-reader">
        {editing ? (
          <div className="kb-article" style={{ display: "grid", gap: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
              <h2 style={{ margin: 0, fontSize: 18 }}>
                {creating
                  ? mode === "playbook"
                    ? tr("新建操作手册", "New Playbook")
                    : tr("新建概念词典", "New Concept Wiki")
                  : tr(`编辑：${detail?.title}`, `Edit: ${detail?.title}`)}
              </h2>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setEditing(false);
                    setCreating(false);
                  }}
                >
                  {tr("取消", "Cancel")}
                </button>
                <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={handleSave}>
                  <Check size={14} /> {tr("保存", "Save")}
                </button>
              </div>
            </div>

            <input
              className="input"
              placeholder={tr("文档标题", "Document title")}
              value={draftTitle}
              onChange={(e) => setDraftTitle(e.target.value)}
            />
            <input
              className="input"
              placeholder={tr("一句话摘要", "One-line summary")}
              value={draftSummary}
              onChange={(e) => setDraftSummary(e.target.value)}
            />

            {mode === "playbook" ? (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                <input
                  className="input"
                  placeholder={tr("适用场景说明", "When to use")}
                  value={draftWhen}
                  onChange={(e) => setDraftWhen(e.target.value)}
                />
                <input
                  className="input"
                  placeholder={tr("触发问法（逗号分隔）", "Trigger phrases (comma-separated)")}
                  value={draftTriggers}
                  onChange={(e) => setDraftTriggers(e.target.value)}
                />
              </div>
            ) : (
              creating && (
                <div style={{ display: "flex", gap: 8 }}>
                  <select
                    className="input"
                    style={{ width: 148 }}
                    value={draftTargetKind}
                    onChange={(e) => {
                      setDraftTargetKind(
                        e.target.value as "object" | "relation" | "operator" | "metric" | "action",
                      );
                      setDraftTargetName("");
                    }}
                  >
                    <option value="object">{tr("业务对象", "Business Object")}</option>
                    <option value="relation">{tr("对象关系", "Relation")}</option>
                    <option value="operator">{tr("查询算子", "Query Operator")}</option>
                    <option value="metric">{tr("治理指标", "Governed Metric")}</option>
                    <option value="action">{tr("业务动作", "Write Action")}</option>
                  </select>
                  {(bindingOptions[draftTargetKind] || []).length > 0 ? (
                    <select
                      className="input mono"
                      style={{ flex: 1 }}
                      value={draftTargetName}
                      onChange={(e) => {
                        const val = e.target.value;
                        setDraftTargetName(val);
                        if (val && !draftTitle.trim()) {
                          setDraftTitle(tr(`${val} 概念说明`, `${val} Concept Wiki`));
                        }
                      }}
                    >
                      <option value="">{tr("选择关联对象…", "Select target to bind…")}</option>
                      {(bindingOptions[draftTargetKind] || []).map((opt) => (
                        <option key={opt.name} value={opt.name}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      className="input"
                      style={{ flex: 1 }}
                      placeholder={tr("输入关联目标名称", "Enter target name")}
                      value={draftTargetName}
                      onChange={(e) => setDraftTargetName(e.target.value)}
                    />
                  )}
                </div>
              )
            )}

            <textarea
              className="textarea mono"
              rows={16}
              style={{ minHeight: 420, fontSize: 13.5, lineHeight: 1.65 }}
              value={draftMarkdown}
              onChange={(e) => setDraftMarkdown(e.target.value)}
            />
          </div>
        ) : detail ? (
          <article className="kb-article">
            <header className="kb-article-header">
              <div style={{ minWidth: 0 }}>
                <h1 className="kb-article-title">{detail.title}</h1>
                {/* Single calm editorial metadata line — zero badge soup */}
                <div className="kb-article-meta">
                  <span>{detail.kind === "playbook" ? tr("操作手册", "Playbook") : tr("概念词典", "Concept Wiki")}</span>
                  <span className="kb-meta-sep">·</span>
                  <span>{originText(detail.origin)}</span>
                  {detail.bindings.length > 0 && (
                    <>
                      <span className="kb-meta-sep">·</span>
                      <span className="mono">
                        {detail.bindings.map((b) => `${targetKindText(b.target_kind)}:${b.target_name}`).join("  ")}
                      </span>
                    </>
                  )}
                  {detail.human_pinned && (
                    <>
                      <span className="kb-meta-sep">·</span>
                      <span>{tr("已锁定", "Pinned")}</span>
                    </>
                  )}
                </div>
                {article?.summary && <p className="kb-article-summary">{article.summary}</p>}
              </div>

              {admin && <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={busy}
                  onClick={() => void handleTogglePin(detail)}
                  title={detail.human_pinned ? tr("解除锁定", "Unpin") : tr("人工锁定，防止自动覆盖", "Pin to prevent overwrite")}
                >
                  {detail.human_pinned ? <Unlock size={13} /> : <Lock size={13} />}
                  {detail.human_pinned ? tr("解锁", "Unpin") : tr("锁定", "Pin")}
                </button>
                <button type="button" className="btn btn-sm" disabled={busy} onClick={() => startEdit(detail)}>
                  {tr("编辑", "Edit")}
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  disabled={busy}
                  title={tr("删除文档", "Delete document")}
                  aria-label={tr("删除文档", "Delete document")}
                  onClick={() =>
                    void (async () => {
                      if (
                        !(await approve(
                          tr(`删除「${detail.title}」`, `Delete "${detail.title}"`),
                          tr(
                            "删除后将解除该文档与所有本体资产的关联，且不可恢复。",
                            "This removes the document and unbinds all linked ontology elements permanently.",
                          ),
                          tr("确认删除", "Delete"),
                        ))
                      ) {
                        return;
                      }
                      setBusy(true);
                      try {
                        await api.deleteKnowledgeDoc(namespaceSlug, detail.slug);
                        await loadData();
                        onSelectSlug("");
                        setDetail(null);
                        onBanner(tr(`已删除「${detail.title}」`, `Deleted "${detail.title}"`));
                      } catch (e) {
                        onBanner((e as Error).message);
                      } finally {
                        setBusy(false);
                      }
                    })()
                  }
                >
                  <Trash2 size={14} color="var(--sem-negative)" />
                </button>
              </div>}
            </header>

            {detail.is_stale && (
              <div
                style={{
                  marginTop: 16,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "10px 14px",
                  borderRadius: 8,
                  background: "var(--sem-warning-bg)",
                  color: "var(--sem-warning)",
                  fontSize: 13,
                }}
              >
                <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <AlertTriangle size={14} />
                  {detail.stale_reason || tr("关联底层结构已变更，请核对正文内容", "Bound schema changed — please review")}
                </span>
                {admin && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void handleClearStale(detail)}>
                  {tr("标记已复核", "Mark Reviewed")}
                </button>}
              </div>
            )}

            {detail.when_to_use && (
              <div className="kb-context-note">
                <div>
                  <strong style={{ color: "var(--ink-primary)" }}>{tr("适用场景：", "When to use: ")}</strong>
                  {detail.when_to_use}
                </div>
                {detail.triggers.length > 0 && (
                  <div style={{ marginTop: 4, fontSize: 12.5, color: "var(--ink-muted)" }}>
                    {tr("常见触发问法：", "Typical triggers: ")}
                    {detail.triggers.join(tr("、", ", "))}
                  </div>
                )}
              </div>
            )}

            {/* Clean Editorial Markdown — No Nested Card Wrapper */}
            <div className="kb-prose">
              <MarkdownText content={article?.body ?? detail.content_markdown} />
            </div>

            <footer
              style={{
                marginTop: 32,
                paddingTop: 14,
                borderTop: "1px solid var(--border-hairline)",
                display: "flex",
                flexWrap: "wrap",
                justifyContent: "space-between",
                gap: 12,
                fontSize: 12,
                color: "var(--ink-muted)",
              }}
            >
              <span className="mono">
                {detail.kind === "playbook"
                  ? `ontopulse playbook show ${detail.slug}`
                  : detail.bindings[0]
                    ? `ontopulse schema wiki ${detail.bindings[0].target_name}`
                    : `ontopulse schema wiki ${detail.slug}`}
              </span>
              {detail.source_anchors.length > 0 && (
                <span className="mono">{detail.source_anchors.join(" · ")}</span>
              )}
            </footer>
          </article>
        ) : (
          <div className="kb-empty">
            <BookOpen size={24} strokeWidth={1.4} color="var(--ink-muted)" />
            <div style={{ fontSize: 15, fontWeight: 500, color: "var(--ink-primary)" }}>
              {tr("知识库文档", "Knowledge Library")}
            </div>
            <p style={{ margin: 0, maxWidth: 420, fontSize: 13, lineHeight: 1.65 }}>
              {tr(
                "统一沉淀面向人与 Agent 共读的操作手册与概念词典。从左侧选择文档阅读。",
                "Centralize Playbooks and Concept Wikis for both humans and Agents. Select a document on the left.",
              )}
            </p>
            <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
              {admin && <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={startCreate}>
                <Plus size={14} /> {mode === "playbook" ? tr("新建操作手册", "New Playbook") : tr("新建概念词典", "New Wiki")}
              </button>}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
