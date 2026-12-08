# MuleNet data platform

An AWS data pipeline for MuleNet's money-mule detection: 224k UPI payments
flow from a replay producer through a Lambda into an S3 lake, are cleaned and
modelled by PySpark into a star schema, scored by MuleNet's model, and served
through Athena and Iceberg tables. Airflow runs it daily, Terraform builds and
destroys it, and every stage has a PASS/FAIL check.

The payments are simulated (see the main README); the pipeline treats them as a
real stream: it never sees the labels except where a model is trained or scored.

```mermaid
flowchart LR
    P[Replay producer<br/>one day per run] -->|micro-batches| L[AWS Lambda<br/>validate]
    L --> R[(S3 raw/<br/>JSON by day)]
    L --> Q[(S3 quarantine/<br/>with reason)]
    R --> S[PySpark ETL<br/>dedupe, keys, 24h windows]
    S --> C[(S3 curated/<br/>Parquet star schema)]
    S --> Q
    C --> M[MuleNet scoring<br/>graph + LightGBM, as of the run date]
    M --> C
    C --> A[Athena + Glue catalog<br/>partition projection]
    A --> I[(Iceberg serving tables<br/>rings, daily alerts, alert history)]
    AF{{Airflow DAG mulenet_daily}} -.runs.-> P & S & M & A
    TF{{Terraform}} -.creates.-> L & R & A
```

## What runs where

| Stage | Built with | Output | Check |
|---|---|---|---|
| Ingestion | Lambda (Python), S3, IAM | `raw/transactions/year=/month=/day=/`, `quarantine/` | `check_ingest.py` |
| ETL | PySpark 3.5 in Docker, S3A | `curated/fact_transactions`, `account_features_daily`, `dim_accounts`, `dim_devices`, `dim_date` | `check_etl.py` |
| Scoring | MuleNet's pipeline, unchanged | `curated/model_scores`, `ring_membership` | in `check_warehouse.py` |
| Warehouse | Athena (Trino SQL), Glue Data Catalog, Iceberg | `mulenet_mart.*`, `mulenet_eval.v_alert_quality` | `check_warehouse.py` |
| Orchestration | Airflow 3.4 (standalone, Docker) | `mulenet_daily`: 7 tasks, 2 quality gates | `check_platform.py` |
| Infrastructure | Terraform (AWS provider 6) | S3, Lambda, IAM, Athena workgroup, Glue databases | `check_setup.py` |

## Results

| Measure | Value |
|---|---|
| Payments replayed | 224,507 over 31 days (including 1,335 broken on purpose) |
| Rejected by the Lambda (per event) | 1,106, each with a reason, all matching what was broken |
| Rejected by Spark (cross-batch duplicates, unknown accounts) | 229, all matching |
| Loaded into the fact table | 223,172; money reconciles to the paisa across S3, Parquet and Athena |
| Model on the cleaned data | PR-AUC 0.99, 197 of the top 200 alerts are real mules (rules: 12.6%) |
| Rings recovered | 30 of 30 |
| Partition pruning | one day scans 34 KB instead of 1,105 KB |
| Cost | under one US cent, from AWS Free Tier credits; nothing left running after `terraform destroy` |

## Proof

Captured on the live AWS deployment before it was torn down.

| | |
|---|---|
| ![Airflow grid](../docs/platform/airflow-grid.png) | ![Airflow graph](../docs/platform/airflow-graph.png) |
| Daily runs, every task green | One run: 7 tasks, 2 quality gates |
| ![Athena: rules vs model](../docs/platform/athena-rules-vs-model.png) | ![Athena: alert queue](../docs/platform/athena-alert-queue.png) |
| Rules vs model, in SQL | The alert queue, in SQL |

![S3 zones](../docs/platform/s3-zones.png)

The lake's zones in S3. Full output of the 33 end-to-end checks:
[docs/platform/check_platform.txt](../docs/platform/check_platform.txt).

## Design choices

- **Two quality layers.** The Lambda rejects what one event can show (format, amount, timestamp).
  Spark rejects what needs context (a resend in a later batch, a payment to an unknown account).
  Both write rejects with a reason; nothing is silently dropped.
- **Idempotent by partition.** Every stage writes only its own day (or scoring run) and overwrites it.
  Reruns, retries and backfills never duplicate data; each check proves it.
- **Labels are fenced off.** Ground truth lives in `labels/`, which the ETL never reads and the
  analyst IAM policy cannot see. Only model training and the evaluation view use it.
- **No future data.** A run for day D scores with payments up to D only (`score.py --as-of`).
- **Iceberg for serving.** `MERGE` keeps one row per alerted account with first and last alert dates,
  computed over all runs so the result is the same in any order.
- **Guardrails.** Athena cancels any query scanning over 1 GB; raw data expires after 30 days;
  the bucket blocks public access and is encrypted; each service has its own least-privilege role.
- **Why Athena, not Redshift.** The account stays on AWS's Free plan, so nothing can be charged.
  `sql/redshift_design.sql` holds the Redshift version of the schema (distribution and sort keys,
  COPY by manifest) for when sub-second dashboards at scale would justify a warehouse cluster.

## Run it

Each day's run sheet is in `DAY1.md` to `DAY4.md`. In short, from the repo root:

```powershell
cd platform\terraform; terraform apply; cd ..\..
python platform\producer\upload_reference.py
docker compose -f platform\airflow\docker-compose.yml up -d --build
docker compose -f platform\airflow\docker-compose.yml exec airflow airflow dags unpause mulenet_daily
docker compose -f platform\airflow\docker-compose.yml exec airflow airflow backfill create --dag-id mulenet_daily --from-date 2026-11-01 --to-date 2026-12-01 --max-active-runs 1
```

Tear everything down afterwards: `cd platform\terraform; terraform destroy`.