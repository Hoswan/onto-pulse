import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Check,
  FileText,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Unlock,
} from "lucide-react";
import { api } from "../api";
import type { KnowledgeDocDetail } from "../types";

interface Props {
  namespaceSlug: string;
  onJumpToReview: (changesetId?: string) => void;
  onBanner: (msg: string) => void;
}

const ORIGIN_LABEL: Record<string, { label: string; color: string }> = {
  extracted: { label: "文档提炼", color: "#2563eb" },
  synthesized: { label: "自动生成", color: "#7c3aed" },
  trace_mined: { label: "轨迹沉淀", color: "#059669" },
  manual: { label: "人工维护", color: "#334155" },
};

const TARGET_KIND_LABEL: Record<string, string> = {
  object: "对象",
  relation: "关系",
  operator: "查询算子",
  metric: "指标",
  action: "动作",
};

export function PlaybooksView({ namespaceSlug, onJumpToReview, onBanner }: Props) {
  const [mode, setMode] = useState<"playbook" | "wiki">("playbook");
  const [playbooks, setPlaybooks] = useState<KnowledgeDocDetail[]>([]);
  const [wikis, setWikis] = useState<KnowledgeDocDetail[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>("");
  const [detail, setDetail] = useState<KnowledgeDocDetail | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [originFilter, setOriginFilter] = useState("");
  const [staleOnly, setStaleOnly] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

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
      const [pbRes, wikiRes] = await Promise.all([
        api.listPlaybooks(namespaceSlug, { include_drafts: true }),
        api.listWikis(namespaceSlug, {
          origin: originFilter || undefined,
          stale_only: staleOnly || undefined,
          search: searchQuery.trim() || undefined,
        }),
      ]);
      setPlaybooks(pbRes.playbooks);
      setWikis(wikiRes.wikis);
    } catch (err) {
      onBanner(err instanceof Error ? err.message : "加载场景手册失败");
    } finally {
      setLoading(false);
    }
  }, [namespaceSlug, originFilter, staleOnly, searchQuery, onBanner]);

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
    setDraftTriggers((doc.triggers || []).join("，"));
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
        ? "# 场景手册标题\n\n## 1. 适用场景\n描述遇到什么业务现象或告警时启用本手册。\n\n## 2. 执行步骤\n1. 先查核心对象确认锚点\n2. 沿关系或查询算子拉取实时证据\n3. 核对前置护栏后再发起受控动作\n"
        : "# 概念说明\n\n## 1. 业务定位\n说明该对象/指标/算子在业务中的准确定义。\n\n## 2. 口径边界与注意事项\n列出状态枚举、排除条件与常见误区。\n",
    );
  };

  const handleSave = async () => {
    if (!draftTitle.trim() || !draftMarkdown.trim()) {
      onBanner("请填写标题与正文内容");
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
        onBanner(`已保存${mode === "playbook" ? "场景手册" : "概念 Wiki"}「${res.doc.title}」`);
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
        onBanner(`已更新「${res.doc.title}」`);
      }
      await loadData();
    } catch (err) {
      onBanner(err instanceof Error ? err.message : "保存失败");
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
      onBanner(res.doc.human_pinned ? "已人工锁定，后续重新挖掘不会覆盖此内容" : "已解除人工锁定");
      await loadData();
    } catch (err) {
      onBanner(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const handleClearStale = async (doc: KnowledgeDocDetail) => {
    setBusy(true);
    try {
      const res = await api.patchKnowledgeDoc(namespaceSlug, doc.slug, { clear_stale: true });
      setDetail(res.doc);
      onBanner("已确认复核并清除过期标记");
      await loadData();
    } catch (err) {
      onBanner(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDistill = async () => {
    setBusy(true);
    try {
      const res = await api.distillPlaybooks(namespaceSlug, 2);
      if (res.changeset_id) {
        onBanner(`已从 ${res.eligible_traces} 条成功轨迹提炼出 ${res.playbooks_proposed} 份 Playbook 草案，正前往评审`);
        onJumpToReview(res.changeset_id);
      } else {
        onBanner(res.message || "暂未发现新的多步成功轨迹可供提炼 Playbook");
      }
    } catch (err) {
      onBanner(err instanceof Error ? err.message : "轨迹提炼失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container" style={{ maxWidth: 1280 }}>
        <div className="page-header">
          <div>
            <h1 className="page-title">场景手册与概念 Wiki</h1>
            <p className="page-subtitle">
              场景手册（Playbook）整篇保留业务步骤与护栏，供消费 Agent 入口自动匹配；概念 Wiki 挂载到对象、关系、查询算子、指标与动作，人机共读
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="btn" disabled={busy} onClick={handleDistill}>
              <Sparkles size={14} strokeWidth={1.6} /> 从成功轨迹提炼 Playbook
            </button>
            <button className="btn btn-primary" disabled={busy} onClick={startCreate}>
              <Plus size={14} strokeWidth={1.6} /> 新建{mode === "playbook" ? "场景手册" : "概念 Wiki"}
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
              <BookOpen size={14} /> 场景手册（Playbook · {playbooks.length}）
            </button>
            <button
              className={`btn ${mode === "wiki" ? "btn-primary" : ""}`}
              onClick={() => {
                setMode("wiki");
                setCreating(false);
                setEditing(false);
              }}
            >
              <FileText size={14} /> 概念 Wiki 总览（{wikis.length}）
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
                placeholder={mode === "playbook" ? "搜索场景、触发词或标题…" : "搜索对象、算子或 Wiki…"}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
            <select
              className="input"
              style={{ height: 32, fontSize: 12.5, width: 120 }}
              value={originFilter}
              onChange={(e) => setOriginFilter(e.target.value)}
            >
              <option value="">全部来源</option>
              <option value="extracted">文档提炼</option>
              <option value="synthesized">自动生成</option>
              <option value="trace_mined">轨迹沉淀</option>
              <option value="manual">人工维护</option>
            </select>
            <label style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12.5, color: "var(--ink-secondary)" }}>
              <input
                type="checkbox"
                checked={staleOnly}
                onChange={(e) => setStaleOnly(e.target.checked)}
              />
              仅看过期
            </label>
            <button className="btn btn-ghost btn-icon" onClick={() => void loadData()} title="刷新">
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
                正在加载…
              </div>
            ) : activeList.length === 0 ? (
              <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                {mode === "playbook"
                  ? "暂无场景手册。可接入 Runbook/排查文档重新挖掘、从成功轨迹提炼，或点击右上角手动新建。"
                  : "暂无概念 Wiki。运行一次本体挖掘后，系统会为每个对象、关系、算子与指标自动生成人机可读 Wiki。"}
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
                          {orig.label}
                        </span>
                        {item.is_stale && (
                          <span className="tag" style={{ fontSize: 10.5, color: "#b45309", borderColor: "#f59e0b55" }}>
                            待复核
                          </span>
                        )}
                        {item.bindings.slice(0, 2).map((b, i) => (
                          <span key={i} className="tag mono" style={{ fontSize: 10.5 }}>
                            {TARGET_KIND_LABEL[b.target_kind] || b.target_kind}:{b.target_name}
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
                      ? `新建${mode === "playbook" ? "场景手册（Playbook）" : "概念 Wiki"}`
                      : `编辑：${detail?.title}`}
                  </h2>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      className="btn"
                      onClick={() => {
                        setEditing(false);
                        setCreating(false);
                      }}
                    >
                      取消
                    </button>
                    <button className="btn btn-primary" disabled={busy} onClick={handleSave}>
                      <Check size={14} /> 保存
                    </button>
                  </div>
                </div>
                <input
                  className="input"
                  placeholder="标题"
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                />
                <input
                  className="input"
                  placeholder="一句话摘要（用于列表和轻量披露）"
                  value={draftSummary}
                  onChange={(e) => setDraftSummary(e.target.value)}
                />
                {mode === "playbook" ? (
                  <>
                    <input
                      className="input"
                      placeholder="适用场景说明（when_to_use）"
                      value={draftWhen}
                      onChange={(e) => setDraftWhen(e.target.value)}
                    />
                    <input
                      className="input"
                      placeholder="典型触发问法（用逗号分隔）"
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
                        onChange={(e) =>
                          setDraftTargetKind(
                            e.target.value as "object" | "relation" | "operator" | "metric" | "action",
                          )
                        }
                      >
                        <option value="object">业务对象</option>
                        <option value="relation">对象关系</option>
                        <option value="operator">查询算子</option>
                        <option value="metric">治理指标</option>
                        <option value="action">业务动作</option>
                      </select>
                      <input
                        className="input"
                        style={{ flex: 1 }}
                        placeholder="挂载的目标名称（如 ServiceApp / APP_HAS_TABLE / ServiceApp.search_logs）"
                        value={draftTargetName}
                        onChange={(e) => setDraftTargetName(e.target.value)}
                      />
                    </div>
                  )
                )}
                <textarea
                  className="input mono"
                  style={{ minHeight: 340, fontSize: 12.5, lineHeight: 1.6, resize: "vertical" }}
                  value={draftMarkdown}
                  onChange={(e) => setDraftMarkdown(e.target.value)}
                />
              </div>
            ) : detail ? (
              <div style={{ display: "grid", gap: 14 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
                  <div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 6 }}>
                      <span className="tag">{detail.kind === "playbook" ? "场景手册" : "概念 Wiki"}</span>
                      <span className="tag">{ORIGIN_LABEL[detail.origin]?.label || detail.origin}</span>
                      <span className="tag mono">{detail.slug}</span>
                      {detail.human_pinned && <span className="tag">已人工锁定</span>}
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
                      {detail.human_pinned ? "解除锁定" : "人工锁定"}
                    </button>
                    <button className="btn btn-primary" disabled={busy} onClick={() => startEdit(detail)}>
                      编辑内容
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
                      <AlertTriangle size={14} /> {detail.stale_reason || "关联的底层资产或本体已变化，请复核"}
                    </span>
                    <button className="btn" disabled={busy} onClick={() => void handleClearStale(detail)}>
                      标记已复核
                    </button>
                  </div>
                )}

                {detail.when_to_use && (
                  <div style={{ padding: "10px 12px", borderRadius: 8, background: "var(--bg-muted)", fontSize: 12.5 }}>
                    <strong>适用场景：</strong>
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
                      关联本体资产（{detail.bindings.length}）
                    </div>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                      {detail.bindings.map((b, i) => (
                        <span key={i} className="tag mono" style={{ fontSize: 11.5 }}>
                          {TARGET_KIND_LABEL[b.target_kind] || b.target_kind} · {b.target_name}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div>
                  <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-muted)", marginBottom: 6 }}>
                    完整正文（人机共读，消费侧绝不切块截断）
                  </div>
                  <pre
                    className="code-block"
                    style={{
                      whiteSpace: "pre-wrap",
                      fontSize: 12.5,
                      lineHeight: 1.65,
                      fontFamily: "var(--font-sans)",
                      maxHeight: "48vh",
                      overflowY: "auto",
                    }}
                  >
                    {detail.content_markdown}
                  </pre>
                </div>

                {detail.source_anchors.length > 0 && (
                  <div style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                    证据锚点：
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
                  CLI 读取：
                  {detail.kind === "playbook"
                    ? `ontopulse playbook show ${detail.slug}`
                    : detail.bindings[0]
                      ? `ontopulse schema wiki ${detail.bindings[0].target_name}`
                      : `ontopulse schema wiki ${detail.slug}`}
                </div>
              </div>
            ) : (
              <div style={{ padding: 36, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
                从左侧选择一份场景手册或概念 Wiki 查看完整内容，或点击右上角新建。
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
