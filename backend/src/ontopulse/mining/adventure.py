"""Reviewed semantic overlay for Microsoft's fictional AdventureWorks manufacturing company."""

from pathlib import Path
from typing import Any

from ontopulse.models.orm import EvalScenario, OntologyView

NAMES = {
    "Department": "部门",
    "Employee": "员工",
    "WorkShift": "班次",
    "Assignment": "岗位任命",
    "Product": "产品与零件",
    "AssemblyPart": "物料清单",
    "Category": "产品大类",
    "Subcategory": "产品系列",
    "Supplier": "供应商",
    "SupplyContract": "供货协议",
    "PurchaseOrder": "采购单",
    "PurchaseLine": "采购明细",
    "WorkOrder": "生产工单",
    "Operation": "工序",
    "ScrapReason": "报废原因",
    "Facility": "生产与仓储地点",
    "Stock": "库存",
    "Customer": "客户账户",
    "Dealer": "经销商",
    "SalesOrder": "销售订单",
    "SalesLine": "销售明细",
    "Territory": "销售区域",
    "Carrier": "运输方式",
    "QualityCase": "质量事件",
}
VIEWS = [
    (
        "01-people",
        "组织与人员",
        "谁在哪个部门、哪个班次工作？",
        "Employee Assignment Department WorkShift",
    ),
    (
        "02-supply",
        "采购与供应",
        "谁向哪家供应商采购了零件？",
        "Supplier SupplyContract PurchaseOrder PurchaseLine Product Employee Carrier",
    ),
    (
        "03-factory",
        "生产与库存",
        "哪些成品使用这款零件，在哪里生产和存放？",
        "Product AssemblyPart Category Subcategory WorkOrder Operation ScrapReason Facility Stock",
    ),
    (
        "04-sales",
        "销售与客户",
        "订单属于哪个客户，由谁负责？",
        "SalesOrder SalesLine Customer Dealer Employee Product Territory Carrier",
    ),
    (
        "05-quality",
        "质量追溯",
        "从采购明细追到成品、经销商和跟进人",
        "QualityCase PurchaseLine PurchaseOrder Supplier Product AssemblyPart SalesLine SalesOrder Customer Dealer Employee Territory",
    ),
]
# Independently verified against the pinned extract. Never derive the expected values from a live query.
METRICS = [
    (
        "exposed_customers",
        ["待核查客户数", "需要核查多少家客户", "可能受影响的客户数"],
        "COUNT(DISTINCT customer_id)",
        "家",
        81,
    ),
    (
        "exposed_sales_usd",
        ["待核查销售额", "涉及多少销售额", "可能受影响的销售额"],
        "ROUND(SUM(line_value),2)",
        "USD",
        1924864.14,
    ),
]
ACTION = "OpenQualityReview"


# Independent expectations. A reversed or missing edge must fail even when the SQL still runs.
PATHS = [
    ("QualityCase", "purchase_line_id", "PurchaseLine"),
    ("PurchaseLine", "purchase_order_id", "PurchaseOrder"),
    ("PurchaseOrder", "supplier_id", "Supplier"),
    ("PurchaseOrder", "buyer_id", "Employee"),
    ("PurchaseLine", "product_id", "Product"),
    ("AssemblyPart", "assembly_id", "Product"),
    ("AssemblyPart", "component_id", "Product"),
    ("SalesLine", "product_id", "Product"),
    ("SalesLine", "sales_order_id", "SalesOrder"),
    ("SalesOrder", "customer_id", "Customer"),
    ("Customer", "dealer_id", "Dealer"),
    ("SalesOrder", "seller_id", "Employee"),
]
VERBS = {
    "component_id": "使用零件",
    "assembly_id": "装配成",
    "purchase_line_id": "追溯至",
    "buyer_id": "由其采购",
    "seller_id": "由其跟进",
    "owner_id": "由其负责",
    "dealer_id": "对应",
    "customer_id": "归属客户",
    "product_id": "对应产品",
    "department_id": "任职于",
    "facility_id": "位于",
    "supplier_id": "由其供货",
    "sales_order_id": "属于订单",
    "purchase_order_id": "属于采购单",
    "work_order_id": "属于工单",
    "work_shift_id": "安排在",
    "employee_id": "分配给",
    "scrap_reason_id": "报废原因",
    "category_id": "归入",
    "subcategory_id": "属于",
    "territory_id": "归属区域",
    "carrier_id": "采用",
}


