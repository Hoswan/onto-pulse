import { ActionReview } from "./ActionDefinitions";
import { Fragment, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Boxes,
  Check,
  CheckCheck,
  CheckCircle2,
  Database,
  FileText,
  GitFork,
  ListChecks,
  Network,
  Plus,
  Scale,
  ShieldAlert,
  SkipForward,
  XCircle,
} from "lucide-react";
import type { ChangesetDetail, ChangesetItem, ChangesetSummary, DataSource } from "../types";
import { CopilotPanel } from "./CopilotPanel";
import { OntologyGraphCanvas } from "./OntologyGraphCanvas";

interface Props {
  activeNs: string;
  sources: DataSource[];
  changesets: ChangesetSummary[];
  activeCsId: string;
  csDetail: ChangesetDetail | null;
  selectedItemId: string | null;
  busy: boolean;
  onSelectChangeset: (csId: string) => Promise<void>;
  onSelectItem: (itemId: string) => void;
  onItemDecision: (itemId: string, status: "approved" | "rejected") => Promise<void>;
  onBatchApproveP2: () => Promise<void>;
  onPublish: () => Promise<void>;
  onSendChat: (message: string) => Promise<void>;
  onBootstrapDemo: () => Promise<void>;
  onOpenAddSource: () => void;
}

const KIND_META: Record<
  ChangesetItem["entity_kind"],
  { label: string; actionLabel: string; icon: typeof Boxes }
> = {
  action: { label: "业务动作", actionLabel: "复核规则与权限", icon: ListChecks },
  retire_action: { label: "停用动作", actionLabel: "复核停用影响", icon: ShieldAlert },
  import: { label: "导入本体", actionLabel: "复核导入内容", icon: Database },
  recipe: { label: "计算方案", actionLabel: "复核计算步骤", icon: BarChart3 },
  conflict: { label: "跨源冲突", actionLabel: "冲突需裁决", icon: AlertTriangle },
  class: { label: "本体类", actionLabel: "新增本体类", icon: Boxes },
  metric: { label: "治理指标", actionLabel: "自动提取指标", icon: BarChart3 },
  relation: { label: "语义关系", actionLabel: "新增语义关系", icon: GitFork },
  rule: { label: "业务规则", actionLabel: "新增业务规则", icon: Scale },
};

const STATUS_LABEL: Record<ChangesetItem["decision_status"], { text: string; tagClass: string }> = {
  pending: { text: "待确认", tagClass: "tag-warning" },
  approved: { text: "已通过", tagClass: "tag-positive" },
  amended: { text: "已修订", tagClass: "tag-positive" },
  rejected: { text: "已拒绝", tagClass: "tag-negative" },
};

const EVIDENCE_TYPE_LABEL: Record<string, string> = {
  db_schema: "数据库结构",
  db_stats: "数据库实测",
  code_ast: "代码定义",
  code_enum: "代码枚举",
  code_sql: "SQL 模型",
  doc_quote: "业务文档",
  implicit_fk: "关联推断",
  trace_feedback: "用户纠偏反馈",
};

function renderInlineRichText(raw: string) {
  const tokens = raw.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**")) {
      return (
        <strong key={i} style={{ fontWeight: 600 }}>
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`")) {
      return (
        <code key={i} className="chat-inline-code">
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <Fragment key={i}>{tok}</Fragment>;
  });
}

function formatSqlForDisplay(sql: string): string {
  return sql
    .replace(/^\s*\/\*[\s\S]*?\*\/\s*/g, "")
    .replace(/\s+(FROM|INNER JOIN|LEFT JOIN|RIGHT JOIN|JOIN|WHERE|GROUP BY|ORDER BY|HAVING)\s+/gi, "\n$1 ")
    .replace(/\s+AND\s+/gi, "\n  AND ")
    .trim();
}

function getItemTitle(item: ChangesetItem): string {
  const raw = String(item.payload_json.name || item.payload_json.title || item.entity_kind);
  return raw.replace(/`/g, "");
}

