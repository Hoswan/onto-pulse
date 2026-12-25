# AdventureWorks 制造集团

**订单 51092 应该交给谁核查？** 销售代表 AW-289 负责订单，采购员 AW-250 核实供货记录，质量负责人 AW-211 核实批次，应收会计 AW-242 对账。此单有 19,770.56 美元待复核。只看经销商当前负责人，在 82 笔质量核查订单中有 44 笔会找错订单销售代表。

[销售订单](mined/sales-order.md) · [应收发票](mined/invoice.md) · [质量事件](mined/quality-case.md) · [系统故障](mined/incident.md) · [生产工单](mined/work-order.md)

[调查记录](mined/findings.md) · [运行与输入摘要](mined/run.json) · [CLI 调用记录](mined/calls.ndjson) · [预检](mined/dry-run.json) · [原始提案](mined/proposal.json) · [提交回执](mined/submit.json)

## 数据与提案来源

示例归档了一次独立 Codex 会话使用 [`onto-mine`](mined/onto-mine.md) 从空白工作空间完成的挖掘。Agent 通过 CLI 获取结构基线、读取数据源样本、核对 SQL 和业务手册，再提交一份统一提案。为了兼容已有调用，任务指定了三个只读查询的名称和参数、九个指标的名称，并在提交前核对了应收查询的快照日期限制。旧提案、既有 Wiki 和评测答案均未提供给挖掘会话。输入文件摘要、Skill 摘要和提案校验值见[运行记录](mined/run.json)。

