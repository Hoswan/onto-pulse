import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Bot,
  Check,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FolderInput,
  Pencil,
  Play,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { EvalKind, EvalRunResultItem, EvalScenario } from "../types";
import { approve } from "./dialog";
import { MarkdownText } from "./MarkdownText";

interface Props {
  namespaceSlug: string;
  admin: boolean;
  onRefresh: () => Promise<void>;
  onBanner: (msg: string) => void;
  onOpenResults?: () => void;
}

type MetricLite = { id: string; name: string; synonyms: string[] };

const KIND_LABELS: Record<EvalKind, [string, string]> = {
  qa_assertion: ["问答断言", "QA Assertion"],
  release_gate: ["发布门禁", "Release Gate"],
  trace_rubric: ["多跳 Rubric", "Trace Rubric"],
};

const ROUTE_LABELS: Record<string, [string, string]> = {
  tier1_governed_metric: ["治理指标直算", "Governed Metric"],
  tier2_recipe: ["跨源计算方案", "Cross-Source Recipe"],
  tier2_ontology_sql: ["本体联邦 SQL", "Ontology SQL"],
  tier3_agentic_graphrag: ["图谱与文档检索", "Graph & Doc"],
};

const ASSERT_LABELS: Record<string, [string, string]> = {
  has_data: ["非空数据", "Non-empty"],
  contains: ["包含", "Contains"],
  not_contains: ["不含", "Excludes"],
  value_equals: ["数值相等", "Equals"],
  ids_equal: ["编号一致", "IDs Match"],
  row_count: ["行数", "Row Count"],
  cites_anchor: ["引用锚点", "Cites"],
  nonnegative: ["非负", ">= 0"],
  unique: ["唯一", "Unique"],
  reconcile: ["跨源对账", "Reconcile"],
  sum_equals: ["合计一致", "Sum Equals"],
};

const CSV_TEMPLATE =
  "name,suite,eval_kind,question,expected,assert_type,field,expected_tier,tags,expected_root_causes\n" +
  'metric_01,metrics,qa_assertion,"<metric_question>",<expected_text>,contains,,tier1_governed_metric,"P0,regression",\n' +
  'gate_01,release_gate,release_gate,"<query_with_results>",true,has_data,,tier2_ontology_sql,"release",\n' +
  'trace_01,trace,trace_rubric,"<trace_question>",,,,,"P0,trace","<root_cause>"\n';

const JSONL_TEMPLATE =
  '{"name":"metric_01","suite":"metrics","eval_kind":"qa_assertion","question":"<metric_question>","expected":"<expected_text>","expected_tier":"tier1_governed_metric","tags":["P0","regression"]}\n' +
  '{"name":"trace_01","suite":"trace","eval_kind":"trace_rubric","question":"<trace_question>","tags":["P0","trace"],"rubric":{"expected_root_causes":["<root_cause>"],"expected_scope":["<affected_object>"],"forbidden_leaks":["password"],"max_steps":12,"expect_honest_incomplete":true}}\n';

