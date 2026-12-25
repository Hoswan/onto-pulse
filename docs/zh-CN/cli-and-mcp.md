# CLI 与 MCP 命令参考

<p><a href="../cli-and-mcp.md">English</a> | <strong>简体中文</strong></p>

onto-pulse 在 `ontopulse` CLI 与 Workspace HTTP / Stdio MCP 服务之间提供**完全对称的渐进式披露命令体系**。Agent 只需掌握一套心智模型，即可无缝在 CLI 与 MCP 之间切换。

---

## 1. 全局参数与环境变量

```bash
ontopulse [--profile <name>] [--server-url <url>] [--workspace <slug>] \
          [--lang zh|en] [--compact] [--fields f1,f2] <command> ...
```

| 参数 | 环境变量 | 说明 |
| --- | --- | --- |
| `--profile <name>` | — | 选择 `~/.ontopulse/profiles/<name>/config.json` 中保存的配置 |
| `--server-url <url>` | `ONTOPULSE_SERVER_URL` | 控制面 API 地址（默认 `http://localhost:8000`） |
| `--workspace <slug>` | `ONTOPULSE_WORKSPACE` | 目标工作空间标识 |
| `--lang zh\|en` | `ONTOPULSE_LANG` | 设置 `Accept-Language` 请求头，切换返回报错与建议语言 |
| `--compact` | — | 输出单行紧凑 JSON（推荐 Agent 使用以节省上下文 Token） |
| `--fields a,b` | — | 仅投影输出指定的顶层 JSON 字段 |
| *（stdin / 环境变量）* | `ONTOPULSE_GRANT_KEY` | 消费凭据、建模凭据、审批凭据或运行端密钥 |

> 当命令在守护进程派发的 Agent 任务内执行时，`ONTOPULSE_TASK_TOKEN` 与 `ONTOPULSE_TASK_ID` 严格优先，不会隐式读取本机个人凭据。

---

## 2. 完整 CLI 与 MCP 对称命令表

### 目录发现与语义查阅（Schema）

| CLI 命令 | MCP 工具 | 说明 |
| --- | --- | --- |
| `ontopulse schema views` | `onto_schema_views` | 列出业务视角（Views），在大规模本体中快速收敛范围 |
| `ontopulse schema discover [--view <slug>]` | `onto_schema_discover` | 发现已发布的对象、关系、只读算子、指标、动作与 Playbook 概览 |
| `ontopulse schema show <Object>` | `onto_schema_show` | 查看对象的属性、主键、关系、挂载的查询算子与 Wiki 索引 |
| `ontopulse schema operator <Object.op>` | `onto_schema_operator` | 查看只读查询算子的必填输入组（`any_of` / `exactly_one_of`）与能力探测状态 |
| `ontopulse schema wiki <name> [--kind object\|relation\|operator\|metric\|action]` | `onto_schema_wiki` | 阅读指定原语的完整概念 Wiki（Markdown 全文） |
| `ontopulse mine wiki-plan --file proposal.json --check` | CLI | 离线核对主词条、关联术语、来源及规则引用，见[写作和评测指南](playbooks-and-wikis.md) |
| `ontopulse eval wiki-review --rubric rubric.json --file review.json` | CLI | 离线核对读者评分和 CLI 阅读成本 |

### 实时查询与图遍历（Query）

| CLI 命令 | MCP 工具 | 说明 |
| --- | --- | --- |
| `ontopulse resolve "<问题>"` | `onto_resolve` | 优先匹配已发布治理指标与联邦计算方案；未命中时返回精简 `context_pack` |
| `ontopulse query object <Object> [--field:op val ...] [--fields ...] [--limit N] [--cursor C] [--rollup JSON]` | `onto_query_object` | 查询对象实时实例，支持 11 种过滤算子、分页与聚合汇总 |
| `ontopulse query relation <Object> <Relation> --id <val> [--direction outgoing\|incoming] [--target-filter k=v]` | `onto_query_relation` | 运行时实例级双向图遍历（支持外键、桥表与邻接 API） |
| `ontopulse query operator <Object.op> [--param val ...] [--describe]` | `onto_query_operator` | 调用挂载在对象上的只读查询算子（日志、链路、监控时序、代码检索） |
| `ontopulse query ask "<问题>" [--trace]` | `onto_query_ask` | 执行完整多层级自然语言检索并返回执行轨迹 |

### 场景手册（Playbooks）

| CLI 命令 | MCP 工具 | 说明 |
| --- | --- | --- |
| `ontopulse playbook list [--domain <tag>] [--origin manual\|extracted\|distilled]` | `onto_playbook_search` | 列出工作空间已发布的所有 Playbooks |
| `ontopulse playbook search "<关键词>" [--limit 5]` | `onto_playbook_search` | 按标题、摘要、触发场景与关联原语检索 Playbook |
| `ontopulse playbook show <slug>` | `onto_playbook_show` | 获取**完整不切片**的 Playbook Markdown 全文及绑定原语 |
| `ontopulse playbook distill --title "<标题>" --trace-ids id1,id2 [--domain <tag>]` | — | 将已验证的成功执行轨迹自动提炼为可复用 Playbook |

### 受控写动作与审批（Action）

