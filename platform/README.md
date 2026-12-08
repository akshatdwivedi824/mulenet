# MuleNet data platform

AWS pipeline for MuleNet: Lambda ingestion into S3, PySpark ETL to Parquet, Redshift Serverless star schema, orchestrated by Airflow and provisioned with Terraform.

| Folder | Holds | Built on |
|---|---|---|
| `terraform/` | S3, Lambda, IAM roles, Redshift Serverless | Day 1, Day 3 |
| `producer/` | Replay producer that sends simulated payments to Lambda | Day 1 |
| `lambda/` | Ingestion function: validate, write to `raw/` or `quarantine/` | Day 1 |
| `spark/` | ETL job: schema, dedupe, features, Parquet to `curated/` | Day 2 |
| `sql/` | Redshift DDL, COPY loads, materialized views, analyst queries | Day 3 |
| `airflow/` | Docker Compose and the `mulenet_daily` DAG | Day 4 |
| `checks/` | PASS/FAIL scripts, one per day | every day |

Run the setup check from the repo root:

```
python platform/checks/check_setup.py
```
