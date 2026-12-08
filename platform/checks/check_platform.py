"""The whole pipeline in one command: ingestion, ETL and warehouse checks, one summary.

Runs inside the Airflow container, which has Spark and every library the checks need:
    docker compose -f platform/airflow/docker-compose.yml exec -w /opt/mulenet airflow \
        /home/airflow/mulenet-venv/bin/python platform/checks/check_platform.py
"""
import re
import subprocess
import sys
import time
from pathlib import Path

CHECKS = Path(__file__).resolve().parent
STAGES = [("Ingestion (S3 + Lambda)", "check_ingest.py"),
          ("ETL (Spark, curated zone)", "check_etl.py"),
          ("Warehouse (Athena + Iceberg)", "check_warehouse.py")]


def main():
    t0 = time.time()
    summary = []
    for name, script in STAGES:
        t = time.time()
        print(f"\n=== {name}: {script}")
        p = subprocess.run([sys.executable, str(CHECKS / script)], capture_output=True, text=True)
        out = p.stdout + (p.stderr if p.returncode not in (0, 1) else "")
        lines = [ln for ln in out.splitlines() if re.match(r"\s+(PASS|WARN|FAIL)\s", ln)]
        print("\n".join(lines) if lines else out[-2000:])
        n_pass = sum(ln.strip().startswith("PASS") for ln in lines)
        n_fail = sum(ln.strip().startswith("FAIL") for ln in lines)
        n_warn = sum(ln.strip().startswith("WARN") for ln in lines)
        ok = p.returncode == 0 and n_fail == 0
        summary.append((name, ok, n_pass, n_warn, n_fail, time.time() - t))

    print("\n=== MuleNet platform")
    for name, ok, n_pass, n_warn, n_fail, secs in summary:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<30} {n_pass:>2} pass, {n_warn} warn, {n_fail} fail  ({secs:.0f} s)")
    total = sum(s[2] for s in summary)
    bad = [s for s in summary if not s[1]]
    print(f"\n  {total} checks passed across {len(summary)} stages in {time.time() - t0:.0f} s"
          + ("" if not bad else f"; {len(bad)} stage(s) failing"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
