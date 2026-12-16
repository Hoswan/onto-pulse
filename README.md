# onto-pulse

**让业务人员和 Agent 用同一套规则查数据、核对依据、发起业务动作。**

onto-pulse 是面向企业的开源本体构建与消费系统。团队把分散在数据库、湖仓、API、代码和文档里的业务知识整理成可验证的「活图谱」。

业务人员问「这次召回该赔哪些运单？」就能看到名单、金额和逐票依据。发起赔付后，还可以追问「还有多少钱待核实？」。

[快速开始](#快速开始) · [设计思想](#设计思想) · [冷链召回](#冷链召回) · [接入自己的数据](#接入自己的数据) · [CLI 与 MCP](#cli-与-mcp) · [开发与部署](#开发与部署)

| 业务人员在决策台核对结果 | 建模人员在本体图谱追溯口径 |
| --- | --- |
| [![决策台显示有效 GMV 为 2,620 元，并解释排除逻辑删除订单的规则](docs/images/oms-desk.png)](docs/images/oms-desk.png) | [![本体图谱展示有效 GMV 与订单对象的依赖关系、实时值和计算公式](docs/images/oms-graph.png)](docs/images/oms-graph.png) |

## 快速开始

用内置[订单示例](examples/oms_demo)走完一次「发现分歧 → 试算 → 发布 → 查询」。只需 Git 和带 Compose 的 Docker，无需模型密钥或本地 Agent。

### 1. 启动本地服务

确认 Docker 正在运行，在终端执行以下命令。

```bash
git clone https://github.com/Hoswan/onto-pulse.git
cd onto-pulse
cp .env.example .env
docker compose up -d --build --wait
```

打开 [决策台](http://localhost:5173)。[健康检查](http://localhost:8000/health) 返回 `"status":"ok"` 表示 API 能连接控制库。[API 文档](http://localhost:8000/docs) 可查看请求和返回结构。

> 默认开发配置只监听本机回环地址，未设置管理员密钥时允许匿名管理。请在隔离的开发机使用示例数据。

### 2. 核对示例里的三处分歧

首次打开时点击 **用订单示例体验**。系统自动创建 `oms-demo` 工作空间，扫描订单数据、业务规范和代码。若已选中其他空工作空间，示例会加载到该空间。页面显示「本地助手离线」也可以继续。

在「待确认变更」点击 **试算影响**。展开证据，按下表处理示例中的三项。每次选择后系统都会重新试算。

| 待确认项 | 本次示例的选择 | 核对依据 |
| --- | --- | --- |
| 履约状态码 `9` | 认可建议口径 | 样本出现了未定义值，代码和文档都没有对应含义。接入真实数据时应向业务负责人核实 |
| 履约状态码 `3` | 按文档 · 已结算 (Settled) | [代码](examples/oms_demo/codebase/oms/models.py)写作归档，示例采用[业务规范](examples/oms_demo/docs/oms_prd_v2.md)的定义 |
| 履约子单 `Fulfillment` | 认可建议口径 | 一笔主订单可拆成多张履约子单，统计交易额时按主订单计算 |

### 3. 发布并验证第一个答案

看到 **2 / 2 项检查通过**、有效 GMV 试算值为 **2,620 元**后，点击 **确认发布**，在弹窗中确认。回到决策台，输入「有效GMV是多少？」并点击 **查看结果**。

可以直接用[主订单样本](examples/oms_demo/lake/t_ord_main.csv)验算。排除已逻辑删除的订单 5004，剩余三笔的金额从分换算为元，得到 `(125000 + 48000 + 89000) ÷ 100 = 2620`。

想让 Agent 复核同一结果，在仓库根目录运行容器内置的 CLI。若使用了其他空间，请替换 `oms-demo`。

```bash
docker compose exec -T api uv run --no-sync ontopulse --workspace oms-demo \
  --compact --fields resolution,data resolve "有效GMV是多少？"
```

```json
{"resolution": "metric_hit", "data": [{"net_gmv_cny": 2620.0}]}
```

<details>
<summary>启动排查和停止服务</summary>

- 页面打不开时，用 `docker compose ps` 查看四个服务的状态，用 `docker compose logs --tail=80 postgres api worker web` 检查启动日志。
- 若端口已占用，可在 `.env` 中调整 `WEB_PORT`、`API_PORT`、`POSTGRES_PORT`，默认分别为 5173、8000、5432。重新执行启动命令，访问对应的新端口。
- 「确认发布」不可用时，检查是否还有待裁决的分歧或未通过的检查。修改候选方案后需要重新试算。
- 执行 `docker compose down` 可停止服务并保留数据卷。下次用 `docker compose up -d --wait` 继续。

</details>

## 设计思想

这里的**本体**是团队共同维护的业务定义。它描述「订单」有哪些字段、订单与履约子单怎样关联、有效 GMV 如何计算，以及谁能对哪些对象执行什么操作。

图谱之所以是**活的**，是因为对象绑定了可查询的数据源。业务记录变化后，同一个已发布口径会读到新结果。来源结构变化时，巡检可以标记受影响的方案。受控动作取得回执后，下一次查询也能区分已确认、待核实和尚未发送的对象。

| 原则 | 在 onto-pulse 中如何实现 |
| --- | --- |
| **Keep Data In Place** | 按需到源端读取业务数据，优先在源端筛选和聚合。控制库保存定义、映射、版本和必要的证据 |
| **联邦查询** | 用同一计算方案组合数据库、湖仓、REST 和 MCP。支持跨源匹配、排除、左连接、分组、比率及同比环比 |
| **渐进式披露** | CLI 与 MCP 先尝试命中已发布的指标或方案。需要深挖时，再按需读取对象目录、字段和有限明细 |
| **自带 Agent Runtime** | 可接入 Codex 或自定义运行端进行本体挖掘、评测诊断和修复提案。负责人核对分歧、检查影响并决定是否发布 |
| **受控执行** | 查询和写入分开授权。动作绑定规则、审批岗位和目标系统，发送前复算，事后按申请号查回执和审计记录 |

## 冷链召回

[冷链示例](examples/cold_chain/README.md)演示更完整的业务流程。假设运输途中多次超温，业务人员想知道哪些运单应赔、赔多少，以及哪些赔付已被财务接收。

1. **建立口径**。比对业务规范和旧代码，确认只计有效签收单，累计超温至少 30 分钟，属于有效召回批次且未被豁免。
2. **跨源计算**。从 PostgreSQL 读取运单，按运单汇总 Parquet 温控记录，匹配 REST 召回名单，用 MCP 工具排除豁免单。最终得到 101、107、108 三票，共 **3,100 元**。
3. **审批执行**。整批申请按示例规则需两级审批。若申请时明确授权自动续办，Worker 在获批后复算。名单或金额变化会使原申请失效。
4. **追问进度**。若只提交 B 批，财务已收单但回执待核实，系统会把这 900 元单独列出，避免再次发送。

| 同一批运单的进度 | 应赔 | 已确认收单 | 待核实 | 尚未发送 |
| --- | ---: | ---: | ---: | ---: |
| 初次查询 | 3,100 元 | 0 元 | 0 元 | 3,100 元 |
| B 批回执不明 | 3,100 元 | 0 元 | 900 元 | 2,200 元 |
| 按原申请号完成对账 | 3,100 元 | 900 元 | 0 元 | 2,200 元 |

冷链实验使用独立环境、合成数据和模拟财务系统。回执代表目标系统确认收单，实际到账需另行核对。可查看[七轮独立 Agent 验收记录](docs/validation-2026-12-16.md)和[审批、对账与异常恢复指南](docs/decision-actions.md)。

## 接入自己的数据

新建独立工作空间，从一个能用现有报表核实的业务问题开始。先接入回答它所需的最少数据，再逐步扩展。

| 目标 | 从哪里开始 | 可以做什么 |
| --- | --- | --- |
| 接入数据和规范 | 决策台 → 接入数据 | 用只读账号连接 PostgreSQL、MySQL、SQLite、DuckDB、湖仓文件、REST 或 MCP。补充代码、文档，核对字段和业务含义 |
| 维护对象和指标 | 本体工作台 → 本体目录、指标口径、变更评审 | 查看映射和证据，导入已有 Turtle 本体，导出 OWL / R2RML，处理候选变更 |
| 验证发布质量 | 本体工作台 → 质量评测 | 固定样本核对数值或编号。动态数据可用历史月份、非负或唯一性规则、独立来源对账 |
| 查询业务结果 | 决策台 | 按批次、区域或时间等已定义条件提问，查看依据、下钻明细、筛选并导出 CSV / Excel |
| 执行业务动作 | 本体工作台 → 业务动作 | 配置提交条件、权限和审批级别。发布后从查询结果发起申请，在「我的待办」处理审批、执行和回执核对 |
| 管理访问和追溯 | 平台设置 | 配置岗位、行级范围、助手与运行端、漂移告警，查阅审计日志 |

当答案标为「仅供探索」或「数据不完整」时，先补齐条件、检查来源或提交反馈。只有已发布的问法、别名和参数覆盖了问题，系统才能复用相应口径。

## CLI 与 MCP

查询已发布的本体用**消费凭据**，委托 Agent 挖掘和评测用**运行端凭据**。按照 [Agent 接入指南](docs/agent-integration.md)安装本机 CLI 并配置 `demo` 后，可在同一工作空间尝试以下命令。

| 任务 | CLI | MCP 工具 |
| --- | --- | --- |
| 直接提问 | `ontopulse --profile demo resolve "有效GMV是多少？"` | `onto_resolve` |
| 查看可用对象 | `ontopulse --profile demo schema discover` | `onto_catalog` |
| 了解订单字段 | `ontopulse --profile demo schema show Order` | `onto_schema_show` |
| 只取三行指定字段 | `ontopulse --profile demo query Order --fields id,total_amount_cents --limit 3` | `onto_query_object` |
| 查看本人的动作申请 | `ontopulse --profile demo action mine` | `onto_action_request` |

动作需要额外授权。`--dry-run` 只预演，`--submit` 正式申请，提交时加 `--resume` 才授权获批后自动执行。MCP 动作工具需为相应岗位凭据显式开启。

更多示例见[调用工作空间 MCP](docs/agent-integration.md#mcp)和[接入 Codex 或自定义运行端](docs/agent-integration.md#接入-codex-或自定义-agent-runtime)。

## 开发与部署

- **本地开发**。准备 Python 3.12、uv、Node.js 22、pnpm 10 和 PostgreSQL 17（含 `vector`、`pg_trgm`）。可用 `make up-db` 单独启动数据库。运行 `make setup`、`make migrate`，再在三个终端分别运行 `make api`、`make worker`、`make web`。详见[贡献指南](CONTRIBUTING.md)。
- **数据边界**。控制库可能保留统计、枚举样本、评测结果和动作证据。文件上传、Git 检出、日志和模型上下文也可能包含业务数据。即使运行端在本机，模型请求仍可能发往外部。接真实数据前请阅读[安全说明](SECURITY.md)。
- **规模与时点**。跨源方案最多 24 步，单个对象步骤最多 10,000 行。大表优先在源端聚合。多个来源可能有不同的数据时间，水位检查不能保证跨源事务快照。参见[实测范围与限制](docs/validation-2026-12-14.md)。
- **生产部署**。启用认证和 HTTPS，配置独立密钥、最小权限、备份和发布检查。升级前核对数据库迁移及未完成申请。详见[部署、发布与升级](docs/decision-workflows.md)和[业务动作指南](docs/decision-actions.md)。

## 许可证

[Apache License 2.0](LICENSE)
