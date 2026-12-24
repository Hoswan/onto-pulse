SELECT po.id, buyer.staff_code, d.title, supplied.title AS part
FROM purchase_order po
JOIN employee buyer ON po.buyer_id = buyer.id
JOIN assignment a ON a.employee_id = buyer.id
JOIN department d ON a.department_id = d.id
JOIN purchase_line pl ON pl.purchase_order_id = po.id
JOIN product supplied ON pl.product_id = supplied.id
