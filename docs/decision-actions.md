# 从决策到业务动作

决策台展示经验证的业务结论。授权用户可以从结果直接发起申请，审批人与申请人在「我的待办」处理。动作定义与每次执行分开授权。设计参考 Palantir Foundry 的[提交条件](https://www.palantir.com/docs/foundry/action-types/submission-criteria)与[动作日志](https://www.palantir.com/docs/foundry/action-types/action-log)。

## 冷链召回示例

冷链规范要求有效签收、累计超温至少 30 分钟、属于有效召回批次并排除豁免。计算方案从 PostgreSQL、Parquet、REST 与 MCP 读取业务数据。文档与旧代码用于核对定义。系统先按运单汇总温控事件，再匹配名单、计算货值。示例给独立登记的本地模拟财务接口提交 101、107、108 三票，金额依次为 1,200、900、1,000 元。

1. 管理员在「平台设置 → 用户与权限」给售后专员和财务复核员分别签发业务查询和业务审批凭据。每人使用独立身份，保存密钥后关闭页面。
2. 在「本体工作台 → 业务动作」选择已验证的召回计算方案和财务接口。将对象编号列表、总金额、逐项明细映射到 `shipment_ids`、`total_cny`、`lines`。配置回执字段 `receipt_id`。
3. 在定义中选择申请和审批岗位，并分别限定到售后专员和财务复核员的授权。示例另设 A、B 批次、每票大于零、整份清单最多 3,500 元且每票限执行一次。这些是演示约束，企业应按真实制度设定。
4. 在决策台核对提案、试算、确认发布。发布仅保存定义。随后查询“冷链召回应赔哪些运单？”并核对金额与名单。点击「发起赔付」提交审批。申请覆盖该次查询的**全部**结果，筛选显示不改变申请范围。仅处理 B 批时，直接提问“B 批召回赔多少？”。
5. 财务复核员在「我的待办」查看条件、明细和说明，可批准或填写原因拒绝。默认由原申请人在有效期内再次确认执行。申请时勾选自动执行后，批准即触发后台复核与执行。系统向财务接口发出一次请求，并按配置核验回执。
6. 在「平台设置 → 审计日志」按申请编号、回执或动作名称查询。展开处理记录可见问题、版本、每步记录数、摘要、身份、处理时间与回执。「我的申请」保留本人最近 50 条记录，审计页读取最近 250 条工作空间动作并按权限筛选。

## 配置规则

`POST /api/v1/namespaces/{slug}/actions` 提交变更提案。使用 `replace_id` 指定原定义可提交同名修订，停用也要按变更流程发布。策略示例见 [actions.py](../examples/cold_chain/actions.py)。以下片段是定义中的 `policy` 字段，省略授权 ID 表示范围覆盖整个列明的岗位。生产使用前应限定授权范围。

```json
{
  "recipe": "cold_recall_payout",
  "bindings": {"shipment_ids":"ids", "total_cny":"amount", "lines":"items"},
  "submit_roles": ["consumer"],
  "review_roles": ["steward"],
  "conditions": [
    {"scope":"summary","field":"amount","op":"lte","value":3500,"label":"单次赔付不超过 3,500 元"},
    {"scope":"each","field":"loss_cny","op":"gt","value":0,"label":"每票赔付大于 0 元"},
    {"scope":"each","field":"lot","op":"in","value":["A","B"],"label":"仅受理 A、B 批次"}
  ],
  "once_per_object": true,
  "ttl_minutes": 30,
  "receipt_field": "receipt_id"
}
```

|环节|服务端校验|
|---|---|
|定义|限定同一工作空间、同一本体域的已验证 `summarize` 方案。固定方案摘要、目标配置摘要，校验参数结构及绑定。外部挖掘任务不能创建、发布或执行动作。|
|推导|仅完整、非空、授权范围内的结果可申请。明细编号唯一，逐项加总与汇总一致。`bindings` 仅输出指定的 `ids`、`count`、`amount` 或 `items`，其中 `items` 每项仅含 `id` 与 `amount`。|
|规则|所有条件同时满足。`summary` 检查总额或数量，`each` 检查每一行。支持 `eq`、`in`、`gt`、`gte`、`lt`、`lte`。字段缺失、值不可比较或参数不符合 JSON Schema 时拒绝。关系、排除和累计条件在已评审的只读方案里计算。|
|岗位|`submit_roles` 管申请与执行，`review_roles` 仅接受业务审批或管理员。可用 `submit_grants` 和 `review_grants` 再限定授权 UUID。岗位和授权范围须同时满足。查询岗位只能执行显式授权的结果动作。|
|复算|申请、批准、执行三个时点均用申请人当前授权重读数据。版本、计划、来源、权限、范围、逐票结果或参数失效时阻断，需重新查询申请。申请人与审批人不能是同一身份或共用一份岗位凭据。执行时再校验审批凭据。|
|执行|由原申请人执行，或由其在提交时授权后台代为执行。请求行加锁，发送前先提交状态与可选的对象占用记录。启用 `once_per_object` 后，同一工作空间、动作名称与对象编号组合只能占用一次，跨申请、范围和定义版本生效。|
|回执|写入 REST 时传递 `Idempotency-Key`，值为申请 UUID。配置回执字段后，响应需含该顶层字段的非空字符串或整数。无法确认时进入待核实状态，无自动重发。|

## 分级审批与自动执行

默认需要一位独立审批人。可在动作定义里另设以下策略，发布后生效。示例参数来自冷链 CLI 实验，每笔申请的限制均在审批前校验。

|申请总额|示例处理|条件|
|---|---|---|
|0 元以上至 1,000 元|规则批准|设置 `auto_approve_up_to=1000`，绑定已验证方案、指定申请授权、逐对象防重及回执字段，且每票金额均为正|
|超过 1,000 元至 2,500 元|一位财务复核员审批|复核员在 `review_grants` 中|
|超过 2,500 元至 3,500 元|两级顺序审批|设置 `second_review_above=2500`，指定互不重叠的 `review_grants`、`second_review_grants`。两人均需符合审批岗位要求，申请人不能审批|
|超过 3,500 元或任一提交条件不满足|禁止提交|不会自动拆单或降低审批级别|

阈值针对单次申请。跨批次累计限额、关联申请合并和防拆单需由企业另行落实，配置低风险自动审批前尤其要考虑这一点。不同凭据能证明授权分离，无法判断持有人是否同一自然人。

申请默认有效 30 分钟，可设 1 至 1,440 分钟。查询凭证从推导时起另行计时。独立动作可使用手动参数，业务查询角色只能申请已授权的结果动作。自动执行需要绑定计算方案、逐对象防重和回执字段，且申请人须在本次申请明确授权。

## CLI、API 与 MCP

各岗位在自己的会话中操作。以下示例使用 `jq` 选取一个动作的凭证，避免写入命令行参数。遇到 `blocked`、范围不明、结果不完整或缺少凭证时停止，先查明原因。

```bash
# 售后专员查询，检查范围和逐票依据
result=$(ontopulse --json query ask "冷链召回应赔哪些运单？")
printf '%s' "$result" | jq '{answer,scope,evidence,actions:[.actions[]? | del(.token)]}'
token=$(printf '%s' "$result" | jq -er '.actions[] | select(.name=="recall_payout") | .token') || exit 1

# 纯预演。核对明细、条件和审批级别后再明确提交
printf '%s' "$token" | ontopulse --json exec recall_payout --dry-run --decision-token -
printf '%s' "$token" | ontopulse --json exec recall_payout --submit --resume --decision-token -
unset result token

# 用返回的申请号设置 REQUEST_ID。等待超时后可按原编号继续查询
ontopulse --json action mine
ontopulse --json action wait "$REQUEST_ID" --timeout 300
ontopulse --json action status "$REQUEST_ID"
```

`--dry-run` 不创建申请。仅 `--submit` 创建正式申请。加上 `--resume` 授权后台在审批完成后按原申请人的权限复算并执行一次。CLI 退出不撤销授权。若未选此项，批准后由原申请人执行 `ontopulse exec recall_payout --request-id "$REQUEST_ID"`。查询凭证、权限、方案、范围与金额均由服务端核对，调用方无法替换清单。

```bash
# 每一级审批人独立查看待办、证据与当前权限，确认后填写实际审批意见
ontopulse --json action inbox
ontopulse --json action status "$REQUEST_ID"
ontopulse --json action approve "$REQUEST_ID" --note "$REVIEW_NOTE"
# 如有分歧则改用 action reject "$REQUEST_ID" --note "$REVIEW_NOTE"
ontopulse --json action audit "$REQUEST_ID"
```

- PostgreSQL 在审批事务提交后通知 Worker。其余 Worker 可通过行锁跳过正在处理的申请，丢失通知时仍会扫描持久化队列。`action wait` 定期读取状态，未授权自动执行时等到批准，已授权时等至执行结束或需要处置。超时仅结束等待，任意客户端可在有权限时用原编号接续。系统不恢复已经退出的模型进程。
- `query ask` 和 `resolve` 可追问“B 批召回已经赔了多少钱？”“冷链召回还有多少钱没赔？”。已确认、待核实、尚未发送互斥。执行事实仅覆盖当前授权、当前匹配的对象，已确认金额来自原申请明细。追问结果不发动作凭证。原问题的 `actions[].outcomes` 同时列出三类金额。完整历史按申请号追溯。
- API 路径以 `/api/v1/namespaces/{slug}` 为前缀。`POST exec/action` 的 `dry_run`、`submit`、`request_id` 三选一，`resume` 仅配合 `submit`。`GET action-requests` 查待办，`?mine=true` 查本人申请。`GET action-requests/{id}` 看状态，`POST action-requests/{id}/approve?approve=true` 批准，传 `false` 拒绝。`GET action-history/{id}` 按权限查关联审计，`POST action-requests/{id}/reconcile` 对账。业务结果看 `ok` 与 `state`。
- HTTP 与 stdio MCP 提供 `onto_exec_action` 与 `onto_action_request`。后者支持 `inbox`、`mine`、`status`、`approve`、`reject`、`audit`、`reconcile`。岗位凭据默认关闭 MCP 动作能力，须显式启用 `mcp_actions`。工具复用调用者的权限和同一套审批规则。

## 对账与故障处理

- 可为原目标配置 `receipt_path`，例如 `/receipts/{request_id}`。同一目标的 GET 应返回原 `request_id`、与完整原始请求体一致的 `params`、`status: "confirmed"` 及配置的回执字段。授权续办的申请缺回执时会自动查询一次。未能确认时保留占用并进入待核实，禁止重发。
- 独立复核人可对待核实或发送中超过 5 分钟的申请运行 `ontopulse action reconcile "$REQUEST_ID"`。若对方明确返回同编号、同参数、无回执、`status: "not_executed"` 且 `final: true`，才释放占用并允许重新申请。超时、404 或参数不匹配都不能证明未执行。
- 原目标无法自动核实时，独立复核人须先查外部账本。已确认收单可用 `action reconcile "$REQUEST_ID" --receipt "$RECEIPT" --note "$EVIDENCE"` 人工补录。无确证时继续冻结。系统不自动冲正，回滚本体无法撤销外部写入。

## 上线与升级

- 先处理未完成申请，备份控制库和加密密钥，停止旧进程。在 backend 目录执行 `uv run alembic upgrade head`，同步更新 API、CLI、MCP、控制台和 `ontopulse-worker`。迁移 `8dff52435895` 会使旧版未执行审批失效，`b34cb4ea831e` 增加续办和 MCP 动作开关。原有自动化需将旧的建单调用改为 `--submit`。升级后旧凭证或审批摘要校验失败须重新推导和申请。
- 为写接口单独设置最小权限账号。目标系统须核对对象状态、额度及幂等键。跨源读取和外部写入之间没有分布式事务。回执表示目标系统确认收单，银行清算需要独立凭证。
- 控制库加密存储执行参数与决策证据，包括必要的对象编号和金额。历史事件中的说明、身份、时间和回执为明文，不要填写密钥或敏感信息。审计库需独立配置保存策略、访问隔离和防篡改归档。共享管理员密钥只能识别为同一身份。

本轮分级审批和失败恢复结果见[冷链 CLI 验收记录](validation-2026-12-16.md)。

## 2026-12-15 验收记录

按[复现指南](../examples/cold_chain/README.md)运行两次，每次创建独立的实验库和模拟账本。两次从合成六源扫描开始，使用仓库保存的挖掘与修复提案，实际运行试算、发布、联邦读取、CLI、权限校验和外部 HTTP 请求。未调用新的在线模型或真实财务服务。

|检查|结果|
|---|---|
|浏览器操作|管理员配置动作并发布 v7。售后专员查到 3 票、3,100 元，财务复核员在独立会话批准。原申请人在 390 像素宽的视口刷新登录会话后确认执行，审计页显示申请编号与对应回执。|
|账本复核|浏览器与接口两次实验各写入一笔。逐项核对了运单编号、金额、总金额和请求编号，且申请、审批、执行与回执能用同一编号关联。|
|CLI 分批申请|只查询 B 批，服务端生成运单 107、900 元的申请，拒绝后不产生写入。|
|权限和结果变化|未授权身份、替换令牌、改写参数、金额超限、豁免清单变化、合计相同但单票金额交换均被拦截。|
|并发防重|两个独立批准的申请覆盖同一组运单，其中一个申请重复执行。三个并发请求只产生一笔财务请求。之后单独查询 B 批也不可重复执行。|
|自动测试|34 项通过，包含撤销审批人授权、过期、缺回执时不重复发送。前端构建、Ruff、Pyright、冷链 6 项检查、数据库备份恢复与迁移校验均通过。|

前端沿用 Damir Sokolovsky 的 [unslop](https://github.com/heydamir/unslop) 设计指导（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)），按中文业务页面调整了导航、确认与处理记录。
