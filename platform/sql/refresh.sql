-- Refresh the Iceberg serving tables for one scoring run. {run_date} is filled in by load.py.
-- Each statement is one atomic Iceberg commit. Rings and daily alerts are replaced per run
-- (DELETE then INSERT); alert_history is an upsert (MERGE), so rerunning a run changes nothing.

DELETE FROM mulenet_mart.high_risk_rings WHERE run_date = DATE '{run_date}';

INSERT INTO mulenet_mart.high_risk_rings
SELECT r.run_date,
       r.ring_id,
       MAX(r.pattern),
       MAX(r.ring_size),
       MAX(CASE WHEN r.is_hub THEN r.account_id END),
       MAX(r.money_moved),
       MAX(r.mean_score),
       MAX(s.score),
       SUM(CASE WHEN s.is_alert THEN 1 ELSE 0 END)
FROM mulenet_mart.ring_membership r
JOIN mulenet_mart.model_scores s
  ON s.account_id = r.account_id AND s.run_date = r.run_date
WHERE r.run_part = '{run_date}' AND s.run_part = '{run_date}'
GROUP BY r.run_date, r.ring_id;

DELETE FROM mulenet_mart.daily_alerts WHERE run_date = DATE '{run_date}';

INSERT INTO mulenet_mart.daily_alerts
SELECT s.run_date,
       f.date_key,
       COUNT(*),
       SUM(f.in_amt),
       SUM(f.out_amt),
       AVG(f.pass_through_ratio),
       MIN(f.min_dwell_min),
       SUM(f.fast_passthrough_cnt)
FROM mulenet_mart.account_features_daily f
JOIN mulenet_mart.model_scores s ON s.account_id = f.account_id
WHERE s.is_alert AND s.run_part = '{run_date}'
GROUP BY s.run_date, f.date_key;

MERGE INTO mulenet_mart.alert_history t
USING (
    SELECT account_id, run_date, score, "rank" AS rnk, detected_ring
    FROM mulenet_mart.model_scores
    WHERE run_part = '{run_date}' AND is_alert
) s
ON t.account_id = s.account_id
WHEN MATCHED AND s.run_date > t.last_alert_date THEN
    UPDATE SET last_alert_date = s.run_date, times_alerted = t.times_alerted + 1,
               last_score = s.score, last_rank = s.rnk, last_ring = s.detected_ring
WHEN MATCHED AND s.run_date = t.last_alert_date THEN
    UPDATE SET last_score = s.score, last_rank = s.rnk, last_ring = s.detected_ring
WHEN NOT MATCHED THEN
    INSERT (account_id, first_alert_date, last_alert_date, times_alerted, last_score, last_rank, last_ring)
    VALUES (s.account_id, s.run_date, s.run_date, 1, s.score, s.rnk, s.detected_ring);
