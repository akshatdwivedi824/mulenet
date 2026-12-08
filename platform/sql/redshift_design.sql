-- REFERENCE ONLY: the Redshift Serverless design of this warehouse (needs the AWS Paid plan, so it is
-- not deployed). Kept to discuss distribution keys, sort keys and COPY loads in interviews.
-- The running warehouse is Athena: see tables.sql.
--
-- MuleNet warehouse: star schema in Redshift Serverless.
--
-- COPY from Parquet maps columns BY POSITION, so every table lists its columns
-- in exactly the order the Parquet files hold them. Do not reorder.
--
-- Distribution and sort keys:
--   * Small dimensions are DISTSTYLE ALL: a full copy on every node, so joins
--     to them never move data.
--   * fact_transactions is distributed on the sending account and sorted by
--     date then time: the common questions are "what did this account send"
--     and "what happened on these days", and date filters skip whole blocks.
--   * account_features_daily and model_scores share DISTKEY(account_id), so
--     joining an account's features to its score happens on the same node.
-- Primary and foreign keys are declared for the query planner and for
-- documentation; Redshift does not enforce them, which is why
-- check_warehouse.py tests them.

CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS eval;

CREATE TABLE IF NOT EXISTS mart.dim_accounts (
    account_id      VARCHAR(16) NOT NULL,
    kind            VARCHAR(16),
    customer_type   VARCHAR(32),
    kyc_tier        VARCHAR(16),
    bank            VARCHAR(16),
    city            VARCHAR(32),
    open_date       DATE,
    PRIMARY KEY (account_id)
)
DISTSTYLE ALL
SORTKEY (account_id);

CREATE TABLE IF NOT EXISTS mart.dim_devices (
    device_id       VARCHAR(16) NOT NULL,
    account_id      VARCHAR(16) NOT NULL,
    first_seen      DATE,
    FOREIGN KEY (account_id) REFERENCES mart.dim_accounts (account_id)
)
DISTSTYLE ALL
SORTKEY (device_id);

CREATE TABLE IF NOT EXISTS mart.dim_date (
    date_key        INTEGER NOT NULL,
    calendar_date   DATE,
    day_name        VARCHAR(10),
    is_weekend      BOOLEAN,
    week_of_year    INTEGER,
    month           INTEGER,
    year            INTEGER,
    PRIMARY KEY (date_key)
)
DISTSTYLE ALL
SORTKEY (date_key);

CREATE TABLE IF NOT EXISTS mart.fact_transactions (
    txn_id          VARCHAR(16) NOT NULL,
    ts              TIMESTAMP,
    date_key        INTEGER,
    src_account_id  VARCHAR(16),
    dst_account_id  VARCHAR(16),
    amount          DECIMAL(14, 2),
    channel         VARCHAR(16),
    hour            INTEGER,
    PRIMARY KEY (txn_id),
    FOREIGN KEY (src_account_id) REFERENCES mart.dim_accounts (account_id),
    FOREIGN KEY (dst_account_id) REFERENCES mart.dim_accounts (account_id),
    FOREIGN KEY (date_key) REFERENCES mart.dim_date (date_key)
)
DISTKEY (src_account_id)
COMPOUND SORTKEY (date_key, ts);

CREATE TABLE IF NOT EXISTS mart.account_features_daily (
    account_id            VARCHAR(16) NOT NULL,
    out_cnt               BIGINT,
    out_amt               DOUBLE PRECISION,
    out_receivers         BIGINT,
    peak_out_cnt_24h      BIGINT,
    peak_out_amt_24h      DOUBLE PRECISION,
    in_cnt                BIGINT,
    in_amt                DOUBLE PRECISION,
    in_senders            BIGINT,
    peak_in_cnt_24h       BIGINT,
    peak_in_amt_24h       DOUBLE PRECISION,
    peak_senders_24h      INTEGER,
    min_dwell_min         DOUBLE PRECISION,
    median_dwell_min      DOUBLE PRECISION,
    fast_passthrough_cnt  BIGINT,
    pass_through_ratio    DOUBLE PRECISION,
    date_key              INTEGER,
    FOREIGN KEY (account_id) REFERENCES mart.dim_accounts (account_id)
)
DISTKEY (account_id)
SORTKEY (date_key);

CREATE TABLE IF NOT EXISTS mart.model_scores (
    run_date        DATE NOT NULL,
    account_id      VARCHAR(16) NOT NULL,
    score           DOUBLE PRECISION,
    alert_rank      INTEGER,
    rule_score      DOUBLE PRECISION,
    rules_fired     VARCHAR(512),
    top_reasons     VARCHAR(2048),
    detected_ring   VARCHAR(16),
    is_alert        BOOLEAN,
    FOREIGN KEY (account_id) REFERENCES mart.dim_accounts (account_id)
)
DISTKEY (account_id)
COMPOUND SORTKEY (run_date, alert_rank);

CREATE TABLE IF NOT EXISTS mart.ring_membership (
    run_date        DATE NOT NULL,
    ring_id         VARCHAR(16) NOT NULL,
    account_id      VARCHAR(16) NOT NULL,
    is_hub          BOOLEAN,
    pattern         VARCHAR(32),
    ring_size       INTEGER,
    money_moved     DOUBLE PRECISION,
    mean_score      DOUBLE PRECISION
)
DISTSTYLE ALL
SORTKEY (run_date, ring_id);

-- Ground truth for measuring alert quality only. Kept in its own schema so it
-- is never joined into features by accident.
CREATE TABLE IF NOT EXISTS eval.account_labels (
    account_id      VARCHAR(16) NOT NULL,
    is_mule         SMALLINT,
    mule_role       VARCHAR(8),
    ring_id         VARCHAR(16)
)
DISTSTYLE ALL
SORTKEY (account_id);