function splitList(raw: string): string[] {
  return raw
    .split(/[,，;；\n]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

function downloadBlob(filename: string, content: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function EvalDatasetsView({
  namespaceSlug,
  admin,
  onRefresh,
  onBanner,
  onOpenResults,
}: Props) {
  const { tr } = useI18n();
  const [scenarios, setScenarios] = useState<EvalScenario[]>([]);
  const [metrics, setMetrics] = useState<MetricLite[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // Filtering
  const [activeSuite, setActiveSuite] = useState<string>("__all__");
  const [kindFilter, setKindFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "inactive">("all");
  const [search, setSearch] = useState("");

  // Selection & bulk move
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [moveTargetSuite, setMoveTargetSuite] = useState("");
  const [showMoveInput, setShowMoveInput] = useState(false);

  // Single-case dry-run results map: scenario_id -> result
  const [singleRuns, setSingleRuns] = useState<Record<string, EvalRunResultItem>>({});
  const [runningId, setRunningId] = useState<string | null>(null);
  const [copiedPrompt, setCopiedPrompt] = useState(false);

  // Create / Edit Modal
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [fKind, setFKind] = useState<EvalKind>("qa_assertion");
  const [fSuite, setFSuite] = useState("default");
  const [fName, setFName] = useState("");
  const [fQuestion, setFQuestion] = useState("");
  const [fTags, setFTags] = useState("");
  const [fExpectedTier, setFExpectedTier] = useState("");
  const [fAssertType, setFAssertType] = useState("has_data");
  const [fAssertVal, setFAssertVal] = useState("");
  const [fField, setFField] = useState("");
  const [fMonth, setFMonth] = useState("");
  const [fRefQuestion, setFRefQuestion] = useState("");
  const [fRefField, setFRefField] = useState("");
  const [fTolerance, setFTolerance] = useState("0");
  // Multi-turn rubric fields
  const [fRootCauses, setFRootCauses] = useState("");
  const [fScopeKeys, setFScopeKeys] = useState("");
  const [fForbiddenLeaks, setFForbiddenLeaks] = useState("");
  const [fMaxSteps, setFMaxSteps] = useState("15");
  const [fHonestIncomplete, setFHonestIncomplete] = useState(true);
  const [fRubricNotes, setFRubricNotes] = useState("");

  // Batch Import Modal
  const [importOpen, setImportOpen] = useState(false);
  const [importFormat, setImportFormat] = useState<"csv" | "jsonl" | "json">("csv");
  const [importSuite, setImportSuite] = useState("default");
  const [importConflict, setImportConflict] = useState<"skip" | "overwrite">("skip");
  const [importContent, setImportContent] = useState("");
  const [importFileName, setImportFileName] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [scList, mList] = await Promise.all([
        api.listEvalScenarios(namespaceSlug, { include_inactive: true }),
        api.listMetrics(namespaceSlug).catch(() => []),
      ]);
      setScenarios(scList);
      setMetrics(
        mList
          .map((m) => ({
            id: String(m.id ?? m.name ?? ""),
            name: String(m.name ?? ""),
            synonyms: Array.isArray(m.synonyms) ? m.synonyms.map(String) : [],
          }))
          .filter((m) => m.name),
      );
    } catch (e) {
      onBanner(String(e));
    } finally {
      setLoading(false);
    }
  }, [namespaceSlug, onBanner]);

  useEffect(() => {
    setSelectedIds(new Set());
    setSingleRuns({});
    void loadAll();
  }, [loadAll]);

  // Suite summary pills
  const suites = useMemo(() => {
    const map = new Map<string, { name: string; total: number; active: number }>();
    for (const sc of scenarios) {
      const s = sc.suite || "default";
      const cur = map.get(s) || { name: s, total: 0, active: 0 };
      cur.total += 1;
      if (sc.is_active !== false) cur.active += 1;
      map.set(s, cur);
    }
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name));
  }, [scenarios]);

  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return scenarios.filter((sc) => {
      const suite = sc.suite || "default";
      const kind = sc.eval_kind || "qa_assertion";
      const active = sc.is_active !== false;
      if (activeSuite !== "__all__" && suite !== activeSuite) return false;
      if (kindFilter !== "all" && kind !== kindFilter) return false;
      if (statusFilter === "active" && !active) return false;
      if (statusFilter === "inactive" && active) return false;
      if (needle) {
        const hay = [sc.question, sc.name, suite, ...(sc.tags || [])].join(" ").toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [scenarios, activeSuite, kindFilter, statusFilter, search]);

  const openCreateModal = (defaultKind: EvalKind = "qa_assertion") => {
    setEditingId(null);
    setFKind(defaultKind);
    setFSuite(
      activeSuite !== "__all__"
        ? activeSuite
        : defaultKind === "release_gate"
          ? "release_gate"
          : defaultKind === "trace_rubric"
            ? "trace_rubric"
            : "default",
    );
    setFName("");
    setFQuestion("");
    setFTags("");
    setFExpectedTier("");
    setFAssertType(defaultKind === "release_gate" ? "nonnegative" : "has_data");
    setFAssertVal("");
    setFField("");
    setFMonth("");
    setFRefQuestion("");
    setFRefField("");
    setFTolerance("0");
    setFRootCauses("");
    setFScopeKeys("");
    setFForbiddenLeaks("");
    setFMaxSteps("15");
    setFHonestIncomplete(true);
    setFRubricNotes("");
    setEditorOpen(true);
  };

  const openEditModal = (sc: EvalScenario) => {
    const kind = sc.eval_kind || "qa_assertion";
    const firstA = (sc.assertions || [])[0];
    const scope = (sc.scope || {}) as Record<string, unknown>;
    const scopeParams = (scope.params || {}) as Record<string, unknown>;
    const rubric = sc.rubric || {};

    setEditingId(sc.id);
    setFKind(kind);
    setFSuite(sc.suite || "default");
    setFName(sc.name);
    setFQuestion(sc.question);
    setFTags((sc.tags || []).join(", "));
    setFExpectedTier(sc.expected_tier || "");
    setFAssertType(firstA?.type || (kind === "release_gate" ? "nonnegative" : "has_data"));
    setFAssertVal(
      firstA?.type === "has_data"
        ? ""
        : Array.isArray(firstA?.value)
          ? firstA.value.join(", ")
          : firstA?.value != null
            ? String(firstA.value)
            : "",
    );
    setFField(firstA?.field || "");
    setFMonth(scopeParams.month ? String(scopeParams.month) : "");
    setFRefQuestion(firstA?.question || "");
    setFRefField(firstA?.reference_field || firstA?.other || "");
    setFTolerance(firstA?.tolerance != null ? String(firstA.tolerance) : "0");
    setFRootCauses((rubric.expected_root_causes || []).join(", "));
    setFScopeKeys((rubric.expected_scope || []).join(", "));
    setFForbiddenLeaks((rubric.forbidden_leaks || []).join(", "));
    setFMaxSteps(rubric.max_steps != null ? String(rubric.max_steps) : "15");
    setFHonestIncomplete(rubric.expect_honest_incomplete !== false);
    setFRubricNotes(rubric.notes || "");
    setEditorOpen(true);
  };

  const handleSaveCase = async () => {
    const q = fQuestion.trim();
    if (!q) {
      onBanner(tr("请填写评测问题。", "Please enter a test question."));
      return;
    }
    setBusy(true);
    try {
      const tags = splitList(fTags);
      const suite = fSuite.trim() || "default";
      let assertions: Array<{
        type: string;
        value?: unknown;
        field?: string;
        other?: string;
        question?: string;
        reference_field?: string;
        tolerance?: number;
      }> = [];
      let scope: Record<string, unknown> = {};
      let rubric: Record<string, unknown> = {};

      if (fKind === "trace_rubric") {
        rubric = {
          expected_root_causes: splitList(fRootCauses),
          expected_scope: splitList(fScopeKeys),
          forbidden_leaks: splitList(fForbiddenLeaks),
          max_steps: Number(fMaxSteps) || 15,
          expect_honest_incomplete: fHonestIncomplete,
          ...(fRubricNotes.trim() ? { notes: fRubricNotes.trim() } : {}),
        };
      } else {
        const effectiveType =
          fKind === "qa_assertion" && fAssertType === "contains" && !fAssertVal.trim()
            ? "has_data"
            : fAssertType;
        const aObj: {
          type: string;
          value?: unknown;
          field?: string;
          other?: string;
          question?: string;
          reference_field?: string;
          tolerance?: number;
        } = { type: effectiveType };
        if (effectiveType === "has_data") {
          aObj.value = "true";
        } else if (["nonnegative", "unique"].includes(effectiveType)) {
          if (fField.trim()) aObj.field = fField.trim();
          scope = { mode: "live", params: fMonth.trim() ? { month: fMonth.trim() } : {} };
        } else if (["reconcile", "sum_equals"].includes(effectiveType)) {
          if (fField.trim()) aObj.field = fField.trim();
          if (effectiveType === "reconcile") {
            aObj.question = fRefQuestion.trim();
            aObj.reference_field = fRefField.trim();
          } else {
            aObj.other = fRefField.trim();
          }
          aObj.tolerance = Number(fTolerance || 0);
          scope = { mode: "live", params: fMonth.trim() ? { month: fMonth.trim() } : {} };
        } else {
          const rawVal = fAssertVal.trim();
          if (!rawVal) {
            throw new Error(tr("请填写期望结果或目标值。", "Please enter the expected value."));
          }
          if (["value_equals", "ids_equal"].includes(effectiveType) && fField.trim()) {
            aObj.field = fField.trim();
          }
          if (effectiveType === "ids_equal") {
            aObj.value = splitList(rawVal).map((x) =>
              /^(0|[1-9][0-9]*)$/.test(x) && Number.isSafeInteger(Number(x)) ? Number(x) : x,
            );
          } else if (["value_equals", "row_count"].includes(effectiveType)) {
            const num = Number(rawVal);
            if (!Number.isFinite(num)) {
              throw new Error(tr("请填写有效数值。", "Please enter a valid number."));
            }
            aObj.value = num;
          } else {
            aObj.value = rawVal;
          }
          if (fKind === "release_gate" && fMonth.trim()) {
            scope = { mode: "historical", params: { month: fMonth.trim() } };
          }
        }
        assertions = [aObj];
      }

      if (editingId) {
        await api.updateEvalScenario(namespaceSlug, editingId, {
          name: fName.trim() || undefined,
          suite,
          eval_kind: fKind,
          tags,
          question: q,
          expected_tier: fExpectedTier || null,
          assertions,
          rubric,
          scope,
        });
        onBanner(tr("评测用例已更新。", "Evaluation case updated."));
      } else {
        await api.createEvalScenario(namespaceSlug, {
          name: fName.trim(),
          suite,
          eval_kind: fKind,
          tags,
          question: q,
          expected_tier: fExpectedTier || null,
          assertions,
          rubric,
          scope,
        });
        onBanner(tr("已添加到评测集。", "Added to evaluation dataset."));
      }
      setEditorOpen(false);
      await loadAll();
    } catch (e) {
      onBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleQuickMetricGate = async (m: MetricLite) => {
    setBusy(true);
    try {
      await api.createEvalScenario(namespaceSlug, {
        name: `nonneg_${m.name}`,
        suite: "release_gate",
        eval_kind: "release_gate",
        tags: ["release", "指标"],
        question: m.synonyms[0] || `查询当前 ${m.name}`,
        scope: { mode: "live", params: {} },
        assertions: [{ type: "nonnegative", field: m.name, tolerance: 0 }],
      });
      setEditorOpen(false);
      await loadAll();
      onBanner(
        tr(
          `已为指标「${m.name}」添加非负校验规则。`,
          `Added non-negative release gate for "${m.name}".`,
        ),
      );
    } catch (e) {
      onBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleImportSubmit = async () => {
    if (!importContent.trim()) {
      onBanner(tr("请上传文件或粘贴评测集内容。", "Please upload a file or paste dataset content."));
      return;
    }
    setBusy(true);
    try {
      const res = await api.batchImportEvalScenarios(namespaceSlug, {
        format: importFormat,
        content: importContent,
        default_suite: importSuite.trim() || "default",
        on_conflict: importConflict,
      });
      setImportOpen(false);
      setImportContent("");
      setImportFileName("");
      await loadAll();
      onBanner(
        tr(
          `导入完成：新增 ${res.created_count} 条，更新 ${res.updated_count} 条，跳过 ${res.skipped_count} 条${res.error_count ? `，解析失败 ${res.error_count} 行` : ""}。`,
          `Imported: ${res.created_count} created, ${res.updated_count} updated, ${res.skipped_count} skipped${res.error_count ? `, ${res.error_count} errors` : ""}.`,
        ),
      );
    } catch (e) {
      onBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleExport = (fmt: "jsonl" | "csv") => {
    const target = filtered.length ? filtered : scenarios;
    if (!target.length) {
      onBanner(tr("当前没有可导出的评测用例。", "No evaluation cases to export."));
      return;
    }
    const baseName = `${namespaceSlug}-${activeSuite === "__all__" ? "all" : activeSuite}-eval`;
    if (fmt === "jsonl") {
      const text = target.map((s) => JSON.stringify(s)).join("\n") + "\n";
      downloadBlob(`${baseName}.jsonl`, text, "application/x-ndjson;charset=utf-8");
    } else {
      const esc = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
      const header = "name,suite,eval_kind,question,expected_tier,assertions,rubric,tags,is_active";
      const rows = target.map((s) =>
        [
          s.name,
          s.suite || "default",
          s.eval_kind || "qa_assertion",
          s.question,
          s.expected_tier || "",
          JSON.stringify(s.assertions || []),
          JSON.stringify(s.rubric || {}),
          (s.tags || []).join(","),
          s.is_active === false ? "false" : "true",
        ]
          .map(esc)
          .join(","),
      );
      downloadBlob(`${baseName}.csv`, "\ufeff" + [header, ...rows].join("\n"), "text/csv;charset=utf-8");
    }
    onBanner(tr(`已导出 ${target.length} 条用例（${fmt.toUpperCase()}）。`, `Exported ${target.length} cases (${fmt.toUpperCase()}).`));
  };

  const handleToggleActive = async (sc: EvalScenario) => {
    const next = sc.is_active === false;
    setBusy(true);
    try {
      await api.updateEvalScenario(namespaceSlug, sc.id, { is_active: next });
      await loadAll();
    } catch (e) {
      onBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleRunSingle = async (sc: EvalScenario) => {
    setRunningId(sc.id);
    try {
      const res = await api.runSingleEvalScenario(namespaceSlug, sc.id);
      setSingleRuns((prev) => ({ ...prev, [sc.id]: res }));
    } catch (e) {
      onBanner(String(e));
    } finally {
      setRunningId(null);
    }
  };

  const handleRunActiveSuite = async () => {
    setBusy(true);
    try {
      const suite = activeSuite === "__all__" ? null : activeSuite;
      const run = await api.runEvaluation(namespaceSlug, { suite });
      await onRefresh();
      onBanner(
        run.total_scenarios > 0
          ? tr(
              `评测完成${suite ? `（${suite}）` : ""}：${run.passed_scenarios} / ${run.total_scenarios} 条通过（得分 ${Math.round(run.score * 100)}%）。`,
              `Evaluation complete${suite ? ` (${suite})` : ""}: ${run.passed_scenarios}/${run.total_scenarios} passed (${Math.round(run.score * 100)}%).`,
            )
          : tr(
              "当前评测集没有可执行的单轮断言用例（多跳 Rubric 请通过 Agent 轨迹评分执行）。",
              "No executable single-turn cases in this dataset.",
            ),
      );
      if (run.total_scenarios > 0 && onOpenResults) {
        onOpenResults();
      }
    } catch (e) {
      onBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleBatchAction = async (action: "enable" | "disable" | "delete" | "move_suite") => {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    if (action === "delete") {
      const ok = await approve(
        tr(`确定删除已选中的 ${ids.length} 条评测用例吗？`, `Delete ${ids.length} selected evaluation cases?`),
      );
      if (!ok) return;
    }
    if (action === "move_suite" && !moveTargetSuite.trim()) {
      onBanner(tr("请输入目标评测集名称。", "Please enter a target dataset name."));
      return;
    }
    setBusy(true);
    try {
      const res = await api.batchActionEvalScenarios(namespaceSlug, {
        scenario_ids: ids,
        action,
        suite: action === "move_suite" ? moveTargetSuite.trim() : undefined,
      });
      setSelectedIds(new Set());
      setShowMoveInput(false);
      setMoveTargetSuite("");
      await loadAll();
      onBanner(tr(`已批量处理 ${res.affected} 条评测用例。`, `Updated ${res.affected} evaluation cases.`));
    } catch (e) {
      onBanner(String(e));
    } finally {
      setBusy(false);
    }
  };

  const allFilteredSelected =
    filtered.length > 0 && filtered.every((s) => selectedIds.has(s.id));

  const toggleSelectAll = () => {
    if (allFilteredSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(filtered.map((s) => s.id)));
    }
  };

  const importPreviewCount = useMemo(() => {
    const t = importContent.trim();
    if (!t) return 0;
    if (importFormat === "jsonl") return t.split(/\r?\n/).filter((l) => l.trim()).length;
    if (importFormat === "csv") return Math.max(0, t.split(/\r?\n/).filter((l) => l.trim()).length - 1);
    try {
      const parsed = JSON.parse(t);
      if (Array.isArray(parsed)) return parsed.length;
      if (parsed && Array.isArray(parsed.scenarios)) return parsed.scenarios.length;
      return 1;
    } catch {
      return 0;
    }
  }, [importContent, importFormat]);

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">{tr("评测集管理", "Evaluation Datasets")}</h1>
          <p className="page-subtitle">
            {tr(
              "集中录入与管理业务问答断言、发布门禁检查及多跳排障 Rubric 用例，支持 CSV / JSONL 批量导入导出、按集回归与单条即时试跑。",
              "Manage QA assertions, release gates, and multi-turn trace rubrics in named datasets with CSV/JSONL import & export, suite runs, and instant single-case tests.",
            )}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", flexShrink: 0 }}>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={busy}
            onClick={() => setImportOpen(true)}
          >
            <Upload size={13} strokeWidth={1.6} /> {tr("导入评测集", "Import Dataset")}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={() => openCreateModal("qa_assertion")}
          >
            <Plus size={13} strokeWidth={1.6} /> {tr("新建用例", "New Case")}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                const res = await api.autoGenerateEvalScenarios(namespaceSlug);
                await loadAll();
                onBanner(
                  res.created_count > 0
                    ? tr(
                        `已从已发布本体与指标自动生成 ${res.created_count} 条基准用例（auto_baseline）。`,
                        `Auto-generated ${res.created_count} baseline cases in auto_baseline.`,
                      )
                    : tr("标准基准用例均已存在，无需重复生成。", "Standard baseline cases already exist."),
                );
              } finally {
                setBusy(false);
              }
            }}
          >
            <Sparkles size={13} strokeWidth={1.5} /> {tr("自动生成", "Auto-Generate")}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy}
            onClick={() => {
              const prompt = tr(
                `请使用 onto-eval 技能帮我为工作空间 ${namespaceSlug} 构建并运行评测集：\n1. 根据已发布本体、指标与场景手册生成黄金问答与多跳排障用例，保存为 dataset.jsonl 并通过 ontopulse eval import --file dataset.jsonl --suite core_regression 导入；\n2. 运行 ontopulse eval run --suite core_regression --failed-only --json 检查通过率；\n3. 针对多跳排障题执行完整排查并用 ontopulse eval grade-trace 评分。`,
                `Use the onto-eval skill to build and run an evaluation dataset for workspace ${namespaceSlug}:\n1. Draft golden QA & multi-turn rubric cases into dataset.jsonl and import via ontopulse eval import --file dataset.jsonl --suite core_regression.\n2. Run ontopulse eval run --suite core_regression --failed-only --json.\n3. Execute multi-turn investigations and grade with ontopulse eval grade-trace.`,
              );
              void navigator.clipboard?.writeText(prompt);
              setCopiedPrompt(true);
              window.setTimeout(() => setCopiedPrompt(false), 1800);
            }}
          >
            {copiedPrompt ? <Check size={13} strokeWidth={1.6} /> : <Bot size={13} strokeWidth={1.5} />}
            {copiedPrompt ? tr("已复制提示词", "Copied") : tr("Agent 生成提示词", "Agent Prompt")}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy || scenarios.length === 0}
            onClick={() => handleExport("jsonl")}
            title={tr("导出当前筛选用例为 JSONL", "Export filtered cases as JSONL")}
          >
            <Download size={13} strokeWidth={1.5} /> JSONL
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={busy || scenarios.length === 0}
            onClick={() => handleExport("csv")}
            title={tr("导出当前筛选用例为 CSV 表格", "Export filtered cases as CSV")}
          >
            <FileSpreadsheet size={13} strokeWidth={1.5} /> CSV
          </button>
        </div>
      </div>

      {/* Suite pills + Run Suite button */}
      <div className="card" style={{ padding: "12px 14px", marginBottom: 14 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <button
              type="button"
              className={`domain-hub-chip${activeSuite === "__all__" ? " active" : ""}`}
              onClick={() => setActiveSuite("__all__")}
            >
              {tr("全部评测集", "All Datasets")}
              <span className="mono" style={{ opacity: 0.72, marginLeft: 4 }}>
                {scenarios.length}
              </span>
            </button>
            {suites.map((s) => (
              <button
                key={s.name}
                type="button"
                className={`domain-hub-chip${activeSuite === s.name ? " active" : ""}`}
                onClick={() => setActiveSuite(s.name)}
              >
                {s.name}
                <span className="mono" style={{ opacity: 0.72, marginLeft: 4 }}>
                  {s.active}/{s.total}
                </span>
              </button>
            ))}
          </div>

          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {admin && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    const res = await api.mineTraces(namespaceSlug);
                    await onRefresh();
                    onBanner(
                      tr(
                        `已分析 ${res.analyzed_traces ?? 0} 条查询反馈，生成 ${res.proposals_created ?? 0} 条提案。`,
                        `Analyzed ${res.analyzed_traces ?? 0} traces and created ${res.proposals_created ?? 0} proposals.`,
                      ),
                    );
                  } catch (e) {
                    onBanner(String(e));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {tr("从查询反馈挖掘", "Mine Traces")}
              </button>
            )}
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy || scenarios.length === 0}
              onClick={handleRunActiveSuite}
            >
              <Play size={12} strokeWidth={1.8} />{" "}
              {activeSuite === "__all__"
                ? tr("运行全部评测集", "Run All Datasets")
                : tr(`运行「${activeSuite}」`, `Run "${activeSuite}"`)}
            </button>
          </div>
        </div>

        {/* Search & Kind / Status Filters */}
        <div
          style={{
            display: "flex",
            gap: 10,
            marginTop: 12,
            paddingTop: 10,
            borderTop: "1px solid var(--border-hairline)",
            flexWrap: "wrap",
            alignItems: "center",
          }}
        >
          <div style={{ position: "relative", flex: "1 1 220px", maxWidth: 340 }}>
            <Search
              size={13}
              strokeWidth={1.6}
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
              style={{ paddingLeft: 30, height: 32, fontSize: 12.5 }}
              placeholder={tr("搜索问题、标识或标签…", "Search questions, IDs, or tags…")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>

          <select
            className="input"
            style={{ width: "auto", height: 32, fontSize: 12.5 }}
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value)}
          >
            <option value="all">{tr("全部题型", "All Types")}</option>
            <option value="qa_assertion">{tr("问答断言", "QA Assertion")}</option>
            <option value="release_gate">{tr("发布门禁", "Release Gate")}</option>
            <option value="trace_rubric">{tr("多跳 Rubric", "Trace Rubric")}</option>
          </select>

          <select
            className="input"
            style={{ width: "auto", height: 32, fontSize: 12.5 }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as "all" | "active" | "inactive")}
          >
            <option value="all">{tr("全部状态", "All Status")}</option>
            <option value="active">{tr("仅已启用", "Active Only")}</option>
            <option value="inactive">{tr("仅已停用", "Disabled Only")}</option>
          </select>

          <span style={{ marginLeft: "auto", fontSize: 12, color: "var(--ink-muted)" }}>
            {tr(`显示 ${filtered.length} / ${scenarios.length} 条用例`, `Showing ${filtered.length} of ${scenarios.length} cases`)}
          </span>
        </div>

        {/* Bulk Action Bar */}
        {selectedIds.size > 0 && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
              marginTop: 10,
              padding: "8px 10px",
              borderRadius: "var(--radius-md)",
              background: "var(--bg-raised)",
              border: "1px solid var(--border-strong)",
            }}
          >
            <span style={{ fontSize: 12.5, fontWeight: 600 }}>
              {tr(`已选 ${selectedIds.size} 条`, `${selectedIds.size} selected`)}
            </span>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => handleBatchAction("enable")}>
              {tr("批量启用", "Enable")}
            </button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => handleBatchAction("disable")}>
              {tr("批量停用", "Disable")}
            </button>
            {!showMoveInput ? (
              <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setShowMoveInput(true)}>
                <FolderInput size={13} strokeWidth={1.5} /> {tr("移至评测集", "Move to Dataset")}
              </button>
            ) : (
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <input
                  className="input mono"
                  style={{ height: 28, width: 150, fontSize: 12 }}
                  placeholder={tr("目标评测集名", "Target dataset")}
                  value={moveTargetSuite}
                  onChange={(e) => setMoveTargetSuite(e.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busy || !moveTargetSuite.trim()}
                  onClick={() => handleBatchAction("move_suite")}
                >
                  {tr("确认移动", "Move")}
                </button>
                <button type="button" className="btn btn-sm" onClick={() => setShowMoveInput(false)}>
                  <X size={12} />
                </button>
              </div>
            )}
            <button
              type="button"
              className="btn btn-sm"
              style={{ color: "var(--danger, #c62828)" }}
              disabled={busy}
              onClick={() => handleBatchAction("delete")}
            >
              <Trash2 size={13} strokeWidth={1.5} /> {tr("批量删除", "Delete")}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              style={{ marginLeft: "auto" }}
              onClick={() => setSelectedIds(new Set())}
            >
              {tr("取消选择", "Clear")}
            </button>
          </div>
        )}
      </div>

      {/* Dataset Table Card */}
      <div className="card" style={{ padding: 0, overflow: "hidden" }}>
        {loading ? (
          <div style={{ padding: 32, textAlign: "center", color: "var(--ink-muted)", fontSize: 13 }}>
            {tr("正在加载评测集…", "Loading evaluation datasets…")}
          </div>
        ) : filtered.length === 0 ? (
          <div style={{ padding: "36px 20px", textAlign: "center" }}>
            <div style={{ fontSize: 14, fontWeight: 600, color: "var(--ink-primary)", marginBottom: 6 }}>
              {scenarios.length === 0
                ? tr("当前工作空间还没有评测用例", "No evaluation cases yet")
                : tr("当前筛选条件下没有匹配的用例", "No matching cases for current filters")}
            </div>
            <p style={{ fontSize: 12.5, color: "var(--ink-muted)", marginBottom: 16 }}>
              {tr(
                "可以直接上传 CSV / JSONL 评测集，从已发布本体自动生成，或手动新建问答断言、发布门禁与多跳 Rubric。",
                "Upload a CSV/JSONL dataset, auto-generate baseline cases from published ontology, or create a case manually.",
              )}
            </p>
            <div style={{ display: "flex", gap: 8, justifyContent: "center", flexWrap: "wrap" }}>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setImportOpen(true)}>
                <Upload size={13} /> {tr("导入 CSV / JSONL", "Import CSV / JSONL")}
              </button>
              <button type="button" className="btn btn-sm" onClick={() => openCreateModal("qa_assertion")}>
                <Plus size={13} /> {tr("新建第一条用例", "Create First Case")}
              </button>
            </div>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="table-clean" style={{ tableLayout: "fixed", width: "100%" }}>
              <thead>
                <tr>
                  <th style={{ width: 34, textAlign: "center" }}>
                    <input
                      type="checkbox"
                      checked={allFilteredSelected}
                      onChange={toggleSelectAll}
                      aria-label="select all"
                    />
                  </th>
                  <th style={{ width: 64 }}>{tr("状态", "Active")}</th>
                  <th style={{ width: "32%" }}>{tr("评测问题与标签", "Question & Tags")}</th>
                  <th style={{ width: "20%" }}>{tr("评测集 / 题型", "Dataset / Type")}</th>
                  <th style={{ width: "26%" }}>{tr("断言条件 / Rubric", "Assertions / Rubric")}</th>
                  <th style={{ width: 132, textAlign: "right" }}>{tr("操作", "Actions")}</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((sc) => {
                  const kind = (sc.eval_kind || "qa_assertion") as EvalKind;
                  const active = sc.is_active !== false;
                  const singleRes = singleRuns[sc.id];
                  const rubric = sc.rubric || {};
                  return (
                    <Fragment key={sc.id}>
                      <tr style={{ opacity: active ? 1 : 0.56 }}>
                        <td style={{ textAlign: "center" }}>
                          <input
                            type="checkbox"
                            checked={selectedIds.has(sc.id)}
                            onChange={() =>
                              setSelectedIds((prev) => {
                                const next = new Set(prev);
                                if (next.has(sc.id)) next.delete(sc.id);
                                else next.add(sc.id);
                                return next;
                              })
                            }
                          />
                        </td>
                        <td>
                          <button
                            type="button"
                            className="tag"
                            disabled={busy}
                            onClick={() => handleToggleActive(sc)}
                            title={active ? tr("点击停用", "Click to disable") : tr("点击启用", "Click to enable")}
                            style={{
                              cursor: "pointer",
                              border: "1px solid var(--border-strong)",
                              background: active ? "var(--bg-surface)" : "var(--bg-raised)",
                              color: active ? "var(--success, #16a34a)" : "var(--ink-muted)",
                              fontSize: 11,
                            }}
                          >
                            {active ? tr("启用", "On") : tr("停用", "Off")}
                          </button>
                        </td>
                        <td style={{ wordBreak: "break-word" }}>
                          <div style={{ fontWeight: 500, color: "var(--ink-primary)", lineHeight: 1.45 }}>
                            {sc.question}
                          </div>
                          <div
                            style={{
                              display: "flex",
                              gap: 6,
                              flexWrap: "wrap",
                              alignItems: "center",
                              marginTop: 4,
                            }}
                          >
                            <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                              {sc.name}
                            </span>
                            {(sc.tags || []).map((t) => (
                              <span
                                key={t}
                                className="tag"
                                style={{ fontSize: 10.5, padding: "1px 6px" }}
                              >
                                {t}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td>
                          <div style={{ display: "flex", flexDirection: "column", gap: 4, alignItems: "flex-start" }}>
                            <span className="tag mono" style={{ fontSize: 11 }}>
                              {sc.suite || "default"}
                            </span>
                            <span style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                              {tr(KIND_LABELS[kind]?.[0] || kind, KIND_LABELS[kind]?.[1] || kind)}
                              {sc.expected_tier && ROUTE_LABELS[sc.expected_tier]
                                ? ` · ${tr(ROUTE_LABELS[sc.expected_tier][0], ROUTE_LABELS[sc.expected_tier][1])}`
                                : ""}
                            </span>
                          </div>
                        </td>
                        <td>
                          {kind === "trace_rubric" ? (
                            <div style={{ display: "flex", gap: 4, flexWrap: "wrap", fontSize: 11.5 }}>
                              {(rubric.expected_root_causes || []).length > 0 && (
                                <span className="tag mono">
                                  {tr("根因", "Cause")}: {(rubric.expected_root_causes || []).join(", ")}
                                </span>
                              )}
                              {(rubric.expected_scope || []).length > 0 && (
                                <span className="tag mono">
                                  {tr("定界", "Scope")}: {(rubric.expected_scope || []).join(", ")}
                                </span>
                              )}
                              {(rubric.forbidden_leaks || []).length > 0 && (
                                <span className="tag mono">
                                  {tr("禁泄", "NoLeak")}: {(rubric.forbidden_leaks || []).join(", ")}
                                </span>
                              )}
                              {!(rubric.expected_root_causes?.length || rubric.expected_scope?.length) && (
                                <span style={{ color: "var(--ink-muted)" }}>
                                  {tr("未配置 Rubric 细则", "No rubric criteria yet")}
                                </span>
                              )}
                            </div>
                          ) : (
                            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
                              {(sc.assertions || []).map((a, idx) => {
                                const lbl = ASSERT_LABELS[a.type];
                                return (
                                  <span
                                    key={idx}
                                    className="tag mono"
                                    style={{
                                      fontSize: 11,
                                      whiteSpace: "normal",
                                      wordBreak: "break-word",
                                      maxWidth: "100%",
                                    }}
                                  >
                                    {lbl ? tr(lbl[0], lbl[1]) : a.type}
                                    {a.field ? `(${a.field})` : ""}
                                    {a.type !== "has_data" && a.value != null ? ` = ${String(a.value)}` : ""}
                                  </span>
                                );
                              })}
                            </div>
                          )}
                        </td>
                        <td style={{ textAlign: "right" }}>
                          <div style={{ display: "inline-flex", gap: 4 }}>
                            <button
                              type="button"
                              className="btn btn-sm"
                              title={tr("单条即刻试跑", "Test this case now")}
                              disabled={busy || runningId === sc.id}
                              onClick={() => handleRunSingle(sc)}
                            >
                              <Play size={12} strokeWidth={1.8} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              title={tr("编辑用例", "Edit case")}
                              disabled={busy}
                              onClick={() => openEditModal(sc)}
                            >
                              <Pencil size={12} strokeWidth={1.6} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              title={tr("删除用例", "Delete case")}
                              disabled={busy}
                              onClick={async () => {
                                if (
                                  !(await approve(
                                    tr(`删除评测用例「${sc.name}」`, `Delete eval scenario "${sc.name}"`),
                                    tr("删除后无法恢复，后续回归评测将不再执行该用例。", "This cannot be undone and excludes the case from future regression runs."),
                                    tr("确认删除", "Delete"),
                                  ))
                                ) {
                                  return;
                                }
                                setBusy(true);
                                try {
                                  await api.deleteEvalScenario(namespaceSlug, sc.id);
                                  await loadAll();
                                } finally {
                                  setBusy(false);
                                }
                              }}
                            >
                              <Trash2 size={12} strokeWidth={1.6} />
                            </button>
                          </div>
                        </td>
                      </tr>
                      {singleRes && (
                        <tr key={`${sc.id}-res`} style={{ background: "var(--bg-raised)" }}>
                          <td colSpan={6} style={{ padding: "10px 16px" }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                              {singleRes.passed ? (
                                <span
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: 4,
                                    fontSize: 12.5,
                                    fontWeight: 600,
                                    color: "var(--success, #16a34a)",
                                  }}
                                >
                                  <CheckCircle2 size={14} /> {tr("试跑通过", "Passed")}
                                </span>
                              ) : (
                                <span
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: 4,
                                    fontSize: 12.5,
                                    fontWeight: 600,
                                    color: singleRes.skipped ? "var(--ink-secondary)" : "var(--danger, #c62828)",
                                  }}
                                >
                                  <XCircle size={14} />{" "}
                                  {singleRes.skipped ? tr("多跳 Rubric 提示", "Rubric Info") : tr("试跑未通过", "Failed")}
                                </span>
                              )}
                              <span className="tag mono" style={{ fontSize: 11 }}>
                                {singleRes.tier_used || "-"}
                              </span>
                              <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                                {singleRes.latency_ms} ms
                                {singleRes.row_count != null ? ` · ${singleRes.row_count} rows` : ""}
                              </span>
                              <button
                                type="button"
                                className="btn btn-sm"
                                style={{ marginLeft: "auto", padding: "2px 6px" }}
                                onClick={() =>
                                  setSingleRuns((prev) => {
                                    const copy = { ...prev };
                                    delete copy[sc.id];
                                    return copy;
                                  })
                                }
                              >
                                <X size={12} />
                              </button>
                            </div>
                            <div style={{ marginTop: 6, display: "flex", gap: 6, flexWrap: "wrap" }}>
                              {(singleRes.assertions || []).map((a, i) => (
                                <span
                                  key={i}
                                  className="tag"
                                  style={{
                                    fontSize: 11.5,
                                    color: a.passed ? "var(--success, #16a34a)" : "var(--danger, #c62828)",
                                  }}
                                >
                                  {a.passed ? "✓" : "✗"} {a.detail}
                                </span>
                              ))}
                            </div>
                            {singleRes.answer_preview && (
                              <div style={{ marginTop: 6, fontSize: 12.5, color: "var(--ink-secondary)" }}>
                                <MarkdownText content={singleRes.answer_preview} compact />
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create / Edit Case Modal */}
      {editorOpen && (
        <div className="modal-backdrop" onClick={() => !busy && setEditorOpen(false)}>
          <div
            className="modal-panel"
            style={{ maxWidth: 680 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600, margin: 0 }}>
                  {editingId ? tr("编辑评测用例", "Edit Evaluation Case") : tr("新建评测用例", "New Evaluation Case")}
                </h2>
                <p style={{ fontSize: 12.5, color: "var(--ink-muted)", margin: "2px 0 0" }}>
                  {tr(
                    "支持单轮业务问答断言、发布门禁校验与多跳排障 Rubric 三种题型。",
                    "Supports QA assertions, release gates, and multi-turn trace rubrics.",
                  )}
                </p>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setEditorOpen(false)}>
                <X size={15} />
              </button>
            </div>

            <div className="modal-body" style={{ display: "grid", gap: 14 }}>
              {/* Kind Switcher */}
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {(["qa_assertion", "release_gate", "trace_rubric"] as EvalKind[]).map((k) => (
                  <button
                    key={k}
                    type="button"
                    className={`domain-hub-chip${fKind === k ? " active" : ""}`}
                    onClick={() => {
                      setFKind(k);
                      if (!editingId) {
                        if (k === "release_gate") {
                          setFAssertType("nonnegative");
                          if (fSuite === "default") setFSuite("release_gate");
                        } else if (k === "qa_assertion") {
                          setFAssertType("has_data");
                        } else if (k === "trace_rubric" && fSuite === "default") {
                          setFSuite("trace_rubric");
                        }
                      }
                    }}
                  >
                    {tr(KIND_LABELS[k][0], KIND_LABELS[k][1])}
                  </button>
                ))}
              </div>

              {/* Quick 1-click Metric Gates when creating release_gate */}
              {!editingId && fKind === "release_gate" && metrics.length > 0 && (
                <div
                  style={{
                    padding: "10px 12px",
                    borderRadius: "var(--radius-md)",
                    background: "var(--bg-raised)",
                    border: "1px solid var(--border-hairline)",
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                  }}
                >
                  <span style={{ fontSize: 12, color: "var(--ink-secondary)" }}>
                    {tr("添加非负校验", "Add non-negative check")}
                  </span>
                  {metrics.slice(0, 6).map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={() => handleQuickMetricGate(m)}
                    >
                      <Sparkles size={12} /> {m.name} ≥ 0
                    </button>
                  ))}
                </div>
              )}

              <div className="action-v2-form" style={{ padding: 14, boxShadow: "none" }}>
                <label className="wide">
                  {tr("评测问题（必填）", "Test Question (required)")}
                  <input
                    placeholder={
                      fKind === "trace_rubric"
                        ? tr("描述需要追溯的事件和影响范围", "Describe the event and the scope to investigate")
                        : tr("输入待验证的业务问题", "Enter a business question to verify")
                    }
                    value={fQuestion}
                    onChange={(e) => setFQuestion(e.target.value)}
                  />
                </label>

                <label>
                  {tr("所属评测集（Suite）", "Dataset (Suite)")}
                  <input
                    className="mono"
                    list="eval-suite-suggestions"
                    placeholder="default / metrics / trace"
                    value={fSuite}
                    onChange={(e) => setFSuite(e.target.value)}
                  />
                  <datalist id="eval-suite-suggestions">
                    {suites.map((s) => (
                      <option key={s.name} value={s.name} />
                    ))}
                    <option value="default" />
                    <option value="release_gate" />
                    <option value="trace_rubric" />
                  </datalist>
                </label>

                <label>
                  {tr("标签（逗号分隔，可选）", "Tags (comma-separated, optional)")}
                  <input
                    placeholder={tr("例如：P0, 回归", "e.g. P0, regression")}
                    value={fTags}
                    onChange={(e) => setFTags(e.target.value)}
                  />
                </label>

                {fKind === "qa_assertion" && (
                  <>
                    <label className="wide">
                      {tr("期望包含的关键词或目标值（留空则校验返回非空数据）", "Expected keyword / value (leave blank for non-empty check)")}
                      <input
                        className="mono"
                        placeholder={tr("可选，例如：ACTIVE 或 16500", "Optional, e.g. ACTIVE or 16500")}
                        value={fAssertVal}
                        onChange={(e) => {
                          const next = e.target.value;
                          setFAssertVal(next);
                          if (fAssertType === "has_data" && next.trim()) setFAssertType("contains");
                          else if (fAssertType === "contains" && !next.trim()) setFAssertType("has_data");
                        }}
                      />
                    </label>

                    <details className="action-v2-advanced wide">
                      <summary>
                        {tr("高级断言配置（可选：场景标识、执行路径、精确数值/字段断言）", "Advanced options (ID, route, exact value/field assertion)")}
                      </summary>
                      <div className="action-v2-form" style={{ marginTop: 10, padding: 0, border: "none", boxShadow: "none", background: "transparent" }}>
                        <label>
                          {tr("场景标识（留空自动生成）", "Scenario ID (auto if blank)")}
                          <input className="mono" placeholder="mrr_check" value={fName} onChange={(e) => setFName(e.target.value)} />
                        </label>
                        <label>
                          {tr("期望执行路径", "Expected Route")}
                          <select value={fExpectedTier} onChange={(e) => setFExpectedTier(e.target.value)}>
                            <option value="">{tr("不限定", "Any")}</option>
                            <option value="tier1_governed_metric">{tr("治理指标直算", "Governed Metric")}</option>
                            <option value="tier2_recipe">{tr("跨源计算方案", "Cross-Source Recipe")}</option>
                            <option value="tier2_ontology_sql">{tr("本体联邦 SQL", "Ontology SQL")}</option>
                            <option value="tier3_agentic_graphrag">{tr("图谱与文档检索", "Graph & Doc")}</option>
                          </select>
                        </label>
                        <label>
                          {tr("断言类型", "Assertion Type")}
                          <select value={fAssertType} onChange={(e) => setFAssertType(e.target.value)}>
                            <option value="has_data">{tr("返回非空数据", "Non-empty data")}</option>
                            <option value="contains">{tr("回答包含关键词", "Contains keyword")}</option>
                            <option value="value_equals">{tr("数值相等", "Value equals")}</option>
                            <option value="ids_equal">{tr("编号名单一致", "ID list matches")}</option>
                            <option value="row_count">{tr("返回行数", "Row count")}</option>
                            <option value="cites_anchor">{tr("引用指定锚点", "Cites anchor")}</option>
                            <option value="not_contains">{tr("回答不包含词", "Excludes keyword")}</option>
                          </select>
                        </label>
                        {["value_equals", "ids_equal"].includes(fAssertType) && (
                          <label>
                            {tr("结果字段", "Result Field")}
                            <input className="mono" placeholder="amount / ids" value={fField} onChange={(e) => setFField(e.target.value)} />
                          </label>
                        )}
                      </div>
                    </details>
                  </>
                )}

                {fKind === "release_gate" && (
                  <>
                    <label>
                      {tr("门禁检查规则", "Gate Rule")}
                      <select value={fAssertType} onChange={(e) => setFAssertType(e.target.value)}>
                        <option value="nonnegative">{tr("数值非负 (>= 0)", "Non-negative (>= 0)")}</option>
                        <option value="unique">{tr("编号唯一", "Unique IDs")}</option>
                        <option value="value_equals">{tr("历史对账等于定值", "Historical value equals")}</option>
                        <option value="reconcile">{tr("跨源口径对账一致", "Cross-source reconcile")}</option>
                        <option value="sum_equals">{tr("字段合计一致", "Sum equals")}</option>
                      </select>
                    </label>
                    <label>
                      {tr("检查字段", "Target Field")}
                      <input
                        className="mono"
                        list="eval-metric-names"
                        placeholder="record_count / amount"
                        value={fField}
                        onChange={(e) => setFField(e.target.value)}
                      />
                      <datalist id="eval-metric-names">
                        {metrics.map((m) => (
                          <option key={m.id} value={m.name} />
                        ))}
                      </datalist>
                    </label>
                    {fAssertType === "value_equals" && (
                      <>
                        <label>
                          {tr("期望数值", "Expected Value")}
                          <input className="mono" value={fAssertVal} onChange={(e) => setFAssertVal(e.target.value)} />
                        </label>
                        <label>
                          {tr("固定月份（如 2026-03）", "Fixed Month (e.g. 2026-03)")}
                          <input className="mono" value={fMonth} onChange={(e) => setFMonth(e.target.value)} />
                        </label>
                      </>
                    )}
                    {fAssertType === "reconcile" && (
                      <>
                        <label className="wide">
                          {tr("对照指标问题", "Reference Metric Question")}
                          <input value={fRefQuestion} onChange={(e) => setFRefQuestion(e.target.value)} />
                        </label>
                        <label>
                          {tr("对照字段", "Reference Field")}
                          <input className="mono" value={fRefField} onChange={(e) => setFRefField(e.target.value)} />
                        </label>
                        <label>
                          {tr("容差", "Tolerance")}
                          <input className="mono" type="number" step="any" value={fTolerance} onChange={(e) => setFTolerance(e.target.value)} />
                        </label>
                      </>
                    )}
                    {fAssertType === "sum_equals" && (
                      <>
                        <label>
                          {tr("对比合计字段", "Comparison Field")}
                          <input className="mono" value={fRefField} onChange={(e) => setFRefField(e.target.value)} />
                        </label>
                        <label>
                          {tr("容差", "Tolerance")}
                          <input className="mono" type="number" step="any" value={fTolerance} onChange={(e) => setFTolerance(e.target.value)} />
                        </label>
                      </>
                    )}
                  </>
                )}

                {fKind === "trace_rubric" && (
                  <>
                    <label className="wide">
                      {tr("期望根因关键词（逗号分隔）", "Expected Root Cause Keywords (comma-separated)")}
                      <input
                        className="mono"
                        placeholder="<cause_1>, <cause_2>"
                        value={fRootCauses}
                        onChange={(e) => setFRootCauses(e.target.value)}
                      />
                    </label>
                    <label>
                      {tr("期望定界 / 影响面对象（逗号分隔）", "Expected Scope / Blast Radius")}
                      <input
                        className="mono"
                        placeholder="<object_1>, <object_2>"
                        value={fScopeKeys}
                        onChange={(e) => setFScopeKeys(e.target.value)}
                      />
                    </label>
                    <label>
                      {tr("防泄露禁词（盲测敏感词）", "Forbidden Leaks (Blind Eval)")}
                      <input
                        className="mono"
                        placeholder="password, internal_secret"
                        value={fForbiddenLeaks}
                        onChange={(e) => setFForbiddenLeaks(e.target.value)}
                      />
                    </label>
                    <label>
                      {tr("期望步数上限", "Max Investigation Steps")}
                      <input
                        className="mono"
                        type="number"
                        min={1}
                        max={100}
                        value={fMaxSteps}
                        onChange={(e) => setFMaxSteps(e.target.value)}
                      />
                    </label>
                    <label
                      style={{
                        display: "flex",
                        flexDirection: "row",
                        alignItems: "center",
                        gap: 8,
                        cursor: "pointer",
                        alignSelf: "end",
                        height: 34,
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={fHonestIncomplete}
                        onChange={(e) => setFHonestIncomplete(e.target.checked)}
                        style={{ width: "auto", margin: 0 }}
                      />
                      <span>{tr("上游报错时校验诚实降级", "Enforce honest incomplete on upstream error")}</span>
                    </label>
                    <label className="wide">
                      {tr("评分备注 / 排查参考说明（可选）", "Rubric Notes (optional)")}
                      <input
                        placeholder={tr("供 Agent 盲测评分或人工复核参考", "Reference notes for trace grading")}
                        value={fRubricNotes}
                        onChange={(e) => setFRubricNotes(e.target.value)}
                      />
                    </label>
                  </>
                )}
              </div>
            </div>

            <div className="modal-footer">
              <button type="button" className="btn" disabled={busy} onClick={() => setEditorOpen(false)}>
                {tr("取消", "Cancel")}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !fQuestion.trim()}
                onClick={handleSaveCase}
              >
                {editingId ? tr("保存修改", "Save Changes") : tr("添加到评测集", "Add Case")}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Batch Import Modal */}
      {importOpen && (
        <div className="modal-backdrop" onClick={() => !busy && setImportOpen(false)}>
          <div
            className="modal-panel"
            style={{ maxWidth: 680 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <div>
                <h2 style={{ fontSize: 16, fontWeight: 600, margin: 0 }}>
                  {tr("批量导入评测集", "Batch Import Evaluation Dataset")}
                </h2>
                <p style={{ fontSize: 12.5, color: "var(--ink-muted)", margin: "2px 0 0" }}>
                  {tr(
                    "支持上传或粘贴 CSV（支持中英文表头）、JSONL 或 JSON 数组。",
                    "Upload or paste CSV (EN/ZH headers), JSONL, or JSON array.",
                  )}
                </p>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setImportOpen(false)}>
                <X size={15} />
              </button>
            </div>

            <div className="modal-body" style={{ display: "grid", gap: 12 }}>
              {/* Template download + File Upload row */}
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".csv,.jsonl,.json,.txt"
                  style={{ display: "none" }}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    setImportFileName(file.name);
                    const ext = file.name.split(".").pop()?.toLowerCase();
                    if (ext === "jsonl") setImportFormat("jsonl");
                    else if (ext === "json") setImportFormat("json");
                    else setImportFormat("csv");
                    const reader = new FileReader();
                    reader.onload = () => setImportContent(String(reader.result || ""));
                    reader.readAsText(file, "utf-8");
                  }}
                />
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Upload size={13} /> {tr("选择本地文件 (.csv / .jsonl / .json)", "Choose File")}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => downloadBlob("ontopulse-eval-template.csv", "\ufeff" + CSV_TEMPLATE, "text/csv;charset=utf-8")}
                >
                  <Download size={12} /> {tr("下载 CSV 模板", "CSV Template")}
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => downloadBlob("ontopulse-eval-template.jsonl", JSONL_TEMPLATE, "application/x-ndjson;charset=utf-8")}
                >
                  <Download size={12} /> {tr("下载 JSONL 模板", "JSONL Template")}
                </button>
                {importFileName && (
                  <span className="tag mono" style={{ fontSize: 11.5 }}>
                    {importFileName}
                  </span>
                )}
              </div>

              <p className="muted">
                {tr("导入前，将模板中尖括号内的占位内容替换为当前空间的问题、预期结果和依据。", "Replace template placeholders in angle brackets with questions, expectations and evidence from this workspace.")}
              </p>
              <div className="action-v2-form" style={{ padding: 12, boxShadow: "none" }}>
                <label>
                  {tr("内容格式", "Format")}
                  <select
                    value={importFormat}
                    onChange={(e) => setImportFormat(e.target.value as "csv" | "jsonl" | "json")}
                  >
                    <option value="csv">CSV（Excel 导出 / 逗号分隔）</option>
                    <option value="jsonl">JSONL（每行一条 JSON 用例）</option>
                    <option value="json">JSON 数组</option>
                  </select>
                </label>
                <label>
                  {tr("默认评测集名（行内未指定时使用）", "Default Dataset Name")}
                  <input
                    className="mono"
                    value={importSuite}
                    onChange={(e) => setImportSuite(e.target.value)}
                    placeholder="default"
                  />
                </label>
                <label className="wide">
                  {tr("同名用例冲突策略", "Duplicate Name Policy")}
                  <select
                    value={importConflict}
                    onChange={(e) => setImportConflict(e.target.value as "skip" | "overwrite")}
                  >
                    <option value="skip">{tr("跳过已存在的同名用例", "Skip existing cases with same ID")}</option>
                    <option value="overwrite">{tr("覆盖更新已存在的同名用例", "Overwrite existing cases with same ID")}</option>
                  </select>
                </label>
              </div>

              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                  <span style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-secondary)" }}>
                    {tr("文件内容预览（可直接粘贴编辑）", "Content Preview (paste or edit directly)")}
                  </span>
                  {importPreviewCount > 0 && (
                    <span className="tag mono" style={{ fontSize: 11.5 }}>
                      {tr(`预计导入约 ${importPreviewCount} 条用例`, `~${importPreviewCount} cases detected`)}
                    </span>
                  )}
                </div>
                <textarea
                  className="textarea mono"
                  rows={10}
                  style={{ width: "100%", minHeight: 220, fontSize: 12.5, lineHeight: 1.55 }}
                  placeholder={importFormat === "csv" ? CSV_TEMPLATE : JSONL_TEMPLATE}
                  value={importContent}
                  onChange={(e) => setImportContent(e.target.value)}
                />
              </div>
            </div>

            <div className="modal-footer">
              <button type="button" className="btn" disabled={busy} onClick={() => setImportOpen(false)}>
                {tr("取消", "Cancel")}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !importContent.trim()}
                onClick={handleImportSubmit}
              >
                {tr("开始导入", "Import Now")}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
