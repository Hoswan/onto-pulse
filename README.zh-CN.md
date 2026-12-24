# onto-pulse

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

**开源企业级本体构建与消费平台——让业务人员与 AI Agent 基于同一套已发布口径查数据、读手册、核依据、执行受控动作。**

onto-pulse 直连分散在数据库、湖仓文件、REST API、MCP 服务、代码库和业务文档中的真实资产，无需将业务数据搬运入仓。团队通过自动化挖掘与三方冲突裁决建立可信的业务本体，经 Savepoint 沙箱试算与哈希锁定发布，并面向业务人员和 AI Agent 提供统一的 Web 工作台、CLI 与 MCP 接口。

[快速开始](#快速开始) · [核心能力](#核心能力) · [系统架构](#系统架构) · [CLI 与 MCP](#cli-与-mcp) · [制造集团演练](#制造集团演练) · [文档中心](docs/zh-CN/README.md) · [开发与部署](#开发与部署)

| 公司全景与共用对象 | 从质量事件追溯到订单和负责人 |
| --- | --- |
| [![公司全景](docs/images/company-map.png)](docs/images/company-map.png) | [![质量追溯](docs/images/quality-trace.png)](docs/images/quality-trace.png) |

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

**一批链条疑似有问题，哪些经销商需要核查，应该找谁？** 这个演练使用微软虚构企业 AdventureWorks 的公开样本。质量事件与审批流程为模拟设定。[查看数据来源、业务规则和重建步骤](examples/adventure_works/README.md)。

1. 在空白工作台点击制造集团示例，系统会创建独立空间 `adventure-works`。无需自备数据、Agent 或模型密钥。
2. 核对客户数、销售额和模拟动作，点击 **试算并核对发布结果**。核对 81 家客户和 1,924,864.14 美元的待核查销售额，确认后发布。
3. 在 **本体图谱** 浏览组织、采购、生产、销售、质量五个业务视图。沿共用的员工、产品和订单查看 24 类对象及 31 条关系。点击 **沿零件追溯到客户** 查看 82 笔订单和 15 名销售代表。缺少批次绑定时只能圈定待核查范围。
4. 在 **问答** 复算指标，在 **本体评测** 查看 2 个问答场景和 12 项关系检查。预演并提交批次复核后，由另一位审批人在 **我的待办** 确认。执行仅产生模拟回执，可在审计记录中追溯。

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
| 查看业务视角（Views） | `ontopulse schema views` | `onto_schema_views` |
| 发现对象、算子与指标目录 | `ontopulse schema discover [--view <slug>]` | `onto_schema_discover` |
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

发布后在同一服务复核质量追溯结果。

```bash
ontopulse --workspace adventure-works schema discover --view 05-quality --json
ontopulse --workspace adventure-works resolve "待核查客户数是多少？" --compact
ontopulse --workspace adventure-works query operator QualityCase.trace_dealers --case_code SIM-0524 --limit 200 --json
ontopulse --workspace adventure-works eval run --json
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
