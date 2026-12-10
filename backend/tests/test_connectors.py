"""Unit tests for all 4 zero-copy connectors: RDBMS, DuckDB, Documents, and Codebase."""

import sqlite3
from pathlib import Path

from docx import Document as DocxDocument

from ontopulse.connectors.codebase import CodebaseConnector
from ontopulse.connectors.documents import DocumentConnector
from ontopulse.connectors.duckdb_connector import DuckDbConnector
from ontopulse.connectors.rdbms import RdbmsConnector
from ontopulse.models.enums import AssetKind, DataSourceKind

EXAMPLES_ROOT = Path(__file__).resolve().parents[2] / "examples" / "oms_demo"


def test_rdbms_sqlite_scan_profiling_and_implicit_fk(tmp_path: Path) -> None:
    db_file = tmp_path / "oms.sqlite"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            tier TEXT
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            status INTEGER NOT NULL
        );
        INSERT INTO customers VALUES (1, 'Acme', 'enterprise'), (2, 'Globex', 'smb');
        INSERT INTO orders VALUES (10, 1, 0), (11, 1, 2), (12, 2, 9);
        """
    )
    conn.close()

    connector = RdbmsConnector(kind=DataSourceKind.SQLITE, config={"path": str(db_file)})
    ok, msg, details = connector.test_connection()
    assert ok, msg
    assert "schemas" in details

    scan = connector.scan()
    tables = [a for a in scan.assets if a.kind == AssetKind.TABLE]
    assert {t.name for t in tables} == {"customers", "orders"}

    # Implicit FK orders.customer_id -> customers.id should be inferred even without physical FK
    implicit_fks = [a for a in scan.assets if a.kind == AssetKind.IMPLICIT_FK]
    assert len(implicit_fks) == 1
    assert implicit_fks[0].metadata["source_column"] == "customer_id"
    assert implicit_fks[0].metadata["target_column"] == "id"

    # Statistical profiling must capture undocumented status=9 in Top-K distribution
    status_col = next(a for a in scan.assets if a.kind == AssetKind.COLUMN and a.name == "status")
    top_vals = {v["value"] for v in status_col.stats["top_values"]}
    assert {"0", "2", "9"} == top_vals

    # Live read-only probe verification
    probe = connector.probe("value_distribution", {"table": "orders", "column": "status"})
    assert probe.ok
    assert {row["value"] for row in probe.data} == {"0", "2", "9"}


def test_duckdb_lake_zero_copy_scan_and_probe() -> None:
    lake_dir = EXAMPLES_ROOT / "lake"
    connector = DuckDbConnector(config={"path": str(lake_dir)})

    ok, msg, details = connector.test_connection()
    assert ok, msg
    assert len(details["tables"]) == 3

    scan = connector.scan()
    table_names = {a.name for a in scan.assets if a.kind == AssetKind.TABLE}
    assert table_names == {"dim_customers", "t_ord_main", "t_ord_sub"}

    # Implicit FK from t_ord_main.customer_id -> dim_customers.id should be discovered
    fk_targets = [
        (a.metadata["source_column"], a.metadata["target_table"].split(".")[-1])
        for a in scan.assets
        if a.kind == AssetKind.IMPLICIT_FK
    ]
    assert ("customer_id", "dim_customers") in fk_targets

    # Verify status=9 captured in DuckDB column stats
    status_col = next(a for a in scan.assets if a.kind == AssetKind.COLUMN and a.name == "status")
    assert any(v["value"] == "9" for v in status_col.stats["top_values"])

    probe = connector.probe("sample_rows", {"table": "t_ord_sub", "limit": 2})
    assert probe.ok
    assert len(probe.data) == 2


def test_document_connector_markdown_and_docx(tmp_path: Path) -> None:
    # Copy demo markdown and add a generated DOCX file
    md_src = (EXAMPLES_ROOT / "docs" / "oms_prd_v2.md").read_text(encoding="utf-8")
    (tmp_path / "oms_prd_v2.md").write_text(md_src, encoding="utf-8")

    docx_path = tmp_path / "settlement_sop.docx"
    doc = DocxDocument()
    doc.add_heading("财务结算 SOP", level=1)
    doc.add_paragraph("所有已签收的履约子单在 T+7 日自动进入对账打款流程。")
    doc.save(str(docx_path))

    connector = DocumentConnector(config={"path": str(tmp_path)})
    ok, msg, details = connector.test_connection()
    assert ok, msg
    assert details["file_count"] == 2

    scan = connector.scan()
    doc_assets = [a for a in scan.assets if a.kind == AssetKind.DOCUMENT]
    assert {a.name for a in doc_assets} == {"oms_prd_v2.md", "settlement_sop.docx"}
    assert len(scan.chunks) >= 3
    assert any("doc:oms_prd_v2.md#sec-" in ch.source_anchor for ch in scan.chunks)

    probe = connector.probe("search_text", {"query": "履约子单"})
    assert probe.ok
    assert len(probe.data) >= 1


def test_codebase_connector_treesitter_and_sqlglot() -> None:
    code_dir = EXAMPLES_ROOT / "codebase"
    connector = CodebaseConnector(config={"path": str(code_dir), "name": "oms-demo"})

    ok, msg, details = connector.test_connection()
    assert ok, msg
    assert details["languages"]["python"] >= 1
    assert details["languages"]["sql"] >= 1

    scan = connector.scan()

    enums = [a for a in scan.assets if a.kind == AssetKind.CODE_ENUM]
    assert any(e.name == "OrderStatus" for e in enums)
    order_status = next(e for e in enums if e.name == "OrderStatus")
    assert order_status.metadata["members"]["ARCHIVED"]["value"] == "3"
    assert "#L" in order_status.source_anchor

    orms = [a for a in scan.assets if a.kind == AssetKind.ORM_MODEL]
    mapped_tables = {o.name: o.metadata.get("mapped_table") for o in orms}
    assert mapped_tables["OrderModel"] == "t_ord_main"
    assert mapped_tables["FulfillmentModel"] == "t_ord_sub"

    services = [a for a in scan.assets if a.kind == AssetKind.SERVICE_RULE]
    assert any(s.name == "SettlementService" for s in services)

    sql_models = [a for a in scan.assets if a.kind == AssetKind.SQL_MODEL]
    assert len(sql_models) == 1
    assert set(sql_models[0].metadata["referenced_tables"]) == {
        "dim_customers",
        "t_ord_main",
        "t_ord_sub",
    }
    assert len(sql_models[0].metadata["joins"]) == 2
    assert any("status <> 9" in w or "status != 9" in w for w in sql_models[0].metadata["where_filters"])

    probe = connector.probe("grep", {"query": "SettlementService"})
    assert probe.ok
    assert len(probe.data) >= 1
