"""Check the published capture via onto-pulse CLI against source CSV files, without executing the source SQL."""

import argparse
import csv
import hashlib
import json
import subprocess
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def verify_capture():
    manifest = json.loads((ROOT / "mined/run.json").read_text(encoding="utf-8"))
    files = {
        **manifest["inputs_sha256"],
        "mined/proposal.json": manifest["proposal_sha256"],
        "mined/calls.ndjson": manifest["cli_log_sha256"],
        "mined/onto-mine.md": manifest["skill_sha256"],
    }
    for path, digest in files.items():
        if hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Changed input or capture: {path}")
    return manifest


def table(name):
    with (ROOT / "lake" / f"{name}.csv").open(encoding="utf-8-sig") as f:
        return {int(r["id"]): r for r in csv.DictReader(f)}


def query(workspace, operator, *args):
    rows = []
    offset = 0
    while True:
        command = [
            "ontopulse",
            "--workspace",
            workspace,
            "query",
            "operator",
            operator,
            *args,
            "--offset",
            str(offset),
            "--limit",
            "200",
            "--json",
        ]
        data = json.loads(subprocess.check_output(command))
        if not data.get("ok"):
            raise RuntimeError(data.get("error") or operator)
        rows.extend(data["rows"])
        if not data["has_more"]:
            return rows
        if data["next_offset"] != len(rows) or len(rows) <= offset:
            raise ValueError(f"Invalid continuation from {operator}")
        offset = data["next_offset"]


