"""Deterministic enterprise exercises built on the shipped AdventureWorks extract.

Only reads the original Microsoft subset. Never overwrites those tables. IDs, dates,
amounts, assignments and lifecycle states below are fictional teaching data.
"""

import csv
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path


def simulate(lake: Path) -> None:
    def read(table):
        with (lake / f"{table}.csv").open(encoding="utf8") as f:
            return list(csv.DictReader(f))

    def write(table, fields, rows):
        with (lake / f"{table}.csv").open("w", newline="", encoding="utf8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["id", *fields.split()])
            for index, row in enumerate(rows, 1):
                writer.writerow([index, *row])

    # Go-to-market: named account coverage and campaigns by market.
    territories = read("territory")
    dealers = read("dealer")
    campaigns = {r["id"]: i for i, r in enumerate(territories, 1)}
    write(
        "campaign",
        "territory_id employee_id title",
        [(r["id"], 16, r["region"] + " Spring Ride") for r in territories],
    )
    write(
        "enrollment",
        "campaign_id dealer_id joined_on",
        [
            (campaigns[r["territory_id"]], r["dealer_id"], "2024-04-01")
            for r in read("customer")
            if int(r["id"]) % 3 == 0
        ],
    )
    write(
        "account_plan",
        "dealer_id employee_id review_due",
        [(r["id"], r["owner_id"], "2024-07-31") for r in dealers],
    )

    # R&D and supplier assurance. Engineering changes are distinct from the effective BOM.
    products = read("product")
    write(
        "project",
        "department_id employee_id category_id title",
        [(1, 3, r["id"], "Redesign " + r["title"]) for r in read("category")],
    )
    categories = {r["id"]: r["category_id"] for r in read("subcategory")}
    revisions = [
        (r["id"], categories[r["subcategory_id"]], "A") for r in products if r["subcategory_id"]
    ]
    write("revision", "product_id project_id design_version", revisions)
    write(
        "change_request",
        "revision_id employee_id stage",
        [
            (i, 5 + i % 2, "validation" if i % 3 else "design")
            for i in range(1, len(revisions) + 1, 7)
        ],
    )
    write(
        "supplier_audit",
        "supplier_id employee_id audited_on result",
        [
            (
                r["id"],
                212,
                "2024-04-26",
                "follow_up" if int(r["rating"]) > 2 else "pass",
            )
            for r in read("supplier")
        ],
    )

    # Manufacturing, quality, plant assets and corporate services.
    facilities = sorted({int(r["facility_id"]) for r in read("operation")})
    write(
        "equipment",
        "facility_id department_id asset_tag",
        [(f, 14, f"SIM-M{f}-{n}") for f in facilities for n in range(1, 4)],
    )
    write(
        "maintenance",
        "equipment_id employee_id planned_for hours",
        [(i, 228, "2024-07-15", 2 + i % 4) for i in range(1, len(facilities) * 3 + 1)],
    )
    write(
        "inspection",
        "operation_id equipment_id employee_id inspected_units",
        [
            (
                r["id"],
                facilities.index(int(r["facility_id"])) * 3 + i % 3 + 1,
                213 + i % 4,
                1,
            )
            for i, r in enumerate(read("operation"))
        ],
    )
    departments = read("department")
    write(
        "cost_center",
        "department_id ledger_code",
        [(r["id"], f"CC-{r['id']}") for r in departments],
    )
    write(
        "budget",
        "cost_center_id employee_id fiscal_year amount_usd",
        [(i, 249, 2024, 500000 + i * 12000) for i in range(1, len(departments) + 1)],
    )
    write(
        "payable",
        "purchase_order_id cost_center_id employee_id stage",
        [
            (r["id"], 5, 246, "review" if i % 7 == 0 else "cleared")
            for i, r in enumerate(read("purchase_order"))
        ],
    )
    apps = [
        "PLM",
        "CAD",
        "CRM",
        "Campaigns",
        "SRM",
        "Lab",
        "MES",
        "APS",
        "HR",
        "ERP",
        "ITSM",
        "DMS",
        "QMS",
        "EAM",
        "WMS",
        "BI",
    ]
    write(
        "application",
        "department_id employee_id title",
        [(i, 263, apps[i - 1]) for i in range(1, 17)],
    )
    write(
        "entitlement",
        "application_id employee_id access_level",
        [(r["department_id"], r["employee_id"], "member") for r in read("assignment")],
    )
    # Technical inventory and operational events are fictional, including staff rotations.
    write("zone", "zone_code location", [(1, "Seattle"), (2, "Denver"), (3, "Boston")])
    write(
        "compute_cluster",
        "zone_id title",
        [(i, f"{kind}-{i:02}") for i in range(1, 4) for kind in ("apps", "data")],
    )
    write(
        "compute_node",
        "compute_cluster_id hostname cpu_cores",
        [(i, f"node-{i:02}-{n}", 16 if i % 2 else 32) for i in range(1, 7) for n in range(1, 5)],
    )
    write(
        "storage_volume",
        "compute_node_id volume_code capacity_gb",
        [(i, f"disk-{i:02}", 1024) for i in range(1, 25)],
    )
    write(
        "middleware",
        "compute_node_id engine title",
        [
            (i * 8 + j + 5, engine, f"{prefix}-{i + 1:02}")
            for i in range(3)
            for j, (engine, prefix) in enumerate(
                [
                    ("Kafka", "events"),
                    ("Redis", "cache"),
                    ("PostgreSQL", "db"),
                    ("Nginx", "gateway"),
                ]
            )
        ],
    )
    services = [
        (i, 267 + i % 3, f"{app.lower()}-{role}")
        for i, app in enumerate(apps, 1)
        for role in ("api", "worker")
    ]
    write("app_service", "application_id employee_id title", services)
    write(
        "service_endpoint",
        "app_service_id path method",
        [(i * 2 - 1, f"/v1/{app.lower()}/events", "GET") for i, app in enumerate(apps, 1)],
    )
    write(
        "deployment",
        "app_service_id compute_node_id version",
        [
            (i, (app - 1) % 3 * 8 + (i - 1) % 4 + 1, f"v2.{i}.0")
            for i, (app, _, _) in enumerate(services, 1)
        ],
    )
    write(
        "topic",
        "middleware_id title",
        [((i - 1) % 3 * 4 + 1, f"{app.lower()}.updates") for i, app in enumerate(apps, 1)],
    )
    write(
        "subscription",
        "topic_id app_service_id consumer_group",
        [(i, 2 * i, f"{app.lower()}-sync") for i, app in enumerate(apps, 1)],
    )
    write(
        "service_binding",
        "app_service_id middleware_id purpose",
        [
            (2 * i - 1, (i - 1) % 3 * 4 + j, purpose)
            for i in range(1, 17)
            for j, purpose in [(2, "cache"), (3, "persist"), (4, "ingress")]
        ],
    )
    write(
        "duty_roster",
        "employee_id shift_name starts_at ends_at",
        [
            (staff, f"ops-{staff}", "2024-06-29 08:00:00", "2024-06-29 16:00:00")
            for staff in (265, 266, 270)
        ],
    )
    write(
        "alert_event",
        "middleware_id duty_roster_id signal observed_at",
        [
            (
                (i - 1) % 3 * 4 + 1,
                (i - 1) % 3 + 1,
                "consumer_lag",
                f"2024-06-29 {8 + i % 7:02}:00:00",
            )
            for i in range(1, 17)
        ],
    )
    write(
        "incident",
        "application_id employee_id severity alert_event_id incident_code started_at ended_at",
        [
            (
                i,
                263,
                "major" if i == 10 else "minor",
                i,
                f"OPS-{i:03}",
                f"2024-06-29 {8 + i % 7:02}:00:00",
                f"2024-06-29 {8 + i % 7:02}:30:00",
            )
            for i in range(1, 17)
        ],
    )
    write(
        "remediation",
        "incident_id deployment_id employee_id operation",
        [(i, i * 2, 267 + i % 3, "scale_consumers") for i in range(1, 17)],
    )
    # Every attempt is an observation. Retries, successful operations and events
    # outside the window are included to make an incorrect impact count observable.
    orders = [
        row["id"] for row in read("sales_order") if row["ordered_at"].startswith("2024-06-29")
    ]
    syncs = [
        (oid, 20, 10, f"2024-06-29 11:{i % 30:02}:00", "delayed" if i < 12 else "ok")
        for i, oid in enumerate(orders)
    ]
    syncs.extend(
        [
            (orders[0], 20, 10, "2024-06-29 11:20:00", "delayed"),
            (orders[12], 20, 10, "2024-06-29 11:30:00", "delayed"),
            (orders[13], 20, 10, "2024-06-29 10:59:59", "delayed"),
            (orders[14], 14, 7, "2024-06-29 11:15:00", "delayed"),
        ]
    )
    write("order_sync", "sales_order_id deployment_id topic_id observed_at result", syncs)
    write(
        "repair",
        "maintenance_id cost_center_id expense_usd",
        [(i, 14, 240 + i * 10) for i in range(1, len(facilities) * 3 + 1)],
    )

    # Order-to-cash. Multiple installments and parcels exercise aggregation before joining.
    lines = defaultdict(list)
    for row in read("sales_line"):
        lines[row["sales_order_id"]].append(row)
    shipments, parcels, events, tickets, visits, returns = [], [], [], [], [], []
    invoices, payments, credits, quotes = [], [], [], []
    for i, order in enumerate(read("sales_order"), 1):
        oid, shipped = order["id"], date.fromisoformat(order["shipped_at"][:10])
        quotes.append((oid, order["customer_id"], order["seller_id"], "accepted"))
        shipments.append((oid, order["carrier_id"], 7, shipped))
        events.append((i, "dispatched", shipped))
        if i % 17:
            events.append((i, "delivered", shipped + timedelta(days=3)))
        amount = sum(Decimal(line["line_value"]) for line in lines[oid]).quantize(Decimal(".01"))
        invoices.append((oid, 3, 242 + i % 3, amount, shipped + timedelta(days=14)))
        paid = (amount * Decimal(".60")).quantize(Decimal(".01"))
        payments.append((i, paid, shipped + timedelta(days=7)))
        if i % 4:
            payments.append((i, amount - paid, shipped + timedelta(days=12)))
        parcels.extend((i, line["id"], line["quantity"]) for line in lines[oid])
        if i % 3 or not i % 17:
            continue
        ticket = len(tickets) + 1
        tickets.append((i, lines[oid][0]["id"], order["seller_id"], "open" if i % 5 else "closed"))
        visits.append((ticket, 213 + i % 4, shipped + timedelta(days=6)))
        if i % 5 == 0 and i % 4 == 0:
            returns.append((ticket, 7, "received"))
            credits.append((i, len(returns), min(Decimal("40"), amount - paid)))
    write("quotation", "sales_order_id customer_id employee_id stage", quotes)
    write("shipment", "sales_order_id carrier_id facility_id shipped_on", shipments)
    write("parcel", "shipment_id sales_line_id quantity", parcels)
    write("delivery_event", "shipment_id event_type event_date", events)
    write("service_ticket", "shipment_id sales_line_id employee_id stage", tickets)
    write("visit", "service_ticket_id employee_id visited_on", visits)
    write("return_request", "service_ticket_id facility_id stage", returns)
    write(
        "invoice",
        "sales_order_id cost_center_id employee_id amount_usd due_on",
        invoices,
    )
    write("payment", "invoice_id amount_usd received_on", payments)
    write("credit_note", "invoice_id return_request_id amount_usd", credits)


if __name__ == "__main__":
    simulate(Path(__file__).resolve().parent / "lake")
