# 系统架构与领域模型

<p><a href="../architecture.md">English</a> | <strong>简体中文</strong></p>

## 1. 设计理念

onto-pulse 围绕五项核心工程原则构建：

1. **数据保留在源端（Keep Data In Place）**：业务原始数据保留在源数据库、湖仓、API 与 MCP 服务中，无需搬运入仓；控制库仅保存语义定义、物理映射、版本快照与治理审计证据。
2. **人与 Agent 共用同一套口径**：业务人员在决策台看到的指标和规则，与 AI Agent 通过 CLI / MCP 调用的是完全一致的已发布定义与护栏。
3. **证据驱动的共治裁决**：自动交叉比对数据库真实样本、应用代码与业务规范文档，将分歧附带精确出处呈现在评审台，解决全部 P0 冲突后方可发布。
4. **渐进式披露（Progressive Disclosure）**：Agent 先从领域 View 或 `resolve` 快路径切入，仅在需要深入排查时按需拉取 Schema、概念 Wiki、Playbook、对象明细、关系边或查询算子。
5. **默认安全执行**：只读查询由 SQLGlot AST 防火墙与 PII 脱敏保护；外部写动作强制经过权限隔离、风险分级审批、三点复算、防重发声明与回执对账。

---

## 2. 统一领域模型

onto-pulse 使用 **四类可执行核心原语**、**两类分析计算资产** 与 **两类结构化知识资产** 完整描述业务领域：

| 类别 | 原语 / 资产 | 职责 |
| --- | --- | --- |
| **核心执行原语** | **业务对象（`OntologyClass`）** | 业务实体（如 `Order`、`ServiceApp`、`DbTable`），含属性类型、主键 `identifier_field`、PII 标记、平滑别名与多源物理映射。 |
| | **可执行关系（`OntologyRelation`）** | 运行时可双向遍历（`outgoing` / `incoming`）的对象连接，支持外键（`foreign_key`）、多对多桥表（`bridge_class`）与独立邻接接口（`api_resolver`），支持目标端过滤。 |
| | **只读查询算子（`QueryOperator`）** | 挂载在对象上的参数化实时查询（如 `ServiceApp.search_logs`、`ServiceApp.search_code`），支持 REST GET/POST、MCP 工具或 SQL 模板，并显式声明必填输入契约（`required_inputs` / `required_input_groups`）。 |
| | **受控写动作（`ActionDefinition`）** | 受审批与护栏保护的外部写操作，同时支持资金/批次对账模式（`mode="summarize"`）与通用运维动作模式（`mode="generic"`）。 |
| **分析计算资产** | **治理指标（`MetricDefinition`）** | 经过只读校验的聚合指标（如 `net_gmv_cny`），维护与上游对象的血缘关系。 |
| | **联邦计算方案（`ExecutionRecipe`）** | 最多 24 步的确定性跨源编排方案（单对象步上限 10,000 行），可组合 PG、DuckDB/Parquet、REST 与 MCP 数据。 |
| **结构化知识资产** | **场景手册（`Playbook`，`kind="playbook"`）** | 面向特定业务场景的整篇操作手册/排障指南，保留全文完整性不做分块破坏。 |
| | **概念 Wiki（`Concept Wiki`，`kind="wiki"`）** | 挂载于对象、关系、查询算子、指标、动作五类原语上的完整说明文档。 |

面对百~千级对象规模，系统提供 **业务视角（`OntologyView`）** 将相关对象、关系、算子、指标与动作按业务域（如 `sre-rca`、`finance-close`）收敛分组。

---

## 3. 全生命周期流转

```mermaid
flowchart TD
  A["1. 接入与扫描源\n（RDBMS / DuckDB / REST / MCP / 代码 / 文档）"] --> B["2. 本体挖掘\n（内置确定性挖掘 + 外挂 Agent Runtime）"]
  B --> C["3. 冲突裁决与语义审查\n（决策档案 + SoD 禁自审 + 6 条规范检查）"]
  C --> D["4. Savepoint 沙箱试算与 Digest 锁定\n（实时指标 + 评测套件 + SHA-256）"]
  D --> E["5. 原子发布与版本快照\n（8 张表事务提交 + 一键回滚）"]
  E --> F["6. 统一消费与持续观测\n（决策台 / CLI / MCP / 漂移巡检 / 轨迹评测）"]
  F -->|源端漂移或补充新文档| B
  F -->|成功排障与执行轨迹| G["自动提炼 Playbook"]
```

