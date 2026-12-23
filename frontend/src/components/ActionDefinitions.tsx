import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  Bot,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Database,
  Play,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Workflow,
} from "lucide-react";
import { api, workspace, type ActionCandidate } from "../api";
import { useI18n } from "../i18n";
import type { DataSource, ExecutionRecipe, OntologyInfo } from "../types";
import { approve } from "./dialog";

type Rule = {
  label: string;
  scope: string;
  field: string;
  op: string;
  value: string | number | (string | number)[];
};

type Policy = {
  mode?: string;
  recipe?: string;
  bindings?: Record<string, string>;
  conditions?: Rule[];
  once_per_object?: boolean;
  ttl_minutes?: number;
  submit_roles?: string[];
  review_roles?: string[];
  submit_grants?: string[];
  review_grants?: string[];
  receipt_field?: string;
  receipt_path?: string;
  second_review_above?: string;
  auto_approve_up_to?: string;
  second_review_grants?: string[];
};

type Definition = {
  id: string;
  name: string;
  display_name: string;
  description: string;
  data_source_id: string;
  binding_kind?: string;
  input_schema: { required?: string[]; properties?: Record<string, unknown> };
  policy: Policy;
  status: string;
  binding_spec: { method?: string; path?: string; tool_name?: string };
};

type SecurityPreset = "standard_approval" | "admin_only" | "strict_review";

const ROLES_MAP: Record<string, [string, string]> = {
  consumer: ["业务查询", "Business Consumer"],
  steward: ["业务审批", "Business Steward"],
  admin: ["管理员", "Administrator"],
  data_engineer: ["数据建模", "Data Engineer"],
};

const OPS_MAP: Record<string, [string, string]> = {
  lte: ["不超过", "<="],
  lt: ["小于", "<"],
  gt: ["大于", ">"],
  gte: ["不低于", ">="],
  eq: ["等于", "="],
  in: ["属于", "in"],
};

const OUTPUTS_MAP: Record<string, [string, string]> = {
  ids: ["对象编号列表", "Object ID List"],
  amount: ["总金额", "Total Amount"],
  count: ["数量", "Count"],
  items: ["逐项编号与金额", "Per-Item ID & Amount"],
};

const mapLabel = (
  map: Record<string, [string, string]>,
  key: string,
  tr: (zh: string, en: string) => string,
) => (map[key] ? tr(map[key][0], map[key][1]) : key);

const parse = (s: string) => (/^-?(0|[1-9]\d*)(\.\d+)?$/.test(s.trim()) ? Number(s) : s.trim());

