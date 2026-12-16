# 从六个数据源核算冷链召回

业务问题是“冷链召回应赔哪些运单？计算应赔总额，按有效签收、累计超温至少30分钟、有效召回批次并排除豁免运单。”

[合成样本](fixture.py) 包含 PostgreSQL 的客户和 9 张运单、Parquet 的 10 条温控事件、OpenAPI 召回接口、MCP 豁免工具、业务规范及旧版服务代码。后两项用于发现口径分歧。业务记录只在实验库中变化。脚本模拟评审员核对规范和批准提案，不执行任何真实赔付。

## 单机复现

建议在独立的 macOS 或 Linux 开发环境以普通用户运行，准备 Python 3.12、uv、bash、curl、Git 和 PostgreSQL 17。将 PostgreSQL 的 `bin` 加入 PATH，确保 `initdb`、`pg_ctl`、`psql`、`createdb`、`pg_dump`、`pg_restore` 可执行，且该发行版可创建 `vector` 与 `pg_trgm` 扩展。DuckDB 初次获取 PostgreSQL 扩展时可能需要联网。

从仓库根目录执行以下命令。

```bash
(cd backend && uv sync --frozen --all-extras --python 3.12)
bash examples/cold_chain/replay.sh
```

默认使用 [挖掘提案](mining.json) 和 [修复提案](fix.json) 重放，数据扫描、内置挖掘、试算、发布、跨源查询、故障与恢复均真实执行。要测试实际模型，将已登录的 `codex` 放在 PATH 中，再执行下列命令。本轮使用 0.177.3。模型服务可能接收提示和工具结果，产生调用费用。

```bash
ONTOPULSE_REAL_CODEX=1 bash examples/cold_chain/replay.sh
```

真实模式通过运行端专用密钥注册 Codex，分别派发挖掘和候选评测任务。第三个独立会话在空目录中使用消费密钥回答业务问题。它得到原问题和 CLI 使用说明，未提供答案。任务明确指定了挖掘范围、交付结构和要核对的指标。结果会随模型与服务环境变化。模型没有发布权限。

脚本使用随机端口和 `/tmp/op-case.*` 新建临时 PostgreSQL 集群、API 和本地模拟服务，不复用配置中的业务库。集群仅监听回环地址，实验期间使用 trust 认证，请在独占环境运行。脚本结束自动停止实验服务，保留终端所示临时目录。仅导出需要的 `results` 文件，勿公开原始日志、运行端配置、数据库或备份。完成核对后可清理本次目录。

## 验证动作和审批

默认回放通过 API 提交动作定义、发布第 7 版、验证独立 CLI 的 B 批申请，并并发执行两份批准过的重叠申请。实验中另行登记本地模拟财务系统，成功时只收到一次请求。`results/payout.json` 同时保留处理记录和模拟账本。

若要逐步验证界面，先安装本机 Chrome 和 Node.js，从仓库根目录运行以下命令。浏览器模式通过本地编译产物与实际实验 API 走通配置、试算、发布、查询、双人审批、手机宽度执行和查阅回执，替代默认的并发执行步骤。两种模式均验证越权、拒绝、条件不满足、豁免变化、单票金额互换与重复执行。

```bash
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
lab_tools="$(mktemp -d)"
npm install --prefix "$lab_tools" playwright@1.66.0
NODE_PATH="$lab_tools/node_modules" ONTOPULSE_BROWSER=1 bash examples/cold_chain/replay.sh
```

## 判定标准

|运单|对账依据|结果|
|---|---|---|
|101|A 批，12 + 18 分钟|1,200 元，只算一次|
|102|A 批，29 分钟|未达门槛|
|103|B 批，31 分钟|豁免|
|104|C 批，60 分钟|未召回|
|105|已取消|排除 8,000 元|
|106|已逻辑删除|排除 6,000 元|
|107|B 批，30 分钟|900 元，包含边界|
|108|A 批，55 分钟|1,000 元|
|109|A 批，0 分钟|未达门槛|

有效签收共 7 票，货值 10,600 元。应赔 3 票，共 3,100 元。`checks.py` 分别通过 PostgreSQL 与 Parquet 联邦 SQL 加远端筛选、MCP 对象独立分组两条路径核对已发布方案的输出。编号、票数、总额都需要一致。

|复核内容|查看 results 目录|
|---|---|
|实际运行端与独立消费回答，仅真实模式生成|`mine_ontology-codex.json`、`consumer.json`、`eval_diagnose-codex.json`|
|从基础可用到精确验证|`auto.json` 的 4/4、`baseline.json` 的 5/6、`final.json` 的 6/6|
|票数和总额相同，编号被替换|比较 `preview2.json` 与 `different-ids.json`，原确认应被拒绝|
|旧服务误计取消单|`regression.json`、`candidate.json`，错误金额 18,600 元不能上线|
|修改四个来源后再复原|`native-*.json`、`cross-*.json` 的金额依次为 3,100、2,200、1,200、1,300、2,000、3,100|
|257 条分页、REST 离线、温控来源结构变化|`pages.json`、`incomplete.json`、`offline-catalog.json`|
|权限、MCP 客户端与上游协议|`auth.json`、`transports.json`、`upstream.json`|
|历史定义恢复、重挖与反馈|`native-rollback.json`、`v6.json`、`feedback.json`|

`replay.sh` 成功退出前还会通过 `pg_dump` 和 `pg_restore` 比较六张控制表的记录数，并在临时库回退、升级、执行 `alembic check`。比较行数只证明这次演练的基本恢复路径。固定样本断言针对这组数据，变化实验结束后先还原样本再做正式评测。实验为了重现首轮缺口关闭了 `ONTOPULSE_REQUIRE_BUSINESS_CHECKS`，严格模式另有 [生命周期测试](../../backend/tests/test_full_lifecycle.py)。

参见[验证结论](../../docs/validation-2026-12-12.md)和[项目接入指南](../../README.md)。
