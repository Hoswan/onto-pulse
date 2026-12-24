# AdventureWorks 制造集团

**如果采购的一批链条存在风险，哪些经销商需要核查，谁负责跟进？**

演练使用微软虚构制造企业 [AdventureWorks OLTP](https://github.com/microsoft/sql-server-samples/tree/f0c567a6bd948c94685f3b7fbe6fedbebfe1c883/samples/databases/adventure-works/oltp-install-script) 的裁剪数据。上游许可见 [Microsoft MIT License](LICENSE.txt)。员工用代号展示。质量事件、调查窗口、责任指派、业务规则和审批动作由本项目设计。该样本不能用于推断真实事故、实际损失或召回名单。

## 体验路径

1. 启动工作台后在空白空间选择制造集团示例。它会建立独立空间 `adventure-works`，扫描本地数据、SQL 和业务文档，将结构基线和预置业务规则合并成一份提案。首次体验无需模型密钥、外部网络或在线 Agent。重复加载会打开已有提案或图谱。已有自有数据的同名空间不会被覆盖。
2. 核对客户数、销售额和模拟复核动作。选择 **试算并核对发布结果**，对照预期后确认发布。**本体图谱** 以五个视图展示 24 类对象和 31 条关系。实线表示已发布的关系，虚线表示视图共用对象。可从员工进入采购、销售或质量追溯，再沿动词逐步查看关联对象。
3. 选择 **沿零件追溯到客户**。点击一条记录，在表格下方查看订单、涉及车型及证据。**问答** 可以复算“待核查客户数是多少？”和“待核查销售额是多少？”。在 **本体评测** 中展开检查，复核结果、引用和 12 个关键关系端点。
4. 选择 **预演批次复核** 并提交申请。独立审批人使用该空间的审批者授权登录，在 **我的待办** 核对并批准，申请人返回待办执行。审批授权可由管理员在平台设置中创建。演练仅写入本地申请、回执及审计记录，无外部写入。模拟审批不代表质量部已核实批次。

[公司全景](../../docs/images/company-map.png) · [质量追溯](../../docs/images/quality-trace.png) · [本体挖掘](../../docs/images/mining-page.png) · [本体评测](../../docs/images/checks.png)

## 业务依据和期望结果

| 路径 | 可复核的事实 |
| --- | --- |
| 组织与人员 | 在岗部门、班次和岗位。质量负责人 AW-211、采购员 AW-250 和订单销售代表承担不同职责。 |
| 采购与供应 | 事件 SIM-0524 → 采购行 706 → 采购单 310 → Varsity Sport Co. → 链条 952。 |
| 生产与库存 | 按有效物料清单的零件和整车两个角色找到使用该链条的车型。工单与库存仅提供核查线索。 |
| 销售与客户 | 2024 年 5 月经销订单，按下单时有效的直接装配关系筛选。按订单归属确定销售代表。 |
| 质量追溯 | 699 条明细、82 笔订单、81 个客户账户、15 名销售代表。待核查销售额为 1,924,864.14 美元。 |

客户按账户 ID 去重。同一客户可以对应多名跟进人。销售额按明细去重后汇总折后行金额，不含税费和运费。原始数据缺少实际批次与产品序列号的绑定，仍需质量部核对。详见[核查规则](docs/quality.md)、[计算 SQL](codebase/exposure.sql) 和[样本定义与发布检查](../../backend/src/ontopulse/mining/adventure.py)。

## CLI 复核

在工作台发布后执行以下命令。CLI 应连接同一服务。

```bash
ontopulse --workspace adventure-works schema discover --view 05-quality --json
ontopulse --workspace adventure-works resolve "待核查客户数是多少？" --compact
ontopulse --workspace adventure-works query operator QualityCase.trace_dealers --case_code SIM-0524 --limit 200 --json
ontopulse --workspace adventure-works eval run --json
```

## 重建与验证

仓库随附 24 个 CSV 文件，共 26,774 条记录。原始 23 张表保留必要字段，裁剪为在岗人员、当前有效物料、关联经销商、2024 年 5 至 6 月的经销订单及工单、2024 年采购记录和采购单 310。额外一张表为模拟质量事件。业务数据由本地 DuckDB 直接读取。

```bash
# 可选。按固定上游提交重新生成，或加 --source DIR 从原始 CSV 目录离线构建
python examples/adventure_works/build.py
git diff -- examples/adventure_works/lake examples/adventure_works/sources.sha256
```

[校验清单](sources.sha256) 记录上游文件摘要。回归测试在已迁移的测试库上运行 `cd backend && uv run pytest tests/test_adventure_works.py`。
