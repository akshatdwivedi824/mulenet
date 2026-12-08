# Day 2 run sheet: PySpark ETL and quality gate

All commands run from the repo root (C:\Users\91830\mulenet) with .venv active.

1. Upload reference data (account master, devices) and, separately, the labels:
       python platform/producer/upload_reference.py

2. Replay again with the Day 2 producer. It adds 0.1% of events that only Spark
   can catch (unknown accounts, cross-batch resends). Same batch IDs, so this
   overwrites Day 1's files instead of adding to them:
       python platform/producer/replay.py
       python platform/checks/check_ingest.py

3. Build the Spark image (one time, 5-10 minutes, about 1.5 GB):
       docker compose -f platform/docker-compose.yml build

4. One day first, then everything:
       docker compose -f platform/docker-compose.yml run --rm spark python platform/spark/etl.py --date 2026-11-02
       docker compose -f platform/docker-compose.yml run --rm spark python platform/spark/etl.py --all

5. Check:
       docker compose -f platform/docker-compose.yml run --rm spark python platform/checks/check_etl.py

6. Prove reruns are safe: reprocess one day, check again; totals must not change.
       docker compose -f platform/docker-compose.yml run --rm spark python platform/spark/etl.py --date 2026-11-14
       docker compose -f platform/docker-compose.yml run --rm spark python platform/checks/check_etl.py

7. Commit (plain message):
       git add platform
       git commit -m "Day 2: PySpark ETL, star schema, rolling features, ETL check"
       git push
