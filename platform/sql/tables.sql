-- MuleNet warehouse on Athena: Glue Data Catalog tables over the lake.
-- {bucket} is filled in by load.py.
--
-- Two kinds of table:
--   * EXTERNAL tables point at the Parquet that Spark and the scoring job write
--     to curated/. Nothing is copied: a new day is queryable as soon as its
--     files land. Athena maps Parquet columns BY NAME, so names match the files.
--   * ICEBERG tables in warehouse/ are the serving layer (the materialized-view
--     equivalent). load.py refreshes them with DELETE/INSERT and MERGE, each an
--     atomic Iceberg commit, so reruns are safe.
--
-- Partition projection: Athena computes the dt= / run_date= folders from the
-- table properties instead of a partition list, so no MSCK REPAIR or crawler is
-- ever needed, and filtering on dt reads only that day's files (pruning).

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.dim_accounts (
    account_id      string,
    kind            string,
    customer_type   string,
    kyc_tier        string,
    bank            string,
    city            string,
    open_date       date
)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/dim_accounts/';

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.dim_devices (
    device_id       string,
    account_id      string,
    first_seen      date
)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/dim_devices/';

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.dim_date (
    date_key        int,
    `date`          date,
    day_name        string,
    is_weekend      boolean,
    week_of_year    int,
    month           int,
    year            int
)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/dim_date/';

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.fact_transactions (
    txn_id          string,
    ts              timestamp,
    date_key        int,
    src_account_id  string,
    dst_account_id  string,
    amount          decimal(14,2),
    channel         string,
    hour            int
)
PARTITIONED BY (dt string)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/fact_transactions/'
TBLPROPERTIES (
    'projection.enabled'          = 'true',
    'projection.dt.type'          = 'date',
    'projection.dt.format'        = 'yyyy-MM-dd',
    'projection.dt.range'         = '2026-11-01,NOW',
    'projection.dt.interval'      = '1',
    'projection.dt.interval.unit' = 'DAYS',
    'storage.location.template'   = 's3://{bucket}/curated/fact_transactions/dt=${dt}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.account_features_daily (
    account_id            string,
    out_cnt               bigint,
    out_amt               double,
    out_receivers         bigint,
    peak_out_cnt_24h      bigint,
    peak_out_amt_24h      double,
    in_cnt                bigint,
    in_amt                double,
    in_senders            bigint,
    peak_in_cnt_24h       bigint,
    peak_in_amt_24h       double,
    peak_senders_24h      int,
    min_dwell_min         double,
    median_dwell_min      double,
    fast_passthrough_cnt  bigint,
    pass_through_ratio    double,
    date_key              int
)
PARTITIONED BY (dt string)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/account_features_daily/'
TBLPROPERTIES (
    'projection.enabled'          = 'true',
    'projection.dt.type'          = 'date',
    'projection.dt.format'        = 'yyyy-MM-dd',
    'projection.dt.range'         = '2026-11-01,NOW',
    'projection.dt.interval'      = '1',
    'projection.dt.interval.unit' = 'DAYS',
    'storage.location.template'   = 's3://{bucket}/curated/account_features_daily/dt=${dt}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.model_scores (
    run_date        date,
    account_id      string,
    score           double,
    `rank`          int,
    rule_score      double,
    rules_fired     string,
    top_reasons     string,
    detected_ring   string,
    is_alert        boolean
)
PARTITIONED BY (run_part string)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/model_scores/'
TBLPROPERTIES (
    'projection.enabled'                = 'true',
    'projection.run_part.type'          = 'date',
    'projection.run_part.format'        = 'yyyy-MM-dd',
    'projection.run_part.range'         = '2026-11-01,NOW',
    'projection.run_part.interval'      = '1',
    'projection.run_part.interval.unit' = 'DAYS',
    'storage.location.template'         = 's3://{bucket}/curated/model_scores/run_date=${run_part}/'
);

CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_mart.ring_membership (
    run_date        date,
    ring_id         string,
    account_id      string,
    is_hub          boolean,
    pattern         string,
    ring_size       int,
    money_moved     double,
    mean_score      double
)
PARTITIONED BY (run_part string)
STORED AS PARQUET
LOCATION 's3://{bucket}/curated/ring_membership/'
TBLPROPERTIES (
    'projection.enabled'                = 'true',
    'projection.run_part.type'          = 'date',
    'projection.run_part.format'        = 'yyyy-MM-dd',
    'projection.run_part.range'         = '2026-11-01,NOW',
    'projection.run_part.interval'      = '1',
    'projection.run_part.interval.unit' = 'DAYS',
    'storage.location.template'         = 's3://{bucket}/curated/ring_membership/run_date=${run_part}/'
);

-- Ground truth: its own database, which the analyst policy cannot read.
CREATE EXTERNAL TABLE IF NOT EXISTS mulenet_eval.account_labels (
    account_id      string,
    is_mule         int,
    mule_role       string,
    ring_id         string
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION 's3://{bucket}/labels/accounts/'
TBLPROPERTIES ('skip.header.line.count' = '1');

-- ---------------------------------------------------------------- serving layer (Iceberg)

CREATE TABLE IF NOT EXISTS mulenet_mart.high_risk_rings (
    run_date         date,
    ring_id          string,
    pattern          string,
    ring_size        int,
    hub_account      string,
    money_moved      double,
    mean_score       double,
    top_score        double,
    members_alerted  bigint
)
PARTITIONED BY (run_date)
LOCATION 's3://{bucket}/warehouse/high_risk_rings/'
TBLPROPERTIES ('table_type' = 'ICEBERG', 'format' = 'parquet', 'write_compression' = 'snappy');

CREATE TABLE IF NOT EXISTS mulenet_mart.daily_alerts (
    run_date                 date,
    date_key                 int,
    alerted_accounts_active  bigint,
    inflow                   double,
    outflow                  double,
    avg_pass_through         double,
    fastest_dwell_min        double,
    fast_passthroughs        bigint
)
PARTITIONED BY (run_date)
LOCATION 's3://{bucket}/warehouse/daily_alerts/'
TBLPROPERTIES ('table_type' = 'ICEBERG', 'format' = 'parquet', 'write_compression' = 'snappy');

-- One row per account ever alerted; MERGE keeps first/last alert dates across runs.
CREATE TABLE IF NOT EXISTS mulenet_mart.alert_history (
    account_id        string,
    first_alert_date  date,
    last_alert_date   date,
    times_alerted     int,
    last_score        double,
    last_rank         int,
    last_ring         string
)
LOCATION 's3://{bucket}/warehouse/alert_history/'
TBLPROPERTIES ('table_type' = 'ICEBERG', 'format' = 'parquet', 'write_compression' = 'snappy');

CREATE OR REPLACE VIEW mulenet_eval.v_alert_quality AS
SELECT s.run_date,
       COUNT(*)                                             AS alerts,
       SUM(l.is_mule)                                       AS true_mules,
       ROUND(CAST(SUM(l.is_mule) AS double) / COUNT(*), 4)  AS "precision",
       ROUND(CAST(SUM(l.is_mule) AS double)
             / (SELECT SUM(a.is_mule) FROM mulenet_eval.account_labels a
                JOIN mulenet_mart.dim_accounts d ON d.account_id = a.account_id
                WHERE d.kind = 'customer'), 4)              AS recall
FROM mulenet_mart.model_scores s
JOIN mulenet_eval.account_labels l ON l.account_id = s.account_id
WHERE s.is_alert
GROUP BY s.run_date;