def enrich(baseline: dict[str, Any], root: Path, lake: str) -> dict[str, Any]:
    items = baseline["items"]
    groups = {name: label for _, label, _, members in reversed(VIEWS) for name in members.split()}
    for item in items:
        p = item["payload"]
        kind = item["entity_kind"]
        name = p.get("name", "")
        if kind == "class":
            label = NAMES[name]
            item["domain_tag"] = groups[name]
            p.update(
                display_name=label,
                domain_tag=groups[name],
                description=f"{groups[name]}中的{label}，以 id 标识。"
                + {
                    "Employee": "以匿名工号关联销售、采购和质量职责。",
                    "QualityCase": "模拟核查事件，仅标记调查范围，不证明批次归属。",
                    "AssemblyPart": "区分整车与零部件，记录生效日期和用量。",
                    "SalesLine": "按销售明细核算折后金额，避免拆单重复计入。",
                }.get(name, ""),
                synonyms=[label, *p.get("synonyms", [])],
            )
        elif kind == "relation":
            spec = p.get("resolution_spec_json") or {}
            if label := VERBS.get(str(spec.get("source_field"))):
                spec["display_name"] = label
        elif kind == "rule":
            p.update(
                target_class_name="QualityCase",
                description="仅纳入排查窗口内、下单时物料已生效的经销订单。",
            )
        elif kind == "wiki":
            binding = next(iter(p.get("bindings") or []), {})
            target = binding.get("target_name", "")
            if target in NAMES:
                title = NAMES[target] + " · 业务定义"
                p.update(title=title, name=title, summary=f"{groups[target]} · {NAMES[target]}")
        elif kind == "playbook":
            p.update(
                title="零件质量异常的影响核查",
                summary="核对供应商、装配关系、客户和销售负责人。请先验证批次，再决定是否联系客户。",
            )
    query = (root / "codebase/exposure.sql").read_text().strip()

    def add(kind, **payload):
        items.append(
            dict(
                entity_kind=kind,
                domain_tag="质量追溯",
                payload=payload,
                rationale="质量事件 SIM-0524 演练，按经销订单核查潜在影响，不推断真实缺陷或损失。",
                evidences=[
                    dict(
                        type="code_sql",
                        ref="exposure.sql",
                        summary="按销售明细去重，限定生效日期与事件窗口。",
                    ),
                    dict(
                        type="doc_quote",
                        ref="quality.md",
                        summary="质量部核对批次之前不得对外联系。",
                    ),
                ],
            )
        )

    for name, labels, expr, unit, _ in METRICS:
        add(
            "metric",
            name=name,
            synonyms=labels,
            unit=unit,
            bound_class_name="QualityCase",
            sql_dialect="duckdb",
            description=f"{labels[0]} · 2024 年 5 月经销订单，按{'客户账户去重' if unit == '家' else '明细去重后加总折后美元金额'}。仅为可能影响范围。",
            sql_expression=f"SELECT {expr} AS {name} FROM ({query}) scoped WHERE case_code = 'SIM-0524'",
        )
    add(
        "operator",
        name="trace_dealers",
        display_name="核查经销商与跟进人",
        bound_class_name="QualityCase",
        description="按事件编号追到经销商、订单负责人和待核查金额",
        binding_kind="sql",
        data_source_id=lake,
        binding_spec_json={
            "sql_template": f"""
                SELECT customer_id, dealer, owner, region, COUNT(DISTINCT order_id) AS orders,
                       ROUND(SUM(line_value),2) AS amount_usd, COUNT(*) AS lines,
                       STRING_AGG(DISTINCT CAST(order_id AS VARCHAR), ', ') AS order_ids,
                       STRING_AGG(DISTINCT model, ', ' ORDER BY model) AS models,
                       supplier_name, buyer, quality_owner
                FROM ({query}) scoped WHERE case_code = :case_code
                GROUP BY customer_id, dealer, owner, region, supplier_name, buyer, quality_owner
                ORDER BY amount_usd DESC, dealer, owner"""
        },
        input_schema_json={
            "type": "object",
            "properties": {"case_code": {"type": "string"}},
            "required": ["case_code"],
        },
        query_contract_json={
            "required_inputs": ["case_code"],
            "sample_params": {"case_code": "SIM-0524"},
        },
    )
    add(
        "action",
        name=ACTION,
        display_name="模拟发起批次复核",
        description="仅生成演练回执，不对外发送。需另一位审批人确认。",
        binding_kind="simulation",
        target_class_name="QualityCase",
        data_source_id=lake,
        requires_confirmation=True,
        input_schema={
            "type": "object",
            "required": ["case_code"],
            "additionalProperties": False,
            "properties": {
                "case_code": {"type": "string", "enum": ["SIM-0524"], "title": "事件编号"}
            },
        },
        policy={
            "mode": "generic",
            "fact_checks": [
                {
                    "label": "核查事件仍存在且对应采购行 706",
                    "target_class": "QualityCase",
                    "filters": {"case_code": "{{params.case_code}}", "purchase_line_id": 706},
                    "op": "count_eq",
                    "value": 1,
                }
            ],
            "receipt_field": "receipt",
            "submit_roles": ["admin", "data_engineer", "consumer"],
            "review_roles": ["steward", "admin"],
            "conditions": [
                {
                    "label": "仅限模拟核查事件",
                    "scope": "params",
                    "field": "case_code",
                    "op": "eq",
                    "value": "SIM-0524",
                }
            ],
        },
    )
    return dict(
        title="AdventureWorks · 从零件质量追到客户与负责人",
        agent_name="AdventureWorks · 预置业务规则",
        ontology_slug=baseline["ontology_slug"],
        ontology_name="AdventureWorks 制造集团",
        create_ontology=True,
        mining_mode="sample_baseline",
        summary="结构扫描与预置语义增强，核对两个指标及一个无外部写入的模拟动作。",
        items=items,
    )


