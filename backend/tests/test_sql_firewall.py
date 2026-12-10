"""Unit tests for the SQLGlot AST Read-Only SQL Firewall."""

from ontopulse.retrieval.sql_firewall import validate_sql_firewall


def test_firewall_blocks_mutations_and_multi_statement() -> None:
    assert not validate_sql_firewall("DELETE FROM orders").allowed
    assert not validate_sql_firewall("DROP TABLE orders").allowed
    assert not validate_sql_firewall("UPDATE orders SET status = 1").allowed
    assert not validate_sql_firewall("SELECT 1; DROP TABLE orders").allowed
    assert not validate_sql_firewall("").allowed


def test_firewall_enforces_table_allowlist_and_column_denylist() -> None:
    # Table allowlist enforcement
    denied_tbl = validate_sql_firewall(
        "SELECT id FROM secret_payroll",
        table_allowlist=["t_ord_main", "t_ord_sub"],
    )
    assert not denied_tbl.allowed
    assert "table_allowlist" in denied_tbl.reason

    # Column denylist blocks explicit projection AND SELECT *, but allows COUNT(*)
    denied_col = validate_sql_firewall(
        "SELECT id, customer_name, phone FROM dim_customers",
        column_denylist=["dim_customers.phone"],
    )
    assert not denied_col.allowed

    denied_star = validate_sql_firewall(
        "SELECT * FROM dim_customers",
        column_denylist=["dim_customers.phone"],
    )
    assert not denied_star.allowed
    assert "SELECT *" in denied_star.reason

    allowed_count = validate_sql_firewall(
        "SELECT COUNT(*) AS n FROM dim_customers",
        column_denylist=["dim_customers.phone"],
    )
    assert allowed_count.allowed

    allowed_safe = validate_sql_firewall(
        "SELECT id, customer_name, tier FROM dim_customers",
        table_allowlist=["dim_customers"],
        column_denylist=["dim_customers.phone"],
        max_rows=50,
    )
    assert allowed_safe.allowed
    assert "LIMIT 50" in allowed_safe.sanitized_sql.upper()
