# onto-pulse

面向企业的开源本体构建与消费系统。业务人员在**决策台**提问、核对数字、处理分歧。系统将获批的对象、指标、规则和计算方案保存在 PostgreSQL 中，按需从数据源读取业务记录。工程师可以在**本体工作台**查看图谱、映射、证据和评测。

[从决策到业务动作](docs/decision-actions.md) · [冷链六源复现指南](examples/cold_chain/README.md) · [验收结果与生产差距](docs/validation-2026-12-14.md) · [部署边界](SECURITY.md) · [参与开发](CONTRIBUTING.md)

## 第一次使用

在本地开发机安装 Docker Compose 后执行以下命令。项目默认仅将服务端口映射到本机回环地址。

```bash
git clone https://github.com/Hoswan/onto-pulse.git
cd onto-pulse
cp .env.example .env
docker compose up -d --build
```

打开 [工作台](http://localhost:5173)，在空工作空间点击「用订单示例体验」。本地示例无需配置模型。

1. 点击「试算影响」，核对主订单金额与履约拆单。在有争议的地方查看证据。有可执行备选项时可直接选用文档或代码口径，重新试算。
2. 查看检查结果后确认发布。输入“有效GMV是多少？”可得 **2,620 元**。两项预置检查中一项专门验证这个数。
3. 在自己的工作空间接入只读数据源，默认扫描后整理规则。已有口径能回答的问题直接显示结果。暂未覆盖的问题可交给本地助手建立计算方案。仅供探索或数据不完整的答案不应用于直接决策。

「添加对账值」接受来自独立报表的预期数值，适合首次发布前的固定样本。若把线上结果保存为检查，先独立核对它。固定样本会随数据变动而失效。在「本体工作台」的「质量评测」中可查看、维护检查并区分候选试算与线上评测。自动检查主要覆盖可读性、引用与路由。

## 从结果发起审批

在「本体工作台 → 业务动作」绑定已验证的计算方案、目标系统、提交条件和岗位权限。发布后，符合条件的用户可在决策结果上直接申请。审批人与申请人通过「我的待办」完成复核和执行，回执可在「平台设置 → 审计日志」追溯。详见[冷链赔付示例与执行限制](docs/decision-actions.md)。

## 运行与升级

本地开发需要 Python 3.12、uv、Node.js、pnpm 10、PostgreSQL 17 及 vector 和 pg_trgm。`make up-db` 可仅启动数据库。执行 `make setup` 和 `make migrate` 后，在三个终端分别运行 `make api`、`make worker`、`make web`。默认开发模式未设置管理员令牌时不要求登录。请使用隔离的开发环境。

- 数据库变更前备份控制库、加密密钥和上传目录。在 backend 目录运行 `uv run alembic upgrade head`。迁移 `e36d874c9951` 包含会话、审计、行过滤、审批和告警表。迁移 `8dff52435895` 增加动作策略、证据和防重记录，旧版未执行的审批需重新申请。手工创建指标、导入本体、定义动作、认证方案都会生成待评审提案。旧草案缺少基线信息时需要重新生成。历史版本无法从迁移前的数据倒推。
- 生产环境设置 `ONTOPULSE_ENV=production`、独立的随机 `ONTOPULSE_SECRET_KEY`（至少 32 字符）和 `ONTOPULSE_ADMIN_TOKEN`，并配置专用源账号、访问边界和备份。工作台支持按岗位登录和企业 OIDC，生产环境需 HTTPS。见[分岗与接入](docs/decision-workflows.md)。
- 发布接口在生产模式要求先调用同一变更的 `/preview` 并提交返回的 `digest`。预览使用全部未拒绝项，发布时相应传 `approve_all_pending=true`。未裁决分歧、旧基线、试算摘要变化、检查失败都会阻止发布。版本恢复会再过当前检查并产生一个新版本，只恢复定义。
- 建议试点开启 `ONTOPULSE_REQUIRE_BUSINESS_CHECKS=true`。默认关闭时，缺少精确业务样本会显示提示，仍可发布。开启后要求有效的业务检查，发布还会核对本次变更的指标和方案是否有对应检查。可用动态不变量、历史月份和独立来源对账。

## CLI 与自定义 Agent

在仓库根目录执行 `source backend/.venv/bin/activate`。在「本体工作台」的「Agent 接入」中签发消费密钥。用 `--key-stdin` 可在终端隐藏输入。以下示例假设已接入并持久化了对应业务空间。

```bash
ontopulse setup --url http://localhost:8000 --workspace coldchain --key-stdin
ontopulse resolve "有效签收货值是多少？" --compact
ontopulse schema discover --compact
ontopulse schema show Shipment
ontopulse query Shipment --status DELIVERED --fields id,lot --limit 20 --offset 0 --compact
ontopulse query ask "有效签收货值是多少？" --trace
ontopulse query ask "B 批召回赔多少？" --trace
ontopulse query Shipment --rollup '{"keys":["lot"],"sums":["loss_cny"]}'
```

先用 `resolve` 查已发布口径，未命中时再取目录、单个对象结构和必要字段。检查 `incomplete`、`has_more`。优先用 `--cursor` 传回 `next_cursor`，无游标时用 `next_offset`。对象每页最多 200 条，跨源集合方案最多 24 步、单个对象最多 10,000 条。超限或发现缺页时，应缩小范围或增加受控的源端聚合。

「平台设置」可生成专用运行端密钥。请使用单独的操作系统账号和工作目录，在同一 Python 环境执行以下命令。可在该目录准备获准使用的规范、代码与本地 CLI。

```bash
ontopulse --profile agent setup --url http://localhost:8000 --workspace coldchain --key-stdin
ontopulse --profile agent daemon status
ontopulse --profile agent daemon start
```

守护进程会发现 PATH 中的 Codex 等运行端。也可在启动前设置 `ONTOPULSE_CUSTOM_RUNTIME_CMD`，包装程序从最后一个命令行参数读取任务提示，通过环境中的服务器地址、工作空间、任务 ID 和短期令牌调用 CLI。标准输出最后一行是 JSON，包含本次生成的 `changeset_id`、`eval_run_id`（按任务类型）与 `summary`。无新增的挖掘任务可返回 `{"no_changes":true,"summary":"已覆盖现有口径"}`。服务端核对任务和产物归属。运行端提交提案，由人决定是否发布。

## MCP 接入

|入口|配置与可用工具|
|---|---|
|工作空间 HTTP|`POST /api/v1/namespaces/{slug}/mcp`，请求头 `X-Grant-Key`。消费端有 `onto_resolve`、`onto_catalog`、`onto_schema_show`、`onto_query_object`、`onto_retrieve`、`onto_report_trace`。管理端另有动作工具。|
|stdio|运行 `ontopulse-mcp`，进程需连接同一个控制库并具备相同的解密配置。设置 `ONTOPULSE_WORKSPACE` 和 `ONTOPULSE_GRANT_KEY`，管理认证开启时必须提供工作空间密钥。共 9 个工具，另含搜索、遍历和受限 SQL。|
|旧版 HTTP|`POST /api/v1/mcp` 保留管理端搜索、遍历、检索、SQL 和反馈工具。新客户端优先使用工作空间入口。|

## 业务数据留在哪里

PostgreSQL、MySQL、SQLite、DuckDB 和本地湖仓文件可按需查询，REST GET 和 MCP 只读工具可参与受控集合运算。当前已测试的组合与限制见[验收报告](docs/validation-2026-12-14.md)。跨源读取时间可以不同。

控制库会存储结构、映射、统计、评测结果和反馈。默认保留部分枚举值。接入时可选择最小化模式（`scope_filter.profile_values="none"`、`index_content=false`）减少样本和正文留存。上传文件、Git 检出、查询中间结果、评测预览、日志及模型上下文有独立的生命周期。使用本机 CLI 也可能调用远端模型。接入真实业务前请核对每个存储面和数据接收方。

## License

[Apache-2.0](LICENSE)
