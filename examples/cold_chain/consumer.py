"""A fresh Codex consumer gets only the question and a read-only grant."""

import json
import os
import shutil
import subprocess

from checks import QUERY
from pipeline import R, save

from ontopulse.cli.daemon import DetectedCli, build_provider_argv
from ontopulse.cli.skills import SKILLS_CATALOG

consumer = R / "consumer"
consumer.mkdir()
subprocess.run(["git", "init", "-q"], cwd=consumer, check=True)
prompt = (
    f"""当前合成测试只允许使用 {shutil.which("ontopulse")} resolve 或 query 命令读取数据。不要读文件、读密钥、调用其他服务或其他 Agent。直接按业务结果作答。只返回单行 JSON 对象，含 ids (数字列表)、count (整数)、amount (数字)、summary (中文)。问题为 """
    + QUERY
    + "\n"
    + SKILLS_CATALOG["onto-consume"]["content"].split("4. **Execute")[0]
)
env = {
    k: os.environ[k]
    for k in (
        "HOME",
        "PATH",
        "USER",
        "LANG",
        "TMPDIR",
        "CODEX_HOME",
        "ONTOPULSE_SERVER_URL",
        "ONTOPULSE_WORKSPACE",
        "ONTOPULSE_GRANT_KEY",
    )
    if k in os.environ
}
result = subprocess.run(
    build_provider_argv(DetectedCli("codex", "codex", shutil.which("codex"), "local"), prompt),
    cwd=consumer,
    env=env,
    capture_output=True,
    text=True,
    check=True,
    timeout=200,
)
answer = save("consumer", json.loads(result.stdout.strip().splitlines()[-1]))
assert (
    sorted(answer["ids"]) == [101, 107, 108] and answer["count"] == 3 and answer["amount"] == 3100
)
print("Independent Codex consumer passed")
