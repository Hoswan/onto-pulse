WITH paid AS (
  SELECT invoice_id, SUM(CAST(amount_usd AS DECIMAL(16,2))) AS total FROM payment GROUP BY invoice_id
), credited AS (
  SELECT invoice_id, SUM(CAST(amount_usd AS DECIMAL(16,2))) AS total FROM credit_note GROUP BY invoice_id
)
SELECT i.id AS invoice_id, o.id AS order_id, d.title AS dealer, t.region,
       seller.staff_code AS sales_owner, accountant.staff_code AS finance_owner,
       i.due_on, ROUND(CAST(i.amount_usd AS DECIMAL(16,2)) - COALESCE(p.total,0) - COALESCE(c.total,0), 2) AS balance_usd
FROM invoice i
JOIN sales_order o ON i.sales_order_id = o.id
JOIN customer a ON o.customer_id = a.id
JOIN dealer d ON a.dealer_id = d.id
JOIN territory t ON o.territory_id = t.id
JOIN employee seller ON o.seller_id = seller.id
JOIN employee accountant ON i.employee_id = accountant.id
LEFT JOIN paid p ON p.invoice_id = i.id
LEFT JOIN credited c ON c.invoice_id = i.id
JOIN (
    SELECT DISTINCT s.sales_order_id, de.event_type, st.stage
    FROM shipment s
    JOIN service_ticket st ON st.shipment_id = s.id
    JOIN delivery_event de ON de.shipment_id = s.id
) disputed ON disputed.sales_order_id = o.id
WHERE i.due_on < DATE '2024-07-31'
  AND CAST(i.amount_usd AS DECIMAL(16,2)) > COALESCE(p.total,0) + COALESCE(c.total,0)
  AND disputed.event_type = 'delivered' AND disputed.stage = 'open'
