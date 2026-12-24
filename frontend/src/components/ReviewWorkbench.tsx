import { ActionReview } from "./ActionDefinitions";
import { Fragment, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  BookOpen,
  Boxes,
  Check,
  CheckCheck,
  CheckCircle2,
  Code2,
  Database,
  FileText,
  GitFork,
  ListChecks,
  MessageSquare,
  Network,
  Pencil,
  Scale,
  ShieldAlert,
  SkipForward,
  Terminal,
  XCircle,
} from "lucide-react";
import { useI18n } from "../i18n";
import type { ChangesetDetail, ChangesetItem, ChangesetSummary, DataSource } from "../types";
import { CopilotPanel } from "./CopilotPanel";
import { MarkdownText } from "./MarkdownText";
import { OntologyGraphCanvas } from "./OntologyGraphCanvas";
import { SlideOverDrawer } from "./SlideOverDrawer";

interface Props {
  sources: DataSource[];
  changesets: ChangesetSummary[];
  activeCsId: string;
  csDetail: ChangesetDetail | null;
  selectedItemId: string | null;
  busy: boolean;
  onSelectChangeset: (csId: string) => Promise<void>;
  onSelectItem: (itemId: string) => void;
  onItemDecision: (
    itemId: string,
    status: "approved" | "rejected" | "amended",
    choice?: string,
    payloadPatch?: Record<string, unknown>,
  ) => Promise<void>;
  onBatchApproveP2: () => Promise<void>;
  onPublish: () => Promise<void>;
  onSendChat: (message: string) => Promise<void>;
  onOpenMining?: () => void;
}

export interface KindMetaEntry {
  labelZh: string;
  labelEn: string;
  actionLabelZh: string;
  actionLabelEn: string;
  icon: typeof Boxes;
}

const DEFAULT_KIND_META: KindMetaEntry = {
  labelZh: "本体变更",
  labelEn: "Ontology Change",
  actionLabelZh: "复核变更内容",
  actionLabelEn: "Review Proposed Change",
  icon: Boxes,
};

export const KIND_META: Record<string, KindMetaEntry> = {
  action: {
    labelZh: "业务动作",
    labelEn: "Business Action",
    actionLabelZh: "复核规则与权限",
    actionLabelEn: "Review Rules & Permissions",
    icon: ListChecks,
  },
  retire_action: {
    labelZh: "停用动作",
    labelEn: "Retire Action",
    actionLabelZh: "复核停用影响",
    actionLabelEn: "Review Retirement Impact",
    icon: ShieldAlert,
  },
  import: {
    labelZh: "导入本体",
    labelEn: "Import Ontology",
    actionLabelZh: "复核导入内容",
    actionLabelEn: "Review Imported Ontology",
    icon: Database,
  },
  recipe: {
    labelZh: "计算方案",
    labelEn: "Execution Recipe",
    actionLabelZh: "复核计算步骤",
    actionLabelEn: "Review Computation Steps",
    icon: BarChart3,
  },
  conflict: {
    labelZh: "跨源冲突",
    labelEn: "Cross-Source Conflict",
    actionLabelZh: "冲突需裁决",
    actionLabelEn: "Conflict to Resolve",
    icon: AlertTriangle,
  },
  class: {
    labelZh: "本体类",
    labelEn: "Ontology Class",
    actionLabelZh: "新增本体类",
    actionLabelEn: "New Ontology Class",
    icon: Boxes,
  },
  metric: {
    labelZh: "治理指标",
    labelEn: "Governed Metric",
    actionLabelZh: "自动提取指标",
    actionLabelEn: "Extracted Metric",
    icon: BarChart3,
  },
  relation: {
    labelZh: "语义关系",
    labelEn: "Semantic Relation",
    actionLabelZh: "新增语义关系",
    actionLabelEn: "New Semantic Relation",
    icon: GitFork,
  },
  rule: {
    labelZh: "业务规则",
    labelEn: "Business Rule",
    actionLabelZh: "新增业务规则",
    actionLabelEn: "New Business Rule",
    icon: Scale,
  },
  operator: {
    labelZh: "查询算子",
    labelEn: "Query Operator",
    actionLabelZh: "新增查询算子",
    actionLabelEn: "New Query Operator",
    icon: Terminal,
  },
  playbook: {
    labelZh: "场景手册",
    labelEn: "Scenario Playbook",
    actionLabelZh: "复核场景手册",
    actionLabelEn: "Review Scenario Playbook",
    icon: BookOpen,
  },
  wiki: {
    labelZh: "概念 Wiki",
    labelEn: "Concept Wiki",
    actionLabelZh: "复核概念说明",
    actionLabelEn: "Review Concept Wiki",
    icon: FileText,
  },
};

export function getKindMeta(entityKind: string): KindMetaEntry {
  return KIND_META[entityKind] || {
    ...DEFAULT_KIND_META,
    labelZh: entityKind || DEFAULT_KIND_META.labelZh,
    labelEn: entityKind || DEFAULT_KIND_META.labelEn,
  };
}

