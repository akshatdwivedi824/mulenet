-- Five analyst queries on the MuleNet warehouse (Athena / Trino SQL).
-- Run in the Athena console (workgroup "mulenet") or:  python platform/warehouse/load.py --query N
-- Each one shows a SQL pattern interviewers ask about.

-- 1. Today's alert queue: top 10 accounts with their reasons and ring.
--    (latest run via a scalar subquery; partition column run_part prunes to one folder)
SELECT s."rank" AS alert_rank, s.account_id, a.customer_type, a.city,
       ROUND(s.score, 4) AS score, s.detected_ring, s.top_reasons
FROM mulenet_mart.model_scores s
JOIN mulenet_mart.dim_accounts a ON a.account_id = s.account_id
WHERE s.run_date = (SELECT MAX(run_date) FROM mulenet_mart.model_scores)
ORDER BY s."rank"
LIMIT 10;

-- 2. Money trail inside the ring that moved the most money, with a running total.
--    (window function: SUM() OVER (ORDER BY ...))
WITH ring AS (
    SELECT ring_id, run_date FROM mulenet_mart.high_risk_rings
    WHERE run_date = (SELECT MAX(run_date) FROM mulenet_mart.high_risk_rings)
    ORDER BY money_moved DESC LIMIT 1
), members AS (
    SELECT m.account_id FROM mulenet_mart.ring_membership m
    JOIN ring r ON r.ring_id = m.ring_id AND r.run_date = m.run_date
)
SELECT f.ts, f.src_account_id, f.dst_account_id, f.amount, f.channel,
       SUM(f.amount) OVER (ORDER BY f.ts ROWS UNBOUNDED PRECEDING) AS running_total
FROM mulenet_mart.fact_transactions f
WHERE f.src_account_id IN (SELECT account_id FROM members)
   OR f.dst_account_id IN (SELECT account_id FROM members)
ORDER BY f.ts;

-- 3. Daily activity of alerted accounts with a 7-day moving average.
--    (window frame: ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
SELECT d."date" AS calendar_date, v.alerted_accounts_active, ROUND(v.outflow, 0) AS outflow,
       ROUND(AVG(v.outflow) OVER (ORDER BY d."date"
                                  ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 0) AS outflow_7d_avg
FROM mulenet_mart.daily_alerts v
JOIN mulenet_mart.dim_date d ON d.date_key = v.date_key
WHERE v.run_date = (SELECT MAX(run_date) FROM mulenet_mart.daily_alerts)
ORDER BY d."date";

-- 4. Top 3 alerted accounts by money received, per city.
--    (top N per group: ROW_NUMBER() OVER (PARTITION BY ...))
WITH inflow AS (
    SELECT dst_account_id AS account_id, SUM(amount) AS received
    FROM mulenet_mart.fact_transactions
    GROUP BY dst_account_id
), ranked AS (
    SELECT a.city, s.account_id, i.received, s.score,
           ROW_NUMBER() OVER (PARTITION BY a.city ORDER BY i.received DESC) AS rn
    FROM mulenet_mart.model_scores s
    JOIN mulenet_mart.dim_accounts a ON a.account_id = s.account_id
    JOIN inflow i ON i.account_id = s.account_id
    WHERE s.is_alert AND s.run_date = (SELECT MAX(run_date) FROM mulenet_mart.model_scores)
)
SELECT city, rn AS city_rank, account_id, ROUND(received, 0) AS received, ROUND(score, 4) AS score
FROM ranked
WHERE rn <= 3
ORDER BY city, rn;

-- 5. Rules versus model on the same run: alerts raised and how many were real mules.
--    (conditional aggregation: SUM(CASE WHEN ...))
SELECT s.run_date,
       SUM(CASE WHEN s.rule_score >= 1 THEN 1 ELSE 0 END)                        AS rule_alerts,
       SUM(CASE WHEN s.rule_score >= 1 AND l.is_mule = 1 THEN 1 ELSE 0 END)      AS rule_true,
       SUM(CASE WHEN s.is_alert THEN 1 ELSE 0 END)                               AS model_alerts,
       SUM(CASE WHEN s.is_alert AND l.is_mule = 1 THEN 1 ELSE 0 END)             AS model_true,
       ROUND(CAST(SUM(CASE WHEN s.rule_score >= 1 AND l.is_mule = 1 THEN 1 ELSE 0 END) AS double)
             / NULLIF(SUM(CASE WHEN s.rule_score >= 1 THEN 1 ELSE 0 END), 0), 3) AS rule_precision,
       ROUND(CAST(SUM(CASE WHEN s.is_alert AND l.is_mule = 1 THEN 1 ELSE 0 END) AS double)
             / NULLIF(SUM(CASE WHEN s.is_alert THEN 1 ELSE 0 END), 0), 3)        AS model_precision
FROM mulenet_mart.model_scores s
JOIN mulenet_eval.account_labels l ON l.account_id = s.account_id
GROUP BY s.run_date
ORDER BY s.run_date;
