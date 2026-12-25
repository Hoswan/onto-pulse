# 销售订单

客户向集团订货时，销售代表要知道谁订、何时订、由谁跟进。销售订单把一次订货归在同一个订单号下，记录客户账户、下单时的销售代表和销售区域。每种商品买了几件、折后多少钱，要看这张单的销售明细（`SalesLine`）。

## 一张单、几行货、多少件
每个不同的订单号 `sales_order.id`计一张单。客户账户（`Customer`）回答谁下单，再由账户查到经销商（`Dealer`）。订单名下每个明细编号记录一种商品在这次订货中的数量与折后净额。假设一张单有两行，分别买三辆车和两个头盔，就是一单、两行、五件。若只有车款符合零件筛查，核查件数为三，金额也只取车这一行，不能把两顶头盔算进去。核实一行归哪张单时，把明细的 `sales_order_id` 与订单号对上，见 exposure.sql 第 13–18 行。

同一客户再次订货会产生另一张订单，统计客户仍只算一个。报价可经销售报价（`Quotation`）对照，但现有资料没有确认报价转成订单的必经步骤，也没有订单取消、结案或审批履历，无法判断哪张单已获批或被撤销。

## 谁跟进，按哪一天判断
《零件质量异常的影响核查》第 2–3 步要求由订单上的销售代表（`SalesOrderSellerEmployee`）跟进。经销商今天的负责人可能已经换人，即使两人不同，也不能用今天的负责人改写历史订单。按客户合并清单时保留原订单与代表的对应，如果同一客户涉及多名代表，手册未指定唯一牵头人。区域也取订单上的销售区域（`Territory`），不能用客户的当前归属替代（collections.sql 第 9–15 行）。

订单中 `ordered_at` 是下单时刻，`due_at` 记录订单期限，`shipped_at` 记录发出时间。三者描述不同环节。查收款期限用应收发票（`Invoice`）的 `due_on`，查收货证据沿发运单（`Shipment`）找配送事件（`DeliveryEvent`）。货物发出后仍可能没有签收记录。反过来，签收也不能代替付款凭证。

## 三个部门看到同一张单时
**质量按商品查。** 质量事件（`QualityCase`）从采购行找到可疑零件，沿装配用料明细（`AssemblyPart`）查直接装配品。再对照订单下单时刻和命中商品。SIM-0524 查 2024 年 5 月 1 日起、6 月 1 日前的经销订单。用料关系须当时已生效且当前有效，但清单没有失效信息，后者仍需另证。按质量事件查销售明细（`QualityCase.trace_exposure`）列的是候选明细，缺批次对应不能认定缺陷、损失或召回，演练不得联系客户。依据见《业务边界》和《核查步骤》第 1–4 步。

**财务按发票查。** 《已签收订单的应收复核》第 1–4 步限定 2024 年 7 月 31 日快照。查签收未结工单的逾期发票（`Invoice.review_overdue`）要求发票在当天之前到期，分别冲减收款和退货贷项后仍有余额，还要有同一发运单既签收又有未结服务工单（`ServiceTicket`）。只有工单或仅有签收都不够。销售核客户反馈，会计核款项，不能据此自动催款。

**运维按同步时间查。** 信息从一个系统传到另一个系统时，订单同步记录（`OrderSync`）留下了尝试的时间和结果。按故障查同步延迟订单（`Incident.trace_impact`）只看故障应用及消息实例上发生的延迟，按协调世界时（UTC）计算，含开始时刻、不含结束时刻。同一单重试仍只算一单。延迟无法证明订单丢失，也不能据此重放消息或修改业务单据（《消息积压时核查订单同步》第 2–4 步）。

## 如何核实一条判断
若两张报表订单数不同，先比较时间筛选的是下单、到期还是同步，再核对行号和单号有没有混算。可在本次演练订单快照上只读复核代表差异。

~~~sql
SELECT count(DISTINCT o.id) AS orders,
       count(DISTINCT CASE WHEN o.seller_id <> d.owner_id THEN o.id END) AS different_owner,
       count(DISTINCT o.ordered_at) AS order_times,
       min(o.ordered_at) AS first_time, max(o.ordered_at) AS last_time
FROM sales_order o
JOIN customer c ON c.id = o.customer_id
JOIN dealer d ON d.id = c.dealer_id
~~~

本次能匹配经销商的 281 张订单中，142 张的销售代表与经销商负责人不同。下单时刻仅 2024 年 5 月 29 日和 6 月 29 日两组，且物流、应收为模拟记录（《月末对账流程》）。这些数能说明两种负责人不能混用，不能代表平日的换人频率、月销售趋势或真实逾期率。

**依据**　`duckdb:lake.main.sales_order`、`doc:quality.md#sec-业务边界`、`doc:quality.md#sec-核查步骤`、`repo:codebase@local:exposure.sql#L1-L21`、`doc:collections.md#sec-月末对账流程`、`doc:collections.md#sec-分工与限制`、`repo:codebase@local:collections.sql#L1-L26`、`doc:operations.md#sec-触发条件`、`doc:operations.md#sec-核查步骤`、`repo:codebase@local:impact.sql#L1-L20`