const STATUS_LABEL: Record<
  ChangesetItem["decision_status"],
  { textZh: string; textEn: string; tagClass: string }
> = {
  pending: { textZh: "待确认", textEn: "Pending", tagClass: "tag-warning" },
  approved: { textZh: "已通过", textEn: "Approved", tagClass: "tag-positive" },
  amended: { textZh: "已修订", textEn: "Amended", tagClass: "tag-positive" },
  rejected: { textZh: "已拒绝", textEn: "Rejected", tagClass: "tag-negative" },
};

const EVIDENCE_TYPE_LABEL: Record<string, [string, string]> = {
  db_schema: ["数据库结构", "DB Schema"],
  db_stats: ["数据库实测", "DB Profile Stats"],
  code_ast: ["代码定义", "Code AST"],
  code_enum: ["代码枚举", "Code Enum"],
  code_sql: ["SQL 模型", "SQL Model"],
  doc_quote: ["业务文档", "Business Doc"],
  implicit_fk: ["关联推断", "Inferred Foreign Key"],
  trace_feedback: ["用户纠偏反馈", "User Correction Feedback"],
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

function getItemSubtitle(item: ChangesetItem, tr: (zh: string, en: string) => string): string {
  const p = item.payload_json;
  if (item.entity_kind === "class") {
    const disp = String(p.display_name || "");
    const propsCount = ((p.properties as unknown[] | undefined) || []).length;
    const countLabel = tr(`${propsCount} 个属性`, `${propsCount} properties`);
    return disp && disp !== String(p.name) ? `${disp} · ${countLabel}` : countLabel;
  }
  if (item.entity_kind === "metric") {
    const dep = ((p.dependent_classes as string[] | undefined) || []).join(tr("、", ", "));
    return dep ? tr(`聚合自 ${dep}`, `Aggregated from ${dep}`) : tr("只读聚合口径", "Read-only aggregate metric");
  }
  if (item.entity_kind === "relation") {
    return `${String(p.source_class_name || "")} → ${String(p.target_class_name || "")}`;
  }
  if (item.entity_kind === "conflict") {
    return String(p.conflict_type || tr("跨源定义不一致", "Cross-source definition mismatch"));
  }
  if (item.entity_kind === "playbook") {
    const bindings = ((p.bindings as unknown[] | undefined) || []).length;
    return String(p.when_to_use || (bindings > 0 ? tr(`绑定 ${bindings} 项资产`, `Bound to ${bindings} assets`) : tr("整篇场景手册", "Full-doc Playbook")));
  }
  if (item.entity_kind === "wiki") {
    const bindings = ((p.bindings as Array<{ target_name?: string }> | undefined) || []);
    return bindings[0]?.target_name
      ? tr(`概念说明 · ${bindings[0].target_name}`, `Concept Wiki · ${bindings[0].target_name}`)
      : tr("概念说明文档", "Concept Wiki Document");
  }
  if (item.entity_kind === "operator") {
    const cls = String(p.bound_class_name || p.class_name || "");
    const kind = String(p.binding_kind || "sql_template");
    return cls ? `${cls} · ${kind}` : kind;
  }
  if (item.entity_kind === "recipe") {
    const steps = ((p.steps as unknown[] | undefined) || []).length;
    return tr(`${steps} 步联邦计算`, `${steps}-step federated recipe`);
  }
  return String(p.rule_type || p.summary || tr("业务约束", "Business Constraint"));
}

function defaultConfirmPrompt(item: ChangesetItem, tr: (zh: string, en: string) => string): string {
  const qs = item.decision_dossier?.open_questions || [];
  if (qs.length > 0) return qs.join(tr("；", "; "));
  if (item.entity_kind === "conflict") {
    return tr(
      "不同数据源对同一概念的定义存在差异，请确认应以哪一方口径为准，或让助手现场查数核实。",
      "Different data sources define this concept inconsistently. Confirm which definition should prevail or ask the assistant to verify against live data.",
    );
  }
  if (item.entity_kind === "metric") {
    return tr(
      "请核对自动提取的 SQL 计算口径、过滤条件与同义词是否符合官方业务定义。",
      "Verify that the extracted SQL formula, filter predicates, and synonyms match the official business definition.",
    );
  }
  if (item.entity_kind === "class") {
    return tr(
      "请核对实体命名、属性类型及敏感字段（PII）标记是否准确。",
      "Verify that the entity naming, property data types, and PII flags are accurate.",
    );
  }
  if (item.entity_kind === "relation") {
    return tr(
      "请确认两个实体之间的关联方向、基数与关联字段是否正确。",
      "Confirm that the relation direction, cardinality, and join keys between the two entities are correct.",
    );
  }
  if (item.entity_kind === "playbook") {
    return tr(
      "请核对场景手册的适用条件、排查步骤与关联对象是否正确。发布后将整篇提供给业务人员与 Agent 消费。",
      "Verify the playbook's applicability, steps, and bound objects. Published playbooks are served whole to users and agents.",
    );
  }
  if (item.entity_kind === "wiki") {
    return tr(
      "请确认该概念说明的业务释义与挂载对象是否准确。",
      "Confirm that this Concept Wiki explanation and target binding are accurate.",
    );
  }
  if (item.entity_kind === "operator") {
    return tr(
      "请确认只读查询算子的必填入参、底层绑定与示例参数是否安全可用。",
      "Verify that this read-only query operator's input contract, binding spec, and sample params are safe and valid.",
    );
  }
  if (item.entity_kind === "action")
    return tr(
      "请核对目标系统、参数、申请和审批权限。发布定义不会发起执行。",
      "Verify target system, parameters, requester, and approval permissions. Publishing a definition does not trigger execution.",
    );
  if (item.entity_kind === "retire_action")
    return tr(
      "停用后将无法提交或执行该动作，已执行的操作不会撤销。",
      "Once retired, this action can no longer be requested or executed. Previously executed operations are not reverted.",
    );
  return tr(
    "请确认该条业务规则是否应作为默认查询约束生效。",
    "Confirm whether this business rule should be enforced as a default query constraint.",
  );
}

export function ReviewWorkbench({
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
  onOpenMining,
}: Props) {
  const { tr } = useI18n();
  const [queueFilter, setQueueFilter] = useState<"pending" | "all">("all");
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [stageMode, setStageMode] = useState<"card" | "graph">("card");
  const [editingInline, setEditingInline] = useState(false);
  const [editDisplayName, setEditDisplayName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editSql, setEditSql] = useState("");
  const [editMarkdown, setEditMarkdown] = useState("");
  const [editProps, setEditProps] = useState<Array<Record<string, unknown>>>([]);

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

  useEffect(() => {
    setEditingInline(false);
  }, [selectedItem?.id]);

  const startInlineEdit = (item: ChangesetItem) => {
    const p = item.payload_json;
    setEditDisplayName(String(p.display_name || p.title || p.name || ""));
    setEditDescription(String(p.description || p.summary || ""));
    setEditSql(String(p.sql_expression || p.expression || ""));
    setEditMarkdown(String(p.content_markdown || ""));
    setEditProps(
      Array.isArray(p.properties)
        ? (p.properties as Array<Record<string, unknown>>).map((pr) => ({ ...pr }))
        : [],
    );
    setEditingInline(true);
  };

  const saveInlineEdit = async (item: ChangesetItem) => {
    const patch: Record<string, unknown> = {};
    if (item.entity_kind === "playbook" || item.entity_kind === "wiki") {
      if (editDisplayName.trim()) patch.title = editDisplayName.trim();
      patch.summary = editDescription.trim();
      if (editMarkdown.trim()) patch.content_markdown = editMarkdown;
    } else {
      if (editDisplayName.trim()) patch.display_name = editDisplayName.trim();
      patch.description = editDescription.trim();
      if (item.entity_kind === "metric" && editSql.trim()) {
        patch.sql_expression = editSql.trim();
      }
      if (item.entity_kind === "rule" && editSql.trim()) {
        patch.expression = editSql.trim();
      }
      if (item.entity_kind === "class" && editProps.length > 0) {
        patch.properties = editProps;
      }
    }
    await onItemDecision(item.id, "amended", undefined, patch);
    setEditingInline(false);
  };

  const nextPendingItem = useMemo(() => {
    if (!selectedItem) return orderedItems.find((i) => i.decision_status === "pending") || null;
    const pendingList = orderedItems.filter((i) => i.decision_status === "pending");
    if (pendingList.length === 0) return null;
    const curIdx = pendingList.findIndex((i) => i.id === selectedItem.id);
    if (curIdx === -1) return pendingList[0];
    return pendingList[(curIdx + 1) % pendingList.length] || null;
  }, [orderedItems, selectedItem]);

  const handleDecisionAndAdvance = async (
    item: ChangesetItem,
    status: "approved" | "rejected",
    choice?: string,
  ) => {
    const pendingAfter = orderedItems.filter(
      (i) => i.decision_status === "pending" && i.id !== item.id
    );
    await onItemDecision(item.id, status, choice);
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
          <h2>{tr("暂无待评审的变更提案", "No Pending Changesets")}</h2>
          {onOpenMining ? (
            <>
              <p>
                {tr(
                  "先在本体挖掘中生成候选方案，再到这里逐项查看证据。",
                  "Generate a candidate changeset in Ontology Mining first, then inspect evidence item by item here.",
                )}
              </p>
              <button className="btn btn-primary" disabled={busy} onClick={onOpenMining}>
                {tr("前往本体挖掘", "Go to Ontology Mining")}
              </button>
            </>
          ) : (
            <p>{tr("请等待数据工程师提交新的变更提案。", "Wait for a data engineer to submit a new changeset.")}</p>
          )}
        </div>
      </div>
    );
  }

  const progressPct = stats.total > 0 ? Math.round((stats.resolved / stats.total) * 100) : 100;
  const confirmQuestion = selectedItem ? defaultConfirmPrompt(selectedItem, tr) : "";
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
            aria-label={tr("选择评审提案", "Select changeset")}
          >
            {changesets.map((cs) => (
              <option key={cs.id} value={cs.id}>
                {cs.title.replace(/^(?:本体挖掘提案|结构预扫提案 \(L1\))[:：]\s*/, "")}
                {cs.status === "published" ? tr(" · 已发布", " · Published") : tr(" · 待评审", " · In Review")}
              </option>
            ))}
          </select>

          {(() => {
            const csMeta = csDetail.changeset;
            const mode = String(csMeta.summary_json?.mining_mode || "");
            if (csMeta.summary_json?.sample === "adventure-works") return <span className="tag">{tr("结构扫描与预置业务规则","Schema scan and curated definitions")}</span>;
            const isAgent =
              mode === "agent_l1_l2" ||
              mode === "agent_proposal" ||
              csMeta.origin === "external_agent";
            const isL1Only =
              mode === "structural_l1_only" ||
              mode === "structural_l1_llm_polish" ||
              (!isAgent && csMeta.origin === "mining");
            if (!isAgent && !isL1Only) return null;
            return (
              <span
                className={`tag ${isAgent ? "tag-positive" : "tag-warning"}`}
                style={{ fontSize: 11.5, whiteSpace: "nowrap" }}
                title={
                  isAgent
                    ? tr(
                        `由外部 Agent (${String(csMeta.summary_json?.agent_name || "Agent Runtime")}) 深度挖掘并提交`,
                        `Mined and submitted by Agent (${String(csMeta.summary_json?.agent_name || "Agent Runtime")})`,
                      )
                    : tr(
                        "仅由内置确定性引擎预扫生成（无 Agent 深度挖掘状态机/复杂规则/指标/算子）",
                        "Generated by built-in deterministic structural pre-scan only (no Agent deep L2 mining)",
                      )
                }
              >
                {isAgent
                  ? tr("Agent 完整挖掘 (L1+L2)", "Agent Mining (L1+L2)")
                  : tr("仅结构预扫 (L1 · 无 Agent)", "Structural Pre-Scan (L1 · No Agent)")}
              </span>
            );
          })()}

          <div className="review-progress-wrap">
            <div className="review-progress-text tabular">
              {isPublished ? (
                <span style={{ color: "var(--sem-positive)", fontWeight: 500 }}>
                  {tr(`已发布归档（共 ${stats.total} 项变更）`, `Published archive (${stats.total} items)`)}
                </span>
              ) : stats.pendingCount === 0 ? (
                <span style={{ color: "var(--sem-positive)", fontWeight: 500 }}>
                  {tr(`全部 ${stats.total} 项已确认，可以发布`, `All ${stats.total} items confirmed — ready to publish`)}
                </span>
              ) : (
                <span>
                  {tr("待确认 ", "Pending ")}
                  <strong>{stats.pendingCount}</strong> / {stats.total}
                  {tr(" 项", " items")}
                  {stats.pendingP0 > 0 && (
                    <span className="review-p0-hint">
                      {tr(
                        ` · 含 ${stats.pendingP0} 项冲突需裁决`,
                        ` · ${stats.pendingP0} conflicts to resolve`,
                      )}
                    </span>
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
          <div className="segmented-control" role="tablist" aria-label={tr("视图切换", "View mode")}>
            <button
              type="button"
              className={`seg-btn ${stageMode === "card" ? "active" : ""}`}
              onClick={() => setStageMode("card")}
            >
              <ListChecks size={13} strokeWidth={1.5} style={{ marginRight: 4, verticalAlign: "-2px" }} />
              {tr("逐项评审", "Item Review")}
            </button>
            <button
              type="button"
              className={`seg-btn ${stageMode === "graph" ? "active" : ""}`}
              onClick={() => setStageMode("graph")}
            >
              <Network size={13} strokeWidth={1.5} style={{ marginRight: 4, verticalAlign: "-2px" }} />
              {tr("变更图谱", "Change Graph")}
            </button>
          </div>

          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setCopilotOpen(true)}
            title={tr("打开评审助手进行现场数据探查与讨论", "Open review assistant for live data probing")}
          >
            <MessageSquare size={13} strokeWidth={1.6} />
            {tr("AI 探查", "AI Probe")}
          </button>

          {!isPublished && (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy}
              onClick={() => {const block=csDetail?.items.find(i=>i.decision_status==="pending"&&i.triage_bucket==="p0_conflict"); if(block){setQueueFilter("pending");onSelectItem(block.id)}else void onPublish()}}
            >
              <CheckCircle2 size={14} strokeWidth={1.5} />
              {stats.pendingP0 > 0 ? tr("查看下一项分歧","Review next issue") : tr("试算并发布","Preview release")}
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
                {tr(`待确认 (${stats.pendingCount})`, `Pending (${stats.pendingCount})`)}
              </button>
              <button
                type="button"
                className={`seg-btn ${effectiveFilter === "all" ? "active" : ""}`}
                style={{ flex: 1 }}
                onClick={() => setQueueFilter("all")}
              >
                {tr(`全部 (${stats.total})`, `All (${stats.total})`)}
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
                  ? tr("优先裁决 · 跨源冲突", "P0 · Cross-Source Conflicts")
                  : bucket === "p1_core"
                  ? tr("核心变更 · 本体与指标", "P1 · Core Ontology & Metrics")
                  : tr("常规映射 · 可批量通过", "P2 · Routine Mappings (Batch)");
              return (
                <div key={bucket} className="rail-group">
                  <div className="rail-group-title">
                    <span>{groupLabel}</span>
                    <span className="mono tabular">{bucketItems.length}</span>
                  </div>
                  {bucketItems.map((it) => {
                    const title = getItemTitle(it);
                    const sub = getItemSubtitle(it, tr);
                    const kindMeta = getKindMeta(it.entity_kind);
                    const stMeta = STATUS_LABEL[it.decision_status] || STATUS_LABEL.pending;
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
                          <span className="review-queue-kind">{tr(kindMeta.labelZh, kindMeta.labelEn)}</span>
                          <span className="review-queue-conf tabular">
                            {isDone
                              ? tr(stMeta.textZh, stMeta.textEn)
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
                <span>
                  {tr(`一键通过常规项（${stats.pendingP2}）`, `Batch Approve Routine (${stats.pendingP2})`)}
                </span>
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
                          : selectedItem.entity_kind === "metric" || selectedItem.entity_kind === "operator"
                          ? "tag-accent"
                          : ""
                      }`}
                    >
                      {tr(
                        getKindMeta(selectedItem.entity_kind).actionLabelZh,
                        getKindMeta(selectedItem.entity_kind).actionLabelEn,
                      )}
                    </span>
                    <span className={`tag ${(STATUS_LABEL[selectedItem.decision_status] || STATUS_LABEL.pending).tagClass}`}>
                      {tr(
                        (STATUS_LABEL[selectedItem.decision_status] || STATUS_LABEL.pending).textZh,
                        (STATUS_LABEL[selectedItem.decision_status] || STATUS_LABEL.pending).textEn,
                      )}
                    </span>
                    <span className="tag">
                      {tr(`域：${selectedItem.domain_tag}`, `Domain: ${selectedItem.domain_tag}`)}
                    </span>
                    <span className="tabular" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                      {tr("置信度 ", "Confidence ")}
                      {Math.round((selectedItem.decision_dossier?.confidence ?? 0.8) * 100)}%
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
                      ? tr("历史评审结论", "Archived Review Decision")
                      : selectedItem.entity_kind === "conflict"
                      ? tr("需要你裁决的冲突", "Conflict Requiring Your Decision")
                      : tr("需要你确认的事项", "Item Requiring Confirmation")}
                  </div>
                  <div className="decision-ask-text">{renderInlineRichText(confirmQuestion)}</div>

                  {!isPublished ? (
                    <div className="decision-action-bar">
                      {selectedItem.entity_kind === "conflict" ? (
                        <>
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={busy}
                            onClick={() => void handleDecisionAndAdvance(selectedItem, "approved", "code")}
                          >
                            <Code2 size={15} strokeWidth={1.6} />
                            {tr("按代码/库表口径确认", "Follow Code / DB")}
                          </button>
                          <button
                            type="button"
                            className="btn"
                            disabled={busy}
                            onClick={() => void handleDecisionAndAdvance(selectedItem, "approved", "doc")}
                          >
                            <FileText size={15} strokeWidth={1.6} />
                            {tr("按业务文档口径确认", "Follow Business Doc")}
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => void handleDecisionAndAdvance(selectedItem, "approved")}
                        >
                          <Check size={15} strokeWidth={1.7} />
                          {nextPendingItem && nextPendingItem.id !== selectedItem.id
                            ? tr("确认通过并看下一项", "Approve & Next")
                            : tr("确认通过", "Approve")}
                        </button>
                      )}
                      {["class", "metric", "relation", "rule", "playbook", "wiki", "operator"].includes(
                        selectedItem.entity_kind,
                      ) && (
                        <button
                          type="button"
                          className="btn"
                          disabled={busy}
                          onClick={() => (editingInline ? setEditingInline(false) : startInlineEdit(selectedItem))}
                        >
                          <Pencil size={14} strokeWidth={1.6} />
                          {editingInline ? tr("取消修订", "Cancel Edit") : tr("就地修订", "Edit Inline")}
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn"
                        disabled={busy}
                        onClick={() => void handleDecisionAndAdvance(selectedItem, "rejected")}
                      >
                        <XCircle size={15} strokeWidth={1.5} /> {tr("拒绝此项", "Reject")}
                      </button>
                      {nextPendingItem && nextPendingItem.id !== selectedItem.id && (
                        <button
                          type="button"
                          className="btn btn-ghost"
                          onClick={() => onSelectItem(nextPendingItem.id)}
                        >
                          <SkipForward size={14} strokeWidth={1.5} /> {tr("跳过，看下一项", "Skip to Next")}
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="decision-archived-note">
                      <CheckCircle2 size={14} strokeWidth={1.5} />
                      <span>
                        {tr(
                          `该变更集已发布为正式本体（v${csDetail.changeset.published_version ?? 1}），当前为只读审计视图。`,
                          `This changeset has been published as Ontology v${csDetail.changeset.published_version ?? 1} (read-only audit view).`,
                        )}
                      </span>
                    </div>
                  )}
                </div>

                {/* Inline Revision Panel */}
                {editingInline && !isPublished && (
                  <div
                    className="decision-section"
                    style={{
                      padding: 14,
                      borderRadius: 10,
                      border: "1px solid var(--border-strong)",
                      background: "var(--bg-muted)",
                    }}
                  >
                    <div className="decision-sec-title" style={{ marginBottom: 10 }}>
                      {tr("就地修订提案内容（保存后自动标记为已修订）", "Inline Revision (Marks item as Amended on save)")}
                    </div>
                    <div style={{ display: "grid", gap: 10 }}>
                      <div>
                        <label style={{ fontSize: 12, color: "var(--ink-muted)", display: "block", marginBottom: 4 }}>
                          {selectedItem.entity_kind === "playbook" || selectedItem.entity_kind === "wiki"
                            ? tr("文档标题", "Document Title")
                            : tr("显示名称", "Display Name")}
                        </label>
                        <input
                          className="input"
                          value={editDisplayName}
                          onChange={(e) => setEditDisplayName(e.target.value)}
                        />
                      </div>
                      <div>
                        <label style={{ fontSize: 12, color: "var(--ink-muted)", display: "block", marginBottom: 4 }}>
                          {selectedItem.entity_kind === "playbook" || selectedItem.entity_kind === "wiki"
                            ? tr("一句话摘要", "Summary")
                            : tr("业务说明", "Description")}
                        </label>
                        <textarea
                          className="textarea"
                          rows={3}
                          value={editDescription}
                          onChange={(e) => setEditDescription(e.target.value)}
                        />
                      </div>
                      {(selectedItem.entity_kind === "metric" || selectedItem.entity_kind === "rule") && (
                        <div>
                          <label style={{ fontSize: 12, color: "var(--ink-muted)", display: "block", marginBottom: 4 }}>
                            {selectedItem.entity_kind === "metric"
                              ? tr("SQL 计算口径", "SQL Expression")
                              : tr("规则表达式", "Rule Expression")}
                          </label>
                          <textarea
                            className="textarea mono"
                            rows={4}
                            value={editSql}
                            onChange={(e) => setEditSql(e.target.value)}
                          />
                        </div>
                      )}
                      {(selectedItem.entity_kind === "playbook" || selectedItem.entity_kind === "wiki") && (
                        <div>
                          <label style={{ fontSize: 12, color: "var(--ink-muted)", display: "block", marginBottom: 4 }}>
                            {tr("完整正文 (Markdown)", "Full Content (Markdown)")}
                          </label>
                          <textarea
                            className="textarea mono"
                            rows={8}
                            value={editMarkdown}
                            onChange={(e) => setEditMarkdown(e.target.value)}
                          />
                        </div>
                      )}
                      {selectedItem.entity_kind === "class" && editProps.length > 0 && (
                        <div>
                          <label style={{ fontSize: 12, color: "var(--ink-muted)", display: "block", marginBottom: 6 }}>
                            {tr("敏感字段 (PII) 快速开关", "Quick PII Field Toggles")}
                          </label>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                            {editProps.map((prop, idx) => (
                              <label
                                key={String(prop.name || idx)}
                                className="tag"
                                style={{
                                  cursor: "pointer",
                                  background: prop.is_pii ? "rgba(220,38,38,0.12)" : "var(--bg-surface)",
                                  borderColor: prop.is_pii ? "var(--sem-negative)" : "var(--border-subtle)",
                                }}
                              >
                                <input
                                  type="checkbox"
                                  checked={Boolean(prop.is_pii)}
                                  onChange={(e) => {
                                    const next = [...editProps];
                                    next[idx] = { ...next[idx], is_pii: e.target.checked };
                                    setEditProps(next);
                                  }}
                                  style={{ marginRight: 4 }}
                                />
                                <span className="mono">{String(prop.name)}</span>
                              </label>
                            ))}
                          </div>
                        </div>
                      )}
                      <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                        <button type="button" className="btn" onClick={() => setEditingInline(false)}>
                          {tr("取消", "Cancel")}
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => void saveInlineEdit(selectedItem)}
                        >
                          <Check size={14} /> {tr("保存修订", "Save Amendment")}
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* 3. Concrete Proposal Payload Preview (What You Are Actually Approving) */}
                {selectedItem.entity_kind === "action" && (
                  <ActionReview payload={selectedItem.payload_json} sources={sources} />
                )}
                {selectedItem.entity_kind === "class" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">
                      {tr("变更内容 · 本体属性与字段映射", "Change Details · Class Properties & Field Mappings")}
                    </div>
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
                              <th>{tr("属性名", "Property")}</th>
                              <th style={{ width: 110 }}>{tr("数据类型", "Data Type")}</th>
                              <th>{tr("业务说明 / 枚举值", "Description / Enum Values")}</th>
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
                    <div className="decision-sec-title">
                      {tr("变更内容 · 自动提取的指标口径", "Change Details · Extracted Metric Definition")}
                    </div>
                    <div className="decision-kv-grid">
                      <div>
                        <span className="decision-kv-k">{tr("依赖本体类", "Dependent Classes")}</span>
                        <div className="decision-kv-v">
                          {((selectedItem.payload_json.dependent_classes as string[]) || []).join(
                            tr("、", ", "),
                          ) || tr("底层物理表", "Physical Table")}
                        </div>
                      </div>
                      <div>
                        <span className="decision-kv-k">{tr("单位 / 粒度", "Unit / Grain")}</span>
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
                    <div className="decision-sec-title">
                      {tr("变更内容 · 语义关联定义", "Change Details · Semantic Relation")}
                    </div>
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
                    <div className="decision-sec-title">
                      {tr("变更内容 · 业务规则表达式", "Change Details · Business Rule Expression")}
                    </div>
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

                {(selectedItem.entity_kind === "playbook" || selectedItem.entity_kind === "wiki") && (
                  <div className="decision-section">
                    <div className="decision-sec-title">
                      {selectedItem.entity_kind === "playbook"
                        ? tr("变更内容 · 场景手册全文", "Change Details · Scenario Playbook")
                        : tr("变更内容 · 概念 Wiki 说明", "Change Details · Concept Wiki")}
                    </div>
                    {Boolean(selectedItem.payload_json.when_to_use) && (
                      <div
                        style={{
                          padding: "8px 12px",
                          borderRadius: 8,
                          background: "var(--bg-muted)",
                          fontSize: 12.5,
                          marginBottom: 8,
                        }}
                      >
                        <strong>{tr("适用场景：", "When to use: ")}</strong>
                        {String(selectedItem.payload_json.when_to_use)}
                      </div>
                    )}
                    {Array.isArray(selectedItem.payload_json.bindings) &&
                      (selectedItem.payload_json.bindings as Array<Record<string, unknown>>).length > 0 && (
                        <div className="inspector-chips" style={{ marginBottom: 8 }}>
                          {(selectedItem.payload_json.bindings as Array<Record<string, unknown>>).map((b, idx) => (
                            <span key={idx} className="tag mono">
                              {String(b.target_kind || "object")} · {String(b.target_name || "")}
                            </span>
                          ))}
                        </div>
                      )}
                    {Boolean(selectedItem.payload_json.content_markdown) && (
                      <div
                        className="panel"
                        style={{
                          padding: "12px 16px",
                          maxHeight: 360,
                          overflowY: "auto",
                          background: "var(--bg-surface)",
                        }}
                      >
                        <MarkdownText content={String(selectedItem.payload_json.content_markdown)} />
                      </div>
                    )}
                  </div>
                )}

                {selectedItem.entity_kind === "operator" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">
                      {tr("变更内容 · 只读查询算子契约", "Change Details · Query Operator Contract")}
                    </div>
                    <div className="decision-kv-grid">
                      <div>
                        <span className="decision-kv-k">{tr("挂载对象", "Bound Object")}</span>
                        <div className="decision-kv-v mono">
                          {String(selectedItem.payload_json.bound_class_name || selectedItem.payload_json.class_name || "—")}
                        </div>
                      </div>
                      <div>
                        <span className="decision-kv-k">{tr("底层绑定方式", "Binding Kind")}</span>
                        <div className="decision-kv-v mono">
                          {String(selectedItem.payload_json.binding_kind || "sql_template")}
                        </div>
                      </div>
                    </div>
                    {Boolean(selectedItem.payload_json.description) && (
                      <p className="decision-body-text" style={{ marginTop: 8 }}>
                        {renderInlineRichText(String(selectedItem.payload_json.description))}
                      </p>
                    )}
                    {Boolean(selectedItem.payload_json.binding_spec_json || selectedItem.payload_json.binding_spec) && (
                      <pre className="code-block" style={{ marginTop: 8, fontSize: 12, whiteSpace: "pre-wrap" }}>
                        {JSON.stringify(
                          selectedItem.payload_json.binding_spec_json || selectedItem.payload_json.binding_spec,
                          null,
                          2,
                        )}
                      </pre>
                    )}
                  </div>
                )}

                {selectedItem.entity_kind === "conflict" && (() => {
                  const descText = String(selectedItem.payload_json.description || "").trim();
                  const showDesc =
                    Boolean(descText) &&
                    descText.replace(/[`'"\s]/g, "") !== confirmQuestion.replace(/[`'"\s]/g, "");
                  const refs = Array.isArray(selectedItem.payload_json.involved_refs)
                    ? (selectedItem.payload_json.involved_refs as Array<Record<string, unknown>>)
                    : [];
                  if (!showDesc && refs.length === 0) return null;
                  const kindLabel = (k: string) => {
                    if (k === "column" || k === "table" || k === "db" || k.startsWith("db_")) return tr("数据库", "Database");
                    if (k === "code_enum" || k === "enum") return tr("代码枚举", "Code Enum");
                    if (k === "code" || k === "ast" || k.startsWith("code_")) return tr("代码定义", "Code");
                    if (k === "doc" || k === "document" || k.startsWith("doc_")) return tr("业务文档", "Document");
                    return k || tr("来源", "Source");
                  };
                  return (
                    <div className="decision-section">
                      <div className="decision-sec-title">
                        {tr("涉及来源与口径对照", "Involved Sources")}
                      </div>
                      {showDesc && (
                        <p className="decision-body-text">
                          {renderInlineRichText(descText)}
                        </p>
                      )}
                      {refs.length > 0 && (
                        <div className="decision-evidence-grid" style={{ marginTop: showDesc ? 8 : 0 }}>
                          {refs.map((ref, idx) => {
                            const kind = String(ref.kind || ref.source || ref.type || "");
                            const anchor = String(ref.anchor || ref.ref || ref.location || "");
                            const detail = String(ref.value || ref.definition || ref.summary || "");
                            return (
                              <div key={idx} className="decision-evidence-card">
                                <div className="decision-evidence-head">
                                  <span style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-secondary)" }}>
                                    {kindLabel(kind)}
                                  </span>
                                  {anchor && (
                                    <span className="mono" style={{ fontSize: 12, color: "var(--ink-primary)" }}>
                                      {anchor}
                                    </span>
                                  )}
                                </div>
                                {detail && <div className="decision-evidence-summary">{detail}</div>}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })()}

                {selectedItem.entity_kind === "recipe" && (
                  <div className="decision-section">
                    <div className="decision-sec-title">
                      {tr("变更内容 · 联邦计算方案步骤", "Change Details · Execution Recipe Steps")}
                    </div>
                    {Boolean(selectedItem.payload_json.summary) && (
                      <p className="decision-body-text">{String(selectedItem.payload_json.summary)}</p>
                    )}
                    {Array.isArray(selectedItem.payload_json.steps) && (
                      <pre className="code-block" style={{ marginTop: 8, fontSize: 12, whiteSpace: "pre-wrap" }}>
                        {JSON.stringify(selectedItem.payload_json.steps, null, 2)}
                      </pre>
                    )}
                  </div>
                )}

                {(selectedItem.entity_kind === "import" || selectedItem.entity_kind === "retire_action") && (
                  <div className="decision-section">
                    <div className="decision-sec-title">
                      {selectedItem.entity_kind === "import"
                        ? tr("变更内容 · 外部导入摘要", "Change Details · Import Summary")
                        : tr("变更内容 · 动作停用摘要", "Change Details · Action Retirement Summary")}
                    </div>
                    <pre className="code-block" style={{ fontSize: 12, whiteSpace: "pre-wrap" }}>
                      {JSON.stringify(selectedItem.payload_json, null, 2)}
                    </pre>
                  </div>
                )}

                {/* 4. Deduplicated Rationale + Full-Width Multi-Source Evidence Cards */}
                {showSeparateRationale && (
                  <div className="decision-section">
                    <div className="decision-sec-title">{tr("分析依据", "Analysis Rationale")}</div>
                    <p className="decision-body-text">{renderInlineRichText(rationaleText)}</p>
                  </div>
                )}

                <div className="decision-section">
                  <div className="decision-sec-title">
                    {tr(
                      `多源证据（${selectedItem.decision_dossier?.evidences?.length ?? 0} 条）`,
                      `Multi-Source Evidence (${selectedItem.decision_dossier?.evidences?.length ?? 0})`,
                    )}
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
                            {EVIDENCE_TYPE_LABEL[ev.type]
                              ? tr(EVIDENCE_TYPE_LABEL[ev.type][0], EVIDENCE_TYPE_LABEL[ev.type][1])
                              : ev.type}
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
                    <div className="decision-sec-title">
                      {tr("已排除的备选方案", "Rejected Alternatives")}
                    </div>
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
              <p style={{ color: "var(--ink-muted)" }}>
                {tr("请从左侧选择一项变更进行评审。", "Select an item from the queue to review.")}
              </p>
            </div>
          )}
        </main>
      </div>

      <SlideOverDrawer
        open={copilotOpen}
        title={tr("评审 AI 探查助手", "Review AI Assistant")}
        subtitle={tr("针对当前变更项实时抽样验证源库数据、追问代码依据或提出修订建议", "Probe live source data, verify code evidence, or discuss this proposed change")}
        size="md"
        noPadding
        onClose={() => setCopilotOpen(false)}
      >
        <CopilotPanel
          detail={csDetail}
          selectedItem={selectedItem}
          busy={busy}
          isPublished={isPublished}
          onSendChat={onSendChat}
        />
      </SlideOverDrawer>
    </div>
  );
}
