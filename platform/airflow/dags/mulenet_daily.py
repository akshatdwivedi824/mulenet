"""MuleNet daily pipeline: one run processes one day of payments end to end.

    ingest -> ingest_gate -> spark_etl -> etl_gate -> score -> refresh_warehouse -> check_warehouse

Every task takes the run's date ({{ ds }}) and only touches that day's partition
(or that day's scoring run), so any run can be retried, rerun or backfilled
without duplicating data. The two gates stop a run before bad data reaches the
next layer; they are not retried, because rerunning a failed check cannot fix data.

Backfill a range (Airflow 3), from the repo root:
    docker compose -f platform/airflow/docker-compose.yml exec airflow \
        airflow backfill create --dag-id mulenet_daily --from-date 2026-11-25 --to-date 2026-12-01
"""
import os
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import dag

REPO = os.environ.get("MULENET_REPO", "/opt/mulenet")
PY = os.path.join(os.environ.get("MULENET_VENV", "/home/airflow/mulenet-venv"), "bin", "python")


def step(task_id, script, args="", retries=2, timeout_min=20, doc=""):
    return BashOperator(
        task_id=task_id,
        bash_command=f"cd {REPO} && {PY} {script} {args}",
        retries=retries,
        retry_delay=timedelta(minutes=1),
        execution_timeout=timedelta(minutes=timeout_min),
        doc_md=doc,
    )


@dag(
    dag_id="mulenet_daily",
    description="Payments -> S3 lake -> Spark -> quality gates -> MuleNet model -> Athena",
    schedule="@daily",
    start_date=datetime(2026, 11, 1),
    end_date=datetime(2026, 12, 1),      # the simulated data covers 1 Nov to 1 Dec 2026
    catchup=False,                       # history is loaded with an explicit backfill, never by surprise
    max_active_runs=1,                   # one day at a time: Spark and the model share one container
    tags=["mulenet", "aml"],
    doc_md=__doc__,
)
def mulenet_daily():
    ingest = step("ingest", "platform/producer/replay.py", "--days {{ ds }}",
                  doc="Replay the day's payments through the ingestion Lambda into raw/ (idempotent: same batch IDs).")
    ingest_gate = step("ingest_gate", "platform/checks/gates.py", "ingest --date {{ ds }}", retries=0, timeout_min=5,
                       doc="Every event sent landed in raw/ or quarantine/; reject rate under 2%.")
    spark_etl = step("spark_etl", "platform/spark/etl.py", "--date {{ ds }}", timeout_min=30,
                     doc="Raw JSON -> typed, de-duplicated star schema and 24-hour features in curated/ (Parquet).")
    etl_gate = step("etl_gate", "platform/checks/gates.py", "etl --date {{ ds }}", retries=0, timeout_min=5,
                    doc="raw in = fact out + rejected; reject rate under 2%; features written.")
    score = step("score", "platform/scoring/score.py", "--as-of {{ ds }}", timeout_min=30,
                 doc="MuleNet's model on payments up to this date only; writes scores and rings to curated/.")
    refresh = step("refresh_warehouse", "platform/warehouse/load.py", "--refresh --run-date {{ ds }}",
                   doc="Rebuild the Iceberg serving tables for this run; MERGE alert history.")
    check = step("check_warehouse", "platform/checks/check_warehouse.py", retries=0,
                 doc="Athena shows exactly what the lake holds; guardrails in place.")

    ingest >> ingest_gate >> spark_etl >> etl_gate >> score >> refresh >> check


mulenet_daily()