function getItemSubtitle(item: ChangesetItem): string {
  const p = item.payload_json;
  if (item.entity_kind === "class") {
    const disp = String(p.display_name || "");
    const propsCount = ((p.properties as unknown[] | undefined) || []).length;
    return disp && disp !== String(p.name) ? `${disp} · ${propsCount} 个属性` : `${propsCount} 个属性`;
  }
  if (item.entity_kind === "metric") {
    const dep = ((p.dependent_classes as string[] | undefined) || []).join("、");
    return dep ? `聚合自 ${dep}` : "只读聚合口径";
  }
  if (item.entity_kind === "relation") {
    return `${String(p.source_class_name || "")} → ${String(p.target_class_name || "")}`;
  }
  if (item.entity_kind === "conflict") {
    return String(p.conflict_type || "跨源定义不一致");
  }
  return String(p.rule_type || "业务约束");
}

function defaultConfirmPrompt(item: ChangesetItem): string {
  const qs = item.decision_dossier?.open_questions || [];
  if (qs.length > 0) return qs.join("；");
  if (item.entity_kind === "conflict") {
    return "不同数据源对同一概念的定义存在差异，请确认应以哪一方口径为准，或让助手现场查数核实。";
  }
  if (item.entity_kind === "metric") {
    return "请核对自动提取的 SQL 计算口径、过滤条件与同义词是否符合官方业务定义。";
  }
  if (item.entity_kind === "class") {
    return "请核对实体命名、属性类型及敏感字段（PII）标记是否准确。";
  }
  if (item.entity_kind === "relation") {
    return "请确认两个实体之间的关联方向、基数与关联字段是否正确。";
  }
  if (item.entity_kind === "action") return "请核对目标系统、参数、申请和审批权限。发布定义不会发起执行。";
  if (item.entity_kind === "retire_action") return "停用后将无法提交或执行该动作，已执行的操作不会撤销。";
  return "请确认该条业务规则是否应作为默认查询约束生效。";
}

