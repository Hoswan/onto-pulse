"""Rebuild the pinned, reduced AdventureWorks sample. Run offline with --source DIR."""

import argparse
import csv
import hashlib
from pathlib import Path
from urllib.request import urlopen

from simulate import simulate

REV = "f0c567a6bd948c94685f3b7fbe6fedbebfe1c883"
URL = f"https://raw.githubusercontent.com/microsoft/sql-server-samples/{REV}/samples/databases/adventure-works/oltp-install-script"
ROOT = Path(__file__).resolve().parent


def main(source: Path | None) -> None:
    hashes = []
    manifest = ROOT / "sources.sha256"
    expected = {}
    if manifest.exists():
        for line in manifest.read_text().splitlines():
            digest, filename = line.split()
            expected[filename] = digest

    def read(table: str):
        filename = f"{table}.csv"
        if source:
            data = (source / filename).read_bytes()
        else:
            with urlopen(f"{URL}/{filename}", timeout=60) as response:
                data = response.read()
        digest = hashlib.sha256(data).hexdigest()
        if expected and expected.get(filename) != digest:
            raise ValueError(f"Source checksum mismatch for {filename} at {REV}")
        hashes.append(f"{digest}  {filename}")
        return [
            line.split("+|" if table == "Store" else "\t")
            for line in data.decode("utf-8-sig").splitlines()
        ]

    def write(name, fields, rows):
        with (ROOT / "lake" / (name + ".csv")).open("w", newline="", encoding="utf8") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(fields.split())
            writer.writerows(rows)

    def pick(table, name, fields, positions, keep=lambda _: True):
        rows = [r for r in read(table) if keep(r)]
        write(name, fields, ([r[i].strip() for i in positions] for r in rows))
        return {r[0] for r in rows}

    pick("Department", "department", "id title division", [0, 1, 2])
    pick("Shift", "work_shift", "id title starts ends", [0, 1, 2, 3])
    write(
        "employee",
        "id staff_code job_title hire_date",
        [(r[0], "AW-" + r[0].zfill(3), r[5], r[9][:10]) for r in read("Employee")],
    )
    write(
        "assignment",
        "id employee_id department_id work_shift_id start_date",
        [
            (i, r[0], r[1], r[2], r[3][:10])
            for i, r in enumerate(read("EmployeeDepartmentHistory"), 1)
            if not r[4]
        ],
    )
    pick("Vendor", "supplier", "id supplier_name rating preferred", [0, 2, 3, 4])
    write(
        "supply_contract",
        "id product_id supplier_id lead_days price",
        [(i, r[0], r[1], r[2], r[3]) for i, r in enumerate(read("ProductVendor"), 1)],
    )
    pick("Product", "product", "id title sku price subcategory_id", [0, 1, 2, 9, 18])
    pick("ProductCategory", "category", "id title", [0, 1])
    pick("ProductSubcategory", "subcategory", "id category_id title", [0, 1, 2])
    pick(
        "BillOfMaterials",
        "assembly_part",
        "id assembly_id component_id valid_from quantity",
        [0, 1, 2, 3, 7],
        lambda r: r[1] and not r[4],
    )
    pick("Location", "facility", "id title cost_rate", [0, 1, 2])
    write(
        "stock",
        "id product_id facility_id shelf quantity",
        [(i, r[0], r[1], r[2], r[4]) for i, r in enumerate(read("ProductInventory"), 1)],
    )
    pick("ShipMethod", "carrier", "id title base_rate", [0, 1, 2])
    pick("SalesTerritory", "territory", "id region country_code market", [0, 1, 2, 3])
    orders = pick(
        "SalesOrderHeader",
        "sales_order",
        "id ordered_at due_at shipped_at customer_id seller_id territory_id carrier_id",
        [0, 2, 3, 4, 10, 11, 12, 15],
        lambda r: r[11] and r[2][:7] in {"2024-05", "2024-06"},
    )
    pick(
        "SalesOrderDetail",
        "sales_line",
        "id sales_order_id quantity product_id line_value",
        [1, 0, 3, 4, 8],
        lambda r: r[0] in orders,
    )
    stores = pick("Store", "dealer", "id title owner_id", [0, 1, 2])
    pick("Customer", "customer", "id dealer_id territory_id", [0, 2, 3], lambda r: r[2] in stores)
    purchases = pick(
        "PurchaseOrderHeader",
        "purchase_order",
        "id buyer_id supplier_id carrier_id ordered_at",
        [0, 3, 4, 5, 6],
        lambda r: r[6][:4] == "2024" or r[0] == "310",
    )
    pick(
        "PurchaseOrderDetail",
        "purchase_line",
        "id purchase_order_id due_at product_id received rejected",
        [1, 0, 2, 4, 7, 8],
        lambda r: r[0] in purchases,
    )
    pick("ScrapReason", "scrap_reason", "id description", [0, 1])
    jobs = pick(
        "WorkOrder",
        "work_order",
        "id product_id quantity scrapped started_at scrap_reason_id",
        [0, 1, 2, 4, 5, 8],
        lambda r: r[5][:7] in {"2024-05", "2024-06"},
    )
    write(
        "operation",
        "id work_order_id facility_id actual_hours",
        [(i, r[0], r[3], r[8]) for i, r in enumerate(read("WorkOrderRouting"), 1) if r[0] in jobs],
    )
    # Explicitly synthetic business incident. It does not assert any actual product defect.
    write(
        "quality_case",
        "id case_code purchase_line_id owner_id opened_at scope_start scope_end",
        [(1, "SIM-0524", 706, find_quality_owner(), "2024-06-03", "2024-05-01", "2024-06-01")],
    )
    simulate(ROOT / "lake")
    (ROOT / "sources.sha256").write_text("\n".join(hashes) + "\n")


def find_quality_owner():
    with (ROOT / "lake/employee.csv").open() as f:
        return next(r["id"] for r in csv.DictReader(f) if "Quality Assurance" in r["job_title"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    main(parser.parse_args().source)
