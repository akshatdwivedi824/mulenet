"""Build and refresh the MuleNet warehouse on Athena.

The star schema is a set of Glue catalog tables pointing at curated/, so there is
nothing to copy: Spark's and the scoring job's files are queryable as soon as they
land. "Loading" means refreshing the Iceberg serving tables for a scoring run.

Run from the repo root with .venv active:
    python platform/warehouse/load.py --init          # create tables and views (safe to rerun)
    python platform/warehouse/load.py --refresh       # refresh serving tables for every scoring run
    python platform/warehouse/load.py --refresh --run-date 2026-12-01
    python platform/warehouse/load.py --query 1       # run analyst query 1 from sql/queries.sql
"""
import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLATFORM = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PLATFORM / "scoring"))
from athena import Athena, split_sql  # noqa: E402
from lake import Lake  # noqa: E402

SERVING = ["mulenet_mart.high_risk_rings", "mulenet_mart.daily_alerts", "mulenet_mart.alert_history"]
COUNTED = ["mulenet_mart.dim_accounts", "mulenet_mart.dim_devices", "mulenet_mart.dim_date",
           "mulenet_mart.fact_transactions", "mulenet_mart.account_features_daily",
           "mulenet_mart.model_scores", "mulenet_mart.ring_membership", "mulenet_eval.account_labels"] + SERVING


def mb(n):
    return f"{n / 1024 / 1024:.2f} MB"


def run_dates(lake):
    return sorted({k.split("run_date=")[1].split("/")[0] for k, _ in lake.list("curated/model_scores/")
                   if "run_date=" in k})


def init(ath, bucket):
    stmts = split_sql((PLATFORM / "sql" / "tables.sql").read_text(encoding="utf-8"))
    for s in stmts:
        s = s.replace("{bucket}", bucket)
        name = next((w for w in s.split() if w.startswith("mulenet_")), "?")
        t = time.time()
        ath.run(s, label=f"create {name}")
        print(f"  created  {name:<40} {time.time() - t:4.1f} s")


def refresh(ath, run_date):
    for s in split_sql((PLATFORM / "sql" / "refresh.sql").read_text(encoding="utf-8")):
        s = s.replace("{run_date}", run_date)
        verb = " ".join(s.split()[:3])
        t = time.time()
        q = ath.run(s, label=verb)
        scanned = q.get("Statistics", {}).get("DataScannedInBytes", 0)
        print(f"  {run_date}  {verb:<45} {time.time() - t:4.1f} s  scanned {mb(scanned)}")


def counts(ath):
    sql = " UNION ALL ".join(f"SELECT '{t}', COUNT(*) FROM {t}" for t in COUNTED)
    _, rows, scanned = ath.query(sql)
    print()
    for t, n in rows:
        print(f"  {t:<42} {int(n):>9,} rows")
    return scanned


def run_query(ath, n):
    stmts = split_sql((PLATFORM / "sql" / "queries.sql").read_text(encoding="utf-8"))
    if not 1 <= n <= len(stmts):
        sys.exit(f"Choose a query from 1 to {len(stmts)}")
    t = time.time()
    cols, rows, scanned = ath.query(stmts[n - 1], label=f"query {n}")
    widths = [min(40, max([len(c)] + [len(str(r[i] or "")) for r in rows])) for i, c in enumerate(cols)]
    fmt = lambda vals: "  " + "  ".join(str(v or "")[:w].ljust(w) for v, w in zip(vals, widths))  # noqa: E731
    print(fmt(cols))
    print("  " + "  ".join("-" * w for w in widths))
    for r in rows[:40]:
        print(fmt(r))
    print(f"\n  {len(rows)} row(s)" + (" (first 40 shown)" if len(rows) > 40 else "")
          + f", scanned {mb(scanned)} in {time.time() - t:.1f} s")


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--init", action="store_true", help="create Glue tables, Iceberg tables and views")
    g.add_argument("--refresh", action="store_true", help="refresh the Iceberg serving tables")
    g.add_argument("--query", type=int, help="run analyst query N from sql/queries.sql")
    ap.add_argument("--run-date", help="with --refresh: only this scoring run (YYYY-MM-DD)")
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--workgroup", default="mulenet")
    a = ap.parse_args()

    ath = Athena(a.profile, a.workgroup)
    if a.query:
        return run_query(ath, a.query)

    t0 = time.time()
    lake = Lake.open(None, a.profile)
    if a.init:
        print(f"\n  creating the warehouse over s3://{lake.bucket}\n")
        init(ath, lake.bucket)
    else:
        dates = [a.run_date] if a.run_date else run_dates(lake)
        if not dates:
            sys.exit("No scoring runs yet. Run: python platform/scoring/score.py")
        print(f"\n  refreshing serving tables for run(s): {', '.join(dates)}\n")
        for d in dates:
            refresh(ath, d)
        counts(ath)
    print(f"\n  done in {time.time() - t0:.0f} s; scanned {mb(ath.bytes_scanned)}, billed as {mb(ath.bytes_billed)} "
          f"(10 MB minimum per query) = about ${ath.bytes_billed / 1024 ** 4 * 5:.4f} at $5/TB, paid from credits\n")


if __name__ == "__main__":
    main()
