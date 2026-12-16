# 业务查询、发布与接入

## 给业务人员

进入决策台，选择业务域后直接提问。用结果上的范围、明细、计算过程和读取时间核对口径。手机可以展开单行看完整字段。表头排序，搜索框筛选，CSV 和 Excel 导出筛选后的全部页。遇到「需要确认范围」或「数据不完整」时先调整问题或提交反馈。前端不会把每次临时判断自动发布为通用规则。

## 给建模和评审人员

在「数据源」接入资料，默认扫描后自动挖掘。也可以取消自动挖掘，进入「本体挖掘」选择已就绪的来源和挖掘方式，再点击「开始挖掘」。内置挖掘无需连接助手。

「本体挖掘」显示待确认的变更，评审人员也可以在决策台直接处理分歧。状态码可以选用代码或文档中的定义，指标有两套可执行 SQL 时可以选择原始报表或文档过滤口径。选择会改变候选提案，试算和确认发布分开进行。缺少可用备选方案时，打开「变更评审」查看证据。

发布后，管理员可在「本体图谱」追溯对象、关系和指标。「本体评测」默认展示评测结果。点击「开始评测」检查已发布版本，使用记录下拉框区分线上评测与候选试算。需要调整检查规则时再打开「评测场景」。

## 给工作空间管理人员

先执行数据库迁移。工作台通过 `POST /api/v1/session` 将凭据换成有效期 8 小时的 HttpOnly 会话。生产环境需 HTTPS，浏览器写请求带 `X-Onto-Client: studio`。密钥只在登录时提交。API 与 CLI 仍支持显式凭据。没有设置管理员密钥的本地开发实例允许匿名管理，不能用于多人分岗。

|身份|主要用途|
|---|---|
|consumer|查询、查看依据、反馈，支持表、列和行范围。可申请并执行明确授权的决策动作|
|data_engineer|管理来源、运行端和定义提案，能读取工作空间数据，不能发布|
|steward|裁决、发布、审批动作、维护检查、看审计，能读取工作空间数据|
|admin|独立管理凭据，签发和撤销工作空间权限|
|runtime|注册、心跳、领取任务，执行时使用短期任务凭据|

在「平台设置 → 用户与权限」中可签发岗位凭据。API 创建消费凭据时，`row_filters` 可接受多张表，例为 `{"orders":{"region":["华东"],"tenant_id":[42]}}`。表名或远端对象名用小写，同列多个值取并集，不同列取交集。设置行范围后未列出的资源拒绝读取。SQL 在聚合前施加条件，REST 和 MCP 在控制服务内核验返回行，缺少策略字段则拒绝返回。使用行权限的账号只能用受控方案、指标或对象读取业务结果。源系统仍应独立限制实际可读记录，特别是远端接口返回预聚合值时。

企业登录使用授权码、PKCE 和验证过的 ID Token。配置 `ONTOPULSE_OIDC_ISSUER`、`ONTOPULSE_OIDC_CLIENT_ID`、`ONTOPULSE_OIDC_CLIENT_SECRET`、`ONTOPULSE_OIDC_REDIRECT_URI`，回调路径为 `/api/v1/session/callback`。`ONTOPULSE_OIDC_GRANTS` 是以用户 sub 为键、已启用工作空间授权 UUID 为值的 JSON 对象。每个 sub 目前映射一份授权。撤销授权后会话失效。「平台设置 → 审计日志」展示最近 250 条记录，审计存于控制库。记录使用共享管理密钥的操作时身份统一为 admin。

在「业务动作」配置规则，发布后从决策台的查询结果发起申请。默认由另一位授权人在「我的待办」审批，原申请人确认执行。也可按金额配置低风险自动批准和两级审批。申请时显式授权自动续办后，Worker 会在批准后复核并执行一次。详见[动作权限、规则和异常处理](decision-actions.md)。

## 方案和检查

已发布方案用 `question_patterns` 定义完整问法，指标用 `synonyms`。路由优先精确问法，再用语气词归一、同义表达和范围解析。多义和未绑定的显式参数会提示澄清。覆盖范围取决于已发布定义，开放式探索结果需另行验证。声明可选参数时，在 recipe 的 payload 内设置以下字段。单表指标省去 `step`，过滤落到 SQL 的主表。复杂嵌套指标应提交专用方案。

```json
{
  "parameters": {
    "lot": {"step": "signed", "field": "lot"},
    "region": {"step": "signed", "field": "region"},
    "tier": {"step": "clients", "field": "tier"},
    "month": {"step": "signed", "field": "signed_at", "type": "month"},
    "period": {"step": "signed", "field": "signed_at", "type": "range"}
  }
}
```

`month` 接受 `2026-11`，`period` 接受 `2026-11-01/2026-11-30`，含首尾两日。在自然语言中可用「2026-11-01 至 2026-11-30」。也可配置 `required`、`values`、`sample`。必填参数需要可用于试算的样例。过滤条件不会覆盖已固化的限制。

