# onto-pulse

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

**开源企业级本体构建与消费平台——让业务人员与 AI Agent 基于同一套已发布口径查数据、读手册、核依据、执行受控动作。**

onto-pulse 直连分散在数据库、湖仓文件、REST API、MCP 服务、代码库和业务文档中的真实资产，无需将业务数据搬运入仓。团队通过自动化挖掘与三方冲突裁决建立可信的业务本体，经 Savepoint 沙箱试算与哈希锁定发布，并面向业务人员和 AI Agent 提供统一的 Web 工作台、CLI 与 MCP 接口。

[快速开始](#快速开始) · [核心能力](#核心能力) · [系统架构](#系统架构) · [CLI 与 MCP](#cli-与-mcp) · [制造集团演练](#制造集团演练) · [文档中心](docs/zh-CN/README.md) · [开发与部署](#开发与部署)

| 按视图分组的本体全景 | 从质量事件追溯到订单和负责人 |
| --- | --- |
| [![工作空间全景](docs/images/company-map.png)](docs/images/company-map.png) | [![质量追溯](docs/images/quality-trace.png)](docs/images/quality-trace.png) |

---

## 核心能力

- **数据保留在源端（Keep Data In Place）**：按需直连 PostgreSQL、MySQL、SQLite、DuckDB/Parquet、REST API（OpenAPI 与免 OpenAPI 声明式 POST）及外部 MCP 服务。控制库只存本体定义、映射、版本与审计证据。
- **统一的业务建模原语**：
  - **业务对象（Objects）**：包含属性定义、主键标识、PII 脱敏标记与多源物理映射。
  - **可执行关系（Executable Relations）**：支持运行时实例级双向图遍历（`foreign_key`、桥表与独立 API Resolver）及目标端过滤。
  - **只读查询算子（Read-Only Query Operators）**：挂载在对象上的参数化实时查询（日志、监控时序、代码检索、诊断接口），声明必填输入组并支持能力探测。
  - **治理指标与联邦计算方案（Metrics & Recipes）**：经过校验的只读 SQL 指标与跨源多步联邦执行方案，由 SQLGlot AST 防火墙保护。
  - **受控写动作（Controlled Write Actions）**：风险分级审批、职责分离（SoD）、提交/审批/执行三点实时复算、防重发声明（ActionClaim）与回执对账。
- **场景手册（Playbooks）与概念 Wiki（Concept Wikis）**：
  - **Playbooks**：面向完整业务场景的整篇操作手册与排障指南（绝不做破坏完整性的 RAG 切片），支持人工沉淀与成功执行轨迹自动提炼。
  - **概念 Wiki**：挂载于对象、关系、查询算子、指标、动作五类原语之上，既面向人可读又面向 Agent 按需查阅；挖掘时自动生成，补充文档重挖后自动反向关联升级，人工编辑后自动锁定（`human_pinned`）防覆盖。
- **证据驱动共治与 Savepoint 发布门禁**：自动对比数据库样本、代码与文档发现三方冲突；P0 冲突硬阻断发布；发布前在数据库 Savepoint 内试算全量指标与评测套件，并通过 SHA-256 Digest 锁定防止漂移。
- **对称的 CLI、MCP 与自动同步 Skills**：`ontopulse` CLI 与 Workspace HTTP / Stdio MCP 采用完全一致的渐进式披露语法。执行 `ontopulse setup` 自动为 Antigravity、Claude Code、Codex、Cursor、OpenCode 同步本地 Skills（`onto-consume`、`onto-mine`、`onto-eval`）。
- **自带 Agent Runtime（BYO Runtime）**：可将本体挖掘、语义审查与评测诊断委派给本机已有的 Antigravity、Claude Code、Codex、Cursor 或自定义 Agent 守护进程，无需维护封闭内置 Agent。

---

## 快速开始

### For Human

从克隆仓库到建立可信的业务本体，按以下 5 步即可跑通（需 Git、Docker Compose；宿主机使用 CLI 需 `uv` 或 Python 3.12+）：

1. **克隆仓库并启动本地服务**：
   ```bash
   git clone https://github.com/Hoswan/onto-pulse.git
   cd onto-pulse
   cp .env.example .env
   docker compose up -d --build --wait
   ```
   打开 **onto-pulse 工作台**：`http://localhost:5173`（健康检查：`http://localhost:8000/health`，OpenAPI：`http://localhost:8000/docs`）。
   > 默认开发配置仅监听 `127.0.0.1`，未设置 `ONTOPULSE_ADMIN_TOKEN` 时允许本机匿名管理。切勿将默认开发配置暴露在公网，生产部署请参阅 [SECURITY.md](SECURITY.md) 与 [部署与运维指南](docs/zh-CN/deployment.md)。

   只想先体验产品，可以直接进入[制造集团演练](#制造集团演练)。以下步骤用于接入自己的数据和 Agent。

2. **一键安装 CLI 并完成统一引导配置**：
   ```bash
   # 在克隆仓库内安装（editable 模式，后续 git pull 自动保持最新）
   ./scripts/install-cli.sh --setup          # 或: make install-cli && ontopulse setup

   # 或无需克隆仓库，直接从 GitHub 全局安装
   uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"
   ontopulse setup
   ```
   `ontopulse setup` 会在单一引导流程内完成服务地址与工作空间选择、连通性校验、自动同步 `onto-consume` / `onto-mine`（L1+L2） / `onto-eval` Skills 到本机 Coding Agent、输出 MCP 接入配置，并检测本地 Agent CLI。

3. **接入本机 Coding Agent 并启动 L1 + L2 完整挖掘**：
   ```bash
   ontopulse daemon start
   ```
   在工作台中接入数据库、湖仓、REST API、代码库或业务文档。守护进程在线后，工作台会自动默认选中 **Agent 完整挖掘 (L1 + L2)**（确定性 L1 结构基线 + Agent 深度 L2 挖掘状态机、前后端校验差异、治理指标、只读算子、概念 Wiki 与场景 Playbook）。

4. **核对证据、Savepoint 试算并发布**：
   进入工作台 **变更评审**。每份候选提案顶部均明确标注来源徽标（**`Agent 完整挖掘 (L1+L2)`** 或 **`仅结构预扫 (L1 · 无 Agent)`**）。裁决 P0 冲突后点击 **试算影响**，通过后点击 **确认发布**。

5. **消费与验证**：
   在工作台 **问答 / 本体图谱 / 知识库** 交互使用，或直接在终端运行 CLI：
   ```bash
   ontopulse schema discover --compact
   ontopulse schema views --compact
   ontopulse eval run --failed-only --json
   ```
   随时运行 `ontopulse --help` 查看完整命令指引。

<details>
<summary>启动排查与停止服务</summary>

- 查看服务状态与日志：`docker compose ps`、`docker compose logs --tail=80 postgres api worker web`。
- 若端口冲突，可在 `.env` 调整 `WEB_PORT`（默认 5173）、`API_PORT`（默认 8000）、`POSTGRES_PORT`（默认 5432）。
- 停止并保留数据卷：`docker compose down`；下次使用 `docker compose up -d --wait` 恢复。

</details>

---

### For Agent

先复制初始化提示词发给 **Antigravity**、**Claude Code**、**Codex**、**Cursor** 或 **OpenCode**：

```text
帮我接入 https://github.com/Hoswan/onto-pulse ：
克隆仓库（如本地尚无）、启动本地服务、安装 `ontopulse` CLI，运行 `ontopulse setup` 完成工作空间配置与 `onto-consume` / `onto-mine` / `onto-eval` Skills 同步，并阅读根目录 `AGENTS.md`。完成后先向我汇报状态，不要擅自执行挖掘或写动作。
```

完成初始化后，按你的目标发送对应提示词：

- **本体挖掘与更新（`onto-mine`，L1 + L2）**：
  > `请使用 onto-mine Skill 对工作空间 <slug> 执行完整 L1 + L2 本体挖掘，合并提交单一提案到变更评审，并列出需要我裁决的 P0 冲突项。`
- **问答查询与业务执行（`onto-consume`）**：
  > `请使用 onto-consume Skill 基于工作空间 <slug> 回答「<你的业务问题或排查目标>」，给出实时数据证据；涉及写动作时先预演并等我确认。`
- **回归评测与修复（`onto-eval`）**：
  > `请使用 onto-eval Skill 对工作空间 <slug> 执行回归评测与语义规范审查，定位失败原因并提交最小修复提案。`

*（Agent 打开仓库后会自动读取 [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md) 中的完整命令协议。）*

---

## 制造集团演练

**哪些订单需要质量部和财务部共同跟进？** 在 AdventureWorks 的样本中，4 笔订单同时进入质量核查和逾期应收清单，待复核余额合计 37,136.51 美元。交集可用于安排核查，无法据此认定缺陷或逾期原因。[查看调查记录](examples/adventure_works/mined/findings.md)

1. 选择 **打开示例空间**。系统扫描微软 AdventureWorks 的裁剪数据和模拟经营记录，核对结构后导入通过 `onto-mine` 生成的[本体提案](examples/adventure_works/mined/proposal.json)。提案按标准流程预检和评审，打开示例无需调用模型。
2. 查看草稿。结构扫描识别了 66 类对象、288 个字段和 113 条关系。Agent 结合 4 份 SQL 和 3 份手册划分领域，标注关系角色并提交了 9 个指标和 3 个只读查询。选择 **核对发布清单**，逐项确认待审内容，再 **试算并发布**。
3. 打开 **本体图谱 → 全景图**。首屏按视图展示全部可见对象，默认隐藏连线。选中[销售订单](docs/images/object-selection.png)可看到它的 9 条直接关系。再次点击该对象或点击画布空白处收起连线。在 **知识库** 阅读[《销售订单》原文](examples/adventure_works/mined/sales-order.md)，了解确认收货和结清货款分别需要哪些凭证。回到图谱选择 **查找关系路径**，查看从收款经发运到售后工单的[跨视图路径](docs/images/relation-path.png)。路径说明对象类型之间如何关联，具体订单还需查询明细。
4. 在 **本体图谱 → 只读查询** 选择查询，点击 **填入示例参数 → 运行查询**。[质量核查](docs/images/quality-trace.png)有 699 行明细，可继续加载。[应收复核](docs/images/receivables.png)有 18 张发票。[系统故障](docs/images/technical-impact.png)涉及 12 笔同步延迟订单。**本体评测** 可核对 9 项指标与 35 条关系断言。
5. 如需独立挖掘，在左上角的工作空间菜单选择 **从示例数据新建空间**，在 **本体挖掘** 中配置运行端、选择来源并开始挖掘。此入口仅接入原始数据、代码和文档。[了解来源和验证方法](examples/adventure_works/README.md)

可以直接阅读五篇示例 Wiki。[销售订单](examples/adventure_works/mined/sales-order.md)串起订货与交付，[应收发票](examples/adventure_works/mined/invoice.md)解释欠款怎么算。[质量事件](examples/adventure_works/mined/quality-case.md)和[生产工单](examples/adventure_works/mined/work-order.md)帮助判断能否把售出的商品追溯到具体批次。[系统故障](examples/adventure_works/mined/incident.md)说明如何区分同步延迟和丢单。

## 系统架构

```mermaid
flowchart LR
  subgraph Sources["异构物理数据源（数据保留在源端）"]
    DB["关系型数据库 (PG / MySQL / SQLite)"]
    Lake["DuckDB / Parquet / CSV"]
    API["REST / OData / POST 接口"]
    MCPIn["外部 MCP 服务"]
    Docs["代码库与业务文档"]
  end

  subgraph Core["onto-pulse 控制与治理平面"]
    Mine["L1+L2 统一本体挖掘\n（确定性基线 + onto-mine Agent Skill）"]
    Gov["冲突裁决与 Savepoint 试算门禁\n（决策档案 + Digest 锁定）"]
    Model["已发布本体资产\n对象 · 关系 · 查询算子\n指标 · 联邦方案 · 写动作\nPlaybooks · 概念 Wiki"]
  end

  subgraph Serve["统一消费平面"]
    Studio["Web 工作台\n本体图谱 · 问答 · 我的待办"]
    CLI["ontopulse CLI + 自动同步 Skills"]
    MCPOut["Workspace HTTP & Stdio MCP"]
  end

  Sources --> Mine --> Gov --> Model
  Model --> Studio
  Model --> CLI
  Model --> MCPOut
```

完整架构解析请阅读 [系统架构与领域模型](docs/zh-CN/architecture.md)。

---

## CLI 与 MCP

`ontopulse` CLI 与 MCP 采用完全对称的渐进式披露命令体系，覆盖初始化、挖掘、目录发现、实例与关系查询、算子调用、Playbook 检索、动作执行、评测与运行端守护进程。

| 任务 | CLI 命令 | MCP 工具 |
| --- | --- | --- |
| 统一初始化与自动同步 Skills | `ontopulse setup` | — |
| 提取 L1 结构基线（供 `onto-mine` 使用） | `ontopulse mine baseline --out baseline.json` | — |
| 直接提问 / 命中指标与方案 | `ontopulse resolve "<问题>"` | `onto_resolve` |
| 查看自定义视图 | `ontopulse schema views` | `onto_schema_discover` → `views` |
| 发现对象、算子与指标目录 | `ontopulse schema discover [--domain <name>] [--view <slug>]` | `onto_schema_discover` |
| 查看对象 / 算子 / 关系详情 | `ontopulse schema show <Object>` / `schema operator <Obj.op>` | `onto_schema_show` / `onto_schema_operator` |
| 查阅概念 Wiki 全文 | `ontopulse schema wiki <name> [--kind <kind>]` | `onto_schema_wiki` |
| 查询对象实例（支持 11 种过滤算子） | `ontopulse query object <Object> --field:op val` | `onto_query_object` |
| 运行时实例级关系遍历 | `ontopulse query relation <Object> <Rel> --id <val>` | `onto_query_relation` |
| 调用只读查询算子 | `ontopulse query operator <Object.op> --param val` | `onto_query_operator` |
| 检索与阅读整篇 Playbook | `ontopulse playbook search "<query>"` / `playbook show <slug>` | `onto_playbook_search` / `onto_playbook_show` |
| 预演、提交与对账受控写动作 | `ontopulse exec plan\|run\|reconcile <Action>` | `onto_action_request` |
| 连接本地 Coding Agent 运行端 | `ontopulse daemon start` | — |

详细命令与参数说明请见 [CLI 与 MCP 命令参考](docs/zh-CN/cli-and-mcp.md) 与 [Agent 与运行端接入指南](docs/zh-CN/agent-integration.md)。

---

## CLI 复核制造集团演练

在仓库根目录运行，按实际空间标识修改 `ws`。最后一条命令通过 CLI 比对五篇 Wiki 的发布正文与归档提案，再读取各页查询结果，用 CSV 独立核查明细、责任人和跨场景交集。

```bash
ws=adventure-works
ontopulse --workspace "$ws" schema discover --json
ontopulse --workspace "$ws" schema wiki SalesOrder --json
ontopulse --workspace "$ws" resolve "质量核查客户数是多少？" --compact
ontopulse --workspace "$ws" query operator QualityCase.trace_exposure --case_code SIM-0524 --limit 200 --json
ontopulse --workspace "$ws" query operator Invoice.review_overdue --as_of_date 2024-07-31 --region France --json
ontopulse --workspace "$ws" query operator Incident.trace_impact --incident_code OPS-010 --json
ontopulse --workspace "$ws" eval run --failed-only --json
ontopulse --workspace "$ws" eval semantic-review --json
python3 examples/adventure_works/verify.py --workspace "$ws"
```

## 文档中心

完整双语文档导航请见 **[docs/zh-CN/README.md](docs/zh-CN/README.md)**（English: **[docs/README.md](docs/README.md)**）：

- [系统架构与领域模型](docs/zh-CN/architecture.md) ([EN](docs/architecture.md))
- [CLI 与 MCP 命令参考](docs/zh-CN/cli-and-mcp.md) ([EN](docs/cli-and-mcp.md))
- [Playbooks 与概念 Wiki 指南](docs/zh-CN/playbooks-and-wikis.md) ([EN](docs/playbooks-and-wikis.md))
- [Agent 与运行端接入指南（Codex / Claude Code / Antigravity / MCP）](docs/zh-CN/agent-integration.md) ([EN](docs/agent-integration.md))
- [生产部署与运维指南](docs/zh-CN/deployment.md) ([EN](docs/deployment.md))
- [决策工作流与治理详解](docs/decision-workflows.md)
- [受控业务动作、审批与对账指南](docs/decision-actions.md)
- [变更日志 (CHANGELOG)](CHANGELOG.md) · [贡献指南 (CONTRIBUTING)](CONTRIBUTING.md) · [安全说明 (SECURITY)](SECURITY.md) · [行为准则 (CODE OF CONDUCT)](CODE_OF_CONDUCT.md)

---

## 开发与部署

- **本地开发环境**：需要 Python 3.12、`uv`、Node.js 22、`pnpm` 10 与 PostgreSQL 17（启用 `pgvector` 与 `pg_trgm`）。
  ```bash
  make up-db
  make setup
  make migrate
  # 在三个终端分别启动：
  make api
  make worker
  make web
  ```
- **代码质量检查**：`make lint`、`make typecheck`、`make test`。
- **生产环境加固**：启用认证（`ONTOPULSE_ENV=production`、高熵 `ONTOPULSE_SECRET_KEY` 与 `ONTOPULSE_ADMIN_TOKEN`）、HTTPS、最小权限只读数据源凭证与定期备份。详见 [生产部署与运维指南](docs/zh-CN/deployment.md) 与 [SECURITY.md](SECURITY.md)。

## 开源协议

基于 [Apache License 2.0](LICENSE) 开源。
