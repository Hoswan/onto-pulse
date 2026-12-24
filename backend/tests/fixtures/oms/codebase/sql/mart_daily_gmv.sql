-- Daily Net GMV & Fulfillment Settlement Mart (dbt-style analytical model)
SELECT
    m.id AS order_id,
    m.customer_id,
    s.id AS sub_order_id,
    s.warehouse_id,
    s.status AS fulfillment_status,
    m.total_amount_cents / 100.0 AS order_amount_cny
FROM t_ord_main AS m
INNER JOIN t_ord_sub AS s
    ON s.parent_order_id = m.id
LEFT JOIN dim_customers AS c
    ON c.id = m.customer_id
WHERE m.is_deleted = 0
  AND s.status != 9
