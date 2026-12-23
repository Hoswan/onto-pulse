import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Bot,
  Check,
  FileText,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Unlock,
} from "lucide-react";
import { api, workspace } from "../api";
import { useI18n } from "../i18n";
import type { KnowledgeDocDetail } from "../types";
import { MarkdownText } from "./MarkdownText";
import { approve } from "./dialog";

interface Props {
  namespaceSlug: string;
  initialSlug?: string | null;
  onSelectSlug?: (docSlug: string) => void;
  onJumpToReview: (changesetId?: string) => void;
  onBanner: (msg: string) => void;
}

const ORIGIN_LABEL: Record<string, { zh: string; en: string; color: string }> = {
  extracted: { zh: "文档提炼", en: "Extracted", color: "#2563eb" },
  synthesized: { zh: "自动生成", en: "Synthesized", color: "#7c3aed" },
  trace_mined: { zh: "轨迹沉淀", en: "Trace Distilled", color: "#059669" },
  manual: { zh: "人工维护", en: "Manual", color: "#334155" },
};

const TARGET_KIND_LABEL: Record<string, { zh: string; en: string }> = {
  object: { zh: "对象", en: "Object" },
  relation: { zh: "关系", en: "Relation" },
  operator: { zh: "查询算子", en: "Operator" },
  metric: { zh: "指标", en: "Metric" },
  action: { zh: "动作", en: "Action" },
};