def supporting_rows(ns_id, items):
    for name, labels, _, _, value in METRICS:
        yield EvalScenario(
            namespace_id=ns_id,
            name="check_" + name,
            question=labels[0] + "是多少？",
            expected_tier="tier1_governed_metric",
            assertions_json=[
                {"type": "value_equals", "field": name, "value": value},
                {"type": "cites_anchor", "value": "metric:" + name},
                *(
                    [
                        {
                            "type": "relation_exists",
                            "source": src,
                            "source_field": field,
                            "target": dst,
                            "target_field": "id",
                            "ontology": "enterprise-domain",
                        }
                        for src, field, dst in PATHS
                    ]
                    if name == "exposed_customers"
                    else []
                ),
            ],
        )
    for slug, label, desc, members in VIEWS:
        classes = members.split()
        yield OntologyView(
            namespace_id=ns_id,
            slug=slug,
            name=label,
            description=desc,
            class_names=classes,
            relation_names=[
                i["payload"]["name"]
                for i in items
                if i["entity_kind"] == "relation"
                and all(
                    i["payload"][k] in classes for k in ("source_class_name", "target_class_name")
                )
            ],
            metric_names=[m[0] for m in METRICS] if "QualityCase" in classes else [],
            action_names=[ACTION] if "QualityCase" in classes else [],
        )
