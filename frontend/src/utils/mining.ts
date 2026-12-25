import type { AgentTaskInfo, ChangesetSummary } from "../types";

type Translate = (zh: string, en: string) => string;

export function miningRequest(
  workspace: string,
  domain: string,
  sourceIds: string[] | undefined,
  goal: string,
  tr: Translate,
) {
  if (sourceIds?.length === 0) {
    throw new Error(tr("请选择数据源", "Select at least one source"));
  }
  const scope = sourceIds?.map((id) => ` --source-id ${id}`).join("") ?? "";
  const cli = `ontopulse --workspace ${workspace}`;
  const instructions = [
    tr(
      "按 onto-mine 流程挖掘本体，只读取指定范围内的数据、代码与文档。",
      "Follow onto-mine. Use only the selected data, code and documents.",
    ),
    `${cli} schema discover --json`,
    `${cli} mine baseline --ontology-slug ${domain}${scope} --out baseline.json --json`,
    `${cli} mine wiki-plan --file baseline.json --json`,
    tr(
      "按 l2_guidance.wiki_writing 给新同事写概念说明。从业务目的和参与者讲起，让读者只读本篇即可理解相关概念、名词、角色和判断条件。首次出现的术语就地解释。交代条件改变后的结果、例外和审批要求。把 rule:规则名、wiki:目标名 和原始依据放入 source_anchors。区分通用背景、本企业有依据的规则和样本推论，写明无法判断的边界。去掉案例后，定义仍应成立。",
      "Follow l2_guidance.wiki_writing for new readers. Make each article self-contained. Explain the purpose, participants and unfamiliar terms. Cover related concepts, consequences, exceptions and approvals. Include rule:<name>, wiki:<target> and original evidence in source_anchors. Distinguish general background, documented company rules and sample findings. State the limits of the evidence. The concept should remain clear without its example.",
    ),
    tr(
      "按 l2_guidance.playbook_writing 写场景手册。保留规程原文，另行归纳的操作指南要注明来源。换一个输入，核对执行人能否按步骤判断、处理异常并交付结果。",
      "Use l2_guidance.playbook_writing for scenario guides. Preserve full source procedures and identify derived guidance. Test with a different input, including an exception and the final handoff.",
    ),
    tr(
      "核对各来源的资产、样本与业务证据。保留有效的字段、关系、隐私标记和待裁决项。按证据标注对象名称、domain_tag 和关系角色，补充规则、指标、带 sample_params 的只读算子、概念说明和操作手册。验证查询，合并为一份 mining_mode=agent_l1_l2 的 proposal.json。预检通过后提交一次，等待评审。",
      "Check assets, samples and evidence for each source. Preserve valid fields, relationships, privacy flags and conflicts. Ground labels, domain_tag, relationship roles, rules, metrics, read-only operators with sample_params, concept pages and playbooks in evidence. Test queries and merge into one proposal.json with mining_mode=agent_l1_l2. Submit once after validation and leave it for review.",
    ),
    `${cli} mine wiki-plan --file proposal.json --check --json`,
    `${cli} proposal submit --file proposal.json --dry-run --json`,
    `${cli} proposal submit --file proposal.json --json`,
    goal.trim(),
  ];
  return {
    task_type: "mine_ontology" as const,
    title: goal.trim().slice(0, 100) || tr("本体挖掘", "Ontology mining"),
    prompt: instructions.filter(Boolean).join("\n"),
    context: {
      ontology_slug: domain,
      mining_pipeline: "l1_l2",
      source_ids: sourceIds,
      goal: goal.trim() || undefined,
    },
  };
}

export function isStructureScan(change: ChangesetSummary) {
  const mode = change.summary_json.mining_mode;
  return change.origin === "mining" || mode === "structural_l1_only" || mode === "structural_l1_llm_polish";
}

export function taskStatus(status: AgentTaskInfo["status"], tr: Translate) {
  const labels = {
    queued: tr("排队中", "Queued"),
    claimed: tr("准备中", "Starting"),
    running: tr("进行中", "In progress"),
    completed: tr("已完成", "Completed"),
    failed: tr("执行失败", "Failed"),
    cancelled: tr("已取消", "Cancelled"),
  };
  return labels[status];
}

export function miningRecords(changes: ChangesetSummary[], tasks: AgentTaskInfo[]) {
  const linked = new Map(tasks.map((task) => [task.result_changeset_id, task]));
  const records: { change?: ChangesetSummary; task?: AgentTaskInfo; at: string }[] = [];
  for (const change of changes) {
    const task = linked.get(change.id);
    if (!task && change.origin !== "mining" && change.origin !== "external_agent") continue;
    records.push({ change, task, at: change.created_at });
  }
  for (const task of tasks) {
    if (task.result_changeset_id && changes.some((c) => c.id === task.result_changeset_id)) continue;
    records.push({ task, at: task.created_at });
  }
  return records.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
}