export function PlaybooksView({ namespaceSlug, initialSlug, onSelectSlug, onJumpToReview, onBanner }: Props) {
  const { lang, tr } = useI18n();
  const originText = (origin: string) => {
    const entry = ORIGIN_LABEL[origin] || ORIGIN_LABEL.manual;
    return lang === "en" ? entry.en : entry.zh;
  };
  const targetKindText = (tk: string) => {
    const entry = TARGET_KIND_LABEL[tk];
    return entry ? (lang === "en" ? entry.en : entry.zh) : tk;
  };
  const [mode, setMode] = useState<"playbook" | "wiki">("playbook");
  const [playbooks, setPlaybooks] = useState<KnowledgeDocDetail[]>([]);
  const [wikis, setWikis] = useState<KnowledgeDocDetail[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>(initialSlug || "");
  const [detail, setDetail] = useState<KnowledgeDocDetail | null>(null);

  useEffect(() => {
    if (initialSlug) {
      setSelectedSlug(initialSlug);
      if (wikis.some((w) => w.slug === initialSlug) && !playbooks.some((p) => p.slug === initialSlug)) {
        setMode("wiki");
      }
    }
  }, [initialSlug, wikis, playbooks]);

  useEffect(() => {
    if (selectedSlug && onSelectSlug) {
      onSelectSlug(selectedSlug);
    }
  }, [selectedSlug, onSelectSlug]);
  const [searchQuery, setSearchQuery] = useState("");
  const [originFilter, setOriginFilter] = useState("");
  const [staleOnly, setStaleOnly] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copiedPrompt, setCopiedPrompt] = useState(false);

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
        api.listPlaybooks(namespaceSlug, { include_drafts: true }),
        api.listWikis(namespaceSlug, {
          origin: originFilter || undefined,
          stale_only: staleOnly || undefined,
          search: searchQuery.trim() || undefined,
        }),
        api.getLivingGraph(namespaceSlug).catch(() => null),
        workspace<Array<{ name: string; display_name?: string; status?: string }>>(namespaceSlug, "actions").catch(() => []),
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
  }, [namespaceSlug, originFilter, staleOnly, searchQuery, onBanner, tr]);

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

  useEffect(() => {
    if (creating) return;
    if (!activeList.length) {
      setSelectedSlug("");
      setDetail(null);
      return;
    }
    const stillThere = activeList.find((d) => d.slug === selectedSlug);
    const next = stillThere || activeList[0];
    setSelectedSlug(next.slug);
    if (mode === "playbook") {
      void api
        .getPlaybook(namespaceSlug, next.slug)
        .then((res) => setDetail(res.playbook || next))
        .catch(() => setDetail(next));
    } else {
      setDetail(next);
    }
  }, [activeList, selectedSlug, mode, namespaceSlug, creating]);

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
        setCreating(false);
        setEditing(false);
        setSelectedSlug(res.doc.slug);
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
      await loadData();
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

  return (
    <div className="page-scroll">
      <div className="page-container" style={{ maxWidth: 1280 }}>
        <div className="page-header">
          <div>
            <h1 className="page-title">{tr("场景手册与概念 Wiki", "Playbooks & Concept Wikis")}</h1>
            <p className="page-subtitle">
              {tr(
                "场景手册（Playbook）整篇保留业务步骤与护栏，供消费 Agent 入口自动匹配；概念 Wiki 挂载到对象、关系、查询算子、指标与动作，人机共读",
                "Whole-document Playbooks preserve full multi-step procedures and guardrails for consumer Agents; Concept Wikis attach to objects, relations, query operators, metrics, and actions for both humans and Agents.",
              )}
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexShrink: 0, alignItems: "center" }}>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                const prompt =
                  lang === "en"
                    ? `Use onto-mine in workspace "${namespaceSlug}": extract whole-document Scenario Playbooks (entity_kind="playbook") from Runbooks/SOP docs and generate/upgrade Concept Wikis (entity_kind="wiki") bound to published objects, relations, operators, metrics, and actions, then submit via ontopulse proposal submit.`
                    : `请使用 onto-mine 技能针对工作空间 "${namespaceSlug}"，结合已接入的业务文档与代码库自动提炼整篇场景手册（entity_kind="playbook"）及各对象/关系/算子/指标的概念 Wiki（entity_kind="wiki"），通过 ontopulse proposal submit 提交到变更评审，无需人工手写。`;
                void navigator.clipboard?.writeText(prompt);
                setCopiedPrompt(true);
                window.setTimeout(() => setCopiedPrompt(false), 1800);
              }}
            >
              {copiedPrompt ? <Check size={14} strokeWidth={1.8} /> : <Bot size={14} strokeWidth={1.6} />}
              {copiedPrompt
                ? tr("已复制 Agent 提炼提示词", "Copied Agent Prompt")
                : tr("复制 Agent 提炼提示词", "Copy Agent Mining Prompt")}
            </button>
            <button className="btn" disabled={busy} onClick={handleDistill}>
              <Sparkles size={14} strokeWidth={1.6} /> {tr("从成功轨迹提炼", "Distill from Traces")}
            </button>
            <button className="btn" disabled={busy} onClick={startCreate}>
              <Plus size={14} strokeWidth={1.6} />{" "}
              {mode === "playbook" ? tr("手动新建手册", "Manual Playbook") : tr("手动新建 Wiki", "Manual Wiki")}
            </button>
          </div>
        </div>

        {/* Mode switch + filter bar */}
        <div
          className="card"
          style={{
            padding: "10px 14px",
            marginBottom: 14,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", gap: 6 }}>
            <button
              className={`btn ${mode === "playbook" ? "btn-primary" : ""}`}
              onClick={() => {
                setMode("playbook");
                setCreating(false);
                setEditing(false);
              }}
            >
              <BookOpen size={14} /> {tr(`场景手册（Playbook · ${playbooks.length}）`, `Playbooks (${playbooks.length})`)}
            </button>
            <button
              className={`btn ${mode === "wiki" ? "btn-primary" : ""}`}
              onClick={() => {
                setMode("wiki");
                setCreating(false);
                setEditing(false);
              }}
            >
              <FileText size={14} /> {tr(`概念 Wiki 总览（${wikis.length}）`, `Concept Wikis (${wikis.length})`)}
            </button>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div style={{ position: "relative" }}>
              <Search
                size={13}
                style={{
                  position: "absolute",
                  left: 10,
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: "var(--ink-muted)",
                }}
              />
              <input
                className="input"
                style={{ paddingLeft: 28, width: 220, height: 32, fontSize: 12.5 }}
                placeholder={
                  mode === "playbook"
                    ? tr("搜索场景、触发词或标题…", "Search playbooks, triggers, or titles…")
                    : tr("搜索对象、算子或 Wiki…", "Search objects, operators, or wikis…")
                }
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
            <select
              className="input"
              style={{ height: 32, fontSize: 12.5, width: 132 }}
              value={originFilter}
              onChange={(e) => setOriginFilter(e.target.value)}
            >
              <option value="">{tr("全部来源", "All origins")}</option>
              <option value="extracted">{tr("文档提炼", "Extracted")}</option>
              <option value="synthesized">{tr("自动生成", "Synthesized")}</option>
              <option value="trace_mined">{tr("轨迹沉淀", "Trace Distilled")}</option>
              <option value="manual">{tr("人工维护", "Manual")}</option>
            </select>
            <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12.5, color: "var(--ink-secondary)" }}>
              <input
                type="checkbox"
                checked={staleOnly}
                onChange={(e) => setStaleOnly(e.target.checked)}
              />
              {tr("仅看过期", "Stale only")}
            </label>
            <button className="btn btn-ghost btn-icon" onClick={() => void loadData()} title={tr("刷新", "Refresh")}>
              <RefreshCw size={14} />
            </button>
          </div>
        </div>

        {/* Split Master-Detail layout */}
        <div style={{ display: "grid", gridTemplateColumns: "330px 1fr", gap: 16, alignItems: "start" }}>
          {/* Left list */}
          <div className="card" style={{ padding: 8, maxHeight: "70vh", overflowY: "auto" }}>
            {loading && activeList.length === 0 ? (
              <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                {tr("正在加载…", "Loading…")}
              </div>
            ) : activeList.length === 0 ? (
              <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                {mode === "playbook"
                  ? tr(
                      "暂无场景手册。可接入 Runbook/排查文档重新挖掘、从成功轨迹提炼，或点击右上角手动新建。",
                      "No playbooks yet. Connect Runbook/procedure docs and mine, distill from verified traces, or create one manually.",
                    )
                  : tr(
                      "暂无概念 Wiki。运行一次本体挖掘后，系统会为每个对象、关系、算子与指标自动生成人机可读 Wiki。",
                      "No concept wikis yet. Run ontology mining to auto-synthesize wikis for every object, relation, operator, and metric.",
                    )}
              </div>
            ) : (
              <div style={{ display: "grid", gap: 6 }}>
                {activeList.map((item) => {
                  const orig = ORIGIN_LABEL[item.origin] || ORIGIN_LABEL.manual;
                  const active = !creating && item.slug === selectedSlug;
                  return (
                    <button
                      key={item.slug}
                      onClick={() => {
                        setCreating(false);
                        setEditing(false);
                        setSelectedSlug(item.slug);
                      }}
                      style={{
                        textAlign: "left",
                        padding: "10px 12px",
                        borderRadius: 8,
                        border: active ? "1px solid var(--accent)" : "1px solid var(--border-subtle)",
                        background: active ? "rgba(37,99,235,0.06)" : "var(--bg-surface)",
                        cursor: "pointer",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                        <strong style={{ fontSize: 13, color: "var(--ink-primary)", lineHeight: 1.35 }}>
                          {item.title}
                        </strong>
                        {item.human_pinned && <Lock size={12} color="var(--ink-muted)" />}
                      </div>
                      <div style={{ display: "flex", gap: 5, flexWrap: "wrap", marginTop: 6 }}>
                        <span
                          className="tag"
                          style={{ fontSize: 10.5, color: orig.color, borderColor: `${orig.color}33` }}
                        >
                          {originText(item.origin)}
                        </span>
                        {item.is_stale && (
                          <span className="tag" style={{ fontSize: 10.5, color: "#b45309", borderColor: "#f59e0b55" }}>
                            {tr("待复核", "Stale")}
                          </span>
                        )}
                        {item.bindings.slice(0, 2).map((b, i) => (
                          <span key={i} className="tag mono" style={{ fontSize: 10.5 }}>
                            {targetKindText(b.target_kind)}:{b.target_name}
                          </span>
                        ))}
                      </div>
                      {item.summary && (
                        <div
                          style={{
                            fontSize: 12,
                            color: "var(--ink-secondary)",
                            marginTop: 5,
                            display: "-webkit-box",
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: "vertical",
                            overflow: "hidden",
                          }}
                        >
                          {item.summary}
                        </div>
                      )}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Right detail / editor */}
          <div className="card" style={{ padding: 20 }}>
            {editing ? (
              <div style={{ display: "grid", gap: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h2 style={{ margin: 0, fontSize: 16 }}>
                    {creating
                      ? mode === "playbook"
                        ? tr("新建场景手册（Playbook）", "New Playbook")
                        : tr("新建概念 Wiki", "New Concept Wiki")
                      : tr(`编辑：${detail?.title}`, `Edit: ${detail?.title}`)}
                  </h2>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      className="btn"
                      onClick={() => {
                        setEditing(false);
                        setCreating(false);
                      }}
                    >
                      {tr("取消", "Cancel")}
                    </button>
                    <button className="btn btn-primary" disabled={busy} onClick={handleSave}>
                      <Check size={14} /> {tr("保存", "Save")}
                    </button>
                  </div>
                </div>
                <input
                  className="input"
                  placeholder={tr("标题", "Title")}
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                />
                <input
                  className="input"
                  placeholder={tr("一句话摘要（用于列表和轻量披露）", "One-line summary for compact discovery")}
                  value={draftSummary}
                  onChange={(e) => setDraftSummary(e.target.value)}
                />
                {mode === "playbook" ? (
                  <>
                    <input
                      className="input"
                      placeholder={tr("适用场景说明（when_to_use）", "When to use this playbook")}
                      value={draftWhen}
                      onChange={(e) => setDraftWhen(e.target.value)}
                    />
                    <input
                      className="input"
                      placeholder={tr("典型触发问法（用逗号分隔）", "Trigger phrases (comma-separated)")}
                      value={draftTriggers}
                      onChange={(e) => setDraftTriggers(e.target.value)}
                    />
                  </>
                ) : (
                  creating && (
                    <div style={{ display: "flex", gap: 8 }}>
                      <select
                        className="input"
                        style={{ width: 150 }}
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
                          <option value="">
                            {tr("选择要挂载的已发布目标…", "Select published target to bind…")}
                          </option>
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
                          placeholder={tr(
                            "暂无该类型已发布资产，可手动输入目标名称",
                            "No published targets of this kind yet — enter target name",
                          )}
                          value={draftTargetName}
                          onChange={(e) => setDraftTargetName(e.target.value)}
                        />
                      )}
                    </div>
                  )
                )}
                <textarea
                  className="textarea mono"
                  rows={14}
                  style={{ minHeight: 360, fontSize: 13, lineHeight: 1.6 }}
                  value={draftMarkdown}
                  onChange={(e) => setDraftMarkdown(e.target.value)}
                />
              </div>
            ) : detail ? (
              <div style={{ display: "grid", gap: 14 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
                  <div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
                      <span className="tag">
                        {detail.kind === "playbook" ? tr("场景手册", "Playbook") : tr("概念 Wiki", "Concept Wiki")}
                      </span>
                      <span className="tag">{originText(detail.origin)}</span>
                      <span className="tag mono">{detail.slug}</span>
                      {detail.human_pinned && <span className="tag">{tr("已人工锁定", "Pinned")}</span>}
                    </div>
                    <h2 style={{ margin: 0, fontSize: 18 }}>{detail.title}</h2>
                    {detail.summary && (
                      <p style={{ margin: "6px 0 0", fontSize: 13, color: "var(--ink-secondary)" }}>
                        {detail.summary}
                      </p>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                    <button className="btn" disabled={busy} onClick={() => void handleTogglePin(detail)}>
                      {detail.human_pinned ? <Unlock size={13} /> : <Lock size={13} />}
                      {detail.human_pinned ? tr("解除锁定", "Unpin") : tr("人工锁定", "Pin")}
                    </button>
                    <button className="btn btn-primary" disabled={busy} onClick={() => startEdit(detail)}>
                      {tr("编辑内容", "Edit")}
                    </button>
                    <button
                      className="btn"
                      style={{ color: "var(--sem-negative)" }}
                      disabled={busy}
                      title={tr("删除文档", "Delete document")}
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
                            setSelectedSlug("");
                            setDetail(null);
                            onBanner(tr(`已删除「${detail.title}」`, `Deleted "${detail.title}"`));
                            await loadData();
                          } catch (e) {
                            onBanner((e as Error).message);
                          } finally {
                            setBusy(false);
                          }
                        })()
                      }
                    >
                      <Trash2 size={13} />
                      {tr("删除", "Delete")}
                    </button>
                  </div>
                </div>

                {detail.is_stale && (
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 10,
                      padding: "10px 12px",
                      borderRadius: 8,
                      background: "rgba(245,158,11,0.1)",
                      border: "1px solid rgba(245,158,11,0.3)",
                      fontSize: 12.5,
                      color: "#92400e",
                    }}
                  >
                    <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <AlertTriangle size={14} />{" "}
                      {detail.stale_reason || tr("关联的底层资产或本体已变化，请复核", "Bound source or ontology element drifted — review required")}
                    </span>
                    <button className="btn" disabled={busy} onClick={() => void handleClearStale(detail)}>
                      {tr("标记已复核", "Mark Reviewed")}
                    </button>
                  </div>
                )}

                {detail.when_to_use && (
                  <div style={{ padding: "10px 12px", borderRadius: 8, background: "var(--bg-muted)", fontSize: 12.5 }}>
                    <strong>{tr("适用场景：", "When to use: ")}</strong>
                    {detail.when_to_use}
                    {detail.triggers.length > 0 && (
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                        {detail.triggers.map((t, i) => (
                          <span key={i} className="tag" style={{ fontSize: 11 }}>
                            {t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {detail.bindings.length > 0 && (
                  <div>
                    <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-muted)", marginBottom: 6 }}>
                      {tr(`关联本体资产（${detail.bindings.length}）`, `Bound Ontology Elements (${detail.bindings.length})`)}
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {detail.bindings.map((b, i) => (
                        <span key={i} className="tag mono" style={{ fontSize: 11.5 }}>
                          {targetKindText(b.target_kind)} · {b.target_name}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div>
                  <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-muted)", marginBottom: 6 }}>
                    {tr("完整正文（人机共读，消费侧绝不切块截断）", "Full Document (Human & Agent readable — never truncated on consumption)")}
                  </div>
                  <div
                    className="panel"
                    style={{
                      padding: "16px 20px",
                      maxHeight: "52vh",
                      overflowY: "auto",
                      background: "var(--bg-surface)",
                    }}
                  >
                    <MarkdownText content={detail.content_markdown} />
                  </div>
                </div>

                {detail.source_anchors.length > 0 && (
                  <div style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                    {tr("证据锚点：", "Evidence anchors:")}
                    {detail.source_anchors.map((a, i) => (
                      <span key={i} className="mono" style={{ marginLeft: 8 }}>
                        {a}
                      </span>
                    ))}
                  </div>
                )}

                <div
                  className="mono"
                  style={{
                    fontSize: 11.5,
                    color: "var(--ink-muted)",
                    paddingTop: 8,
                    borderTop: "1px solid var(--border-subtle)",
                  }}
                >
                  {tr("CLI 读取：", "CLI: ")}
                  {detail.kind === "playbook"
                    ? `ontopulse playbook show ${detail.slug}`
                    : detail.bindings[0]
                      ? `ontopulse schema wiki ${detail.bindings[0].target_name}`
                      : `ontopulse schema wiki ${detail.slug}`}
                </div>
              </div>
            ) : (
              <div style={{ padding: 36, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                {tr("从左侧选择一份场景手册或概念 Wiki 查看完整内容，或点击右上角新建。", "Select a Playbook or Concept Wiki on the left, or click New in the top right.")}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
