"""Optional real runtime acceptance test. Run only on an isolated synthetic workspace."""

import os
import subprocess
import sys

from checks import QUERY
from pipeline import R, api, save, url, work, ws

from ontopulse.cli import config
from ontopulse.cli.daemon import (
    detect_local_agent_clis,
    register_detected_runtimes,
    run_daemon_once,
)

kind = sys.argv[1]
provider = "codex"
os.chdir(work)
subprocess.run(["git", "init", "-q"], check=True)
config.CONFIG_ROOT = R / "profile"
grant = api("/grants", dict(name="runtime-" + kind + "-" + os.urandom(3).hex(), role="runtime"))
prof = config.load_profile(workspace=ws, server_url=url, grant_key=grant["api_key"])
agents = [c for c in detect_local_agent_clis() if c.provider == provider]
assert len(agents) == 1
runtime = register_detected_runtimes(prof, agents)
prompt = """只在当前合成测试目录中工作。禁止读取登录信息、修改项目源码或发布，只提交评审提案。不要访问网络上的其他服务，不要调用其他 Agent。只看 docs/policy.md、code/ 和本地 ontopulse CLI 的结果。使用任务所给的绝对路径执行 CLI。如果本地 API 访问失败，报告错误。提案 ontology_slug 用 cold，agent_name 为 codex。item 必须有 payload 对象，evidences 为对象数组。请尽量少用工具。"""
if kind == "mine_ontology":
    prompt += (
        """挖掘已发布本体遗漏的温控和运单之间的联系、召回应赔规则和可执行的跨源计算方案。仅新增1个 relation、1个 rule 和1个 recipe，不要重复类或指标，不要改旧报表。关系使用 name,source_class_name,target_class_name,cardinality(N:1 或 1:N),join_hint,description。规则使用 name,target_class_name,expression,description,rule_type=constraint。recipe 用给定集合运算格式，保留原始问题，并加入短问法“召回赔多少？”和“冷链召回应赔哪些运单？”。在 recipe.payload.parameters 增加 lot 可选参数，值为 {"field":"lot","step":"signed"}，签收对象读取步骤 id 用 signed，不要在该步骤写固定批次限制。业务问题为 """
        + QUERY
    )
else:
    prompt += (
        """请评测这个指定的候选版本，使用 --changeset-id """
        + sys.argv[2]
        + """，诊断并仅修复 delivered_loss 与规范的差异。需创建另一份正确的修复提案，准确值由数据计算，不能写死。metric 的 payload 包括 name、sql_expression（完整只读 SQL，计算列别名 delivered_loss）、synonyms、description、unit、bound_class_name 和 parameters（{"lot":{"field":"lot"}}）。最终 JSON 需要本次评测的 eval_run_id 和修复提案的 changeset_id。"""
    )
task = api(
    "/tasks",
    {
        "task_type": kind,
        "runtime_id": runtime[0][1]["id"],
        "title": "Cold chain " + kind,
        "prompt": prompt,
    },
)
print(provider, task["id"], flush=True)
print("processed", run_daemon_once(prof, runtime, task_timeout_seconds=360))
done = next(x for x in api("/tasks") if x["id"] == task["id"])
brief = {
    k: done.get(k)
    for k in [
        "id",
        "task_type",
        "status",
        "result_changeset_id",
        "result_eval_run_id",
        "result_summary",
        "error_message",
    ]
}
print(brief)
save(kind + "-" + provider, brief)
api("/grants/" + grant["id"], method="DELETE")
assert done["status"] == "completed" and done["result_changeset_id"]
