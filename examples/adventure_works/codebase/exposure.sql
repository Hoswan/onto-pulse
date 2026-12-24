SELECT DISTINCT l.id AS line_id, l.line_value, l.quantity, o.id AS order_id,
       o.customer_id, d.title AS dealer, e.staff_code AS owner, t.region,
       p.title AS model, s.supplier_name, q.case_code, buyer.staff_code AS buyer,
       inspector.staff_code AS quality_owner
FROM quality_case q
JOIN purchase_line pl ON q.purchase_line_id = pl.id
JOIN purchase_order po ON pl.purchase_order_id = po.id
JOIN employee buyer ON po.buyer_id = buyer.id
JOIN employee inspector ON q.owner_id = inspector.id
JOIN supplier s ON po.supplier_id = s.id
JOIN product part ON pl.product_id = part.id
JOIN assembly_part b ON b.component_id = part.id
JOIN product p ON b.assembly_id = p.id
JOIN sales_line l ON l.product_id = p.id
JOIN sales_order o ON l.sales_order_id = o.id
JOIN customer c ON o.customer_id = c.id
JOIN dealer d ON c.dealer_id = d.id
JOIN employee e ON o.seller_id = e.id
JOIN territory t ON o.territory_id = t.id
WHERE o.ordered_at >= q.scope_start AND o.ordered_at < q.scope_end
  AND b.valid_from <= o.ordered_at
