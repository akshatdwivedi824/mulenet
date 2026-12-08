# Day 4 run sheet: Airflow, backfill, proof and teardown

All commands from the repo root (C:\Users\91830\mulenet) in PowerShell.

1. Build and start Airflow (first build 10-15 minutes, about 3 GB):
       docker compose -f platform/airflow/docker-compose.yml up -d --build
       docker compose -f platform/airflow/docker-compose.yml logs -f airflow     # Ctrl+C once you see the API server running
   Open http://localhost:8080. The DAG "mulenet_daily" appears (paused) within a minute.

2. Check the DAG parsed and the container can reach AWS:
       docker compose -f platform/airflow/docker-compose.yml exec airflow airflow dags list-import-errors
       docker compose -f platform/airflow/docker-compose.yml exec airflow /home/airflow/mulenet-venv/bin/python -c "import boto3; print(boto3.Session(profile_name='mulenet').client('sts').get_caller_identity()['Arn'])"

3. One day first (about 5 minutes):
       docker compose -f platform/airflow/docker-compose.yml exec airflow airflow dags unpause mulenet_daily
       docker compose -f platform/airflow/docker-compose.yml exec airflow airflow backfill create --dag-id mulenet_daily --from-date 2026-11-30 --to-date 2026-11-30 --max-active-runs 1
   Watch it in the UI: Dags > mulenet_daily > Grid. All 7 boxes should turn green.

4. Backfill the last week (about 30 minutes, one day at a time):
       docker compose -f platform/airflow/docker-compose.yml exec airflow airflow backfill create --dag-id mulenet_daily --from-date 2026-11-25 --to-date 2026-12-01 --max-active-runs 1

5. Prove reruns are safe: in the UI, open the 2026-11-28 run, select "Clear" on the whole run
   and let it run again. Then the whole-pipeline check (about 10 minutes):
       docker compose -f platform/airflow/docker-compose.yml exec -w /opt/mulenet airflow /home/airflow/mulenet-venv/bin/python platform/checks/check_platform.py

6. Proof for the README and interviews: save screenshots into docs/platform/
       - Airflow Grid view with the green runs, and the Graph view of one run
       - Athena console: query 5 (rules vs model) and query 1 (alert queue)
       - S3 console: the zones raw/, quarantine/, curated/, warehouse/
       - Billing > Bills or Credits: the cost
   and the terminal output of check_platform.py.

7. Commit (plain message):
       git add -A platform docs
       git status          # no .work/, out/, .terraform/ or .tfstate files
       git commit -m "Day 4: Airflow DAG with quality gates, backfill, platform check, README"
       git push

8. Tear down (only after the screenshots are saved):
       docker compose -f platform/airflow/docker-compose.yml down
       cd platform/terraform
       terraform destroy        # removes the bucket and all its data, Lambda, Athena, Glue, IAM
       cd ../..
   Rebuild for a demo later with: terraform apply, then the Day 1-4 run sheets.
