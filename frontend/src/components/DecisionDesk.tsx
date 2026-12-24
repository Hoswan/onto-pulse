import { MiningPanel } from "./MiningPanel";
import { ActionReview } from "./ActionDefinitions";
import { DecisionAction, type Offer } from "./ActionInbox";
import { useEffect, useState } from "react";
import { ArrowRight, Check, History, Search, ShieldCheck } from "lucide-react";
import { ResultTable } from "./ResultTable";
import { askText, approve } from "./dialog";
import { workspace, api, type Trial } from "../api";
import { type Lang, useI18n } from "../i18n";
import type {
  AgentTaskInfo,
  AgentRuntimeInfo,
  ChangesetDetail,
  ChangesetSummary,
  DataSource,
  EvalRun,
  OntologyInfo, OntologyViewInfo,
} from "../types";
import "./desk.css";

interface Props {
  role: string;
  mining: boolean;
  openMining: () => void;
  openSources: () => void;
  openEvaluation: () => void;
  openGraph?: () => void;
  showMetric: (name:string)=>void;
  investigate?:()=>void;
  lens:string;
  views:OntologyViewInfo[];
  changeLens:(s:string)=>void;
  ns: string;
  sources: DataSource[];
  changes: ChangesetSummary[];
  runs: EvalRun[];
  ontologies: OntologyInfo[];
  busy: boolean;
  demo: () => Promise<void>;
  refresh: () => Promise<void>;
  add: () => void;
  review: (id: string) => Promise<void>;
  settings: () => void;
  inbox: () => void;
  prefillQuestion?: string;
  onConsumePrefill?: () => void;
}
type Answer = {
  actions?: Offer[];
  evidence?: {
    id: unknown;
    checks: { total?: string; measure?: string; minimum?: number; source: string }[];
  }[];
  has_more?: boolean;
  unit?: string;
  scope?: Record<string, unknown>;
  choices?: string[];
  details?: Record<string, unknown>[];
  citations?: { ref?: string; summary?: string }[];
  watermarks?: { source: string; as_of?: string; read_at: string }[];
  answer: string;
  tier: string;
  incomplete?: boolean;
  data?: Record<string, unknown>[];
  ontology_version?: number;
  metric_name?: string;
  recipe?: { summary?: string };
  steps_executed?: {
    step: string;
    key?: string;
    right?: string;
    right_key?: string;
    input?: string;
    kind?: string;
    class_name?: string;
    row_count: number;
    started_at?: string;
  }[];
};
const STEP_TITLES: Record<string, [string, string]> = {
  left_join: ["拼接关联字段", "Join Related Fields"],
  group_by: ["多维分组", "Group By Dimensions"],
  period_change: ["计算期间变化", "Period-over-Period Change"],
  ratio: ["计算比率", "Compute Ratio"],
  group_sum: ["分组累计并核对门槛", "Group Sum & Threshold Check"],
  semi_join: ["保留匹配记录", "Keep Matching Records"],
  anti_join: ["排除匹配记录", "Exclude Matching Records"],
  summarize: ["按编号汇总", "Summarize by ID"],
};
const plain = (value: unknown) => String(value ?? "").replace(/[*`]/g, "");
const value = (number: number | null | undefined, lang: Lang) =>
  number == null
    ? "—"
    : Number(number).toLocaleString(lang === "en" ? "en-US" : "zh-CN", { maximumFractionDigits: 20 });

function evidenceFor(answer: Answer, row: Record<string, unknown>, tr: (zh: string, en: string) => string) {
  const steps = answer.steps_executed || [];
  const stepMap = new Map(steps.map((step) => [step.step, step]));
  const source = (id: string): string => {
    const entry = stepMap.get(id);
    return entry?.class_name || (entry?.input ? source(entry.input) : id);
  };
  const rowId = steps.at(-1)?.key;
  const refs = (answer.evidence?.find((f) => rowId && f.id === row[rowId])?.checks || [])
    .filter((c) => c.total != null)
    .map(
      (c) =>
        c.source +
        " · " +
        c.measure +
        tr(" 累计 ", " total ") +
        c.total +
        (c.minimum != null ? tr("，最低要求 ", ", min required ") + c.minimum : ""),
    );
  let node = steps.at(-1);
  while (node) {
    if (
      ["semi_join", "anti_join", "left_join"].includes(node.kind || "") &&
      node.right &&
      node.key &&
      row[node.key] != null
    ) {
      const via = stepMap.get(node.right);
      const action =
        node.kind === "anti_join"
          ? tr("未命中排除项", "Not in exclusion set")
          : node.kind === "left_join"
            ? tr("左连接", "Left join")
            : tr("匹配", "Matched");
      refs.push(
        `${action} · ${source(node.right)}.${node.right_key} = ${row[node.key]}${via?.kind === "group_sum" ? tr("（汇总后）", " (aggregated)") : ""}`,
      );
    }
    if (node.class_name) refs.push(tr("来源对象 · ", "Source object · ") + node.class_name);
    node = !node.class_name && node.input ? stepMap.get(node.input) : undefined;
  }
  return refs.reverse();
}
function alternatives(
  i: ChangesetDetail["items"][number],
  tr: (zh: string, en: string) => string,
  detail?: ChangesetDetail,
) {
  const refs = (i.payload_json.involved_refs || []) as {
    ref?: string;
    kind?: string;
    value?: string;
    code?: string;
  }[];
  const code = refs.find((ref) => ref.kind === "code_enum" && ref.code);
  const doc = refs.find((ref) => ref.kind === "doc_table");
  if (code && doc)
    return [
      ["policy", tr("按文档 · ", "Use doc · ") + doc.value],
      ["model", tr("按代码 · ", "Use code · ") + code.value],
    ];
  if (
    detail?.items.some(
      (m) =>
        m.payload_json.alternatives &&
        m.payload_json.policy_ref &&
        refs.some((r) => r.ref === m.payload_json.policy_ref),
    )
  )
    return [
      ["policy", tr("按文档口径试算", "Simulate with Doc Spec")],
      ["model", tr("按原始报表试算", "Simulate with Raw Report")],
    ];
  return [["", tr("认可建议口径", "Accept Recommended Spec")]];
}
const amount = (v: unknown) => {
  const [integer, ...fraction] = String(v ?? "—").split(".");
  return [integer.replace(/\B(?=(\d{3})+(?!\d))/g, ","), ...fraction].join(".");
};
export function DecisionDesk({
  role,
  mining,
  openMining,
  openSources,
  openEvaluation,
  openGraph,showMetric,investigate,lens,views,changeLens,
  ns,
  sources,
  changes,
  runs,
  ontologies,
  busy,
  demo,
  refresh,
  add,
  review,
  settings,
  inbox,
  prefillQuestion,
  onConsumePrefill,
}: Props) {
  const { tr, lang } = useI18n();
  const locale = lang === "en" ? "en-US" : "zh-CN";
  const formatUnit = (u?: string) => (u === "CNY" ? tr("元", "CNY") : u || "");
  const reader = role === "consumer";
  const canApprove = role === "admin" || role === "steward";
  const builder = role === "admin" || role === "data_engineer";
  const [agents, setAgents] = useState<AgentRuntimeInfo[]>([]);
  const online = agents.find((a) => a.status === "online");
  const [question, setQuestion] = useState("");
  const [recentQueries, setRecentQueries] = useState<string[]>([]);
  const [answered, setAnswered] = useState("");
  const [answer, setAnswer] = useState<Answer>();
  const [labels, setLabels] = useState<Record<string, { title: string; unit: string }>>({});
  const [choices, setChoices] = useState<string[]>([]);
  const [trial, setTrial] = useState<Trial>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);

  useEffect(() => {
    if (!ns) return;
    try {
      const raw = localStorage.getItem(`ontopulse.recent.${ns}`);
      setRecentQueries(raw ? (JSON.parse(raw) as string[]).slice(0, 6) : []);
    } catch {
      setRecentQueries([]);
    }
  }, [ns]);

  useEffect(() => {
    if (prefillQuestion && !mining) {
      setQuestion(prefillQuestion);
      setAnswer(undefined);
      onConsumePrefill?.();
    }
  }, [prefillQuestion, mining, onConsumePrefill]);

  useEffect(() => {
    setNotice("");
    setError("");
  }, [mining]);
  const [detail, setDetail] = useState<ChangesetDetail>();
  const [task, setTask] = useState<AgentTaskInfo>();
  const [selected, setSelected] = useState("");
  const [history, setHistory] = useState<{ version: number; title: string }[]>([]);
  const [selectedDomain, setSelectedDomain] = useState("");
  const domains = ontologies.filter((o) => o.kind !== "builtin" && o.status === "published");
  const live = domains.find((o) => o.slug === selectedDomain) ||
    domains.find((o) => o.id === changes[0]?.ontology_id) || domains[0];
  const candidate = ontologies.find((o) => o.kind === "induced" && o.slug !== "manual");
  const domain = live?.slug || candidate?.slug || "enterprise-domain";
  const pending = changes.filter((c) => !live || !c.ontology_id || c.ontology_id === live.id ||
    !domains.some((o) => o.id === c.ontology_id));
  const change = pending.find((c) => c.id === selected) || pending[0];
  const id = change?.id;
  const running = !!task && ["queued", "claimed", "running"].includes(task.status);
  const run = runs.find((r) => !r.is_preview && r.total_scenarios > 0);
  const ready = sources.filter((s) => s.sync_status === "ready").length;
  const blocked = working || busy;
  const ids = answer?.data?.[0]?.ids;
  const label = answer?.metric_name ? labels[answer.metric_name] : undefined;
  const scalar =
    answer?.metric_name && answer.data?.length === 1 && Object.keys(answer.data[0]).length === 1
      ? Object.values(answer.data[0])[0]
      : undefined;
  const numbers =
    answer?.data?.length === 1
      ? Object.entries(answer.data[0]).filter(
          ([, v]) => typeof v === "number" || (typeof v === "string" && /^-?\d+\.\d+$/.test(v)),
        )
      : [];

  async function act(fn: () => Promise<void>) {
    setWorking(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr("操作未完成，请重试", "Action did not complete. Please retry."));
    } finally {
      setWorking(false);
    }
  }
  useEffect(() => {
    let alive = true;
    const metricPrefix = lang === "en" ? "Query metric " : "查询指标 ";
    if (ns && (reader||lens)) {
      workspace<{ metrics: { name: string; synonyms?:string[]; unit?:string }[] }>(ns, "schema/discover"+(lens?"?"+(lens.startsWith("domain:")?"domain="+encodeURIComponent(lens.slice(7)):"view="+encodeURIComponent(lens)):""))
        .then((data) => {
          if (alive) {
            setChoices(data.metrics.slice(0, 6).map((m) => metricPrefix + m.name));
            setLabels(Object.fromEntries(data.metrics.map(m=>[m.name,{title:m.synonyms?.[0]||m.name,unit:m.unit||""}])));
          }
        })
        .catch(() => {});
    }
    if (ns && !reader && !lens)
      Promise.all([
        api.listExperiences(ns),
        api.listMetrics(ns),
        live ? api.versions(ns, domain) : Promise.resolve([]),
      ])
        .then(([plans, metrics, versions]) => {
          if (!alive) return;
          const names = Object.fromEntries(
            metrics.map((metric) => {
              const aliases = Array.isArray(metric.synonyms) ? metric.synonyms : [];
              const title = aliases.find(
                (a) => typeof a === "string" && /[一-龥]/.test(a) && !a.startsWith("指标口径"),
              );
              return [
                String(metric.name),
                {
                  title: title || String(metric.name),
                  unit: plain(metric.unit),
                },
              ];
            }),
          );
          setLabels(names);
          setChoices(
            [
              ...plans
                .filter((p) => p.trust_status === "verified" && (!live || p.ontology_id === live.id))
                .map((p) => [...p.question_patterns].sort((a, b) => a.length - b.length)[0])
                .filter(Boolean),
              ...metrics.filter((m) => !live || m.ontology_id === live.id).map((m) => metricPrefix + m.name),
            ].slice(0, 4),
          );
          setHistory(versions);
        })
        .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [ns, live, domain, reader, lang,lens]);
  useEffect(() => {
    let alive = true;
    setTrial(undefined);
    setDetail(undefined);
    if (id)
      api
        .getChangesetDetail(ns, id)
        .then((d) => alive && setDetail(d))
        .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [id, ns]);
  useEffect(() => {
    if (reader || !ns || !builder) return;
    let alive = true;
    let fallback: number | undefined;
    const update = (runtimes: AgentRuntimeInfo[], tasks: AgentTaskInfo[]) => {
      if (!alive) return;
      setAgents(runtimes);
      const next = tasks.find((t) => t.id === task?.id);
      if (next && task) {
        setTask(next);
        if (next.status === "completed" && task.status !== "completed") {
          setSelected(next.result_changeset_id || "");
          void refresh();
        }
      }
    };
    const events = new EventSource(`/api/v1/namespaces/${ns}/tasks/events`);
    events.onmessage = (e) => {
      const data = JSON.parse(e.data);
      update(data.runtimes, data.tasks);
    };
    events.onopen = () => {
      window.clearInterval(fallback);
      fallback = undefined;
    };
    events.onerror = () => {
      if (!alive || fallback !== undefined) return;
      const poll = () =>
        Promise.all([api.listRuntimes(ns), api.listAgentTasks(ns)])
          .then(([r, t]) => update(r, t))
          .catch(() => setAgents([]));
      void poll();
      fallback = window.setInterval(poll, 5000);
    };
    return () => {
      alive = false;
      events.close();
      window.clearInterval(fallback);
    };
  }, [reader, builder, ns, task?.id, task?.status]);
  const ask = (q: string) =>
    act(async () => {
      setQuestion(q);
      setAnswer(undefined);
      setAnswered(q);
      if (q.trim() && ns) {
        setRecentQueries((prev) => {
          const next = [q.trim(), ...prev.filter((x) => x !== q.trim())].slice(0, 6);
          try {
            localStorage.setItem(`ontopulse.recent.${ns}`, JSON.stringify(next));
          } catch {
            /* ignore storage quota errors */
          }
          return next;
        });
      }
      setAnswer((await api.askRetrieve(ns, q, live?.slug)) as unknown as Answer);
    });
  async function delegate(diagnose: boolean) {
    const agents = (await api.listRuntimes(ns)).filter((r) => r.status === "online");
    const agent = agents.find((r) => r.provider === "codex") || agents[0];
    if (!agent) {
      setError(
        role === "admin"
          ? tr(
              "当前没有可用的本地助手。请在平台设置中查看启动步骤。",
              "No local assistant is currently available. Check Platform Settings for startup instructions.",
            )
          : tr(
              "当前没有可用的本地助手。请联系管理员启动已授权的运行端。",
              "No local assistant is currently available. Contact your administrator to start an authorized runtime.",
            ),
      );
      return;
    }
    const prompt = diagnose
      ? tr(
          `评测候选版本 ${id}，使用 --changeset-id ${id}，诊断未通过的检查，提交修复方案。`,
          `Evaluate candidate changeset ${id} with --changeset-id ${id}, diagnose failing checks, and submit a fix proposal.`,
        )
      : tr(
          `根据现有证据，提交可复算的只读方案，保留完整原始问题。${question.trim()}`,
          `Propose a reproducible read-only recipe from existing evidence preserving the original question: ${question.trim()}`,
        );
    setTask(
      await api.createAgentTask(ns, {
        runtime_id: agent.id,
        task_type: diagnose ? "eval_diagnose" : "mine_ontology",
        title: diagnose ? tr("诊断候选版本", "Diagnose Candidate Changeset") : question.trim().slice(0, 100),
        prompt: tr(`目标 ontology_slug 为 ${domain}。${prompt}`, `Target ontology_slug: ${domain}. ${prompt}`),
      }),
    );
  }
  function startMining(sourceIds: string[], runtimeId: string, goal: string) {
    return act(async () => {
      if (runtimeId) {
        const names = sources.filter((s) => sourceIds.includes(s.id)).map((s) => s.name);
        const result = await api.createAgentTask(ns, {
          runtime_id: runtimeId,
          task_type: "mine_ontology",
          title: goal.slice(0, 100) || tr("Agent 完整本体挖掘 (L1+L2)", "Full Agent Ontology Mining (L1+L2)"),
          prompt: tr(
            `目标 ontology_slug 为 ${domain}。仅分析所选来源 ${JSON.stringify(names)}。
请严格按 onto-mine Skill 执行 L1+L2 两阶段挖掘：
1) 先运行 \`ontopulse mine baseline --ontology-slug ${domain} --out baseline.json\` 获取 L1 确定性结构基线（保留有效表/列/主键/PII/外键关系/P0 漂移冲突）；
2) 深度阅读源码、业务文档与样本数据执行 L2 挖掘，补齐状态机与校验规则、治理指标、只读算子 (含 sample_params)、Concept Wiki 与完整 Playbook；
3) 合并为一份 proposal.json（标注 \`mining_mode: "agent_l1_l2"\`），经 \`--dry-run\` 预检后提交。
${goal}`,
            `Target ontology_slug: ${domain}. Scope to selected sources: ${JSON.stringify(names)}.
Follow the onto-mine Skill for unified L1+L2 mining:
1) Run \`ontopulse mine baseline --ontology-slug ${domain} --out baseline.json\` for the deterministic L1 structural baseline (preserve tables, columns, keys, PII, FKs, and P0 drift conflicts);
2) Inspect source code, docs, and live samples for L2 enrichment: state machines, validation rules, governed metrics, read-only query operators (with sample_params), Concept Wikis, and whole-doc Playbooks;
3) Merge into one proposal.json (with \`mining_mode: "agent_l1_l2"\`), validate via \`--dry-run\`, and submit.
${goal}`,
          ),
          context: { ontology_slug: domain, source_ids: sourceIds, mining_pipeline: "l1_l2" },
        });
        setTask(result);
        return;
      }
      const cs = await api.runMining(ns, domain, live?.name || candidate?.name, sourceIds);
      setSelected(cs.id);
      await refresh();
      setNotice(
        tr(
          "已生成快速结构预扫草案（仅 L1 · 无 Agent）。接入本地 Agent Runtime 可继续深挖状态机、规则、指标与算子。",
          "Structural pre-scan draft generated (L1 only · no Agent). Connect a local Agent Runtime to deep-mine state machines, rules, metrics, and operators.",
        ),
      );
    });
  }
  const decisions =
    detail?.items.filter(
      (i) =>
        i.decision_status === "pending" &&
        (i.entity_kind === "conflict" || i.triage_bucket === "p0_conflict"),
    ) || [];
  const trusted =
    answer &&
    !answer.incomplete &&
    !answer.has_more &&
    ["tier1_governed_metric", "tier2_recipe"].includes(answer.tier);
  const flowSteps = [
    tr("接入数据", "Connect Data"),
    tr("扫描结构", "Scan Schema"),
    tr("本体挖掘", "Mine Ontology"),
    tr("核对分歧", "Resolve Conflicts"),
    tr("试算发布", "Simulate & Publish"),
  ];
  return (
    <main className="desk" key={mining ? "mine" : "desk"}>
      <div className="desk-inner">
        {mining && <h1>{tr("本体挖掘", "Ontology Mining")}</h1>}
        {(live||reader)&&<div className="case-top"><div className="atlas-kicker">{tr("按已发布口径查询","Published definitions")}</div>
          <div className="case-actions" style={{margin:0}}>{!!views.length&&<select aria-label={tr("推荐问题的业务视图","View for suggested questions")} className="ns-select" style={{width:"auto"}} value={lens} onChange={e=>{changeLens(e.target.value);setAnswer(undefined);setChoices([])}}>
            <option value="">{tr("全部业务视图","All views")}</option>{lens.startsWith("domain:")&&<option value={lens}>{lens.slice(7)}</option>}{views.map(v=><option key={v.slug} value={v.slug}>{v.name}</option>)}</select>}
            <button className="task-link" onClick={openGraph}>{tr("查看本体图谱","Open graph")} →</button></div></div>}
        <div className="desk-line" style={live||reader?{display:domains.length>1?"flex":"none"}:undefined}>
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            {reader ? (
              <span className="desk-kicker">
                {tr("按当前账号的授权范围查询", "Querying within your account's authorized scope")}
              </span>
            ) : (
              <span className="desk-kicker">
                <span className={ready === sources.length && ready ? "dot-on" : "dot-off"} />
                {sources.length
                  ? tr(`${ready} / ${sources.length} 个来源已就绪`, `${ready} / ${sources.length} sources ready`)
                  : tr("尚未接入数据", "No sources connected")}
              </span>
            )}
            {builder && !live && sources.length > 0 && (
              <>
                <span style={{ color: "var(--ink-muted)", opacity: 0.45 }}>·</span>
                <span className="runtime-state" title={online?.display_name}>
                  {online
                    ? tr(
                        `${online.display_name || online.provider} 在线`,
                        `${online.display_name || online.provider} online`,
                      )
                    : agents.some((a) => a.status === "busy")
                      ? tr("助手正在处理任务", "Assistant busy")
                      : tr("本地助手离线", "Local assistant offline")}
                </span>
              </>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {domains.length > 1 && (
              <select
                className="ns-select"
                style={{ width: "auto", height: 30, fontSize: 12.5 }}
                disabled={blocked}
                aria-label={tr("业务域", "Business domain")}
                value={domain}
                onChange={(e) => {
                  setAnswer(undefined);
                  setQuestion("");
                  setSelectedDomain(e.target.value);
                  setTrial(undefined);
                }}
              >
                {domains.map((o) => (
                  <option key={o.id} value={o.slug}>
                    {o.name}
                  </option>
                ))}
              </select>
            )}
            {builder && !live && sources.length > 0 && (
              <button type="button" className="btn btn-sm" onClick={add} disabled={blocked}>
                {tr("添加数据源", "Add Source")}
              </button>
            )}
          </div>
        </div>
        {!reader && !live && (mining || !sources.length) && (
          <ol className="desk-flow" aria-label={tr("首次接入进度", "Onboarding progress")}>
            {flowSteps.map((name, i) => {
              const current = !sources.length ? 0 : !ready ? 1 : !change ? 2 : decisions.length ? 3 : 4;
              return (
                <li key={i} aria-current={i === current ? "step" : undefined}>
                  {i < current ? <Check size={14} /> : i + 1} {name}
                </li>
              );
            })}
          </ol>
        )}
        {!mining && (
          <h1>
            {sources.length || reader
              ? tr("业务查询", "Business Query")
              : tr("接入第一个数据源", "Connect Your First Data Source")}
          </h1>
        )}
        {!sources.length && !reader ? (
          <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginTop: 12 }}>
            {role === "admin" && (
              <div className="panel" style={{ padding: 16, display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 12 }}>
                <div>
                  <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>
                    {tr("体验制造集团", "Explore AdventureWorks")}
                  </div>
                  <p style={{ margin: 0, fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
                    {tr(
                      "从零件质量事件出发，核查受影响的经销商、订单和销售代表。示例使用独立空间。",
                      "Trace a quality incident from procurement to dealers and account owners in a separate workspace.",
                    )}
                  </p>
                </div>
                <button disabled={blocked} className="btn btn-primary" onClick={() => void demo()}>
                  {tr("加载制造集团示例", "Explore AdventureWorks")} <ArrowRight size={14} />
                </button>
              </div>
            )}
            {builder && (
              <div className="panel" style={{ padding: 16, display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 12 }}>
                <div>
                  <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>
                    {tr("接入自己的数据或文档", "Connect Your Own Data")}
                  </div>
                  <p style={{ margin: 0, fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
                    {tr(
                      "连接只读 PostgreSQL / MySQL / DuckDB / REST API，或直接拖入业务 Markdown/PDF 文档。",
                      "Connect read-only Postgres / MySQL / DuckDB / REST APIs, or upload Markdown/PDF docs.",
                    )}
                  </p>
                </div>
                <button className="btn" onClick={add} disabled={blocked}>
                  {ns ? tr("接入数据源", "Connect Data Source") : tr("创建工作空间", "Create Workspace")}
                </button>
              </div>
            )}
            {role === "admin" && (
              <div className="panel" style={{ padding: 16, display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 12 }}>
                <div>
                  <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>
                    {tr("连接本机 Coding Agent", "Connect Local Coding Agent")}
                  </div>
                  <p style={{ margin: 0, fontSize: 12.5, color: "var(--ink-secondary)", lineHeight: 1.5 }}>
                    {tr(
                      "挂载 Claude Code / Codex / Antigravity，深度挖掘状态机、业务规则、算子与场景手册。",
                      "Pair Claude Code / Codex / Antigravity to deep-mine state machines, rules, operators, and playbooks.",
                    )}
                  </p>
                </div>
                <button className="btn" onClick={settings} disabled={blocked}>
                  {tr("查看接入与配置", "Configure Runtime")}
                </button>
              </div>
            )}
            {!builder && role !== "admin" && (
              <div className="panel" style={{ padding: 16 }}>
                <p style={{ margin: 0, fontSize: 13, color: "var(--ink-secondary)" }}>
                  {tr("请联系数据工程师接入数据并发布本体。", "Ask a data engineer to connect sources and publish the ontology.")}
                </p>
              </div>
            )}
          </section>
        ) : mining ? (
          <MiningPanel
            key={domain + (id || "")}
            namespaceSlug={ns}
            domainSlug={domain}
            sources={sources}
            agents={agents}
            blocked={blocked || running}
            pending={!!change}
            openSources={openSources}
            settings={role === "admin" ? settings : undefined}
            start={startMining}
          />
        ) : (
          <>
            <form
              className="desk-search"
              onSubmit={(e) => {
                e.preventDefault();
                void ask(question.trim());
              }}
            >
              <Search size={19} />
              <input
                aria-label={tr("业务问题", "Business question")}
                disabled={blocked}
                maxLength={1200}
                value={question}
                onChange={(e) => {
                  setAnswer(undefined);
                  setQuestion(e.target.value);
                }}
                placeholder={tr(
                  "输入业务问题，例如哪些订单需要跟进？",
                  "Ask a business question, e.g. Which orders require follow-up?",
                )}
              />
              <button className="btn btn-primary" disabled={blocked || !question.trim()}>
                {tr("查看结果", "Run Query")}
              </button>
            </form>
            {!answer && (
              <div style={{ display: "grid", gap: 10 }}>
                {!!lens&&<p>{tr("按当前视图推荐问题，自由提问仍将检索已授权的业务范围。","Suggestions use this view. Free-text questions search your authorized workspace.")}</p>}
                {investigate&&<div className="case-note"><strong>{tr("零件异常可能影响哪些客户？","Which customers might be affected?")}</strong>
                  <p>{tr("从模拟事件 SIM-0524 追到经销商、销售代表与待核查销售额。","Follow SIM-0524 to dealers, sales reps and potential exposure.")}</p>
                  <button className="task-link" onClick={investigate}>{tr("追溯到经销商","Trace dealers")} →</button></div>}
                {choices.length > 0 && (
                  <div className="desk-choices">
                    {choices.map((q) => {
                      const metricKey = q.startsWith("查询指标 ")
                        ? q.slice(5)
                        : q.startsWith("Query metric ")
                        ? q.slice(13)
                        : null;
                      return (
                        <button key={q} title={q} disabled={blocked} onClick={() => void ask(q)}>
                          {metricKey
                            ? labels[metricKey]
                              ? tr(labels[metricKey].title + "是多少？", `What is ${labels[metricKey].title}?`)
                              : tr(`查询指标 ${metricKey}`, `Query metric ${metricKey}`)
                            : q}
                        </button>
                      );
                    })}
                  </div>
                )}
                {recentQueries.length > 0 && (
                  <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginTop: 4 }}>
                    <span style={{ fontSize: 12, color: "var(--ink-muted)", display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <History size={12} /> {tr("最近提问：", "Recent:")}
                    </span>
                    {recentQueries.map((rq) => (
                      <button
                        key={rq}
                        type="button"
                        className="chip-btn"
                        disabled={blocked}
                        onClick={() => void ask(rq)}
                      >
                        {rq.length > 32 ? `${rq.slice(0, 32)}…` : rq}
                      </button>
                    ))}
                  </div>
                )}
                {!reader && pending.length > 0 && (
                  <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4, fontSize: 12.5, color: "var(--ink-muted)" }}>
                    <span>
                      {tr(
                        `当前空间有 ${pending.length} 个待评审本体变更提案`,
                        `${pending.length} pending ontology changeset(s) awaiting review`,
                      )}
                    </span>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => (id && canApprove ? void review(id) : openMining())}
                    >
                      {tr("前往构建与评审 →", "Go to Build & Review →")}
                    </button>
                  </div>
                )}
              </div>
            )}
            {answer && (
              <section className="desk-answer" aria-live="polite">
                <div className="desk-kicker">
                  {answer.tier === "clarification"
                    ? tr("需要确认范围", "Scope Clarification Needed")
                    : answer.incomplete || answer.has_more
                      ? tr("数据不完整 · 暂停决策", "Incomplete Data · Decision Paused")
                      : trusted
                        ? tr("按已发布口径计算", "Computed from Published Spec")
                        : tr("仅供探索 · 还没有匹配的确定性口径", "Exploratory Only · No Governed Spec Matched")}
                </div>
                {trusted ? (
                  <h2 className="answer-amount">
                    {Array.isArray(ids) ? (
                      <>
                        {amount(answer.data?.[0].amount)} {formatUnit(answer.unit)}
                        <small>{tr(`共 ${ids.length} 项`, `${ids.length} items`)}</small>
                      </>
                    ) : scalar != null ? (
                      <>
                        {amount(scalar)} {formatUnit(label?.unit || answer.unit)}
                        <small>{label?.title || answer.metric_name}</small>
                      </>
                    ) : (
                      tr(`共 ${answer.data?.length ?? 0} 条记录`, `${answer.data?.length ?? 0} records`)
                    )}
                  </h2>
                ) : (
                  <p>{plain(answer.answer)}</p>
                )}
                {answer.choices?.map((c) => (
                  <button className="btn" key={c} onClick={() => setQuestion(c)}>
                    {c}
                  </button>
                ))}
                {answer.scope && (
                  <p>
                    {Object.entries(answer.scope)
                      .map(([k, v]) => (k === "lot" ? tr("批次", "Lot") : k) + " " + v)
                      .join(" · ")}
                  </p>
                )}
                {trusted && answer.recipe?.summary && <p>{plain(answer.recipe.summary)}</p>}
                {trusted &&
                  answer.actions?.map((offer) => (
                    <DecisionAction
                      key={offer.name}
                      ns={ns}
                      offer={offer}
                      summary={
                        amount(answer.data?.[0].amount) +
                        " " +
                        (answer.unit || "") +
                        " · " +
                        String(answer.data?.[0].count) +
                        tr(" 项", " items")
                      }
                      inbox={inbox}
                    />
                  ))}
                {trusted && scalar == null && !!answer.data?.length && (
                  <ResultTable
                    lineage={(row) => evidenceFor(answer, row, tr)}
                    rows={
                      answer.details?.length
                        ? answer.details
                        : Array.isArray(ids)
                          ? ids.map((id) => ({ id }))
                          : answer.data
                    }
                    evidence={answer.citations?.map((c) => [c.ref, c.summary].filter(Boolean).join(" · "))}
                  />
                )}
                {trusted&&answer.metric_name&&<div className="case-actions">
                  <button className="task-link" onClick={()=>showMetric(answer.metric_name!)}>{tr("在图谱中查看计算依据","View calculation in graph")} →</button>
                  {investigate&&answer.metric_name.startsWith("exposed_")&&<button className="task-link" onClick={investigate}>{tr("查看经销商与跟进人","Dealers and owners")} →</button>}
                </div>}
                {trusted && !!answer.citations?.length && (
                  <details>
                    <summary>{tr("查看依据与数据时间", "View Evidence & Data Timestamps")}</summary>
                    {answer.citations.map((c, i) => (
                      <p key={i}>
                        {c.ref?.startsWith("metric:")?<button className="task-link" onClick={()=>showMetric(c.ref!.slice(7))}>{labels[c.ref.slice(7)]?.title||c.ref.slice(7)}</button>:c.ref}　{plain(c.summary)}
                      </p>
                    ))}
                    {!answer.watermarks?.length&&<p>{tr("来源未提供数据时间","Source timestamp unavailable")}</p>}
                    {answer.watermarks?.map((m, i) => (
                      <p key={i}>
                        {m.source} ·{" "}
                        {m.as_of
                          ? tr("业务时间 ", "As of ") + new Date(m.as_of).toLocaleString(locale)
                          : tr("未提供业务时间", "No business timestamp")}{" "}
                        · {tr("读取于 ", "Read at ")}
                        {new Date(m.read_at).toLocaleString(locale)}
                      </p>
                    ))}
                  </details>
                )}
                <button
                  className="btn btn-ghost"
                  onClick={() =>
                    void act(async () => {
                      const note = await askText(
                        tr("哪一项结果需要复核？", "Which part of this result needs review?"),
                      );
                      if (note) {
                        await workspace(ns, "traces", {
                          question: answered,
                          tier_used: answer.tier,
                          feedback_signal: "correction",
                          correction_note: note,
                        });
                        setNotice(tr("反馈已提交。", "Feedback submitted."));
                      }
                    })
                  }
                >
                  {tr("反馈问题", "Report Issue")}
                </button>
                {!!answer.steps_executed?.length && (
                  <details>
                    <summary>
                      {tr(
                        `核对计算过程 · ${answer.steps_executed.length} 步`,
                        `Verify Computation · ${answer.steps_executed.length} steps`,
                      )}
                      {answer.ontology_version ? " · v" + answer.ontology_version : ""}
                    </summary>
                    {answer.steps_executed.map((s) => (
                      <div key={s.step} className="desk-line">
                        <span>
                          {s.class_name ||
                            (STEP_TITLES[s.kind || ""]
                              ? tr(STEP_TITLES[s.kind || ""][0], STEP_TITLES[s.kind || ""][1])
                              : s.step)}
                        </span>
                        {s.started_at && (
                          <time dateTime={s.started_at}>
                            {s.kind === "object_query"
                              ? tr("读取于", "Read at")
                              : tr("计算于", "Computed at")}{" "}
                            {new Date(s.started_at).toLocaleString(locale)}
                          </time>
                        )}
                        <span>{tr(`${s.row_count} 条`, `${s.row_count} rows`)}</span>
                      </div>
                    ))}
                  </details>
                )}
                {trusted && canApprove && numbers.length > 0 && (
                  <button
                    className="btn btn-ghost"
                    disabled={blocked}
                    onClick={() =>
                      void act(async () => {
                        if (
                          !(await approve(
                            tr(
                              "只适用于结果固定的测试数据。确认将本次数值和编号作为以后每次发布的验收标准？源数据变化也会触发拦截。",
                              "Only suitable for static test datasets. Save these exact values and IDs as a release acceptance gate? Any upstream data change will also trigger a block.",
                            ),
                          ))
                        )
                          return;
                        const assertions = [
                          ...numbers.map(([field, v]) => ({ type: "value_equals", field, value: v })),
                          ...(Array.isArray(ids) ? [{ type: "ids_equal", field: "ids", value: ids }] : []),
                        ];
                        await api.createEvalScenario(ns, {
                          name: tr("验收 · ", "Acceptance · ") + answered.slice(0, 60),
                          question: answered,
                          scope: { domain: live?.slug },
                          assertions,
                        });
                        setTrial(undefined);
                        setNotice(
                          tr(
                            "已加入发布检查。请在数据变化时复核基准。",
                            "Added to release checks. Re-verify baselines if source data changes.",
                          ),
                        );
                      })
                    }
                  >
                    {tr("保存为固定样本检查", "Save as Fixed Sample Check")}
                  </button>
                )}
              </section>
            )}
            {builder && (
              <div className="desk-line desk-tools">
                <button
                  hidden={!online && !answer?.incomplete && !!live}
                  disabled={blocked || !online || !question.trim()}
                  className="btn btn-ghost"
                  onClick={() => void act(() => delegate(false))}
                >
                  {tr("请本地助手建立计算方案", "Ask Local Assistant to Build Recipe")}
                </button>
                {!live && (
                  <button disabled={blocked} className="btn btn-ghost" onClick={openMining}>
                    {tr("前往本体挖掘", "Go to Ontology Mining")} <ArrowRight size={14} />
                  </button>
                )}
              </div>
            )}
          </>
        )}
        {task && (
          <p role="status">
            {task.log_tail && <code className="logs">{task.log_tail}</code>}
            {task.runtime_name} ·{" "}
            {task.error_message ||
              task.result_summary ||
              (task.status === "cancelled"
                ? tr("已取消", "Cancelled")
                : tr("正在处理，完成后自动更新", "Processing — will update automatically when done"))}
            {["queued", "claimed", "running"].includes(task.status) && (
              <button
                className="btn btn-ghost"
                onClick={() => void act(async () => setTask(await api.cancelTask(ns, task.id)))}
              >
                {tr("取消任务", "Cancel Task")}
              </button>
            )}
          </p>
        )}
        {blocked && <p role="status">{tr("正在核对数据，请稍候…", "Verifying data, please wait…")}</p>}
        {error && (
          <div className="desk-warning" role="alert">
            {error}{" "}
            {role === "admin" && (error.includes("平台设置") || error.includes("Platform Settings")) && (
              <button className="btn" onClick={settings}>
                {tr("平台设置", "Platform Settings")}
              </button>
            )}
          </div>
        )}
        {notice && <p role="status">{notice}</p>}
        {mining && !reader && (!!id || !!live || (!builder && !!sources.length)) && (
          <div className="desk-columns">
            <section>
              <div className="desk-line">
                <h2>
                  {tr("待确认变更", "Pending Changes")} <small>{pending.length}</small>
                </h2>
                {id && canApprove && (
                  <button
                    className="btn btn-ghost"
                    disabled={blocked}
                    onClick={() => void act(() => review(id))}
                  >
                    {tr("查看全部证据", "Inspect All Evidence")}
                  </button>
                )}
              </div>
              {!change ? (
                <>
                  <p>{tr("当前没有待确认的变更。", "No pending changes to confirm.")}</p>
                  {live && openGraph && (
                    <button className="btn" onClick={openGraph}>
                      {tr("查看本体图谱", "View Ontology Graph")}
                    </button>
                  )}
                </>
              ) : (
                <>
                  {pending.length > 1 ? (
                    <select
                      aria-label={tr("待确认的方案", "Pending changeset")}
                      value={id}
                      disabled={blocked}
                      onChange={(e) => {
                        setSelected(e.target.value);
                        setError("");
                      }}
                    >
                      {pending.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.title}
                          {pending.some((other) => other.id !== c.id && other.title === c.title)
                            ? " · " + new Date(c.created_at).toLocaleString(locale)
                            : ""}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <h3>{change.title}</h3>
                  )}
                  {(() => {
                    const mode = String(change.summary_json?.mining_mode || "");
            if (change.summary_json?.sample === "adventure-works") return <span className="tag">{tr("结构扫描与预置业务规则","Schema scan and curated definitions")}</span>;
                    const isAgent =
                      mode === "agent_l1_l2" ||
                      mode === "agent_proposal" ||
                      change.origin === "external_agent";
                    const isL1Only =
                      mode === "structural_l1_only" ||
                      mode === "structural_l1_llm_polish" ||
                      (!isAgent && change.origin === "mining");
                    if (!isAgent && !isL1Only) return null;
                    const firstOnline = agents.find((a) => a.status === "online");
                    return (
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", margin: "6px 0" }}>
                        <span
                          className={`tag ${isAgent ? "tag-positive" : "tag-warning"}`}
                          style={{ fontSize: 11.5 }}
                        >
                          {isAgent
                            ? tr("Agent 完整挖掘 (L1+L2)", "Agent Mining (L1+L2)")
                            : tr("仅结构预扫 (L1 · 无 Agent)", "Structural Pre-Scan Only (L1 · No Agent)")}
                        </span>
                        {isL1Only && builder && firstOnline && (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={blocked}
                            onClick={() =>
                              void startMining(
                                sources.filter((s) => s.sync_status === "ready").map((s) => s.id),
                                firstOnline.id,
                                tr(
                                  "基于 L1 结构基线补齐状态机与业务校验规则、治理指标、只读算子与 Concept Wiki。",
                                  "Enrich the L1 structural baseline with state-machine & validation rules, governed metrics, read-only operators, and Concept Wikis.",
                                ),
                              )
                            }
                          >
                            {tr("交由 Agent 继续深挖 (L1+L2)", "Enrich with Agent (L1+L2)")} <ArrowRight size={13} />
                          </button>
                        )}
                        {isL1Only && role === "admin" && !firstOnline && (
                          <button type="button" className="btn btn-ghost btn-sm" onClick={settings}>
                            {tr("连接 Agent Runtime 启用深度挖掘", "Connect Agent Runtime for L2 Mining")}{" "}
                            <ArrowRight size={13} />
                          </button>
                        )}
                      </div>
                    );
                  })()}
                  <p>
                    {plain(change.summary_json.summary) ||
                      tr(
                        "先试算变更对业务结果的影响，线上数据保持原样。",
                        "Simulate impact on business results before publishing; production data stays untouched.",
                      )}
                  </p>
                  {detail?.items
                    .filter((i) => i.entity_kind === "action")
                    .map((i) => (
                      <ActionReview key={i.id} payload={i.payload_json} sources={sources} />
                    ))}
                  {decisions.length > 0 && (
                    <p>
                      {tr(`有 ${decisions.length} 项需要核对。`, `${decisions.length} items require review. `)}
                      {canApprove
                        ? tr("选择口径后将自动试算。", "Selecting a spec will trigger a trial simulation.")
                        : tr(
                            "请业务审批人确认口径并发布。",
                            "A business steward must confirm the definitions and publish.",
                          )}
                    </p>
                  )}
                  {decisions.map((i) => (
                    <div className="desk-decision" key={i.id}>
                      <strong>{plain(i.payload_json.title || i.payload_json.name)}</strong>
                      <p>{plain(i.payload_json.description || i.decision_dossier.rationale)}</p>
                      {i.decision_dossier.evidences?.slice(0, 2).map((e, k) => (
                        <p key={k}>{plain(e.summary)}</p>
                      ))}
                      {canApprove &&
                        alternatives(i, tr, detail).map(([choice, title]) => (
                          <button
                            className="btn"
                            key={title}
                            disabled={blocked}
                            onClick={() =>
                              void act(async () => {
                                setTrial(undefined);
                                await api.updateItemDecision(
                                  ns,
                                  id,
                                  i.id,
                                  "approved",
                                  title,
                                  choice || undefined,
                                );
                                setDetail(await api.getChangesetDetail(ns, id));
                                setTrial(await api.preview(ns, id));
                              })
                            }
                          >
                            <Check size={14} />
                            {title}
                          </button>
                        ))}
                      <button
                        hidden={!canApprove}
                        className="btn btn-ghost"
                        disabled={blocked}
                        onClick={() => void act(() => review(id))}
                      >
                        {tr("需要调整", "Needs Adjustment")}
                      </button>
                    </div>
                  ))}
                  {trial && (
                    <div className="desk-trial">
                      <strong>{tr("线上值与试算值", "Live vs. Simulated Values")}</strong>
                      {Object.entries(trial.after).map(([key, metric]) => (
                        <div key={key} className="desk-line">
                          <span>{metric.label || labels[key]?.title || key}</span>
                          <strong>
                            {value(trial.before[key]?.value, lang)} → {value(metric.value, lang)}{" "}
                            {formatUnit(metric.unit)}
                          </strong>
                          {metric.field &&
                            canApprove &&
                            typeof metric.value === "number" &&
                            !trial.business.some((b) => b.question === "查询指标 " + key) && (
                              <button
                                className="btn btn-ghost"
                                disabled={blocked}
                                onClick={() =>
                                  void act(async () => {
                                    const label = metric.label || key;
                                    const input = await askText(
                                      tr(
                                        `请从独立对账单中输入「${label}」的预期值（${metric.unit || "数值"}）。仅适用于固定样本，后续结果变化会阻止发布。`,
                                        `Enter the expected value for "${label}" (${metric.unit || "number"}) from an independent reconciliation report. Only for static datasets; future drift will block publishing.`,
                                      ),
                                    );
                                    if (input === null) return;
                                    const raw = input.trim();
                                    if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(raw))
                                      throw new Error(
                                        tr(
                                          "请填写对账单上的数字",
                                          "Please enter a valid number from the reconciliation report.",
                                        ),
                                      );
                                    const expected = Number(raw.replaceAll(",", ""));
                                    if (
                                      !Number.isFinite(expected) ||
                                      Math.abs(expected) > Number.MAX_SAFE_INTEGER
                                    )
                                      throw new Error(
                                        tr("数值超出可核对范围", "Value exceeds verifiable numeric range."),
                                      );
                                    await api.createEvalScenario(ns, {
                                      name: tr("固定样本 · ", "Fixed sample · ") + key,
                                      question: "查询指标 " + key,
                                      expected_tier: "tier1_governed_metric",
                                      assertions: [
                                        { type: "value_equals", field: metric.field, value: expected },
                                      ],
                                    });
                                    setTrial(undefined);
                                    setTrial(await api.preview(ns, id));
                                    setNotice(
                                      tr(
                                        "已加入对账检查并重新试算。可在“本体评测 → 评测场景”中管理固定样本。",
                                        'Added reconciliation check and re-ran simulation. Manage fixed samples under "Evaluation → Scenarios".',
                                      ),
                                    );
                                  })
                                }
                              >
                                {tr("添加对账值", "Add Reconciliation Value")}
                              </button>
                            )}
                        </div>
                      ))}
                      {trial.samples?.map((s) => (
                        <p key={s.name}>
                          {tr("试算结果 · ", "Simulation Result · ")}
                          {s.answer}
                        </p>
                      ))}
                      {trial.business?.map((b) => (
                        <p key={b.question}>
                          {b.passed ? tr("通过", "Passed") : tr("未通过", "Failed")} · {plain(b.question)}
                          <br />
                          {plain(b.answer)}
                        </p>
                      ))}
                      <p>
                        {trial.checks
                          ? tr(
                              `${trial.passed} / ${trial.checks} 项检查通过`,
                              `${trial.passed} / ${trial.checks} checks passed`,
                            )
                          : tr("尚未配置检查", "No checks configured")}
                        {trial.unresolved
                          ? tr(
                              ` · 还有 ${trial.unresolved} 项分歧`,
                              ` · ${trial.unresolved} unresolved conflicts`,
                            )
                          : ""}
                      </p>
                      {!trial.business?.length && (
                        <p className="desk-warning">
                          {tr(
                            "缺少精确的业务样本，当前检查无法证明金额或名单正确。",
                            "Missing exact business samples — current checks cannot prove exact amounts or record lists.",
                          )}
                        </p>
                      )}
                      {!!trial.failures.length && (
                        <div className="desk-warning">
                          {tr(
                            `保留线上版本。未通过的检查有 ${trial.failures.join("、")}`,
                            `Keeping live version. Failed checks: ${trial.failures.join(", ")}`,
                          )}{" "}
                          <button
                            className="btn"
                            disabled={!builder || !online}
                            onClick={() => void act(() => delegate(true))}
                          >
                            {tr("请助手诊断", "Ask Assistant to Diagnose")}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                  <div className="desk-actions">
                    <button
                      className="btn btn-secondary"
                      disabled={blocked || !detail}
                      onClick={() =>
                        void act(async () => {
                          setTrial(undefined);
                          setTrial(await api.preview(ns, id));
                        })
                      }
                    >
                      {trial ? tr("重新试算", "Re-run Simulation") : tr("试算影响", "Simulate Impact")}
                    </button>
                    <button
                      className="btn btn-primary"
                      hidden={!canApprove}
                      disabled={!canApprove || blocked || !trial?.ready}
                      onClick={() =>
                        void act(async () => {
                          if (
                            !(await approve(
                              tr(
                                `确认发布此方案中所有未拒绝的变更？${trial?.business?.length ? "" : "本次缺少业务样本检查。"}`,
                                `Publish all non-rejected changes in this proposal?${trial?.business?.length ? "" : " Note: no business sample checks are configured."}`,
                              ),
                            ))
                          )
                            return;
                          const published = await api.publishChangeset(ns, id, true, trial?.digest);
                          setTrial(undefined);
                          setAnswer(undefined);
                          await refresh();
                          setNotice(
                            tr(
                              `已发布 v${published.published_version}。可在本体图谱查看结果，或运行本体评测。`,
                              `Published v${published.published_version}. Inspect it in Ontology Graph or run Ontology Evaluation.`,
                            ),
                          );
                        })
                      }
                    >
                      {tr("确认发布", "Confirm & Publish")}
                    </button>
                  </div>
                </>
              )}
            </section>
            <aside>
              <h2>
                <ShieldCheck size={18} /> {tr("本体评测", "Ontology Evaluation")}
              </h2>
              {live && (
                <p>
                  {run
                    ? tr(
                        `最近通过 ${run.passed_scenarios} / ${run.total_scenarios} 项检查`,
                        `Latest: ${run.passed_scenarios} / ${run.total_scenarios} checks passed`,
                      )
                    : tr("还没有线上检查记录", "No live evaluation runs yet")}
                </p>
              )}
              {live && run && <p>{new Date(run.created_at).toLocaleString(locale)}</p>}
              {live ? (
                <button className="btn btn-secondary" disabled={blocked} onClick={openEvaluation}>
                  {tr("前往本体评测", "Open Evaluation")} <ArrowRight size={14} />
                </button>
              ) : (
                <p>
                  {tr(
                    "先试算并发布首个版本，再评测线上结果。",
                    "Simulate and publish your first version before running live evaluations.",
                  )}
                </p>
              )}
              {history.length > 0 && (
                <>
                  <h2 className="desk-history">
                    <History size={17} /> {tr("发布记录", "Release History")}
                  </h2>
                  {history.map((h) => (
                    <div className="desk-version" key={h.version}>
                      <strong>v{h.version}</strong> {h.title}
                      {h.version === live?.version ? (
                        <small>{tr("当前", "Current")}</small>
                      ) : (
                        <button
                          className="btn btn-ghost"
                          disabled={blocked}
                          hidden={!canApprove}
                          onClick={() =>
                            void act(async () => {
                              if (
                                !live ||
                                !(await approve(
                                  tr(
                                    `使用当前检查重新验证 v${h.version} 并恢复？将保留发布记录。`,
                                    `Re-validate v${h.version} with current checks and restore it? Release history will be preserved.`,
                                  ),
                                ))
                              )
                                return;
                              const out = await api.restore(ns, domain, h.version, live.version);
                              setAnswer(undefined);
                              setTrial(undefined);
                              await refresh();
                              setNotice(
                                tr(
                                  `已恢复并发布为 v${out.published_version}`,
                                  `Restored and published as v${out.published_version}`,
                                ),
                              );
                            })
                          }
                        >
                          {tr("恢复", "Restore")}
                        </button>
                      )}
                    </div>
                  ))}
                </>
              )}
            </aside>
          </div>
        )}
      </div>
    </main>
  );
}