export function ActionDefinitions({
  ns,
  admin,
  adminOrBuilder,
  sources,
  ontologies,
  refresh,
  inbox,
  openSources,
  openReview,
}: {
  ns: string;
  admin: boolean;
  adminOrBuilder: boolean;
  sources: DataSource[];
  ontologies: OntologyInfo[];
  refresh: () => Promise<void>;
  inbox: () => void;
  openSources?: () => void;
  openReview?: () => void;
}) {
  const { tr, lang } = useI18n();
  const sep = tr("、", ", ");

  const [actions, setActions] = useState<Definition[]>([]);
  const [candidates, setCandidates] = useState<ActionCandidate[]>([]);
  const [recipes, setRecipes] = useState<ExecutionRecipe[]>([]);
  const [grants, setGrants] = useState<Record<string, unknown>[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [message, setMessage] = useState("");
  const [lastProposedId, setLastProposedId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [proposingAssetId, setProposingAssetId] = useState<string | null>(null);
  const [copiedPrompt, setCopiedPrompt] = useState(false);
  const [presets, setPresets] = useState<Record<string, SecurityPreset>>({});
  const [dryRunActionId, setDryRunActionId] = useState<string | null>(null);

  // Advanced manual/edit drawer state
  const [edit, setEdit] = useState<Definition | null>();
  const [recipe, setRecipe] = useState("");
  const [rules, setRules] = useState<Rule[]>([]);
  const [submit, setSubmit] = useState("steward");
  const [review, setReview] = useState("steward");
  const [formDraft, setFormDraft] = useState({
    label: "",
    name: "",
    description: "",
    data_source_id: "",
    path: "",
    fields: "",
    receipt: "",
    lookup: "",
  });

  const writeSources = useMemo(
    () => sources.filter((s) => ["rest_api", "sap_odata", "mcp_server"].includes(s.kind)),
    [sources],
  );

  const loadData = useCallback(async () => {
    try {
      const [defs, cands, plans, people] = await Promise.all([
        workspace<Definition[]>(ns, "actions"),
        api.listActionCandidates(ns).catch(() => [] as ActionCandidate[]),
        api.listExperiences(ns).catch(() => [] as ExecutionRecipe[]),
        admin ? api.listGrants(ns).catch(() => []) : Promise.resolve([]),
      ]);
      setActions(defs.filter((a) => a.status === "published"));
      setCandidates(cands);
      setRecipes(
        plans.filter(
          (p) => p.trust_status === "verified" && p.ontology_id && p.steps.at(-1)?.kind === "summarize",
        ),
      );
      setGrants(people.filter((g) => g.is_active));
      setLoaded(true);
    } catch (e) {
      setMessage(String(e));
      setLoaded(true);
    }
  }, [ns, admin]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const unpublishedCandidates = useMemo(
    () => candidates.filter((c) => !c.already_published),
    [candidates],
  );

  const agentMiningPrompt = useMemo(() => {
    if (lang === "en") {
      return `Use the onto-mine skill in workspace "${ns}": inspect connected REST/OData APIs, MCP tools, codebase routers, and policy docs, then mine governed write Actions (entity_kind: "action") with input_schema, safety guardrails (conditions/fact_checks), receipt lookup paths, and approval roles, and submit them into Review Workbench via ontopulse proposal submit.`;
    }
    return `请使用 onto-mine 技能针对工作空间 "${ns}" 挖掘业务动作：检查已接入的 REST/OData 接口、MCP 工具、代码路由以及审批规范文档，自动生成带参数 Schema、安全护栏条件、回执对账路径和审批角色的业务动作（entity_kind: "action"），通过 ontopulse proposal submit 提交到变更评审，无需人工手动填表。`;
  }, [ns, lang]);

  function handleCopyPrompt() {
    void navigator.clipboard?.writeText(agentMiningPrompt);
    setCopiedPrompt(true);
    window.setTimeout(() => setCopiedPrompt(false), 2000);
  }

  async function handleOneClickPropose(cand: ActionCandidate) {
    setProposingAssetId(cand.asset_id);
    setMessage("");
    setLastProposedId(null);
    try {
      const preset = presets[cand.asset_id] || "standard_approval";
      const res = await api.proposeActionCandidate(ns, {
        asset_id: cand.asset_id,
        preset,
      });
      setLastProposedId(res.changeset_id);
      setMessage(
        tr(
          `已为「${cand.suggested_display_name}」自动生成动作审批提案，请在「变更评审」确认并发布。`,
          `Auto-generated action proposal for "${cand.suggested_display_name}". Review and publish in Review Workbench.`,
        ),
      );
      await refresh();
      await loadData();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setProposingAssetId(null);
    }
  }

  function startManual(d: Definition | null) {
    setEdit(d);
    setRecipe(d?.policy.recipe || "");
    setRules(d?.policy.conditions || []);
    setSubmit(d?.policy.submit_roles?.[0] || "steward");
    setReview(d?.policy.review_roles?.[0] || "steward");
    setFormDraft({
      label: d?.display_name || "",
      name: d?.name || "",
      description: d?.description || "",
      data_source_id: d?.data_source_id || writeSources[0]?.id || "",
      path: d?.binding_spec.path || d?.binding_spec.tool_name || "",
      fields: (d?.input_schema?.required || []).join(", "),
      receipt: d?.policy.receipt_field || "",
      lookup: d?.policy.receipt_path || "",
    });
    setMessage("");
  }

  function applyCandidateToForm(assetId: string) {
    const cand = candidates.find((c) => c.asset_id === assetId);
    if (!cand) return;
    setFormDraft({
      label: cand.suggested_display_name,
      name: cand.suggested_name,
      description: cand.description,
      data_source_id: cand.data_source_id,
      path: cand.binding_spec.path || cand.binding_spec.tool_name || "",
      fields: cand.required_params.join(", "),
      receipt: cand.suggested_receipt_field || "",
      lookup: cand.suggested_receipt_path || "",
    });
  }

  function updateRule(i: number, patch: Partial<Rule>) {
    setRules(rules.map((r, index) => (i === index ? { ...r, ...patch } : r)));
  }

  async function save(fn: () => Promise<string>) {
    setBusy(true);
    setMessage("");
    try {
      setMessage(await fn());
      await refresh();
      await loadData();
      setEdit(undefined);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const plan = recipes.find((r) => r.name === recipe);
  const fieldMapping = (v: string) =>
    Object.entries(edit?.policy.bindings || {}).find(([, key]) => key === v)?.[0] ??
    (!edit && ["ids", "amount"].includes(v) ? v : "");

  function personSelect(type: string, role: string, prev?: string[]) {
    return (
      <label>
        {type === "second"
          ? tr("复审凭据", "Second-Review Credential")
          : tr("限定凭据（可选）", "Restrict to Credential (optional)")}
        <select key={role} name={type} defaultValue={prev?.[0] || ""}>
          <option value="">
            {type === "second"
              ? tr("不启用复审", "Disable second review")
              : tr("该岗位全部用户", "All users in this role")}
          </option>
          {prev?.[0] && !grants.some((g) => g.id === prev[0]) && (
            <option value={prev[0]}>
              {tr("原凭据已失效，请重新选择", "Previous credential expired — please select another")}
            </option>
          )}
          {grants
            .filter((g) => g.role === role)
            .map((g) => (
              <option key={String(g.id)} value={String(g.id)}>
                {String(g.name)} · {String(g.id).slice(0, 8)}
              </option>
            ))}
        </select>
      </label>
    );
  }

  return (
    <main className="desk">
      <div className="desk-inner action-page-v2">
        {/* Header: Clear plain-language explanation + Agent-first CTA */}
        <header className="action-v2-header">
          <div className="action-v2-title-group">
            <div className="action-v2-title-row">
              <Workflow size={18} strokeWidth={1.6} color="var(--accent)" />
              <h1>{tr("业务动作", "Business Actions")}</h1>
              <span className="tag tabular">
                {tr(`${actions.length} 个已发布`, `${actions.length} published`)}
              </span>
            </div>
            <p className="action-v2-subtitle">
              {tr(
                "受控写操作（如发起赔付、服务限流、工单派发）。无需手填复杂接口与 JSON——系统自动从已接入的 API / MCP 数据源发现可写接口，或交由 Coding Agent 自动挖掘，人只需在「变更评审」确认审批规则即可生效。",
                "Governed write operations (payouts, traffic throttling, ticket dispatch). No manual endpoint or JSON entry needed—discover write endpoints automatically from connected API/MCP sources or let your Coding Agent mine full action specs, then approve in Review Workbench.",
              )}
            </p>
          </div>

          {edit === undefined && (
            <div className="action-v2-header-btns">
              <button type="button" className="btn btn-primary" onClick={handleCopyPrompt}>
                {copiedPrompt ? <Check size={14} strokeWidth={1.8} /> : <Bot size={14} strokeWidth={1.6} />}
                {copiedPrompt
                  ? tr("已复制挖掘提示词", "Copied Agent Prompt")
                  : tr("复制 Agent 挖掘提示词", "Copy Agent Mining Prompt")}
              </button>
              {adminOrBuilder && (
                <button
                  type="button"
                  className="btn"
                  disabled={!loaded}
                  onClick={() => startManual(null)}
                >
                  <SlidersHorizontal size={13} strokeWidth={1.6} />
                  {tr("高级：手动定义", "Advanced: Manual")}
                </button>
              )}
            </div>
          )}
        </header>

        {/* Feedback Banner */}
        {message && (
          <div className="action-v2-banner" role="status">
            <span>{message}</span>
            {lastProposedId && openReview && (
              <button type="button" className="btn btn-primary btn-sm" onClick={openReview}>
                {tr("前往变更评审", "Open Review Workbench")} <ArrowRight size={13} />
              </button>
            )}
          </div>
        )}

        {/* Section 1: Auto-Discovered Write Candidates (Zero Manual Form!) */}
        {edit === undefined && unpublishedCandidates.length > 0 && (
          <section className="action-v2-section">
            <div className="action-v2-section-head">
              <div>
                <h2>
                  <Sparkles size={15} strokeWidth={1.6} color="var(--accent)" />
                  {tr(
                    `自动发现的可写接口候选（${unpublishedCandidates.length}）`,
                    `Auto-Discovered Write Candidates (${unpublishedCandidates.length})`,
                  )}
                </h2>
                <p>
                  {tr(
                    "已从接入的 REST / MCP 数据源自动识别接口路径、入参结构和回执对账路径。选择审批级别即可一键生成提案，无需手动填表。",
                    "Endpoints, input schemas, and receipt lookup paths are extracted automatically from connected REST/MCP sources. Pick an approval preset to propose in one click.",
                  )}
                </p>
              </div>
            </div>

            <div className="action-cand-grid">
              {unpublishedCandidates.map((cand) => {
                const preset = presets[cand.asset_id] || "standard_approval";
                const isRest = cand.binding_kind === "api_endpoint";
                const endpointLabel = isRest
                  ? `${cand.binding_spec.method || "POST"} ${cand.binding_spec.path || ""}`
                  : `MCP · ${cand.binding_spec.tool_name || cand.suggested_name}`;
                return (
                  <div key={cand.asset_id} className="action-cand-card">
                    <div className="action-cand-top">
                      <div className="action-cand-meta">
                        <span className="living-source-pill">
                          {isRest ? "REST" : "MCP"}
                        </span>
                        <span className="mono action-cand-endpoint" title={endpointLabel}>
                          {endpointLabel}
                        </span>
                      </div>
                      <span className="tag" style={{ fontSize: 11 }}>
                        {cand.data_source_name}
                      </span>
                    </div>

                    <div className="action-cand-title">{cand.suggested_display_name}</div>
                    <p className="action-cand-desc">{cand.description}</p>

                    <div className="action-cand-chips">
                      {cand.all_params.length > 0 ? (
                        cand.all_params.slice(0, 6).map((p) => (
                          <span key={p} className="tag mono" style={{ fontSize: 11 }}>
                            {p}
                            {cand.required_params.includes(p) ? "*" : ""}
                          </span>
                        ))
                      ) : (
                        <span className="action-cand-muted">
                          {tr("无需额外必填参数", "No required parameters detected")}
                        </span>
                      )}
                      {cand.suggested_receipt_path && (
                        <span className="tag tag-accent mono" style={{ fontSize: 10.5 }}>
                          {tr("自动对账", "Auto-reconcile")}: {cand.suggested_receipt_path}
                        </span>
                      )}
                    </div>

                    {adminOrBuilder && (
                      <div className="action-cand-footer">
                        <select
                          className="input action-preset-select"
                          aria-label={tr("审批级别预设", "Approval preset")}
                          value={preset}
                          onChange={(e) =>
                            setPresets((prev) => ({
                              ...prev,
                              [cand.asset_id]: e.target.value as SecurityPreset,
                            }))
                          }
                        >
                          <option value="standard_approval">
                            {tr("标准双人审批（推荐）", "Standard Peer Approval (Recommended)")}
                          </option>
                          <option value="admin_only">
                            {tr("仅管理员审批", "Admin-Only Approval")}
                          </option>
                          <option value="strict_review">
                            {tr("高风险严审（15m 有效期）", "Strict Review (15m TTL)")}
                          </option>
                        </select>
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={proposingAssetId === cand.asset_id}
                          onClick={() => void handleOneClickPropose(cand)}
                        >
                          {proposingAssetId === cand.asset_id
                            ? tr("生成中…", "Proposing…")
                            : tr("一键生成提案", "Propose in 1 Click")}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* Section 2: Clean Onboarding Guide when zero actions & zero candidates */}
        {edit === undefined && loaded && actions.length === 0 && unpublishedCandidates.length === 0 && (
          <section className="action-v2-empty-card">
            <div className="action-v2-empty-head">
              <h2>{tr("如何零表单接入业务动作？", "How to Onboard Business Actions Without Manual Forms")}</h2>
              <p>
                {tr(
                  "不需要人手写 URL、JSON Schema 和风控参数。只需接入业务接口源，系统与 Coding Agent 会自动提取动作定义，由业务负责人在评审台确认上线。",
                  "No manual URL, JSON Schema, or guardrail authoring required. Connect a write-capable API or MCP source and let onto-pulse or your Coding Agent generate reviewable action proposals.",
                )}
              </p>
            </div>
            <div className="action-v2-steps">
              <div className="action-v2-step">
                <span className="action-v2-step-num tabular">1</span>
                <div>
                  <strong>{tr("接入可写数据源", "Connect API or MCP Source")}</strong>
                  <p>
                    {tr(
                      "在「数据源」注册带 OpenAPI 的 REST 服务或 MCP Server，系统会自动扫描所有 POST / PUT / DELETE 写接口与工具。",
                      "Register a REST OpenAPI service or MCP Server in Data Sources to auto-scan write endpoints and tools.",
                    )}
                  </p>
                </div>
              </div>
              <div className="action-v2-step">
                <span className="action-v2-step-num tabular">2</span>
                <div>
                  <strong>{tr("一键采纳或由 Agent 深挖", "1-Click Adopt or Agent Mine")}</strong>
                  <p>
                    {tr(
                      "可写接口会自动出现在本页候选列表中供 1 键提审；若含复杂业务审批红线，直接复制提示词交由 Coding Agent 深度挖掘。",
                      "Detected endpoints appear here for 1-click proposal, or copy the prompt for your Coding Agent to mine guardrails from policy docs.",
                    )}
                  </p>
                </div>
              </div>
              <div className="action-v2-step">
                <span className="action-v2-step-num tabular">3</span>
                <div>
                  <strong>{tr("审批发布 · 受控执行", "Approve & Run Safely")}</strong>
                  <p>
                    {tr(
                      "在「变更评审」确认审批人与安全护栏后发布；之后业务人员在决策台或 Agent 通过 CLI/MCP 即可预演、提审并带回执对账执行。",
                      "Confirm approvers and guardrails in Review Workbench; humans and Agents can then dry-run, submit for approval, and execute with receipt reconciliation.",
                    )}
                  </p>
                </div>
              </div>
            </div>
            <div className="action-v2-empty-actions">
              {openSources && (
                <button type="button" className="btn btn-primary" onClick={openSources}>
                  <Database size={14} strokeWidth={1.6} />
                  {tr("前往数据源接入 API / MCP", "Connect REST / MCP Source")}
                </button>
              )}
              <button type="button" className="btn" onClick={handleCopyPrompt}>
                {copiedPrompt ? <Check size={14} strokeWidth={1.8} /> : <Copy size={14} strokeWidth={1.6} />}
                {copiedPrompt
                  ? tr("已复制提示词", "Copied Prompt")
                  : tr("复制 Coding Agent 挖掘提示词", "Copy Coding Agent Prompt")}
              </button>
            </div>
          </section>
        )}

        {/* Section 3: Published Business Actions List */}
        {edit === undefined && actions.length > 0 && (
          <section className="action-v2-section">
            <div className="action-v2-section-head">
              <h2>
                <ShieldCheck size={15} strokeWidth={1.6} color="var(--sem-positive)" />
                {tr(`已发布的业务动作（${actions.length}）`, `Published Actions (${actions.length})`)}
              </h2>
            </div>

            <div className="action-pub-list">
              {actions.map((a) => {
                const src = sources.find((s) => s.id === a.data_source_id);
                const endpoint =
                  a.binding_spec.tool_name
                    ? `MCP · ${a.binding_spec.tool_name}`
                    : `${a.binding_spec.method || "POST"} ${a.binding_spec.path || ""}`;
                const isDryRunOpen = dryRunActionId === a.id;
                const canEditRules =
                  admin &&
                  [
                    a.policy.submit_roles,
                    a.policy.review_roles,
                    a.policy.submit_grants,
                    a.policy.review_grants,
                    a.policy.second_review_grants,
                  ].every((x) => !x || x.length <= 1);

                return (
                  <article key={a.id} className="action-pub-card">
                    <div className="action-pub-top">
                      <div>
                        <div className="action-pub-title-row">
                          <h3>{a.display_name}</h3>
                          {a.display_name !== a.name && (
                            <span className="mono action-pub-slug">{a.name}</span>
                          )}
                          <span className="tag">
                            {a.policy.recipe
                              ? tr(`方案联动 · ${a.policy.recipe}`, `Recipe · ${a.policy.recipe}`)
                              : tr("独立运维动作", "Standalone Action")}
                          </span>
                        </div>
                        {a.description && <p className="action-pub-desc">{a.description}</p>}
                      </div>

                      <div className="action-pub-endpoint">
                        <span className="living-source-pill">
                          {src?.name || tr("目标系统", "Target")}
                        </span>
                        <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-secondary)" }}>
                          {endpoint}
                        </span>
                      </div>
                    </div>

                    {/* Clean 1-row Governance Summary */}
                    <div className="action-pub-gov tabular">
                      <span>
                        <strong>{tr("申请", "Submit")}:</strong>{" "}
                        {a.policy.submit_roles?.map((r) => mapLabel(ROLES_MAP, r, tr)).join(sep) || "—"}
                      </span>
                      <span className="telemetry-sep">→</span>
                      <span>
                        <strong>{tr("审批", "Approve")}:</strong>{" "}
                        {a.policy.review_roles?.map((r) => mapLabel(ROLES_MAP, r, tr)).join(sep) || "—"}
                      </span>
                      <span className="telemetry-sep">·</span>
                      <span>
                        {tr(`有效期 ${a.policy.ttl_minutes || 30} 分钟`, `Valid ${a.policy.ttl_minutes || 30}m`)}
                      </span>
                      {a.policy.once_per_object && (
                        <>
                          <span className="telemetry-sep">·</span>
                          <span>{tr("逐对象防重发", "Once per object")}</span>
                        </>
                      )}
                      {a.policy.receipt_path && (
                        <>
                          <span className="telemetry-sep">·</span>
                          <span className="mono">
                            {tr("回执对账", "Receipt")}: {a.policy.receipt_path}
                          </span>
                        </>
                      )}
                    </div>

                    {/* Guardrail Conditions & Risk Tiers */}
                    {(a.policy.conditions?.length ||
                      a.policy.auto_approve_up_to != null ||
                      a.policy.second_review_above != null) && (
                      <div className="action-pub-rules">
                        <Risk policy={a.policy} />
                        {a.policy.conditions?.map((r, i) => (
                          <span key={i} className="tag" style={{ fontSize: 11.5 }}>
                            {r.label} ({r.field} {mapLabel(OPS_MAP, r.op, tr)} {String(r.value)})
                          </span>
                        ))}
                      </div>
                    )}

                    {/* Actions Row */}
                    <div className="action-pub-footer">
                      {!a.policy.recipe && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setDryRunActionId(isDryRunOpen ? null : a.id)}
                        >
                          <Play size={12} strokeWidth={1.7} />
                          {tr("预演测试", "Dry Run")}
                          {isDryRunOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                        </button>
                      )}
                      {canEditRules && (
                        <button type="button" className="btn btn-sm" onClick={() => startManual(a)}>
                          <SlidersHorizontal size={12} strokeWidth={1.6} />
                          {tr("调整审批规则", "Tune Guardrails")}
                        </button>
                      )}
                      {adminOrBuilder && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          style={{ marginLeft: "auto", color: "var(--ink-muted)" }}
                          onClick={async () => {
                            if (
                              await approve(
                                tr("提交停用动作的变更评审？", "Submit a changeset to retire this action?"),
                              )
                            )
                              void save(async () => {
                                await api.retireAction(ns, a.id);
                                return tr("已提交停用评审。", "Retirement proposal submitted for review.");
                              });
                          }}
                        >
                          <Trash2 size={12} strokeWidth={1.6} />
                          {tr("申请停用", "Retire")}
                        </button>
                      )}
                    </div>

                    {/* Collapsible Dry Run Runner (with typed Schema hints!) */}
                    {!a.policy.recipe && isDryRunOpen && (() => {
                      const schemaProps =
                        (a.input_schema as { properties?: Record<string, { type?: string; description?: string }> }).properties ||
                        {};
                      const reqSet = new Set(a.input_schema.required || []);
                      const fieldKeys = Array.from(new Set([...(a.input_schema.required || []), ...Object.keys(schemaProps)]));
                      return (
                        <form
                          className="action-dryrun-box"
                          onSubmit={(e) => {
                            e.preventDefault();
                            const data = new FormData(e.currentTarget);
                            void save(async () => {
                              const params: Record<string, unknown> = {};
                              for (const [k, raw] of data) {
                                const strVal = String(raw).trim();
                                if (!strVal && !reqSet.has(k)) continue;
                                const fType = schemaProps[k]?.type;
                                if (fType === "integer" || fType === "number") {
                                  const num = Number(strVal);
                                  params[k] = Number.isNaN(num) ? strVal : num;
                                } else if (fType === "boolean") {
                                  params[k] = strVal === "true";
                                } else if (fType === "object" || fType === "array") {
                                  try {
                                    params[k] = JSON.parse(strVal);
                                  } catch {
                                    params[k] = strVal;
                                  }
                                } else {
                                  params[k] = strVal;
                                }
                              }
                              const preview = await workspace<{ ok: boolean; error?: string }>(ns, "exec/action", {
                                action_name: a.name,
                                params,
                                dry_run: true,
                              });
                              if (!preview.ok) throw Error(preview.error);
                              if (!(await approve(tr("预演通过，确认提交审批？", "Dry run succeeded. Submit for approval?"))))
                                return tr("已预演，未提交。", "Dry run completed; not submitted.");
                              const r = await workspace<{ ok: boolean; error?: string }>(ns, "exec/action", {
                                action_name: a.name,
                                params,
                                submit: true,
                              });
                              if (!r.ok) throw Error(r.error);
                              inbox();
                              return tr("已提交审批。", "Submitted for approval.");
                            });
                          }}
                        >
                          <div className="action-dryrun-fields">
                            {fieldKeys.length > 0 ? (
                              fieldKeys.map((k) => {
                                const meta = schemaProps[k] || {};
                                const fType = meta.type || "string";
                                const isReq = reqSet.has(k);
                                return (
                                  <label key={k}>
                                    <span style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
                                      <span className="mono" style={{ fontWeight: 500 }}>
                                        {k}
                                        {isReq && <span style={{ color: "var(--sem-negative)" }}> *</span>}
                                      </span>
                                      <span className="tag mono" style={{ fontSize: 10.5, padding: "0 5px" }}>
                                        {fType}
                                      </span>
                                    </span>
                                    {fType === "boolean" ? (
                                      <select className="input" name={k} defaultValue="false">
                                        <option value="true">true</option>
                                        <option value="false">false</option>
                                      </select>
                                    ) : (
                                      <input
                                        className="input"
                                        type={fType === "integer" || fType === "number" ? "number" : "text"}
                                        step="any"
                                        required={isReq}
                                        name={k}
                                        placeholder={meta.description || (fType === "array" ? '["a","b"]' : k)}
                                      />
                                    )}
                                  </label>
                                );
                              })
                            ) : (
                              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                                {tr("该动作无必填参数，可直接预演。", "No required parameters — ready to dry run.")}
                              </span>
                            )}
                          </div>
                          <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
                            <Play size={12} strokeWidth={1.7} /> {tr("执行预演并提审", "Run Dry Run")}
                          </button>
                        </form>
                      );
                    })()}
                  </article>
                );
              })}
            </div>
          </section>
        )}

        {/* Section 4: Streamlined Advanced Manual / Edit Form (Hidden by default) */}
        {edit !== undefined && (
          <form
            key={edit?.id || "new"}
            className="action-editor action-v2-form"
            onSubmit={(e) => {
              e.preventDefault();
              const d = Object.fromEntries(new FormData(e.currentTarget));
              void save(async () => {
                const tool =
                  writeSources.find((s) => s.id === formDraft.data_source_id)?.kind === "mcp_server";
                const domain = ontologies.find((o) => o.id === plan?.ontology_id);
                if (
                  recipe &&
                  !Object.keys(OUTPUTS_MAP).some(
                    (k) => ["ids", "items"].includes(k) && String(d[k] || "").trim(),
                  )
                )
                  throw Error(
                    tr(
                      "请映射对象编号列表或逐项编号与金额",
                      "Please map either the Object ID List or Per-Item ID & Amount.",
                    ),
                  );
                if (recipe && !domain)
                  throw Error(tr("请选择已发布的计算方案", "Please select a published execution recipe."));
                const entries = Object.keys(OUTPUTS_MAP)
                  .map((k) => [String(d[k] || "").trim(), k])
                  .filter(([v]) => v);
                const bindings = Object.fromEntries(entries);
                if (Object.keys(bindings).length !== entries.length)
                  throw Error(
                    tr(
                      "不同结果需要映射到不同参数",
                      "Each output field must map to a distinct parameter name.",
                    ),
                  );
                const required = recipe
                  ? Object.keys(bindings)
                  : formDraft.fields
                      .split(",")
                      .map((k) => k.trim())
                      .filter(Boolean);
                if (d.autoLimit && (!d.once || !formDraft.receipt || !d.applicant))
                  throw Error(
                    tr(
                      "自动审批需要限定申请凭据、每个对象仅执行一次和回执编号字段。",
                      "Auto-approval requires a restricted requester credential, once-per-object enforcement, and a receipt ID field.",
                    ),
                  );
                if (
                  Boolean(d.secondLimit) !== Boolean(d.second) ||
                  (d.second && (!d.reviewer || d.reviewer === d.second))
                )
                  throw Error(
                    tr(
                      "请填写复审金额，并分别指定两位审批人。",
                      "Specify a second-review threshold and assign two distinct approver credentials.",
                    ),
                  );
                if (d.autoLimit && d.secondLimit && Number(d.autoLimit) > Number(d.secondLimit))
                  throw Error(
                    tr(
                      "自动审批上限不能高于复审起点。",
                      "Auto-approval limit cannot exceed the second-review threshold.",
                    ),
                  );
                const conditions = rules.map((r) => ({
                  ...r,
                  value: r.op === "in" ? String(r.value).split(",").map(parse) : parse(String(r.value)),
                }));
                const domOnto =
                  domain ||
                  ontologies.find((o) => o.kind === "induced" && o.status === "published");
                await workspace(ns, "actions", {
                  ontology_slug: domOnto?.slug || "manual",
                  name: formDraft.name.trim(),
                  display_name: formDraft.label.trim(),
                  description: formDraft.description.trim(),
                  replace_id: edit?.id,
                  data_source_id: formDraft.data_source_id,
                  binding_kind: tool ? "mcp_tool" : "api_endpoint",
                  binding_spec: tool
                    ? { tool_name: formDraft.path.trim() }
                    : { method: "POST", path: formDraft.path.trim() },
                  input_schema: edit?.input_schema?.properties
                    ? edit.input_schema
                    : { ...edit?.input_schema, type: "object", required },
                  policy: {
                    mode: recipe ? "decision_batch" : "generic",
                    recipe,
                    bindings,
                    conditions,
                    ttl_minutes: Number(d.ttl || 30),
                    once_per_object: recipe ? !!d.once : false,
                    receipt_field: formDraft.receipt.trim(),
                    receipt_path: formDraft.lookup.trim(),
                    auto_approve_up_to: d.autoLimit || null,
                    second_review_above: d.secondLimit || null,
                    second_review_grants: d.second ? [d.second] : [],
                    submit_roles: [submit],
                    review_roles: [review],
                    submit_grants: d.applicant ? [d.applicant] : [],
                    review_grants: d.reviewer ? [d.reviewer] : [],
                  },
                });
                return tr(
                  "已提交动作定义提案。请在「变更评审」核对并发布。",
                  "Action definition proposal submitted. Review and publish in Review Workbench.",
                );
              });
            }}
          >
            <div className="wide action-v2-form-hint">
              <span>
                {edit
                  ? tr(`调整「${edit.display_name}」的审批与执行规则`, `Tune guardrails for "${edit.display_name}"`)
                  : tr(
                      "高级手动定义：通常推荐使用「自动发现」或 Coding Agent 自动挖掘，减少人工填错风险。",
                      "Advanced manual setup: prefer Auto-Discovery or Coding Agent mining to avoid manual config errors.",
                    )}
              </span>
            </div>

            {!edit && candidates.length > 0 && (
              <label className="wide">
                {tr("从已扫描接口一键回填（推荐）", "Auto-fill from Discovered Endpoint (Recommended)")}
                <select
                  defaultValue=""
                  onChange={(e) => {
                    if (e.target.value) applyCandidateToForm(e.target.value);
                  }}
                >
                  <option value="">
                    {tr("选择已扫描的 REST / MCP 可写接口自动填充…", "Pick a scanned REST/MCP write endpoint to auto-fill…")}
                  </option>
                  {candidates.map((c) => (
                    <option key={c.asset_id} value={c.asset_id}>
                      [{c.data_source_name}] {c.binding_spec.path || c.binding_spec.tool_name} ·{" "}
                      {c.suggested_display_name}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <h2>{tr("1. 基本信息与目标接口", "1. Basic Info & Target Endpoint")}</h2>
            <label>
              {tr("业务名称", "Display Name")}
              <input
                name="label"
                required
                value={formDraft.label}
                onChange={(e) => setFormDraft((p) => ({ ...p, label: e.target.value }))}
                placeholder={tr("例如：服务限流 / 发起赔付", "e.g. Throttle Service / Issue Payout")}
              />
            </label>
            <label>
              {tr("动作标识", "Action Identifier")}
              <input
                name="name"
                required
                readOnly={!!edit}
                value={formDraft.name}
                onChange={(e) => setFormDraft((p) => ({ ...p, name: e.target.value }))}
                pattern="[A-Za-z_][A-Za-z0-9_]*"
                placeholder="limit_app_traffic"
              />
            </label>
            <label>
              {tr("目标系统", "Target System")}
              <select
                name="data_source_id"
                required
                value={formDraft.data_source_id}
                onChange={(e) => setFormDraft((p) => ({ ...p, data_source_id: e.target.value }))}
              >
                <option value="">
                  {tr("选择 REST、OData 或 MCP 来源", "Select a REST, OData, or MCP source")}
                </option>
                {writeSources.map((s) => (
                  <option value={s.id} key={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {tr("接口路径或 MCP 工具名", "POST Path or MCP Tool Name")}
              <input
                name="path"
                required
                value={formDraft.path}
                onChange={(e) => setFormDraft((p) => ({ ...p, path: e.target.value }))}
                placeholder="/traffic/throttle"
              />
            </label>
            <label className="wide">
              {tr("执行说明", "Execution Impact")}
              <input
                name="description"
                required
                value={formDraft.description}
                onChange={(e) => setFormDraft((p) => ({ ...p, description: e.target.value }))}
                placeholder={tr(
                  "说明该写操作对业务系统的影响范围",
                  "Describe what this write action changes in the target system",
                )}
              />
            </label>

            {!recipe && (
              <label className="wide">
                {tr("必填参数（逗号分隔，可自动从接口填充）", "Required Parameters (comma-separated)")}
                <input
                  name="fields"
                  value={formDraft.fields}
                  onChange={(e) => setFormDraft((p) => ({ ...p, fields: e.target.value }))}
                  placeholder="app_name, qps_limit"
                />
              </label>
            )}

            <h2>{tr("2. 审批角色", "2. Approval Policy")}</h2>
            <label>
              {tr("申请与执行岗位", "Requester Role")}
              <select value={submit} onChange={(e) => setSubmit(e.target.value)}>
                {Object.entries(ROLES_MAP)
                  .filter(([r]) => recipe || r !== "consumer")
                  .map(([r, [zh, en]]) => (
                    <option key={r} value={r}>
                      {tr(zh, en)}
                    </option>
                  ))}
              </select>
            </label>
            <label>
              {tr("审批岗位", "Approver Role")}
              <select value={review} onChange={(e) => setReview(e.target.value)}>
                <option value="steward">{tr("业务审批", "Business Steward")}</option>
                <option value="admin">{tr("管理员", "Administrator")}</option>
              </select>
            </label>

            {/* Collapsed Advanced Guardrails, Recipe Bindings, Receipt Reconciliation */}
            <details className="wide action-v2-advanced" open={Boolean(edit?.policy.recipe)}>
              <summary>
                {tr(
                  "高级配置（可选）：计算方案联动、风控护栏、分级审批与回执对账",
                  "Advanced (optional): Recipe binding, custom guardrails, tiered approval & receipt lookup",
                )}
              </summary>
              <div className="action-v2-advanced-grid">
                <label className="wide">
                  {tr("绑定计算方案（仅批量金额/决策类动作需要）", "Bind Execution Recipe (batch/payout actions only)")}
                  <select
                    name="recipe"
                    value={recipe}
                    onChange={(e) => {
                      setRecipe(e.target.value);
                      setRules([]);
                      if (!e.target.value && submit === "consumer") setSubmit("steward");
                    }}
                  >
                    <option value="">
                      {tr("不绑定（独立运维/业务动作）", "None (standalone action)")}
                    </option>
                    {recipes.map((r) => (
                      <option value={r.name} key={r.id}>
                        {r.question_patterns[0] || r.name} · {r.name}
                      </option>
                    ))}
                  </select>
                </label>

                {recipe && (
                  <>
                    {Object.entries(OUTPUTS_MAP).map(([k, [zh, en]]) => (
                      <label key={k}>
                        {tr(zh, en)}
                        <input name={k} defaultValue={fieldMapping(k)} />
                      </label>
                    ))}
                    <label className="wide">
                      <span>
                        <input
                          type="checkbox"
                          name="once"
                          defaultChecked={edit?.policy.once_per_object ?? true}
                        />{" "}
                        {tr(
                          "每个对象只允许执行一次，跨批次检查重复编号",
                          "Execute at most once per object (deduplicate IDs across batches)",
                        )}
                      </span>
                    </label>
                    {rules.map((rule, i) => (
                      <fieldset className="wide" key={i}>
                        <legend>{tr(`护栏条件 ${i + 1}`, `Guardrail ${i + 1}`)}</legend>
                        <label>
                          {tr("范围", "Scope")}
                          <select
                            value={rule.scope}
                            onChange={(e) =>
                              updateRule(i, {
                                scope: e.target.value,
                                field:
                                  e.target.value === "summary"
                                    ? "amount"
                                    : String(plan?.steps.at(-1)?.field || ""),
                              })
                            }
                          >
                            <option value="summary">{tr("整份结果", "Batch summary")}</option>
                            <option value="each">{tr("每条明细", "Each item")}</option>
                          </select>
                        </label>
                        <label>
                          {tr("字段", "Field")}
                          {rule.scope === "summary" ? (
                            <select
                              value={rule.field}
                              onChange={(e) => updateRule(i, { field: e.target.value })}
                            >
                              <option value="amount">{tr("金额", "Amount")}</option>
                              <option value="count">{tr("数量", "Count")}</option>
                            </select>
                          ) : (
                            <input
                              required
                              value={rule.field}
                              onChange={(e) => updateRule(i, { field: e.target.value })}
                            />
                          )}
                        </label>
                        <label>
                          {tr("比较方式", "Operator")}
                          <select
                            value={rule.op}
                            onChange={(e) => updateRule(i, { op: e.target.value })}
                          >
                            {Object.entries(OPS_MAP).map(([v, [zh, en]]) => (
                              <option key={v} value={v}>
                                {tr(zh, en)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          {tr("阈值", "Value")}
                          <input
                            required
                            value={String(rule.value)}
                            onChange={(e) => updateRule(i, { value: e.target.value })}
                          />
                        </label>
                        <label>
                          {tr("业务说明", "Rationale")}
                          <input
                            required
                            value={rule.label}
                            onChange={(e) => updateRule(i, { label: e.target.value })}
                          />
                        </label>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setRules(rules.filter((_, j) => j !== i))}
                        >
                          {tr("移除", "Remove")}
                        </button>
                      </fieldset>
                    ))}
                    <div className="wide">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          setRules([
                            ...rules,
                            { label: "", scope: "summary", field: "amount", op: "lte", value: "" },
                          ])
                        }
                      >
                        {tr("+ 添加护栏条件", "+ Add Guardrail Condition")}
                      </button>
                    </div>
                  </>
                )}

                <label>
                  {tr("回执编号字段（可选）", "Receipt ID Field (optional)")}
                  <input
                    name="receipt"
                    value={formDraft.receipt}
                    onChange={(e) => setFormDraft((p) => ({ ...p, receipt: e.target.value }))}
                    placeholder="receipt_id"
                  />
                </label>
                <label>
                  {tr("回执对账路径（可选）", "Receipt Lookup Path (optional)")}
                  <input
                    name="lookup"
                    value={formDraft.lookup}
                    onChange={(e) => setFormDraft((p) => ({ ...p, lookup: e.target.value }))}
                    placeholder="/receipts/{request_id}"
                  />
                </label>
                <label>
                  {tr("有效期（分钟）", "Validity Window (minutes)")}
                  <input
                    type="number"
                    name="ttl"
                    min={1}
                    max={1440}
                    defaultValue={edit?.policy.ttl_minutes || 30}
                    required
                  />
                </label>
                {admin && personSelect("applicant", submit, edit?.policy.submit_grants)}
                {admin && personSelect("reviewer", review, edit?.policy.review_grants)}
                {admin && recipe && (
                  <>
                    <label>
                      {tr("自动审批上限（含）", "Auto-Approve Up To")}
                      <input
                        type="number"
                        name="autoLimit"
                        min="0"
                        step="any"
                        defaultValue={edit?.policy.auto_approve_up_to ?? ""}
                      />
                    </label>
                    <label>
                      {tr("超过此金额需复审", "Second Review Above")}
                      <input
                        type="number"
                        name="secondLimit"
                        min="0"
                        step="any"
                        defaultValue={edit?.policy.second_review_above ?? ""}
                      />
                    </label>
                    {personSelect("second", review, edit?.policy.second_review_grants)}
                  </>
                )}
              </div>
            </details>

            <div className="wide action-buttons">
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {tr("提交变更评审", "Submit for Review")}
              </button>
              <button type="button" className="btn" onClick={() => setEdit(undefined)}>
                {tr("取消", "Cancel")}
              </button>
            </div>
          </form>
        )}
      </div>
    </main>
  );
}

export function ActionReview({
  payload,
  sources,
}: {
  payload: Record<string, unknown>;
  sources: DataSource[];
}) {
  const { tr } = useI18n();
  const sep = tr("、", ", ");
  const def = payload as unknown as Definition;
  const policy = def.policy;
  if (!policy) return null;
  const scope = (allowed?: string[], ids?: string[]) =>
    (allowed || []).map((r) => mapLabel(ROLES_MAP, r, tr)).join(sep) +
    (ids?.length
      ? tr(" · 限定凭据 ", " · Restricted credentials: ") + ids.join(sep)
      : tr(" · 该岗位全部用户", " · All users in role"));
  return (
    <div className="desk-decision">
      <strong>
        {def.display_name} · {policy.recipe || tr("独立动作", "Standalone Action")}
      </strong>
      <p>{def.description}</p>
      <p>
        {tr("目标系统", "Target System")}
        {"　"}
        {sources.find((s) => s.id === def.data_source_id)?.name || tr("未绑定", "Unbound")} ·{" "}
        {def.binding_spec.path || def.binding_spec.tool_name}
      </p>
      <p>
        {tr("申请与执行", "Request & Execute")}
        {"　"}
        {scope(policy.submit_roles, policy.submit_grants)}
      </p>
      <p>
        {tr("审批", "Approval")}
        {"　"}
        {scope(policy.review_roles, policy.review_grants)}
      </p>
      <p>
        {tr(`有效期 ${policy.ttl_minutes} 分钟`, `Valid ${policy.ttl_minutes} min`)} ·{" "}
        {policy.once_per_object
          ? tr("每个对象限执行一次", "Once per object")
          : tr("允许重复申请同一对象", "Allows repeat requests per object")}
      </p>
      <Risk policy={policy} />
      {policy.conditions?.map((rule, i) => (
        <p key={i}>
          {rule.label}
          {tr("（", " (")}
          {rule.scope === "each" ? tr("逐条", "per item") : tr("合计", "total")} · {rule.field}{" "}
          {mapLabel(OPS_MAP, rule.op, tr)} {String(rule.value)}
          {tr("）", ")")}
        </p>
      ))}
      {policy.bindings &&
        Object.entries(policy.bindings).map(([name, key]) => (
          <p key={name}>
            {mapLabel(OUTPUTS_MAP, key, tr)} → {name}
          </p>
        ))}
    </div>
  );
}

function Risk({ policy: p }: { policy: Policy }) {
  const { tr } = useI18n();
  const sep = tr("、", ", ");
  return (
    <>
      {p.auto_approve_up_to != null && (
        <span className="tag">
          {tr(
            `≤ ${p.auto_approve_up_to} 自动批准`,
            `Auto-approve <= ${p.auto_approve_up_to}`,
          )}
        </span>
      )}
      {p.second_review_above != null && (
        <span className="tag tag-warning">
          {tr(
            `> ${p.second_review_above} 需双人复审${p.second_review_grants?.length ? ` (${p.second_review_grants.join(sep)})` : ""}`,
            `2-step review > ${p.second_review_above}`,
          )}
        </span>
      )}
    </>
  );
}
