-- Monthly Recurring Revenue (MRR) analytics report query
SELECT
    a.tier,
    c.status,
    COUNT(c.id) AS contract_count,
    ROUND(SUM(c.mrr_cents) / 100.0, 2) AS mrr_usd
FROM t_sub_contract c
INNER JOIN t_ent_account a ON c.account_id = a.id
WHERE c.is_deleted = 0
  AND a.is_deleted = 0
GROUP BY a.tier, c.status;