|计算|参数与处理|
|---|---|
|object_query.rollup|`{"keys":["region","dt"],"month":"dt","sums":["amount"]}` 在 SQL 源端分组，附带 count|
|group_by|input 与相同分组字段，对已取回的跨源结果计算，month 使用年月|
|left_join|input、right、key、right_key、columns，例为 `{"waiver":"reason"}`。右键重复报错|
|ratio|input、numerator、denominator、as，分母为零时返回空值|
|period_change|input、keys、month、field、months、as。输入月份用 YYYY-MM，months 选 1 或 12，缺期不补零|

对象步骤的 `as_of` 指定带时区的业务时间列，以返回行中最大时间为水位。`max_age_seconds` 限制可接受延迟，最后一步 `max_skew_seconds` 限制各源水位偏差。要求核验时缺水位会中止。读取时间不能证明来源已同步，主键游标也不保证跨源事务快照。单列主键在输出中可用时支持游标。无主键来源仍使用偏移量，联邦中间结果单步上限为 10,000 行。

检查默认 `fixed`，适合静态测试集。`scope.mode=historical` 配合 `scope.params.month` 固定结算月，`live` 适用于持续更新的数据。支持 `unique`、`nonnegative`、`lte`、`item_count`、`value_equals`、`ids_equal`、`row_count`。`reconcile` 指定独立指标的 question、reference_field 和 tolerance，需要来源 ID 无交集。对同一目标存在固定样本时保留固定摘要校验。动态目标在发布时重算规则，检查与候选定义变化仍需重新试算。

## 连接和告警

安装可选驱动用 `cd backend && uv sync --extra warehouses --extra dev`。容器部署时 API 和 worker 的镜像都需要相应驱动。Hive 用 `hive://`，ClickHouse 用 `clickhousedb://`，StarRocks 用 `mysql+pymysql://`，Snowflake 用 `snowflake://`，传入配置的 url 字段。请使用专用只读账号。多源查询通过分步对象方案组合，不能把这些方言的 SQL 任意混写。

SAP OData v4 通过 OpenAPI 描述接入，按 value 和同路径 @odata.nextLink 分页。通用 REST 与 MCP 可在接入页的高级选项填 `{"pagination":{"items":"items","next":"next_token","param":"cursor","max_pages":50}}`。双向 TLS 使用服务端可读的 ca_cert、client_cert、client_key。oauth2 对象支持 token_url、client_id、client_secret、scope，通过客户端凭据按请求取令牌。只读 GET 对限流和部分 5xx 做有界重试。MCP 工具调用与写动作不自动重试。

worker 读取 `ONTOPULSE_ALERT_CHANNELS` 的 JSON 数组。机器人元素含 kind 和 url，kind 可选 feishu、wecom、dingtalk、slack。邮件使用 kind=email 以及 host、port、from、to、username、password，端口使用字符串，默认 465。未配置时只保留站内告警。当前所有渠道接收实例级告警，配置前确认接收者有权查看全部工作空间的对象名称。失败后退避重试，最多 6 次，多渠道部分失败时可能重复送达。

## 部署、发布与升级

1. 生产部署设置 `ONTOPULSE_ENV=production`、独立随机的 `ONTOPULSE_ADMIN_TOKEN` 和 `ONTOPULSE_SECRET_KEY`（至少 32 字符）。API、Worker 和 stdio 进程需要一致的解密配置。使用 HTTPS、专用源账号和隔离的存储目录。更多边界见[安全说明](../SECURITY.md)。
2. 需要减少样本和正文留存时，将数据源范围设置为 `scope_filter.profile_values="none"`，并关闭 `index_content`。同时检查上传文件、Git 检出、查询中间结果、评测预览、日志与外部模型收到的内容。
3. 试点建议启用 `ONTOPULSE_REQUIRE_BUSINESS_CHECKS=true`。默认关闭时，缺少精确业务检查会显示提示，仍可发布。开启后要求有效的业务检查，发布时还会核对本次变更的指标和方案是否有对应检查。把线上结果保存为固定检查前，先用独立报表核对。
4. 生产模式的发布 API 要求先对同一变更调用 `/preview`。试算覆盖所有未拒绝项，发布时提交返回的 `digest` 和 `approve_all_pending=true`。未裁决分歧、旧基线、试算摘要变化或检查失败会阻止发布。恢复版本会重新执行当前检查并发布一个新版本，只恢复定义，不能撤销外部写入。
5. 升级前先处理未完成的动作申请，备份控制库、加密密钥和上传目录。停用旧版本进程后，在 `backend` 目录执行 `uv run alembic upgrade head`，同步更新 API、Worker、控制台和客户端。Docker Compose 中 API 启动时会自动迁移。

| 迁移 | 影响 |
| --- | --- |
| `e36d874c9951` | 引入会话、审计、行过滤、审批和告警表。旧草案缺少基线时需重新生成，历史版本无法从迁移前的数据倒推 |
| `8dff52435895` | 增加动作策略、证据和防重记录，旧版未执行的审批需重新申请 |
| `b34cb4ea831e` | 增加续办授权和 MCP 动作开关，原有脚本需显式使用 `--submit` 申请。详见[动作升级说明](decision-actions.md#上线与升级) |
