# Day 1 run sheet: Terraform and ingestion

All commands run from the repo root (C:\Users\91830\mulenet) in PowerShell.

1. Install boto3 in the Python you use for MuleNet (activate .venv first if you have one):
       pip install -r platform/requirements.txt

2. Create the bucket, the Lambda and its role:
       cd platform/terraform
       terraform init
       terraform validate
       terraform plan        # read it: 9 resources to add, 0 to change, 0 to destroy
       terraform apply       # type yes
       cd ../..

3. Dry run, then one day, then everything:
       python platform/producer/replay.py --dry-run
       python platform/producer/replay.py --days 2026-11-01
       python platform/producer/replay.py

4. Check:
       python platform/checks/check_ingest.py

5. Prove idempotency: rerun the replay for one day and the check again.
   The counts must not change.
       python platform/producer/replay.py --days 2026-11-05
       python platform/checks/check_ingest.py

6. Commit (plain message):
       git add platform .gitignore
       git commit -m "Day 1: S3 lake, ingestion Lambda, replay producer, ingest check"
       git push
