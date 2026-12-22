# onto-pulse

<p align="center">
  <a href="README.md">English</a> | <strong>简体中文</strong>
</p>

**开源企业级本体构建与消费平台——让业务人员与 AI Agent 基于同一套已发布口径查数据、读手册、核依据、执行受控动作。**

onto-pulse 直连分散在数据库、湖仓文件、REST API、MCP 服务、代码库和业务文档中的真实资产，无需将业务数据搬运入仓。团队通过自动化挖掘与三方冲突裁决建立可信的业务本体，经 Savepoint 沙箱试算与哈希锁定发布，并面向业务人员和 AI Agent 提供统一的 Web 工作台、CLI 与 MCP 接口。

[快速开始](#快速开始) · [核心能力](#核心能力) · [系统架构](#系统架构) · [CLI 与 MCP](#cli-与-mcp) · [典型示例](#典型示例) · [文档中心](docs/zh-CN/README.md) · [开发与部署](#开发与部署)

| 业务人员在决策台核对结果 | 建模人员在本体图谱追溯口径与概念 Wiki |
| --- | --- |
| [![决策台显示有效 GMV 为 2,620 元，并解释排除逻辑删除订单的规则](docs/images/oms-desk.png)](docs/images/oms-desk.png) | [![本体图谱展示有效 GMV 与订单对象的依赖关系、实时值和概念 Wiki](docs/images/oms-graph.png)](docs/images/oms-graph.png) |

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
- **对称的 CLI、MCP 与自动同步 Skills**：`ontopulse` CLI 与 Workspace HTTP / Stdio MCP 采用完全一致的渐进式披露语法。执行 `setup` 自动为 Codex、Claude Code、Antigravity、Gemini CLI 同步本地 Skills（`onto-consume`、`onto-mine`、`onto-eval`）。
- **自带 Agent Runtime（BYO Runtime）**：可将本体挖掘、语义审查与评测诊断委派给本机已有的 Codex、Claude Code 或自定义 Agent 守护进程，无需维护封闭内置 Agent。
- **完整中英文双语支持**：Web 工作台一键切换中/英文（`中文 / EN`），后端 API 与结构化错误支持 `Accept-Language`，CLI 支持 `--lang zh|en`，概念 Wiki 生成自动适配工作空间语言。

---

## 快速开始

用内置[订单示例](examples/oms_demo)走通「接入 → 挖掘 → 裁决 → 试算发布 → 核验」，验证有效 GMV 为 **2,620 元**。仅需 Git 与 Docker Compose，无需配置外部模型密钥。

### 1. 启动本地服务

```bash
git clone https://github.com/Hoswan/onto-pulse.git
cd onto-pulse
cp .env.example .env
docker compose up -d --build --wait
```

打开 **onto-pulse 工作台**：`http://localhost:5173`（可在左侧栏底部或登录页随时切换中/英文）。
- 健康检查：`http://localhost:8000/health`（返回 `{"status": "ok"}`）
- OpenAPI 接口文档：`http://localhost:8000/docs`

> 默认开发配置仅监听本机回环地址（`127.0.0.1`），未设置 `ONTOPULSE_ADMIN_TOKEN` 时允许本机匿名管理。切勿将默认开发配置暴露在公网，生产部署请参阅 [SECURITY.md](SECURITY.md) 与 [部署与运维指南](docs/zh-CN/deployment.md)。

### 2. 核对三处分歧并发布

1. 首次打开工作台点击 **用订单示例体验**，系统自动创建 `oms-demo` 工作空间并扫描订单样本、PRD 文档与 ORM 代码。
2. 进入 **本体挖掘**，点击 **试算影响**，按下方依据裁决三处自动识别的分歧：

| 待确认项 | 示例选择 | 核对依据 |
| --- | --- | --- |
| 履约状态码 `9` | 认可建议口径 | 数据样本出现未定义枚举值，代码和文档均未说明 |
| 履约状态码 `3` | 按文档 · 已结算 (`Settled`) | [代码](examples/oms_demo/codebase/oms/models.py)写作归档，示例采用[业务规范](examples/oms_demo/docs/oms_prd_v2.md)定义 |
| 履约子单 `Fulfillment` | 认可建议口径 | 一笔主订单对应多条履约子单，GMV 统一按主订单统计 |

3. 确认 **2 / 2 项检查通过**、有效 GMV 试算值为 **2,620 元**后，点击 **确认发布**。

### 3. 安装 CLI、一键初始化并接入本地 Coding Agent

在宿主机一键安装 `ontopulse`（别名 `opulse`）CLI 并运行统一引导配置（一次完成服务地址、工作空间、连通性校验、自动同步 `onto-consume` / `onto-mine` [L1+L2] / `onto-eval` Skills 到 Antigravity / Claude Code / Codex / Cursor / OpenCode，以及 MCP 配置输出）：

```bash
# 方式 A：在克隆仓库内一键安装（editable 模式，后续 git pull 自动同步最新 CLI）
./scripts/install-cli.sh --setup          # 或: make install-cli && ontopulse setup

# 方式 B：无需克隆仓库，直接从 GitHub 全局安装
uv tool install "git+https://github.com/Hoswan/onto-pulse.git#subdirectory=backend"
ontopulse setup
```

随后启动本机守护进程，把本地 Coding Agent 接入 Studio，按 **`onto-mine` Skill（L1 结构基线 + L2 深度语义/状态机/规则/指标/算子挖掘）** 自动执行完整本体挖掘：

```bash
ontopulse daemon start
```

或直接用 CLI 查询已发布口径（也可零本地 Python 依赖在容器内执行）：

```bash
# 宿主机 CLI（执行 `ontopulse setup --workspace oms-demo` 后）
ontopulse --lang zh --compact --fields resolution,data resolve "有效GMV是多少？"

# 或容器内置 CLI
docker compose exec -T api uv run --no-sync ontopulse --workspace oms-demo \
  --lang zh --compact --fields resolution,data resolve "有效GMV是多少？"
```

```json
{"resolution": "metric_hit", "data": [{"net_gmv_cny": 2620.0}]}
```

*（运行 `ontopulse --help` 查看完整命令指引。任意 Coding Agent 克隆并打开本仓库时会自动读取根目录 [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md)。）*

<details>
<summary>启动排查与停止服务</summary>

- 查看服务状态与日志：`docker compose ps`、`docker compose logs --tail=80 postgres api worker web`。
- 若端口冲突，可在 `.env` 调整 `WEB_PORT`（默认 5173）、`API_PORT`（默认 8000）、`POSTGRES_PORT`（默认 5432）。
- 停止并保留数据卷：`docker compose down`；下次使用 `docker compose up -d --wait` 恢复。

</details>

---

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
    Mine["本体挖掘与漂移引擎\n（内置挖掘 + 外挂 Agent Runtime）"]
    Gov["冲突裁决与 Savepoint 试算门禁\n（决策档案 + Digest 锁定）"]
    Model["已发布本体资产\n对象 · 关系 · 查询算子\n指标 · 联邦方案 · 写动作\nPlaybooks · 概念 Wiki"]
  end

  subgraph Serve["统一消费平面"]
    Studio["Web 工作台（中 / 英）\n决策台 · 本体图谱 · Playbooks · 待办"]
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

`ontopulse` CLI 与 MCP 采用完全对称的渐进式披露命令体系，覆盖目录发现、实例与关系查询、算子调用、Playbook 检索、动作执行、评测与运行端守护进程。

| 任务 | CLI 命令 | MCP 工具 |
| --- | --- | --- |
| 直接提问 / 命中指标与方案 | `ontopulse resolve "<问题>"` | `onto_resolve` |
| 查看业务视角（Views） | `ontopulse schema views` | `onto_schema_views` |
| 发现对象、算子与指标目录 | `ontopulse schema discover [--view <slug>]` | `onto_schema_discover` |
| 查看对象 / 算子 / 关系详情 | `ontopulse schema show <Object>` / `schema operator <Obj.op>` | `onto_schema_show` / `onto_schema_operator` |
| 查阅概念 Wiki 全文 | `ontopulse schema wiki <name> [--kind <kind>]` | `onto_schema_wiki` |
| 查询对象实例（支持 11 种过滤算子） | `ontopulse query object <Object> --field:op val` | `onto_query_object` |
| 运行时实例级关系遍历 | `ontopulse query relation <Object> <Rel> --id <val>` | `onto_query_relation` |
| 调用只读查询算子 | `ontopulse query operator <Object.op> --param val` | `onto_query_operator` |
| 检索与阅读整篇 Playbook | `ontopulse playbook search "<query>"` / `playbook show <slug>` | `onto_playbook_search` / `onto_playbook_show` |
| 预演、提交与追踪写动作 | `ontopulse action exec <name> --dry-run\|--submit` | `onto_action_request` |
| 同步本地 Agent Skills | `ontopulse skill sync`（`setup` 时自动执行） | — |

详细命令与参数说明请见 [CLI 与 MCP 命令参考](docs/zh-CN/cli-and-mcp.md) 与 [Agent 与运行端接入指南](docs/zh-CN/agent-integration.md)。

---

## 典型示例

| 示例项目 | 适用场景 | 重点展示能力 |
| --- | --- | --- |
| [订单管理示例（`examples/oms_demo`）](examples/oms_demo) | 有效 GMV 与订单口径核对 | DB/代码/文档三方冲突裁决、Savepoint 试算门禁、决策台 |
| [冷链召回赔付（`examples/cold_chain`）](examples/cold_chain/README.md) | 跨源赔付测算与财务对账 | PG + Parquet + REST + MCP 联邦计算、两级 SoD 审批、回执对账 |
| [告警根因排查（`examples/alert_rca`）](examples/alert_rca) | SRE 多跳生产故障定位 | 语义 View、双向桥表关系遍历、POST 日志算子、结构化报错、Playbook 与通用限流动作 |
| [SaaS 计费治理（`examples/sim_saas_billing`）](examples/sim_saas_billing) | 订阅计费口径管理 | 多源模型诱导与指标治理 |

---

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
