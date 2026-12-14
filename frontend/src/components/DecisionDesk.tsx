import { useEffect, useState } from "react";
import { ArrowRight, Check, History, Search, ShieldCheck } from "lucide-react";
import { api, type Trial } from "../api";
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
}
type Answer = {
  answer: string;
  tier: string;
  incomplete?: boolean;
  data?: Record<string, unknown>[];
  ontology_version?: number;
  metric_name?: string;
  recipe?: { summary?: string };
  steps_executed?: {
    step: string;
    kind?: string;
    class_name?: string;
    row_count: number;
    started_at?: string;
  }[];
};
const stepTitles: Record<string, string> = {
  group_sum: "分组累计并核对门槛",
  semi_join: "保留匹配记录",
  anti_join: "排除匹配记录",
  summarize: "按编号汇总",
};
const plain = (value: unknown) => String(value ?? "").replace(/[*`]/g, "");
const value = (number: number | null | undefined) =>
  number == null ? "—" : Number(number).toLocaleString("zh-CN", { maximumFractionDigits: 20 });

export function DecisionDesk({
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
}: Props) {
  const [question, setQuestion] = useState("");
  const [answered, setAnswered] = useState("");
  const [answer, setAnswer] = useState<Answer>();
  const [labels, setLabels] = useState<Record<string, { title: string; unit: string }>>({});
  const [choices, setChoices] = useState<string[]>([]);
  const [trial, setTrial] = useState<Trial>();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const [detail, setDetail] = useState<ChangesetDetail>();
  const [task, setTask] = useState<AgentTaskInfo>();
  const [selected, setSelected] = useState("");
  const [history, setHistory] = useState<{ version: number; title: string }[]>([]);
  const [selectedDomain, setSelectedDomain] = useState("");
  const domains = ontologies.filter((o) => o.kind === "induced" && o.status === "published");
  const live = domains.find((o) => o.slug === selectedDomain) || domains[0];
  const domain = live?.slug || "enterprise-domain";
  const pending = changes.filter(
    (c) =>
      ["draft", "in_review"].includes(c.status) &&
      (!live ||
        !c.ontology_id ||
        (c.ontology_id === live.id && c.summary_json.base_version === live.version) ||
        c.summary_json.base_version === 0),
  );
  const change = pending.find((c) => c.id === selected) || pending[0];
  const id = change?.id;
  const run = runs.find((r) => !r.is_preview && r.total_scenarios > 0);
  const ready = sources.filter((s) => s.sync_status === "ready").length;
  const blocked = working || busy;
  const ids = answer?.data?.[0]?.ids;
  const label = answer?.metric_name ? labels[answer.metric_name] : undefined;
  const scalar =
    answer?.metric_name && answer.data?.length === 1 && Object.keys(answer.data[0]).length === 1
      ? answer.data[0][answer.metric_name]
      : undefined;
  const numbers =
    answer?.data?.length === 1 ? Object.entries(answer.data[0]).filter(([, v]) => typeof v === "number") : [];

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
    if (ns)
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
              ...plans.filter((p) => p.trust_status === "verified").flatMap((p) => p.question_patterns),
              ...metrics.map((m) => "查询指标 " + m.name),
            ].slice(0, 4),
          );
          setHistory(versions);
        })
        .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [ns, live, domain]);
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
    if (!task || !["queued", "running", "claimed"].includes(task.status)) return;
    const poll = window.setInterval(async () => {
      try {
        const next = (await api.listAgentTasks(ns)).find((t) => t.id === task.id);
        if (!next) return;
        setTask(next);
        if (next.status === "completed") {
          setSelected(next.result_changeset_id || "");
          await refresh();
        }
      } catch (e) {
        setError(String(e));
      }
    }, 4500);
    return () => window.clearInterval(poll);
  }, [task, ns, refresh]);
  const ask = (q: string) =>
    act(async () => {
      setQuestion(q);
      setAnswer(undefined);
      setAnswered(q);
      setAnswer((await api.askRetrieve(ns, q)) as unknown as Answer);
    });
  async function delegate(diagnose: boolean) {
    const agents = (await api.listRuntimes(ns)).filter((r) => r.status === "online");
    const agent = agents.find((r) => r.provider === "codex") || agents[0];
    if (!agent) {
      setError("当前没有可用的本地助手。请在接入设置中启动已授权的运行端。");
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
  const decisions =
    detail?.items.filter(
      (i) =>
        i.decision_status === "pending" && (i.entity_kind === "conflict" || i.triage_bucket === "p0_conflict"),
    ) || [];
  const trusted =
    answer && !answer.incomplete && ["tier1_governed_metric", "tier2_recipe"].includes(answer.tier);
  return (
    <main className="desk">
      <div className="desk-inner">
        <div className="desk-line">
          <span className="desk-kicker">
            <span className={ready === sources.length && ready ? "dot-on" : "dot-off"} />
            {sources.length ? `${ready} / ${sources.length} 个来源已就绪` : "尚未接入数据"}
          </span>
          {domains.length > 1 && (
            <select
              aria-label="业务域"
              value={domain}
              onChange={(e) => {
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
          <button className="btn btn-ghost" onClick={add} disabled={blocked}>
            {ns ? "接入数据" : "创建工作空间"}
          </button>
        </div>
        <h1>{sources.length ? "你想确认什么？" : "从一个业务问题开始"}</h1>
        {!sources.length ? (
          <section className="desk-start">
            <p>接入业务数据和规则，系统会整理证据，把有分歧的地方交给你确认。</p>
            <button disabled={blocked} className="btn btn-primary" onClick={() => void demo()}>
              用订单示例体验 <ArrowRight size={15} />
            </button>
          </section>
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
                maxLength={1200}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="输入业务问题，例如哪些订单需要跟进？"
              />
              <button className="btn btn-primary" disabled={blocked || !question.trim()}>
                查看结果
              </button>
            </form>
            <div className="desk-choices">
              {choices.map((q) => (
                <button key={q} title={q} disabled={blocked} onClick={() => void ask(q)}>
                  {q.startsWith("查询指标 ") && labels[q.slice(5)] ? labels[q.slice(5)].title + "是多少？" : q}
                </button>
              ))}
            </div>
            {answer && (
              <section className="desk-answer" aria-live="polite">
                <div className="desk-kicker">
                  {answer.incomplete
                    ? "数据不完整 · 暂停决策"
                    : trusted
                      ? "按已发布口径计算"
                      : "仅供探索 · 还没有匹配的确定性口径"}
                </div>
                <h2>
                  {trusted && label && typeof scalar === "number"
                    ? `${label.title}为 ${value(scalar)} ${label.unit}`
                    : plain(answer.answer)}
                </h2>
                {trusted && answer.recipe?.summary && <p>{plain(answer.recipe.summary)}</p>}
                {trusted && Array.isArray(ids) && ids.length > 30 && (
                  <details>
                    <summary>查看全部 {ids.length} 个编号</summary>
                    <p>{ids.map(String).join("、")}</p>
                  </details>
                )}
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
                {trusted && numbers.length > 0 && (
                  <button
                    className="btn btn-ghost"
                    disabled={blocked}
                    onClick={() =>
                      void act(async () => {
                        if (
                          !confirm(
                            "只适用于结果固定的测试数据。确认将本次数值和编号作为以后每次发布的验收标准？源数据变化也会触发拦截。",
                          )
                        )
                          return;
                        const assertions = [
                          ...numbers.map(([field, v]) => ({ type: "value_equals", field, value: v })),
                          ...(Array.isArray(ids) ? [{ type: "ids_equal", field: "ids", value: ids }] : []),
                        ];
                        await api.createEvalScenario(ns, {
                          name: "验收 · " + answered.slice(0, 60),
                          question: answered,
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
            <div className="desk-line desk-tools">
              <button
                disabled={blocked || !question.trim()}
                className="btn btn-ghost"
                onClick={() => void act(() => delegate(false))}
              >
                请本地助手建立计算方案
              </button>
              <button
                disabled={blocked}
                className="btn btn-ghost"
                onClick={() =>
                  void act(async () => {
                    const cs = await api.runMining(ns, domain, live?.name);
                    setSelected(cs.id);
                    await refresh();
                  })
                }
              >
                从已有资料整理规则
              </button>
            </div>
          </>
        )}
        {task && (
          <p role="status">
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
            {error.includes("接入设置") && (
              <button className="btn" onClick={settings}>
                接入设置
              </button>
            )}
          </div>
        )}
        {notice && <p role="status">{notice}</p>}
        {!!sources.length && (
          <div className="desk-columns">
            <section>
              <div className="desk-line">
                <h2>
                  待你确认 <small>{pending.length}</small>
                </h2>
                {id && (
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
                <p>当前没有待确认的变更。</p>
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
                        </option>
                      ))}
                    </select>
                  ) : (
                    <h3>{change.title}</h3>
                  )}
                  <p>
                    {plain(change.summary_json.summary) || "先试算变更对业务结果的影响，线上数据保持原样。"}
                  </p>
                  {decisions.map((i) => (
                    <div className="desk-decision" key={i.id}>
                      <strong>{plain(i.payload_json.title || i.payload_json.name)}</strong>
                      <p>{plain(i.payload_json.description || i.decision_dossier.rationale)}</p>
                      {i.decision_dossier.evidences.slice(0, 2).map((e, k) => (
                        <p key={k}>{plain(e.summary)}</p>
                      ))}
                      <button
                        className="btn btn-secondary"
                        disabled={blocked}
                        onClick={() =>
                          void act(async () => {
                            setTrial(undefined);
                            await api.updateItemDecision(
                              ns,
                              id,
                              i.id,
                              "approved",
                              "已核对证据，认可本次试算采用的规则",
                            );
                            setDetail(await api.getChangesetDetail(ns, id));
                            setTrial(await api.preview(ns, id));
                          })
                        }
                      >
                        <Check size={14} /> 认可建议口径
                      </button>
                      <button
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
                      {Object.entries(trial.after).map(([key, metric]) => (
                        <div key={key} className="desk-line">
                          <span>{metric.label || labels[key]?.title || key}</span>
                          <strong>
                            {value(trial.before[key]?.value)} → {value(metric.value)}{" "}
                            {metric.unit === "CNY" ? "元" : metric.unit}
                          </strong>
                          {metric.field &&
                            typeof metric.value === "number" &&
                            !trial.business.some((b) => b.question === "查询指标 " + key) && (
                              <button
                                className="btn btn-ghost"
                                disabled={blocked}
                                onClick={() =>
                                  void act(async () => {
                                    const label = metric.label || key;
                                    const input = prompt(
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
                                      "已加入对账检查并重新试算。可在专业工具的质量评测中管理固定样本。",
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
                          <button className="btn" onClick={() => void act(() => delegate(true))}>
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
                      disabled={blocked || !trial?.ready}
                      onClick={() =>
                        void act(async () => {
                          if (
                            !confirm(
                              `确认发布此方案中所有未拒绝的变更？${trial?.business?.length ? "" : "本次缺少业务样本检查。"}`,
                            )
                          )
                            return;
                          const published = await api.publishChangeset(ns, id, true, trial?.digest);
                          setTrial(undefined);
                          setAnswer(undefined);
                          await refresh();
                          setNotice(`已发布 v${published.published_version}。可在右侧查看历史版本。`);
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
                <ShieldCheck size={18} /> 线上验证
              </h2>
              <p>
                {run
                  ? `最近通过 ${run.passed_scenarios} / ${run.total_scenarios} 项检查`
                  : "还没有线上检查记录"}
              </p>
              {run && <p>{new Date(run.created_at).toLocaleString("zh-CN")}</p>}
              <button
                className="btn btn-secondary"
                disabled={blocked || !live}
                onClick={() =>
                  void act(async () => {
                    const r = await api.runEvaluation(ns);
                    await refresh();
                    setNotice(`通过 ${r.passed_scenarios} / ${r.total_scenarios} 项检查`);
                  })
                }
              >
                立即验证
              </button>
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
                          onClick={() =>
                            void act(async () => {
                              if (
                                !live ||
                                !confirm(`使用当前检查重新验证 v${h.version} 并恢复？将保留发布记录。`)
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