export function ReviewWorkbench({
  activeNs,
  sources,
  changesets,
  activeCsId,
  csDetail,
  selectedItemId,
  busy,
  onSelectChangeset,
  onSelectItem,
  onItemDecision,
  onBatchApproveP2,
  onPublish,
  onSendChat,
  onBootstrapDemo,
  onOpenAddSource,
}: Props) {
  const [queueFilter, setQueueFilter] = useState<"pending" | "all">("all");
  const [stageMode, setStageMode] = useState<"card" | "graph">("card");

  const items = useMemo(() => csDetail?.items ?? [], [csDetail]);
  const isPublished = csDetail?.changeset.status === "published";

  const stats = useMemo(() => {
    const total = items.length;
    const pending = items.filter((i) => i.decision_status === "pending");
    const pendingP0 = pending.filter((i) => i.triage_bucket === "p0_conflict").length;
    const pendingP1 = pending.filter((i) => i.triage_bucket === "p1_core").length;
    const pendingP2 = pending.filter((i) => i.triage_bucket === "p2_batch").length;
    const resolved = total - pending.length;
    return { total, pendingCount: pending.length, pendingP0, pendingP1, pendingP2, resolved };
  }, [items]);

  // Effective filter: if user picked "pending" but everything is already decided, show "all" cleanly
  const effectiveFilter = queueFilter === "pending" && stats.pendingCount > 0 ? "pending" : "all";

  const orderedItems = useMemo(() => {
    const bucketOrder: Record<ChangesetItem["triage_bucket"], number> = {
      p0_conflict: 0,
      p1_core: 1,
      p2_batch: 2,
    };
    return [...items].sort((a, b) => {
      // Pending items first, then bucket priority
      const aPend = a.decision_status === "pending" ? 0 : 1;
      const bPend = b.decision_status === "pending" ? 0 : 1;
      if (aPend !== bPend) return aPend - bPend;
      return bucketOrder[a.triage_bucket] - bucketOrder[b.triage_bucket];
    });
  }, [items]);

  const selectedItem = useMemo(
    () => items.find((i) => i.id === selectedItemId) || orderedItems[0] || null,
    [items, orderedItems, selectedItemId]
  );

  const nextPendingItem = useMemo(() => {
    if (!selectedItem) return orderedItems.find((i) => i.decision_status === "pending") || null;
    const pendingList = orderedItems.filter((i) => i.decision_status === "pending");
    if (pendingList.length === 0) return null;
    const curIdx = pendingList.findIndex((i) => i.id === selectedItem.id);
    if (curIdx === -1) return pendingList[0];
    return pendingList[(curIdx + 1) % pendingList.length] || null;
  }, [orderedItems, selectedItem]);

  const handleDecisionAndAdvance = async (item: ChangesetItem, status: "approved" | "rejected") => {
    const pendingAfter = orderedItems.filter(
      (i) => i.decision_status === "pending" && i.id !== item.id
    );
    await onItemDecision(item.id, status);
    if (pendingAfter.length > 0) {
      onSelectItem(pendingAfter[0].id);
    }
  };

  if (!csDetail) {
    return (
      <div className="page-scroll">
        <div className="empty-state">
          <div className="empty-icon">
            <ListChecks size={22} strokeWidth={1.5} />
          </div>
          <h2>暂无待评审的变更提案</h2>
          <p>
            接入关系型数据库、分析湖仓、代码库、业务文档或 API 后，系统会自动分析并生成待确认的本体与指标变更提案。
          </p>
          <div style={{ display: "flex", justifyContent: "center", gap: 10 }}>
            <button className="btn btn-primary" disabled={busy} onClick={onBootstrapDemo}>
              加载 OMS 示例并开始挖掘
            </button>
            {activeNs && (
              <button className="btn" disabled={busy} onClick={onOpenAddSource}>
                <Plus size={15} strokeWidth={1.5} /> 添加数据源
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  const progressPct = stats.total > 0 ? Math.round((stats.resolved / stats.total) * 100) : 100;
  const confirmQuestion = selectedItem ? defaultConfirmPrompt(selectedItem) : "";
  const rationaleText = selectedItem?.decision_dossier?.rationale?.trim() || "";
  // Avoid displaying exact duplicate text in both "需要你确认" and "判断依据"
  const showSeparateRationale =
    Boolean(rationaleText) &&
    rationaleText.replace(/[`'"\s]/g, "") !== confirmQuestion.replace(/[`'"\s]/g, "");

  return (
    <div className="review-shell">
      {/* Top Guided Review Summary Bar */}
      <div className="review-topbar">
        <div className="review-topbar-left">
          <select
            className="ns-select"
            style={{ width: 260, height: 32 }}
            value={activeCsId}
            onChange={(e) => void onSelectChangeset(e.target.value)}
            aria-label="选择评审提案"
          >
            {changesets.map((cs) => (
              <option key={cs.id} value={cs.id}>
                {cs.title.replace(/^本体挖掘提案[:：]\s*/, "")}
                {cs.status === "published" ? " · 已发布" : " · 待评审"}
              </option>
            ))}
          </select>

          <div className="review-progress-wrap">
            <div className="review-progress-text tabular">
              {isPublished ? (
                <span style={{ color: "var(--sem-positive)", fontWeight: 500 }}>
                  已发布归档（共 {stats.total} 项变更）
                </span>
              ) : stats.pendingCount === 0 ? (
                <span style={{ color: "var(--sem-positive)", fontWeight: 500 }}>
                  全部 {stats.total} 项已确认，可以发布
                </span>
              ) : (
                <span>
                  待确认 <strong>{stats.pendingCount}</strong> / {stats.total} 项
                  {stats.pendingP0 > 0 && (
                    <span className="review-p0-hint"> · 含 {stats.pendingP0} 项冲突需裁决</span>
                  )}
                </span>
              )}
            </div>
            <div className="review-progress-track" aria-hidden="true">
              <div className="review-progress-fill" style={{ width: `${progressPct}%` }} />
            </div>
          </div>
        </div>

        <div className="review-topbar-right">
          <div className="segmented-control" role="tablist" aria-label="视图切换">
            <button
              type="button"
              className={`seg-btn ${stageMode === "card" ? "active" : ""}`}
              onClick={() => setStageMode("card")}
            >
              <ListChecks size={13} strokeWidth={1.5} style={{ marginRight: 4, verticalAlign: "-2px" }} />
              逐项评审
            </button>
            <button
              type="button"
              className={`seg-btn ${stageMode === "graph" ? "active" : ""}`}
              onClick={() => setStageMode("graph")}
            >
              <Network size={13} strokeWidth={1.5} style={{ marginRight: 4, verticalAlign: "-2px" }} />
              变更图谱
            </button>
          </div>

          {!isPublished && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy}
              onClick={() => void onPublish()}
            >
              <CheckCircle2 size={14} strokeWidth={1.5} />
              {stats.pendingCount > 0 ? "一键确认并发布" : "发布到本体图谱"}
            </button>
          )}
        </div>
      </div>

      {/* Main 3-Column Guided Review Body */}
      <div className="review-body">
        {/* Left: Clean Review Checklist */}
        <aside className="review-queue">
          <div className="review-queue-head">
            <div className="segmented-control" style={{ width: "100%" }}>
              <button
                type="button"
                className={`seg-btn ${effectiveFilter === "pending" ? "active" : ""}`}
                style={{ flex: 1 }}
                disabled={stats.pendingCount === 0}
                onClick={() => setQueueFilter("pending")}
              >
                待确认 ({stats.pendingCount})
              </button>
              <button
                type="button"
                className={`seg-btn ${effectiveFilter === "all" ? "active" : ""}`}
                style={{ flex: 1 }}
                onClick={() => setQueueFilter("all")}
              >
                全部 ({stats.total})
              </button>
            </div>
          </div>

          <div className="rail-scroll">
            {(["p0_conflict", "p1_core", "p2_batch"] as const).map((bucket) => {
              const bucketItems = items.filter((i) => {
                if (i.triage_bucket !== bucket) return false;
                if (effectiveFilter === "pending") return i.decision_status === "pending";
                return true;
              });
              if (bucketItems.length === 0) return null;
              const groupLabel =
                bucket === "p0_conflict"
                  ? "优先裁决 · 跨源冲突"
                  : bucket === "p1_core"
                  ? "核心变更 · 本体与指标"
                  : "常规映射 · 可批量通过";
              return (
                <div key={bucket} className="rail-group">
                  <div className="rail-group-title">
                    <span>{groupLabel}</span>
                    <span className="mono tabular">{bucketItems.length}</span>
                  </div>
                  {bucketItems.map((it) => {
                    const title = getItemTitle(it);
                    const sub = getItemSubtitle(it);
                    const kindMeta = KIND_META[it.entity_kind];
                    const isDone = it.decision_status !== "pending";
                    const isRejected = it.decision_status === "rejected";
                    return (
                      <button
                        key={it.id}
                        type="button"
                        className={`review-queue-item ${selectedItem?.id === it.id ? "selected" : ""} ${
                          isDone ? "is-done" : ""
                        }`}
                        onClick={() => onSelectItem(it.id)}
                      >
                        <div className="review-queue-item-top">
                          <span
                            className={`status-dot ${
                              isRejected
                                ? "negative"
                                : isDone
                                ? "positive"
                                : bucket === "p0_conflict"
                                ? "negative"
                                : "warning"
                            }`}
                          />
                          <span className="review-queue-kind">{kindMeta.label}</span>
                          <span className="review-queue-conf tabular">
                            {isDone
                              ? STATUS_LABEL[it.decision_status].text
                              : `${Math.round((it.decision_dossier?.confidence ?? 0.8) * 100)}%`}
                          </span>
                        </div>
                        <div className="review-queue-title">{title}</div>
                        <div className="review-queue-sub">{sub}</div>
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>

          {!isPublished && stats.pendingP2 > 0 && (
            <div className="rail-footer">
              <button
                type="button"
                className="btn"
                style={{ width: "100%" }}
                disabled={busy}
                onClick={() => void onBatchApproveP2()}
              >
                <CheckCheck size={15} strokeWidth={1.5} />
                <span>一键通过常规项（{stats.pendingP2}）</span>
              </button>
            </div>
          )}
        </aside>

        {/* Center: Guided Decision Card OR Full-Height Change Graph */}
        <main className="review-stage">
          {stageMode === "graph" ? (
            <OntologyGraphCanvas
              items={items}
              selectedItemId={selectedItem?.id ?? null}
              onSelectItem={(id) => onSelectItem(id)}
            />
          ) : selectedItem ? (
            <div className="decision-scroll">
              <div className="decision-card">
                {/* 1. Card Header: Clear Action Type + Full Un-truncated Title */}
                <div className="decision-card-head">
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span
                      className={`tag ${
                        selectedItem.entity_kind === "conflict"
                          ? "tag-negative"
                          : selectedItem.entity_kind === "metric"
                          ? "tag-accent"
                          : ""
                      }`}
                    >
                      {KIND_META[selectedItem.entity_kind].actionLabel}
                    </span>
                    <span className={`tag ${STATUS_LABEL[selectedItem.decision_status].tagClass}`}>
                      {STATUS_LABEL[selectedItem.decision_status].text}
                    </span>
                    <span className="tag">域：{selectedItem.domain_tag}</span>
                    <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                      置信度 {Math.round((selectedItem.decision_dossier?.confidence ?? 0.8) * 100)}%
                    </span>
                  </div>

                  <h1 className="decision-title">{getItemTitle(selectedItem)}</h1>
                  {Boolean(selectedItem.payload_json.display_name) &&
                    String(selectedItem.payload_json.display_name) !== getItemTitle(selectedItem) && (
                      <p className="decision-subtitle">
                        {String(selectedItem.payload_json.display_name)}
                      </p>
                    )}
                </div>

                {/* 2. Primary Callout: EXACTLY What Needs Human Confirmation */}
                <div
                  className={`decision-ask-box ${
                    isPublished
                      ? "is-archived"
                      : selectedItem.entity_kind === "conflict"
                      ? "is-conflict"
                      : "is-review"
                  }`}
                >
                  <div className="decision-ask-label">
                    {isPublished
                      ? "历史评审结论"
                      : selectedItem.entity_kind === "conflict"
                      ? "需要你裁决的冲突"
                      : "需要你确认的事项"}
                  </div>
                  <div className="decision-ask-text">{renderInlineRichText(confirmQuestion)}</div>

                  {!isPublished ? (
                    <div className="decision-action-bar">
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={busy}
                        onClick={() => void handleDecisionAndAdvance(selectedItem, "approved")}
                      >
                        <Check size={15} strokeWidth={1.7} />
                        {nextPendingItem && nextPendingItem.id !== selectedItem.id
                          ? "确认通过并看下一项"
                          : "确认通过"}
                      </button>
                      <button
                        type="button"
                        className="btn"
                        disabled={busy}
                        onClick={() => void handleDecisionAndAdvance(selectedItem, "rejected")}
                      >
                        <XCircle size={15} strokeWidth={1.5} /> 拒绝此项
                      </button>
                      {nextPendingItem && nextPendingItem.id !== selectedItem.id && (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => onSelectItem(nextPendingItem.id)}
                        >
                          <SkipForward size={14} strokeWidth={1.5} /> 跳过，看下一项
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="decision-archived-note">
                      <CheckCircle2 size={14} strokeWidth={1.5} />
                      <span>
                        该变更集已发布为正式本体（v{csDetail.changeset.published_version ?? 1}），当前为只读审计视图。
                      </span>
                    </div>
                  )}
                </div>

                {/* 3. Concrete Proposal Payload Preview (What You Are Actually Approving) */}
                {selectedItem.entity_kind === "action" && (
                  <ActionReview payload={selectedItem.payload_json} sources={sources} />
                )}
                {selectedItem.entity_kind === "class" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">变更内容 · 本体属性与字段映射</div>
                    {Boolean(selectedItem.payload_json.description) && (
                      <p className="decision-body-text">
                        {renderInlineRichText(String(selectedItem.payload_json.description))}
                      </p>
                    )}
                    {(((selectedItem.payload_json.properties as Array<Record<string, unknown>>) || [])
                      .length > 0) && (
                      <div className="decision-table-wrap">
                        <table className="table-clean">
                          <thead>
                            <tr>
                              <th>属性名</th>
                              <th style={{ width: 110 }}>数据类型</th>
                              <th>业务说明 / 枚举值</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(
                              (selectedItem.payload_json.properties as Array<
                                Record<string, unknown>
                              >) || []
                            ).map((prop) => {
                              const enumKeys = Object.keys(
                                (prop.enum_values as Record<string, unknown>) || {}
                              );
                              return (
                                <tr key={String(prop.name)}>
                                  <td className="mono" style={{ fontWeight: 500 }}>
                                    {String(prop.name)}
                                    {Boolean(prop.is_pii) && (
                                      <span className="pii-mini">
                                        <ShieldAlert size={10} strokeWidth={1.8} /> PII
                                      </span>
                                    )}
                                  </td>
                                  <td className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                                    {String(prop.xsd_type || "string").replace("xsd:", "")}
                                  </td>
                                  <td style={{ color: "var(--ink-secondary)", fontSize: 12.5 }}>
                                    <div>{String(prop.description || "—")}</div>
                                    {enumKeys.length > 0 && (
                                      <div className="inspector-chips" style={{ marginTop: 4 }}>
                                        {enumKeys.slice(0, 6).map((ek) => (
                                          <span key={ek} className="tag mono">
                                            {ek}
                                          </span>
                                        ))}
                                      </div>
                                    )}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}

                {selectedItem.entity_kind === "metric" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">变更内容 · 自动提取的指标口径</div>
                    <div className="decision-kv-grid">
                      <div>
                        <span className="decision-kv-k">依赖本体类</span>
                        <div className="decision-kv-v">
                          {((selectedItem.payload_json.dependent_classes as string[]) || []).join("、") ||
                            "底层物理表"}
                        </div>
                      </div>
                      <div>
                        <span className="decision-kv-k">单位 / 粒度</span>
                        <div className="decision-kv-v mono">
                          {String(selectedItem.payload_json.unit || "-")}
                          {selectedItem.payload_json.time_grain
                            ? ` · ${String(selectedItem.payload_json.time_grain)}`
                            : ""}
                        </div>
                      </div>
                    </div>
                    {((selectedItem.payload_json.synonyms as string[]) || []).length > 0 && (
                      <div className="inspector-chips" style={{ marginTop: 8 }}>
                        {((selectedItem.payload_json.synonyms as string[]) || []).map((s) => (
                          <span key={s} className="tag">
                            {s}
                          </span>
                        ))}
                      </div>
                    )}
                    {Boolean(selectedItem.payload_json.sql_expression) && (
                      <pre
                        className="code-block"
                        style={{
                          marginTop: 10,
                          fontSize: 12,
                          whiteSpace: "pre-wrap",
                          wordBreak: "break-word",
                        }}
                      >
                        {formatSqlForDisplay(String(selectedItem.payload_json.sql_expression))}
                      </pre>
                    )}
                  </div>
                )}

                {selectedItem.entity_kind === "relation" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">变更内容 · 语义关联定义</div>
                    <div className="decision-relation-pill">
                      <strong>{String(selectedItem.payload_json.source_class_name || "")}</strong>
                      <ArrowRight size={14} strokeWidth={1.5} color="var(--accent)" />
                      <span className="tag tag-accent mono">
                        {String(selectedItem.payload_json.name || "")} ·{" "}
                        {String(selectedItem.payload_json.cardinality || "N:1")}
                      </span>
                      <ArrowRight size={14} strokeWidth={1.5} color="var(--accent)" />
                      <strong>{String(selectedItem.payload_json.target_class_name || "")}</strong>
                    </div>
                    {Boolean(selectedItem.payload_json.join_hint) && (
                      <pre
                        className="code-block"
                        style={{ marginTop: 8, fontSize: 12, whiteSpace: "pre-wrap" }}
                      >
                        JOIN ON {String(selectedItem.payload_json.join_hint)}
                      </pre>
                    )}
                  </div>
                )}

                {selectedItem.entity_kind === "rule" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">变更内容 · 业务规则表达式</div>
                    {Boolean(selectedItem.payload_json.description) && (
                      <p className="decision-body-text">
                        {renderInlineRichText(String(selectedItem.payload_json.description))}
                      </p>
                    )}
                    {Boolean(selectedItem.payload_json.expression) && (
                      <pre
                        className="code-block"
                        style={{ marginTop: 6, fontSize: 12, whiteSpace: "pre-wrap" }}
                      >
                        {String(selectedItem.payload_json.expression)}
                      </pre>
                    )}
                  </div>
                )}

                {/* 4. Deduplicated Rationale + Full-Width Multi-Source Evidence Cards */}
                {showSeparateRationale && (
                  <div className="decision-section">
                    <div className="decision-sec-title">分析依据</div>
                    <p className="decision-body-text">{renderInlineRichText(rationaleText)}</p>
                  </div>
                )}

                <div className="decision-section">
                  <div className="decision-sec-title">
                    多源证据（{selectedItem.decision_dossier?.evidences?.length ?? 0} 条）
                  </div>
                  <div className="decision-evidence-grid">
                    {(selectedItem.decision_dossier?.evidences || []).map((ev, idx) => (
                      <div key={idx} className="decision-evidence-card">
                        <div className="decision-evidence-head">
                          <span className="tag">
                            {ev.type.startsWith("db") ? (
                              <Database size={11} strokeWidth={1.5} />
                            ) : (
                              <FileText size={11} strokeWidth={1.5} />
                            )}
                            {EVIDENCE_TYPE_LABEL[ev.type] || ev.type}
                          </span>
                          <span className="decision-evidence-ref mono" title={ev.ref}>
                            {ev.ref}
                          </span>
                        </div>
                        <div className="decision-evidence-summary">
                          {renderInlineRichText(ev.summary)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {(selectedItem.decision_dossier?.alternatives_rejected?.length ?? 0) > 0 && (
                  <div className="decision-section">
                    <div className="decision-sec-title">已排除的备选方案</div>
                    <div style={{ display: "grid", gap: 8 }}>
                      {selectedItem.decision_dossier.alternatives_rejected.map((alt, idx) => (
                        <div key={idx} className="decision-alt-card">
                          <div style={{ fontWeight: 500, color: "var(--ink-primary)" }}>
                            {renderInlineRichText(alt.option)}
                          </div>
                          <div style={{ color: "var(--ink-secondary)", fontSize: 12.5, marginTop: 2 }}>
                            {renderInlineRichText(alt.reason)}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="empty-state">
              <p style={{ color: "var(--ink-muted)" }}>请从左侧选择一项变更进行评审。</p>
            </div>
          )}
        </main>

        {/* Right: Focused Review Assistant */}
        <CopilotPanel
          detail={csDetail}
          selectedItem={selectedItem}
          busy={busy}
          isPublished={isPublished}
          onSendChat={onSendChat}
        />
      </div>
    </div>
  );
}