| CLI 命令 | MCP 工具 | 说明 |
| --- | --- | --- |
| `ontopulse action list` | `onto_action_list` | 列出已发布的写动作与参数 Schema |
| `ontopulse action exec <name> --dry-run\|--submit [--resume] [--param val ...]` | `onto_action_request` | 预演护栏校验（`--dry-run`）或正式提交审批申请（`--submit`） |
| `ontopulse action mine` | `onto_action_request` | 查看本人提交的动作申请进度、审批状态与回执 |
| `ontopulse action approve <request_id> [--comment "..."]` | — | 使用独立审批人凭据审批待办申请（强制禁自审） |
| `ontopulse action execute <request_id>` | — | 执行已获批动作（`ActionClaim` 防并发重发） |
| `ontopulse action reconcile <request_id>` | — | 对回执状态不明的写请求执行外部对账 |

### 初始化引导、L1+L2 统一挖掘、评测与守护进程

| CLI 命令 | 说明 |
| --- | --- |
| `ontopulse setup [--url <url>] [--workspace <slug>] [--skills-target auto\|all\|...]` | 统一初始化向导：配置服务/工作空间/语言、连通性校验、自动同步 `onto-consume` / `onto-mine` (L1+L2) / `onto-eval` Skills、输出 MCP 配置并可一键启动守护进程 |
| `ontopulse mine baseline --out baseline.json` | Stage 1（L1）确定性结构基线提取，供 `onto-mine` Skill 执行 L2 深度语义挖掘 |
| `ontopulse mine drift` | 检测工作空间上游表结构、代码与文档漂移 |
| `ontopulse mine dispatch [--runtime-id <id>] [--goal "..."]` | 向在线本地 Agent Runtime 派发完整 L1+L2 `onto-mine` 挖掘任务 |
| `ontopulse proposal submit --file proposal.json [--dry-run]` | 预检（`--dry-run`）并提交单一完整提案进入「变更评审」 |
| `ontopulse source probe <source_id>` | 运行多字段、算子、关系与 QueryOperator 实时能力探测（Capability Probe） |
| `ontopulse eval run [--changeset-id <id>] [--failed-only]` | 运行回归评测场景并输出通过率与失败明细 |
| `ontopulse eval semantic-review` | 运行 6 条本体与 View 语义质量审查规则 |
| `ontopulse eval grade-trace --file rubric.json [--llm-judge]` | 对多轮 Agent 排障轨迹评分（确定性 Rubric + 可选独立 LLM 判官） |
| `ontopulse skill install --target all\|claude\|codex\|antigravity\|cursor\|opencode` | 手动安装便携式 `SKILL.md` 到本机 Coding Agent |
| `ontopulse daemon start \| status \| runtimes` | 探测本机 Coding Agent CLI、注册运行端并自动领取 L1+L2 挖掘与评测任务 |

---

## 3. 11 种过滤算子（`query object`）

所有过滤参数采用 `--<字段>:<算子> <值>`（省略 `:<算子>` 默认为 `:eq`）：

| 算子 | 示例 | 语义 |
| --- | --- | --- |
| `eq` | `--status DELIVERED` 或 `--id:eq AL-01` | 精确等于 |
| `ne` | `--status:ne CANCELLED` | 不等于 |
| `in` | `--region:in 华东,华北` | 逗号分隔集合包含 |
| `contains` | `--message:contains timeout` | 子串包含（SQL 自动安全转义并声明 `ESCAPE '\'`，远程源支持下推） |
| `starts_with` | `--order_no:starts_with ORD-2026` | 前缀匹配 |
| `like` | `--name:like %ledger%` | SQL 通配符匹配 |
| `gt` / `gte` | `--latency_ms:gt 5000` / `--timestamp:gte 2026-12-21T10:00:00Z` | 大于 / 大于等于 |
| `lt` / `lte` | `--amount:lt 1000` / `--timestamp:lte 2026-12-21T10:02:00Z` | 小于 / 小于等于 |
| `is_null` | `--deleted_at:is_null true` | 空值判断（`true` / `false`） |

### 严格参数校验与分页
- 传入对象未声明的字段名时，CLI 会立即返回 `INVALID_FILTER_OPERATOR` 并列出该对象的全部合法字段，绝不静默忽略。
- 单页最多返回 200 行。请始终检查 `has_more` 与 `incomplete`，翻页优先使用 `--cursor <next_cursor>`（无游标时使用 `--offset <next_offset>`）。

---

## 4. 推荐的 Agent 排障与消费路径

```bash
# 1. 先尝试快路径命中已发布治理指标或联邦方案
ontopulse resolve "当前活跃P1告警有多少？" --compact

# 2. 若属开放式调查，先查场景 Playbook 并按 View 收窄范围
ontopulse playbook search "慢查询 超时 告警" --compact
ontopulse playbook show slow-query-timeout-rca
ontopulse schema views --compact
ontopulse schema discover --view sre-rca --compact

# 3. 按需查阅对象定义与概念 Wiki 全文
ontopulse schema show AlertEvent --compact
ontopulse schema wiki AlertEvent --kind object
ontopulse schema wiki AlertEvent --focus "谁负责复核告警？" --json
ontopulse schema wiki AlertEvent --evidence --json

# 4. 查询实例、沿关系多跳遍历、调用只读查询算子
ontopulse query object AlertEvent --id:eq AL-20261221-01 --compact
ontopulse query relation AlertEvent ALERT_BELONGS_TO_APP --id AL-20261221-01 --compact
ontopulse query operator ServiceApp.search_logs \
  --app_name order-settlement-svc \
  --timestamp:gte 2026-12-21T10:00:00Z \
  --timestamp:lte 2026-12-21T10:02:00Z \
  --message:contains timeout --compact
```