def verify(workspace):
    manifest = verify_capture()
    items = json.loads((ROOT / "mined/proposal.json").read_text(encoding="utf-8"))[
        "items"
    ]
    articles = {
        binding["target_name"]: item["payload"]["content_markdown"]
        for item in items
        if item["entity_kind"] == "wiki"
        for binding in item["payload"]["bindings"]
        if binding["target_kind"] == "object"
        and binding["binding_role"] == "primary_wiki"
    }
    for name, filename in manifest["articles"].items():
        article = articles[name]
        if (ROOT / "mined" / filename).read_text(encoding="utf-8") != article:
            raise ValueError(f"{filename} 与归档提案不一致。")
        page = json.loads(
            subprocess.check_output(
                [
                    "ontopulse",
                    "--workspace",
                    workspace,
                    "schema",
                    "wiki",
                    name,
                    "--json",
                ]
            )
        )
        wiki = page.get("primary_wiki") or {}
        if (
            wiki.get("status") != "published"
            or wiki.get("is_stale")
            or wiki.get("content_markdown") != article
        ):
            raise ValueError(
                f"{name} Wiki 已过期、未发布或与归档提案不一致，请确认当前示例版本。"
            )
        print(f"{name} Wiki 与原始提案一致，共 {len(article)} 个字符")
    quality = query(workspace, "QualityCase.trace_exposure", "--case_code", "SIM-0524")
    bills = query(
        workspace,
        "Invoice.review_overdue",
        "--as_of_date",
        "2024-07-31",
        "--region",
        "*",
    )
    delays = query(workspace, "Incident.trace_impact", "--incident_code", "OPS-010")

    # Compute the quality perimeter with the BOM and order dates, independent of the Agent SQL.
    event = next(
        c for c in table("quality_case").values() if c["case_code"] == "SIM-0524"
    )
    part = table("purchase_line")[int(event["purchase_line_id"])]["product_id"]
    effective = {}
    for r in table("assembly_part").values():
        if r["component_id"] == part:
            product = r["assembly_id"]
            effective[product] = min(
                effective.get(product, r["valid_from"]), r["valid_from"]
            )
    orders, dealers, customers = (
        table("sales_order"),
        table("dealer"),
        table("customer"),
    )
    staff = table("employee")
    lines = set()
    for uid, line in table("sales_line").items():
        date = orders[int(line["sales_order_id"])]["ordered_at"]
        if (
            event["scope_start"] <= date < event["scope_end"]
            and effective.get(line["product_id"], "Z") <= date
        ):
            lines.add(uid)
    assert (
        len(quality) == len(lines) == 699 and {i["line_id"] for i in quality} == lines
    )
    affected = {r["order_id"] for r in quality}
    assert len(affected) == 82 and len({r["customer_id"] for r in quality}) == 81
    for r in quality:
        seller = orders[r["order_id"]]["seller_id"]
        assert r["owner"] == staff[int(seller)]["staff_code"]
    changed = {
        uid
        for uid in affected
        if orders[uid]["seller_id"]
        != dealers[int(customers[int(orders[uid]["customer_id"])]["dealer_id"])][
            "owner_id"
        ]
    }
    assert len(changed) == 44

    signed = {
        e["shipment_id"]
        for e in table("delivery_event").values()
        if e["event_type"] == "delivered"
    }
    pending = {
        t["shipment_id"]
        for t in table("service_ticket").values()
        if t["stage"] == "open"
    }
    disputed = {
        s["sales_order_id"]
        for i, s in table("shipment").items()
        if str(i) in signed & pending
    }
    offsets = defaultdict(Decimal)
    for name in ("payment", "credit_note"):
        for row in table(name).values():
            offsets[int(row["invoice_id"])] += Decimal(row["amount_usd"])
    expected = {}
    for uid, inv in table("invoice").items():
        balance = Decimal(inv["amount_usd"]) - offsets[uid]
        if (
            inv["due_on"] < "2024-07-31"
            and inv["sales_order_id"] in disputed
            and balance > 0
        ):
            expected[uid] = balance
    assert len(bills) == len(expected) == 18
    assert {r["invoice_id"]: Decimal(str(r["balance_usd"])) for r in bills} == expected
    assert sum(expected.values()) == Decimal("207275.51")

    incident = next(
        i for i in table("incident").values() if i["incident_code"] == "OPS-010"
    )
    alert = table("alert_event")[int(incident["alert_event_id"])]
    duty = table("duty_roster")[int(alert["duty_roster_id"])]
    assert duty["starts_at"] <= alert["observed_at"] < duty["ends_at"]
    deploy, services, topics = table("deployment"), table("app_service"), table("topic")
    subscriptions = {
        (r["topic_id"], r["app_service_id"]) for r in table("subscription").values()
    }
    delayed = set()
    for r in table("order_sync").values():
        service = deploy[int(r["deployment_id"])]["app_service_id"]
        if (
            r["result"] == "delayed"
            and incident["started_at"] <= r["observed_at"] < incident["ended_at"]
            and services[int(service)]["application_id"] == incident["application_id"]
            and topics[int(r["topic_id"])]["middleware_id"] == alert["middleware_id"]
            and (r["topic_id"], service) in subscriptions
        ):
            delayed.add(int(r["sales_order_id"]))
    assert {r["order_id"] for r in delays} == delayed and len(delays) == len(
        delayed
    ) == 12
    assert {r["on_call"] for r in delays} == {
        staff[int(duty["employee_id"])]["staff_code"]
    }
    assert len({r["customer_id"] for r in delays}) == 11 and not affected & delayed
    assert not query(workspace, "Incident.trace_impact", "--incident_code", "unknown")
    assert not query(
        workspace,
        "Invoice.review_overdue",
        "--as_of_date",
        "2024-08-31",
        "--region",
        "*",
    )
    assert not query(workspace, "QualityCase.trace_exposure", "--case_code", "unknown")

    print(
        f"质量核查 {len(lines)} 行，{len(affected)} 单，其中 {len(changed)} 单的销售代表与经销商当前负责人不同"
    )
    print(
        f"应收复核 {len(bills)} 张，余额 {sum(expected.values()):,.2f} USD。故障期间同步延迟 {len(delayed)} 单"
    )
    for label, scope in [("质量与应收", affected), ("延迟与应收", delayed)]:
        both = [b for b in bills if b["order_id"] in scope]
        amount = sum(expected[b["invoice_id"]] for b in both)
        print(label, sorted({b["order_id"] for b in both}), f"{amount:,.2f} USD")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    verify(parser.parse_args().workspace)