| 阶段 | 可核查的结果 |
| --- | --- |
| 输入 | [微软虚构制造企业 AdventureWorks OLTP](https://github.com/microsoft/sql-server-samples/tree/f0c567a6bd948c94685f3b7fbe6fedbebfe1c883/samples/databases/adventure-works/oltp-install-script) 的 23 张裁剪表和 43 张模拟表，共 43,095 条记录。另有 4 份项目编写的 SQL 和 3 份演练手册，明确给出了调查条件。上游许可见 [MIT License](LICENSE.txt)。 |
| L1 扫描 | `schema discover` 和 `mine baseline` 生成 364 项。包括 66 类对象、113 条关系、179 篇概念说明、3 份手册和 3 条过滤规则。CSV 关联来自推断，非空引用在当前快照中全部命中。 |
| L2 挖掘 | 11 个领域，66 个对象、113 条关系、10 条规则、9 个指标、3 个只读查询、3 份手册和 191 篇主 Wiki，另有 3 项待核验的业务约束，共 398 项。每个对象、关系、指标和查询均有主 Wiki。员工代号被标为敏感字段。来源没有可验证的写入接口，提案不含动作。 |
| 发布验证 | [验证脚本](verify.py)通过 CLI 读取已发布的查询结果，按 CSV 独立复算。9 个评测场景覆盖指标口径与 35 条关系断言。 |

提案提交时，9 个指标与 3 项业务约束需要评审。装配清单只有生效起日，缺少当前有效的凭证，质量查询仅提供候选明细。运维查询还需单独核实两件事。第一，消息主题是否由对应服务订阅。第二，客户账户是否存在，处置记录能否对上同一次故障和部署。本次窗口内的 13 条延迟记录均可核对，后续数据仍应逐次验证。

视图根据对象的 `domain_tag` 自动分组，示例没有预建视图。不同的来源、挖掘目标或模型可能产生不同的领域划分。原始数据缺少零件序列号与批次绑定，无法确认实际缺陷、损失或事故根因。

## 使用示例数据

- **打开示例空间**。系统扫描数据源，核对文件摘要、对象、字段绑定、敏感标记及关系方向，再将已归档的 Agent 提案绑定到当前空间。选择 **核对发布清单**，确认待审项后 **试算并发布**。导入不会调用模型。评测用例在提交后加载。若已有旧版示例，系统将保留原空间并为新版另建空间。再次打开同一版本会复用已有提案。
- **从示例数据新建空间**。管理员在左上角工作空间菜单选择此项，仅接入 `lake/`、`codebase/` 和 `docs/`。在 **本体挖掘 → 配置运行端** 连接 Agent，再选择来源，点击 **开始本体挖掘**。如需独立验证，可将运行端的文件访问范围限定在这三个目录。

草稿和发布后的全景图使用相同的展示规则。示例空间展示 66 类对象，默认隐藏全部 113 条连线。选中[销售订单](../../docs/images/object-selection.png)后，图上只显示它的 4 条视图内关系和 5 条跨视图关系，右侧可查看相关指标。再次点击对象或点击画布空白处即可收起。试试 **查找关系路径**，从「收款」途经「发运单」找到「服务工单」。沿线能看到应收发票和销售订单扮演的角色。箭头表示关系定义的方向，可以逆向查找。

[工作空间全景](../../docs/images/company-map.png) · [关系路径](../../docs/images/relation-path.png) · [本体挖掘](../../docs/images/mining-page.png) · [本体评测](../../docs/images/checks.png)

## 从图谱到调查清单

发布后在 **本体图谱 → 查找关系路径**，从收款经发运单到服务工单，可看到路径还经过应收发票和销售订单。要确认订单是否符合条件，打开 **只读查询**，选择算子并点击 **填入示例参数 → 运行查询**。

| 查询 | 本次结果 | 注意事项 |
| --- | --- | --- |
| [零件质量异常](../../docs/images/quality-trace.png) | `SIM-0524`，699 行，82 笔订单，81 个客户，净额 1,924,864.14 美元 | 按订单上的代表跟进。净额是核查范围，不能计作损失。 |
| [逾期应收](../../docs/images/receivables.png) | 截至 2024-07-31，18 张发票，余额 207,275.51 美元 | 扣除收款和贷项。仅支持该快照，区域填 `*` 表示全部。 |
| [同步延迟](../../docs/images/technical-impact.png) | `OPS-010`，13 条延迟记录去重后 12 单，涉及 11 个客户 | 同一应用、同一消息实例，窗口含起点不含终点。延迟不能证明丢单。 |

按订单号交叉复核，51092、51104、51116、51152 同时进入质量与应收清单，余额合计 37,136.51 美元。51690 同时进入故障和应收清单，余额 1,268.25 美元。调查顺序可以据此调整，因果判断仍需要额外证据。

### 一张工单为什么会被算好几次

在 [生产工单](mined/work-order.md) 中，一张工单对应一次生产任务。它可以有多道工序。只看有工序记录的 2,762 张工单，登记数量合计 61,946 件。若先连上每条工序再对工单数量求和，就会得到 96,118 件。多出的 34,172 件来自重复计数。需要按工单编号去重，直接对数量值去重也会把同样数量的不同工单合并。

下面的 DuckDB 查询在本目录下即可复算。两列使用相同的工单集合，登记数量不能当作合格入库量。

```sql
WITH routes AS (
    SELECT work_order_id, count(*) AS steps
    FROM read_csv_auto('lake/operation.csv')
    GROUP BY work_order_id
)
SELECT count(*) AS jobs, sum(w.quantity) AS order_units,
       sum(w.quantity * r.steps) AS units_if_counted_per_step
FROM read_csv_auto('lake/work_order.csv') w
JOIN routes r ON r.work_order_id = w.id;
```

## CLI 复核

在仓库根目录运行。将 `ws` 替换为已发布的示例空间标识。最后一条命令会通过 CLI 比对上述五篇 Wiki 的正文与归档提案，读取所有分页并用原始 CSV 复算。独立重挖的空间可能有不同的正文和查询接口，可先用 `schema discover` 查看实际目录。

```bash
ws=adventure-works
ontopulse --workspace "$ws" schema discover --json
ontopulse --workspace "$ws" schema wiki SalesOrder
ontopulse --workspace "$ws" schema wiki Invoice --focus "关闭工单会改变欠款吗？" --json
ontopulse --workspace "$ws" schema wiki Incident --evidence --json
ontopulse --workspace "$ws" resolve "质量核查客户数是多少？" --compact
ontopulse --workspace "$ws" query operator QualityCase.trace_exposure --case_code SIM-0524 --limit 200 --json
ontopulse --workspace "$ws" query operator Invoice.review_overdue --as_of_date 2024-07-31 --region France --json
ontopulse --workspace "$ws" query operator Incident.trace_impact --incident_code OPS-010 --json
ontopulse --workspace "$ws" eval run --failed-only --json
ontopulse --workspace "$ws" eval semantic-review --json
python3 examples/adventure_works/verify.py --workspace "$ws"
```

## 重建与验证

仓库随附 66 个 CSV 文件，共 43,095 条记录。原始 23 张表保留必要字段，裁剪为在岗人员、当前有效物料、关联经销商、2024 年 5 至 6 月的经销订单及工单、2024 年采购记录和采购单 310。其余 43 张表包括模拟质量事件和由 [simulate.py](simulate.py) 生成的 42 张经营和技术模拟表。业务数据由本地 DuckDB 直接读取。

```bash
# 只重建 42 张经营和技术模拟表，无需联网
python examples/adventure_works/simulate.py
# 可选。按固定上游提交重新生成，或加 --source DIR 从原始 CSV 目录离线构建
python examples/adventure_works/build.py
git diff -- examples/adventure_works/lake examples/adventure_works/sources.sha256
```

[校验清单](sources.sha256) 记录上游文件摘要。回归测试在已迁移的测试库上运行 `cd backend && uv run pytest tests/test_adventure_works.py`。
