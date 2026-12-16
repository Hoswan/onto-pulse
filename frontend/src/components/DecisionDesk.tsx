import { RuntimePicker, useAgentFeed } from "./RuntimeAccess";
import { MiningPanel } from "./MiningPanel";
import { ActionReview } from "./ActionDefinitions";
import { DecisionAction, type Offer } from "./ActionInbox";
import { useEffect, useState } from "react";
import { ArrowRight, Check, History, Search, ShieldCheck } from "lucide-react";
import { ResultTable } from "./ResultTable";
import { askText, approve } from "./dialog";
import { workspace, api, type Trial } from "../api";
import type {
  AgentTaskInfo,
  ChangesetDetail,
  ChangesetSummary,
  DataSource,
  EvalRun,
  OntologyInfo,
} from "../types";
import "./desk.css";

interface Props {
  role: string;
  mining: boolean;
  openMining: () => void;
  openSources: () => void;
  openEvaluation: () => void;
  openGraph?: () => void;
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
const stepTitles: Record<string, string> = {
  left_join: "拼接关联字段",
  group_by: "多维分组",
  period_change: "计算期间变化",
  ratio: "计算比率",
  group_sum: "分组累计并核对门槛",
  semi_join: "保留匹配记录",
  anti_join: "排除匹配记录",
  summarize: "按编号汇总",
};
const plain = (value: unknown) => String(value ?? "").replace(/[*`]/g, "");
const value = (number: number | null | undefined) =>
  number == null ? "—" : Number(number).toLocaleString("zh-CN", { maximumFractionDigits: 20 });

function evidenceFor(answer: Answer, row: Record<string, unknown>) {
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
        " 累计 " +
        c.total +
        (c.minimum != null ? "，最低要求 " + c.minimum : ""),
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
        node.kind === "anti_join" ? "未命中排除项" : node.kind === "left_join" ? "左连接" : "匹配";
      refs.push(
        `${action} · ${source(node.right)}.${node.right_key} = ${row[node.key]}${via?.kind === "group_sum" ? "（汇总后）" : ""}`,
      );
    }
    if (node.class_name) refs.push("来源对象 · " + node.class_name);
    node = !node.class_name && node.input ? stepMap.get(node.input) : undefined;
  }
  return refs.reverse();
}
function alternatives(i: ChangesetDetail["items"][number], detail?: ChangesetDetail) {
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
      ["policy", "按文档 · " + doc.value],
      ["model", "按代码 · " + code.value],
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
      ["policy", "按文档口径试算"],
      ["model", "按原始报表试算"],
    ];
  return [["", "认可建议口径"]];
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
  openGraph,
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
}: Props) {
  const reader = role === "consumer";
  const canApprove = role === "admin" || role === "steward";
  const builder = role === "admin" || role === "data_engineer";
  const { agents, tasks } = useAgentFeed(ns, builder);
  const [agentId, setAgentId] = useState("");
  const availableAgents = agents.filter((a) => a.status === "online");
  const online = agentId ? availableAgents.find((a) => a.id === agentId) : availableAgents[0];
  const [question, setQuestion] = useState("");
  const [answered, setAnswered] = useState("");
  const [answer, setAnswer] = useState<Answer>();
  const [labels, setLabels] = useState<Record<string, { title: string; unit: string }>>({});
  const [choices, setChoices] = useState<string[]>([]);
  const [trial, setTrial] = useState<Trial>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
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
      setError(e instanceof Error ? e.message : "操作未完成，请重试");
    } finally {
      setWorking(false);
    }
  }
  useEffect(() => {
    let alive = true;
    if (ns && reader) {
      workspace<{ metrics: { name: string }[] }>(ns, "schema/discover")
        .then((data) => {
          if (alive) setChoices(data.metrics.slice(0, 4).map((m) => "查询指标 " + m.name));
        })
        .catch(() => {});
    }
    if (ns && !reader)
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
                  unit: metric.unit === "CNY" ? "元" : plain(metric.unit),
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
              ...metrics.filter((m) => !live || m.ontology_id === live.id).map((m) => "查询指标 " + m.name),
            ].slice(0, 4),
          );
          setHistory(versions);
        })
        .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [ns, live, domain, reader]);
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
    const next = tasks.find((t) => t.id === task?.id);
    if (!next || !task || task === next) return;
    setTask(next);
    if (next.status === "completed" && task.status !== "completed") {
      setSelected(next.result_changeset_id || "");
      void refresh();
    }
  }, [tasks, task?.id]);
  const ask = (q: string) =>
    act(async () => {
      setQuestion(q);
      setAnswer(undefined);
      setAnswered(q);
      setAnswer((await api.askRetrieve(ns, q, live?.slug)) as unknown as Answer);
    });
  async function delegate(diagnose: boolean) {
    const agents = (await api.listRuntimes(ns)).filter((r) => r.status === "online");
    const agent = agentId ? agents.find((r) => r.id === agentId) : agents.length === 1 ? agents[0] : undefined;
    if (!agent) {
      setError(
        agents.length ? "请先选择一个在线的 Agent。" : role === "admin"
          ? "当前没有可用的本地助手。请到 Agent 接入查看启动步骤。"
          : "当前没有可用的本地助手。请联系管理员启动已授权的运行端。",
      );
      return;
    }
    const prompt = diagnose
      ? `评测候选版本 ${id}，使用 --changeset-id ${id}，诊断未通过的检查，提交修复方案。`
      : `根据现有证据，提交可复算的只读方案，保留完整原始问题。${question.trim()}`;
    setTask(
      await api.createAgentTask(ns, {
        runtime_id: agent.id,
        task_type: diagnose ? "eval_diagnose" : "mine_ontology",
        title: diagnose ? "诊断候选版本" : question.trim().slice(0, 100),
        prompt: `目标 ontology_slug 为 ${domain}。${prompt}`,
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
          title: goal.slice(0, 100) || "本体挖掘",
          prompt: `目标 ontology_slug 为 ${domain}。仅分析所选来源 ${JSON.stringify(names)}。根据证据提出对象、关系和业务规则，标明分歧。
${goal}`,
          context: { ontology_slug: domain, source_ids: sourceIds },
        });
        setTask(result);
        return;
      }
      const cs = await api.runMining(ns, domain, live?.name || candidate?.name, sourceIds);
      setSelected(cs.id);
      await refresh();
      setNotice("已生成候选方案，请核对以下变更并试算。");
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
  return (
    <main className="desk" key={mining ? "mine" : "desk"}>
      <div className="desk-inner">
        {mining && <h1>本体挖掘</h1>}
        <div className="desk-line">
          {reader ? (
            <span className="desk-kicker">按当前账号的授权范围查询</span>
          ) : (
            <span className="desk-kicker">
              <span className={ready === sources.length && ready ? "dot-on" : "dot-off"} />
              {sources.length ? `${ready} / ${sources.length} 个来源已就绪` : "尚未接入数据"}
            </span>
          )}
          {!mining && builder && sources.length > 0 && (
            <span className="runtime-state" title={online?.display_name}>
              {availableAgents.length > 1 && !agentId
                ? `${availableAgents.length} 个本地助手在线`
                : online
                ? `${online.display_name || online.provider} 在线`
                : agents.some((a) => a.status === "busy")
                  ? "助手正在处理任务"
                  : "本地助手离线"}
            </span>
          )}
          {domains.length > 1 && (
            <select
              disabled={blocked}
              aria-label="业务域"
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
          {builder && sources.length > 0 && (
            <button className="btn btn-ghost" onClick={add} disabled={blocked}>
              接入数据
            </button>
          )}
        </div>
        {!reader && !live && (mining || !sources.length) && (
          <ol className="desk-flow" aria-label="首次接入进度">
            {["接入数据", "扫描结构", "本体挖掘", "核对分歧", "试算发布"].map((name, i) => {
              const current = !sources.length ? 0 : !ready ? 1 : !change ? 2 : decisions.length ? 3 : 4;
              return (
                <li key={name} aria-current={i === current ? "step" : undefined}>
                  {i < current ? <Check size={14} /> : i + 1} {name}
                </li>
              );
            })}
          </ol>
        )}
        {mining && builder && ns && (
          <RuntimePicker ns={ns} agents={agents} admin={role === "admin"} value={agentId}
            change={setAgentId} disabled={blocked || running} label="挖掘方式" />
        )}
        {!mining && <h1>{sources.length || reader ? "业务查询" : "接入第一个数据源"}</h1>}
        {!sources.length && !reader ? (
          <section className="desk-start">
            <p>{builder ? "接入数据源后，系统会扫描结构、挖掘本体，并把有分歧的地方交给你确认。" : "请联系数据工程师接入数据并生成候选方案。"}</p>
            {builder && <button className="btn btn-secondary" onClick={add} disabled={blocked}>
              {ns ? "接入数据源" : "创建工作空间"}
            </button>}
            {role === "admin" && (
              <button disabled={blocked} className="btn btn-primary" onClick={() => void demo()}>
                用订单示例体验 <ArrowRight size={15} />
              </button>
            )}
          </section>
        ) : mining ? (
          <MiningPanel
            key={domain + (id || "")}
            sources={sources}
            agents={agents}
            blocked={blocked || running}
            pending={!!change}
            openSources={openSources}
            agentId={agentId}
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
                aria-label="业务问题"
                disabled={blocked}
                maxLength={1200}
                value={question}
                onChange={(e) => {
                  setAnswer(undefined);
                  setQuestion(e.target.value);
                }}
                placeholder="输入业务问题，例如哪些订单需要跟进？"
              />
              <button className="btn btn-primary" disabled={blocked || !question.trim()}>
                查看结果
              </button>
            </form>
            {!answer && (
              <div className="desk-choices">
                {choices.map((q) => (
                  <button key={q} title={q} disabled={blocked} onClick={() => void ask(q)}>
                    {q.startsWith("查询指标 ") && labels[q.slice(5)]
                      ? labels[q.slice(5)].title + "是多少？"
                      : q}
                  </button>
                ))}
              </div>
            )}
            {answer && (
              <section className="desk-answer" aria-live="polite">
                <div className="desk-kicker">
                  {answer.tier === "clarification"
                    ? "需要确认范围"
                    : answer.incomplete || answer.has_more
                      ? "数据不完整 · 暂停决策"
                      : trusted
                        ? "按已发布口径计算"
                        : "仅供探索 · 还没有匹配的确定性口径"}
                </div>
                {trusted ? (
                  <h2 className="answer-amount">
                    {Array.isArray(ids) ? (
                      <>
                        {amount(answer.data?.[0].amount)} {answer.unit === "CNY" ? "元" : answer.unit}
                        <small>共 {ids.length} 项</small>
                      </>
                    ) : scalar != null ? (
                      <>
                        {amount(scalar)} {label?.unit || answer.unit}
                        <small>{label?.title || answer.metric_name}</small>
                      </>
                    ) : (
                      `共 ${answer.data?.length ?? 0} 条记录`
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
                      .map(([k, v]) => (k === "lot" ? "批次" : k) + " " + v)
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
                        " 项"
                      }
                      inbox={inbox}
                    />
                  ))}
                {trusted && scalar == null && !!answer.data?.length && (
                  <ResultTable
                    lineage={(row) => evidenceFor(answer, row)}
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
                {trusted && !!answer.citations?.length && (
                  <details>
                    <summary>查看依据与数据时间</summary>
                    {answer.citations.map((c, i) => (
                      <p key={i}>
                        {c.ref}　{plain(c.summary)}
                      </p>
                    ))}
                    {answer.watermarks?.map((m, i) => (
                      <p key={i}>
                        {m.source} ·{" "}
                        {m.as_of ? "业务时间 " + new Date(m.as_of).toLocaleString() : "未提供业务时间"} ·
                        读取于 {new Date(m.read_at).toLocaleString()}
                      </p>
                    ))}
                  </details>
                )}
                <button
                  className="btn btn-ghost"
                  onClick={() =>
                    void act(async () => {
                      const note = await askText("哪一项结果需要复核？");
                      if (note) {
                        await workspace(ns, "traces", {
                          question: answered,
                          tier_used: answer.tier,
                          feedback_signal: "correction",
                          correction_note: note,
                        });
                        setNotice("反馈已提交。");
                      }
                    })
                  }
                >
                  反馈问题
                </button>
                {!!answer.steps_executed?.length && (
                  <details>
                    <summary>
                      核对计算过程 · {answer.steps_executed.length} 步
                      {answer.ontology_version ? " · v" + answer.ontology_version : ""}
                    </summary>
                    {answer.steps_executed.map((s) => (
                      <div key={s.step} className="desk-line">
                        <span>{s.class_name || stepTitles[s.kind || ""] || s.step}</span>
                        {s.started_at && (
                          <time dateTime={s.started_at}>
                            {s.kind === "object_query" ? "读取于" : "计算于"}{" "}
                            {new Date(s.started_at).toLocaleString("zh-CN")}
                          </time>
                        )}
                        <span>{s.row_count} 条</span>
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
                            "只适用于结果固定的测试数据。确认将本次数值和编号作为以后每次发布的验收标准？源数据变化也会触发拦截。",
                          ))
                        )
                          return;
                        const assertions = [
                          ...numbers.map(([field, v]) => ({ type: "value_equals", field, value: v })),
                          ...(Array.isArray(ids) ? [{ type: "ids_equal", field: "ids", value: ids }] : []),
                        ];
                        await api.createEvalScenario(ns, {
                          name: "验收 · " + answered.slice(0, 60),
                          question: answered,
                          scope: { domain: live?.slug },
                          assertions,
                        });
                        setTrial(undefined);
                        setNotice("已加入发布检查。请在数据变化时复核基准。");
                      })
                    }
                  >
                    保存为固定样本检查
                  </button>
                )}
              </section>
            )}
            {builder && (
              <div className="desk-line desk-tools">
                {(availableAgents.length > 1 || agentId) && (
                  <select aria-label="选择本地助手" value={agentId} disabled={blocked || running}
                    onChange={(e) => setAgentId(e.target.value)}>
                    <option value="">选择本地助手</option>
                    {agentId && !online && <option disabled value={agentId}>所选助手不可用</option>}
                    {availableAgents.map((a) =>
                      <option key={a.id} value={a.id}>{a.display_name || a.provider}</option>)}
                  </select>
                )}
                <button
                  hidden={!availableAgents.length && !answer?.incomplete && !!live}
                  disabled={blocked || running || !online || (!agentId && availableAgents.length > 1) || !question.trim()}
                  className="btn btn-ghost"
                  onClick={() => void act(() => delegate(false))}
                >
                  请本地助手建立计算方案
                </button>
                {!live && (
                  <button disabled={blocked} className="btn btn-ghost" onClick={openMining}>
                    前往本体挖掘 <ArrowRight size={14} />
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
              (task.status === "cancelled" ? "已取消" : "正在处理，完成后自动更新")}
            {["queued", "claimed", "running"].includes(task.status) && (
              <button
                className="btn btn-ghost"
                onClick={() => void act(async () => setTask(await api.cancelTask(ns, task.id)))}
              >
                取消任务
              </button>
            )}
          </p>
        )}
        {blocked && <p role="status">正在核对数据，请稍候…</p>}
        {error && (
          <div className="desk-warning" role="alert">
            {error}{" "}
            {role === "admin" && error.includes("Agent 接入") && (
              <button className="btn" onClick={settings}>
                Agent 接入
              </button>
            )}
          </div>
        )}
        {notice && <p role="status">{notice}</p>}
        {!reader && (!!id || (mining && !!live) || (!builder && !!sources.length)) && (
          <div className="desk-columns">
            <section>
              <div className="desk-line">
                <h2>
                  待确认变更 <small>{pending.length}</small>
                </h2>
                {id && canApprove && (
                  <button
                    className="btn btn-ghost"
                    disabled={blocked}
                    onClick={() => void act(() => review(id))}
                  >
                    查看全部证据
                  </button>
                )}
              </div>
              {!change ? (
                <>
                  <p>当前没有待确认的变更。</p>
                  {live && openGraph && <button className="btn" onClick={openGraph}>查看本体图谱</button>}
                </>
              ) : (
                <>
                  {pending.length > 1 ? (
                    <select
                      aria-label="待确认的方案"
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
                            ? " · " + new Date(c.created_at).toLocaleString("zh-CN")
                            : ""}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <h3>{change.title}</h3>
                  )}
                  <p>
                    {plain(change.summary_json.summary) || "先试算变更对业务结果的影响，线上数据保持原样。"}
                  </p>
                  {detail?.items
                    .filter((i) => i.entity_kind === "action")
                    .map((i) => (
                      <ActionReview key={i.id} payload={i.payload_json} sources={sources} />
                    ))}
                  {decisions.length > 0 && (
                    <p>有 {decisions.length} 项需要核对。{canApprove ? "选择口径后将自动试算。" : "请业务审批人确认口径并发布。"}</p>
                  )}
                  {decisions.map((i) => (
                    <div className="desk-decision" key={i.id}>
                      <strong>{plain(i.payload_json.title || i.payload_json.name)}</strong>
                      <p>{plain(i.payload_json.description || i.decision_dossier.rationale)}</p>
                      {i.decision_dossier.evidences?.slice(0, 2).map((e, k) => (
                        <p key={k}>{plain(e.summary)}</p>
                      ))}
                      {canApprove &&
                        alternatives(i, detail).map(([choice, title]) => (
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
                        需要调整
                      </button>
                    </div>
                  ))}
                  {trial && (
                    <div className="desk-trial">
                      <strong>线上值与试算值</strong>
                      {Object.entries(trial.after).map(([key, metric]) => (
                        <div key={key} className="desk-line">
                          <span>{metric.label || labels[key]?.title || key}</span>
                          <strong>
                            {value(trial.before[key]?.value)} → {value(metric.value)}{" "}
                            {metric.unit === "CNY" ? "元" : metric.unit}
                          </strong>
                          {metric.field &&
                            canApprove && typeof metric.value === "number" &&
                            !trial.business.some((b) => b.question === "查询指标 " + key) && (
                              <button
                                className="btn btn-ghost"
                                disabled={blocked}
                                onClick={() =>
                                  void act(async () => {
                                    const label = metric.label || key;
                                    const input = await askText(
                                      `请从独立对账单中输入「${label}」的预期值（${metric.unit || "数值"}）。仅适用于固定样本，后续结果变化会阻止发布。`,
                                    );
                                    if (input === null) return;
                                    const raw = input.trim();
                                    if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(raw))
                                      throw new Error("请填写对账单上的数字");
                                    const expected = Number(raw.replaceAll(",", ""));
                                    if (
                                      !Number.isFinite(expected) ||
                                      Math.abs(expected) > Number.MAX_SAFE_INTEGER
                                    )
                                      throw new Error("数值超出可核对范围");
                                    await api.createEvalScenario(ns, {
                                      name: "固定样本 · " + key,
                                      question: "查询指标 " + key,
                                      expected_tier: "tier1_governed_metric",
                                      assertions: [
                                        { type: "value_equals", field: metric.field, value: expected },
                                      ],
                                    });
                                    setTrial(undefined);
                                    setTrial(await api.preview(ns, id));
                                    setNotice(
                                      "已加入对账检查并重新试算。可在“本体评测 → 评测场景”中管理固定样本。",
                                    );
                                  })
                                }
                              >
                                添加对账值
                              </button>
                            )}
                        </div>
                      ))}
                      {trial.samples?.map((s) => (
                        <p key={s.name}>试算结果 · {s.answer}</p>
                      ))}
                      {trial.business?.map((b) => (
                        <p key={b.question}>
                          {b.passed ? "通过" : "未通过"} · {plain(b.question)}
                          <br />
                          {plain(b.answer)}
                        </p>
                      ))}
                      <p>
                        {trial.checks ? `${trial.passed} / ${trial.checks} 项检查通过` : "尚未配置检查"}
                        {trial.unresolved ? ` · 还有 ${trial.unresolved} 项分歧` : ""}
                      </p>
                      {!trial.business?.length && (
                        <p className="desk-warning">缺少精确的业务样本，当前检查无法证明金额或名单正确。</p>
                      )}
                      {!!trial.failures.length && (
                        <div className="desk-warning">
                          保留线上版本。未通过的检查有 {trial.failures.join("、")}{" "}
                          <button
                            className="btn"
                            disabled={!builder || running || !online || (!agentId && availableAgents.length > 1)}
                            onClick={() => void act(() => delegate(true))}
                          >
                            请助手诊断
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
                      {trial ? "重新试算" : "试算影响"}
                    </button>
                    <button
                      className="btn btn-primary"
                      hidden={!canApprove}
                      disabled={!canApprove || blocked || !trial?.ready}
                      onClick={() =>
                        void act(async () => {
                          if (
                            !(await approve(
                              `确认发布此方案中所有未拒绝的变更？${trial?.business?.length ? "" : "本次缺少业务样本检查。"}`,
                            ))
                          )
                            return;
                          const published = await api.publishChangeset(ns, id, true, trial?.digest);
                          setTrial(undefined);
                          setAnswer(undefined);
                          await refresh();
                          setNotice(`已发布 v${published.published_version}。可在本体图谱查看结果，或运行本体评测。`);
                        })
                      }
                    >
                      确认发布
                    </button>
                  </div>
                </>
              )}
            </section>
            <aside>
              <h2>
                <ShieldCheck size={18} /> 本体评测
              </h2>
              {live && <p>
                {run
                  ? `最近通过 ${run.passed_scenarios} / ${run.total_scenarios} 项检查`
                  : "还没有线上检查记录"}
              </p>}
              {live && run && <p>{new Date(run.created_at).toLocaleString("zh-CN")}</p>}
              {live ? (
                <button className="btn btn-secondary" disabled={blocked} onClick={openEvaluation}>
                  前往本体评测 <ArrowRight size={14} />
                </button>
              ) : <p>先试算并发布首个版本，再评测线上结果。</p>}
              {history.length > 0 && (
                <>
                  <h2 className="desk-history">
                    <History size={17} /> 发布记录
                  </h2>
                  {history.map((h) => (
                    <div className="desk-version" key={h.version}>
                      <strong>v{h.version}</strong> {h.title}
                      {h.version === live?.version ? (
                        <small>当前</small>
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
                                  `使用当前检查重新验证 v${h.version} 并恢复？将保留发布记录。`,
                                ))
                              )
                                return;
                              const out = await api.restore(ns, domain, h.version, live.version);
                              setAnswer(undefined);
                              setTrial(undefined);
                              await refresh();
                              setNotice(`已恢复并发布为 v${out.published_version}`);
                            })
                          }
                        >
                          恢复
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
