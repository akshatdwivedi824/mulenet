"""Day 3 check: does the Athena warehouse show exactly what the lake holds, safely and cheaply?

Run from the repo root with .venv active, in this order:
    python platform/scoring/score.py
    python platform/warehouse/load.py --init        (once)
    python platform/warehouse/load.py --refresh
    python platform/checks/check_warehouse.py

Each check runs on its own: a problem shows as a FAIL line with the reason,
never as a crash, and the summary says which step to rerun.
"""
import argparse
import io
import json
import sys
import traceback
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq

PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLATFORM / "warehouse"))
sys.path.insert(0, str(PLATFORM / "scoring"))
from athena import Athena  # noqa: E402
from lake import Lake  # noqa: E402

M = "mulenet_mart"
TABLES = {"dim_accounts": "curated/dim_accounts/", "dim_devices": "curated/dim_devices/",
          "dim_date": "curated/dim_date/", "fact_transactions": "curated/fact_transactions/",
          "account_features_daily": "curated/account_features_daily/",
          "model_scores": "curated/model_scores/", "ring_membership": "curated/ring_membership/"}
results = []
hints = set()


class Fail(Exception):
    """A check that ran but found a problem: (detail, hint for the fix)."""
    def __init__(self, detail, hint=None):
        super().__init__(detail)
        self.hint = hint


def check(name, fn):
    """Run one check; record PASS with its detail, or FAIL with the reason. Never raises."""
    try:
        results.append((name, "PASS", fn() or ""))
    except Fail as e:
        results.append((name, "FAIL", str(e)))
        if e.hint:
            hints.add(e.hint)
    except Exception as e:  # an unexpected error is a FAIL with its message, not a crash
        msg = str(e).splitlines()[0] if str(e) else type(e).__name__
        if "TABLE_NOT_FOUND" in msg or "does not exist" in msg:
            hints.add("python platform/warehouse/load.py --init")
        results.append((name, "FAIL", msg[:110]))
        if "--debug" in sys.argv:
            traceback.print_exc()


