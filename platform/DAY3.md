# Day 3 run sheet: Athena warehouse (Free plan, no card charges)

All commands from the repo root (C:\Users\91830\mulenet) with .venv active.
Stay on the Free plan: Athena and the Glue Data Catalog are included, and the
Free plan cannot charge your card. Athena's small cost comes out of credits.

0. If you copied the earlier Redshift version of Day 3, remove its files first:
       Remove-Item platform\terraform\redshift.tf, platform\sql\ddl.sql, platform\sql\views.sql, platform\warehouse\redshift.py -ErrorAction SilentlyContinue

1. Dependencies:
       pip install -r platform/requirements.txt

2. Create the Athena workgroup, Glue databases and analyst policy:
       cd platform/terraform
       terraform plan      # 4 to add, 1 to change (the S3 lifecycle rule), 0 to destroy
       terraform apply
       cd ../..

3. Score accounts with MuleNet's model, reading the curated zone (about 1 minute):
       python platform/scoring/score.py

4. Create the tables, then fill the Iceberg serving tables:
       python platform/warehouse/load.py --init
       python platform/warehouse/load.py --refresh

5. Check:
       python platform/checks/check_warehouse.py

6. Analyst queries (1 to 5), also runnable in the Athena console (workgroup "mulenet"):
       python platform/warehouse/load.py --query 1
       python platform/warehouse/load.py --query 5

7. Prove refreshes are safe: refresh again, check again; nothing may change.
       python platform/warehouse/load.py --refresh
       python platform/checks/check_warehouse.py

8. Commit (plain message):
       git add -A platform
       git commit -m "Day 3: Athena warehouse, Iceberg serving tables, scoring job, warehouse check"
       git push