### 挖掘与冲突发现
- 自动扫描表结构、样本枚举分布、ORM 代码、SQL 与 Markdown 规范文档。
- 自动识别数据库样本、代码与文档三方不一致，并生成附带来源锚点的 `DecisionDossier`。
- 自动为五类原语合成或反向关联升级概念 Wiki，并严格尊重 `human_pinned` 人工锁定保护。

### Savepoint 试算门禁与原子发布
- 试算阶段在 PostgreSQL `SAVEPOINT` 内真实应用待发布变更、执行全量治理指标与 `EvalScenario` 评测套件、生成 SHA-256 Digest 后安全回滚。
- 正式发布在行级锁保护下校验零未决 P0 冲突、`base_version`、`source_digest` 与 `preview_digest`，原子提交并生成完整 8 表 `OntologyRevision` 快照支持一键回滚。
- 支持纯文案/描述修改的 `SAFE_METADATA_KEYS` 轻量通道、`aliases` 平滑重命名以及 `retire_at` 定时退场（到期自动返回 `RESOURCE_RETIRED` 隔离错误预算）。

---

## 4. 运行时执行与韧性机制

### 分层查询执行
1. **Tier 1 — 治理口径快路径（`resolve`）**：优先命中已发布的治理指标或跨源联邦计算方案，直接返回可审计的确定性结果。
2. **Tier 2 — 结构化对象、关系与算子查询**：
   - `query instance`：支持 11 种过滤算子（`eq`、`ne`、`in`、`contains`、`starts_with`、`like`、`gt`、`gte`、`lt`、`lte`、`is_null`），SQL 侧统一 `ESCAPE '\'` 安全转义，远程源支持参数下推、游标/偏移分页与聚合汇总（`--rollup`）。
   - `query relation`：支持外键、桥表与邻接 API 的双向实例遍历及目标端过滤。
   - `query operator`：调用前先校验 `required_inputs` 与 `required_input_groups`（`any_of`、`exactly_one_of`、`at_most_one_of`），缺参立即给出可执行 CLI 修复建议。
3. **Tier 3 — 联邦 DuckDB + SQLGlot AST 防火墙**：阻断任何写语句和 `SELECT *`，对消费凭据强制注入行级范围条件，并自动脱敏 PII 列。

### 连接器韧性与观测
- **结构化错误分类（`ConnectorErrorCode`）**：将 HTTP 异常及 HTTP 200 JSON 业务错误统一映射为标准错误码（`UPSTREAM_TIMEOUT`、`RATE_LIMITED`、`AUTH_EXPIRED`、`MISSING_REQUIRED_INPUT`、`CIRCUIT_OPEN` 等），并按 `Accept-Language` 输出中/英文 `error` 与 `suggestion`。
- **熔断与并发隔板**：连续故障自动熔断保护，限制单源最大并发连接。
- **凭证与会话复用**：OAuth2 Token TTL 内存缓存 + MCP HTTP 会话池复用。
- **能力探测（Capability Probe）**：支持 `$now` 样本占位符，自动探测多字段×多算子与关系遍历可用性，并将健康结果回写至契约元数据。
- **漂移巡检与指数退避**：Worker 定期巡检源端语义指纹，漂移时自动置受影响方案为 `stale` 并去重生成 `DRIFT_REINDUCE` 提案；持续失效源自动执行指数退避避免刷屏重试。

---

## 5. 中英文双语架构（i18n）

- **前端（`frontend/src/i18n.tsx`）**：基于 React Context 的 `useI18n()` 提供 `zh` / `en` 即时切换并持久化至 `localStorage`，同步更新 `<html lang>`、页面标题、数字/时间格式，并在所有 API 请求中携带 `Accept-Language`。
- **后端（`backend/src/ontopulse/core/i18n.py`）**：中间件从请求头 `Accept-Language` 写入 `ContextVar`，驱动结构化错误与建议的双语本地化；工作空间 `Namespace.language` 控制挖掘自动生成概念 Wiki 的默认语言。
- **CLI（`--lang zh|en` / `ONTOPULSE_LANG`）**：自动在每次请求发送 `Accept-Language` 并支持保存到 Profile 配置。
