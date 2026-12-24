# CloudPulse SaaS 订阅与账单业务规范 (PRD v2.3)

## 1. 核心业务对象定义

### 1.1 EnterpriseAccount (企业客户 / 租户账户)
对应底层物理表 `t_ent_account`。企业客户分为三个等级：`VIP`、`ENT`、`SMB`。
所有报表查询必须默认过滤逻辑删除记录（`is_deleted = 0`）。
字段 `owner_email` 属于高敏 PII 客户联系方式，严禁向普通销售或外部 AI Agent 暴露。

### 1.2 SubscriptionContract (订阅合同)
对应底层物理表 `t_sub_contract`，通过 `account_id` 关联到企业客户。
PRD 约定的合同生命周期状态仅包含三种：`ACTIVE`（生效中）、`PAST_DUE`（逾期宽限期）、`CHURNED`（已流失）。

### 1.3 InvoiceLedger (财务账单)
对应底层物理表 `t_inv_ledger`，通过 `contract_id` 关联到订阅合同。状态包括 `PAID`、`OPEN`、`VOID`。

## 2. 财务指标口径规范

### 2.1 Active MRR (有效月经常性收入)
财务官方口径：**仅统计 `status = 'ACTIVE'` 且 `is_deleted = 0` 的订阅合同**，单位为美元（`mrr_cents / 100.0`）。
逾期 (`PAST_DUE`) 与试用 (`TRIAL`) 合同不计入官方 Active MRR。

## 3. VIP 客户 SLA 与法务冻结说明
VIP 客户享有 7x24 小时 15 分钟响应 SLA，并配备专属技术客户经理（TAM）。
如发生合同纠纷，需由法务团队走工单冻结开票，账单状态置为 `VOID`。