def parquet_rows(lake, prefix):
    return sum(pq.ParquetFile(io.BytesIO(lake.get(k))).metadata.num_rows
               for k, s in lake.list(prefix) if k.endswith(".parquet") and s > 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--workgroup", default="mulenet")
    ap.add_argument("--debug", action="store_true", help="print full tracebacks for unexpected errors")
    a = ap.parse_args()
    ath = Athena(a.profile, a.workgroup)
    lake = Lake.open(None, a.profile)
    session = ath.session
    state = {}

    # ---------------------------------------------------------------- the lake as Athena sees it

    def row_counts():
        sql = " UNION ALL ".join(f"SELECT '{t}', COUNT(*) FROM {M}.{t}" for t in TABLES)
        wh = {t: int(n) for t, n in ath.query(sql)[1]}
        lk = {t: parquet_rows(lake, p) for t, p in TABLES.items()}
        if lk["model_scores"] == 0:
            raise Fail("no scoring run in curated/model_scores/", "python platform/scoring/score.py")
        off = [f"{t}: athena {wh.get(t)}, lake {lk[t]}" for t in TABLES if wh.get(t) != lk[t]]
        if off:
            raise Fail("; ".join(off[:3]))
        return f"fact {wh['fact_transactions']:,}, features {wh['account_features_daily']:,}, scores {wh['model_scores']:,}"

    def money():
        lake_sum = Decimal(0)
        for k, s in lake.list("curated/fact_transactions/"):
            if k.endswith(".parquet") and s > 0:
                col = pq.read_table(io.BytesIO(lake.get(k)), columns=["amount"]).column("amount")
                lake_sum += sum((v for v in col.to_pylist() if v is not None), Decimal(0))
        wh_sum = Decimal(ath.scalar(f"SELECT CAST(SUM(amount) AS varchar) FROM {M}.fact_transactions") or "0")
        if wh_sum != lake_sum:
            raise Fail(f"athena Rs {wh_sum:,.2f}, lake Rs {lake_sum:,.2f}")
        return f"Rs {wh_sum:,.2f}"

    def no_dups():
        d = int(ath.scalar(f"SELECT COUNT(*) - COUNT(DISTINCT txn_id) FROM {M}.fact_transactions"))
        if d:
            raise Fail(f"{d} duplicates")

    def keys():
        n = int(ath.scalar(f"""
            SELECT (SELECT COUNT(*) FROM {M}.fact_transactions f LEFT JOIN {M}.dim_accounts a ON a.account_id = f.src_account_id WHERE a.account_id IS NULL)
                 + (SELECT COUNT(*) FROM {M}.fact_transactions f LEFT JOIN {M}.dim_accounts a ON a.account_id = f.dst_account_id WHERE a.account_id IS NULL)
                 + (SELECT COUNT(*) FROM {M}.fact_transactions f LEFT JOIN {M}.dim_date d ON d.date_key = f.date_key WHERE d.date_key IS NULL)
                 + (SELECT COUNT(*) FROM {M}.model_scores s LEFT JOIN {M}.dim_accounts a ON a.account_id = s.account_id WHERE a.account_id IS NULL)"""))
        if n:
            raise Fail(f"{n} orphan keys")

    def pruning():
        _, _, full = ath.query(f"SELECT SUM(amount) FROM {M}.fact_transactions")
        _, _, one = ath.query(f"SELECT SUM(amount) FROM {M}.fact_transactions WHERE dt = '2026-11-14'")
        days = int(ath.scalar(f"SELECT COUNT(DISTINCT dt) FROM {M}.fact_transactions"))
        detail = f"all {days} days {full / 1024:.0f} KB, one day {one / 1024:.0f} KB"
        if not (full > 0 and one < full * 0.10):
            raise Fail(detail)
        return detail

    check("Row counts in Athena = rows in the lake (7 tables)", row_counts)
    check("Total amount in Athena = total in the lake", money)
    check("No duplicate txn_id", no_dups)
    check("Every foreign key resolves (accounts, dates, scores)", keys)
    check("Partition pruning: one day scans <10% of all days", pruning)

    # ---------------------------------------------------------------- serving layer (needs a scoring run + refresh)

    def latest_run():
        last = ath.scalar(f"SELECT CAST(MAX(run_date) AS varchar) FROM {M}.model_scores")
        if last is None:
            raise Fail("no scoring run yet", "python platform/scoring/score.py")
        state["last"] = last
        return last

    def need_run():
        if "last" not in state:
            raise Fail("skipped: no scoring run", "python platform/scoring/score.py")
        return state["last"]

    def rings():
        last = need_run()
        got = int(ath.scalar(f"SELECT COUNT(*) FROM {M}.high_risk_rings WHERE run_date = DATE '{last}'"))
        want = int(ath.scalar(f"SELECT COUNT(DISTINCT ring_id) FROM {M}.ring_membership WHERE run_date = DATE '{last}'"))
        if got != want or got == 0:
            raise Fail(f"{got} rings in the table, {want} detected", "python platform/warehouse/load.py --refresh")
        return f"{got} rings"

    def daily():
        last = need_run()
        n = int(ath.scalar(f"SELECT COUNT(*) FROM {M}.daily_alerts WHERE run_date = DATE '{last}'"))
        if n == 0:
            raise Fail("empty for the latest run", "python platform/warehouse/load.py --refresh")
        return f"{n} days"

    def history():
        need_run()
        _, h, _ = ath.query(f"""SELECT COUNT(*), COALESCE(MAX(times_alerted), 0),
                                      (SELECT COUNT(DISTINCT run_date) FROM {M}.model_scores),
                                      (SELECT COUNT(DISTINCT account_id) FROM {M}.model_scores WHERE is_alert)
                               FROM {M}.alert_history""")
        n_hist, max_times, n_runs, n_alerted = (int(x) for x in h[0])
        detail = f"{n_hist} accounts, max times_alerted {max_times} over {n_runs} run(s)"
        if n_hist == 0:
            raise Fail("empty", "python platform/warehouse/load.py --refresh")
        if n_hist != n_alerted or max_times > n_runs:
            raise Fail(detail + f"; expected {n_alerted} accounts")
        return detail

    def quality():
        last = need_run()
        key = f"curated/_runs/model/run_date={last}/metrics.json"
        metrics = json.loads(lake.get(key))
        _, q, _ = ath.query(f"""SELECT alerts, true_mules, "precision" FROM mulenet_eval.v_alert_quality
                                WHERE run_date = DATE '{last}'""")
        if not q:
            raise Fail("view returned no rows", "python platform/warehouse/load.py --init")
        alerts, true_mules, prec = int(q[0][0]), int(q[0][1]), float(q[0][2])
        want_p = metrics["model"]["precision@200"]
        detail = f"{true_mules}/{alerts} = {prec:.3f} (model says {want_p})"
        if alerts != metrics.get("alerts", 200) or abs(prec - want_p) >= 1e-3:
            raise Fail(detail)
        return detail

    check("Latest scoring run found", latest_run)
    check("high_risk_rings has every detected ring", rings)
    check("daily_alerts covers the activity days", daily)
    check("alert_history: one row per alerted account, no double counting", history)
    check("Alert precision in SQL = model's precision@200", quality)

    # ---------------------------------------------------------------- guardrails

    def scan_cap():
        cfg = session.client("athena").get_work_group(WorkGroup=a.workgroup)["WorkGroup"]["Configuration"]
        cutoff = cfg.get("BytesScannedCutoffPerQuery", 0)
        if not (cfg.get("EnforceWorkGroupConfiguration") and cutoff > 0):
            raise Fail("no enforced cap", "cd platform/terraform; terraform apply")
        return f"{cutoff / 1024 / 1024:.0f} MB per query, enforced"

    def analyst_policy():
        acct = session.client("sts").get_caller_identity()["Account"]
        iam = session.client("iam")
        arn = f"arn:aws:iam::{acct}:policy/mulenet-athena-analyst"
        ver = iam.get_policy(PolicyArn=arn)["Policy"]["DefaultVersionId"]
        doc = json.dumps(iam.get_policy_version(PolicyArn=arn, VersionId=ver)["PolicyVersion"]["Document"])
        bucket, region = lake.bucket, session.region_name
        cases = [("s3:GetObject", f"arn:aws:s3:::{bucket}/curated/x.parquet", "allowed"),
                 ("s3:GetObject", f"arn:aws:s3:::{bucket}/labels/accounts/account_labels.csv", "denied"),
                 ("s3:GetObject", f"arn:aws:s3:::{bucket}/raw/x.json", "denied"),
                 ("s3:PutObject", f"arn:aws:s3:::{bucket}/curated/x.parquet", "denied"),
                 ("glue:GetTable", f"arn:aws:glue:{region}:{acct}:table/mulenet_eval/account_labels", "denied")]
        wrong = []
        for action, res, want in cases:
            r = iam.simulate_custom_policy(PolicyInputList=[doc], ActionNames=[action], ResourceArns=[res])
            got = "allowed" if r["EvaluationResults"][0]["EvalDecision"] == "allowed" else "denied"
            if got != want:
                wrong.append(f"{action} on {res.split(':')[-1]} is {got}")
        if wrong:
            raise Fail("; ".join(wrong))
        return "reads curated/ only; labels/, raw/ and eval tables hidden; no writes"

    check("Workgroup enforces a per-query scan cap", scan_cap)
    check("Analyst policy: curated yes; labels, raw, writes no", analyst_policy)

    # ---------------------------------------------------------------- report
    w = max(len(r[0]) for r in results)
    print()
    for name, status, detail in results:
        print(f"  {status:<4}  {name:<{w}}  {detail}")
    fails = sum(1 for r in results if r[1] == "FAIL")
    print(f"\n  {len(results) - fails} PASS, {fails} FAIL   (scanned {ath.bytes_scanned / 1024 / 1024:.1f} MB, "
          f"billed as {ath.bytes_billed / 1024 / 1024:.0f} MB = about ${ath.bytes_billed / 1024 ** 4 * 5:.4f}, from credits)")
    if fails == 0:
        print("  Day 3 done: start Day 4.\n")
    else:
        order = ["python platform/scoring/score.py", "python platform/warehouse/load.py --init",
                 "python platform/warehouse/load.py --refresh", "cd platform/terraform; terraform apply"]
        todo = [h for h in order if h in hints]
        if todo:
            print("  To fix, run:\n" + "".join(f"      {h}\n" for h in todo) + "  then this check again.\n")
        else:
            print("  Fix the FAIL rows (add --debug for full errors), then rerun.\n")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()