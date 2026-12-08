"""MuleNet scoring job: curated zone in, model scores and rings out.

The model is MuleNet's own pipeline, unchanged. This job only changes where its
inputs come from: instead of the simulator's CSVs it rebuilds them from the
curated zone (what survived ingestion and the ETL quality gate), then runs
build_graph -> build_features -> train_models -> detect_rings in a separate
workspace, so the repo's own data/ and models/ are never touched.

Training needs labels; those come from labels/, the restricted prefix the ETL
never reads. Outputs go back to the lake for Redshift to load:
    curated/model_scores/run_date=D/part-0.parquet       one row per customer
    curated/ring_membership/run_date=D/part-0.parquet    one row per ring member
    curated/_runs/model/run_date=D/metrics.json

Run from the repo root with .venv active:
    python platform/scoring/score.py
    python platform/scoring/score.py --as-of 2026-11-25                 # as Airflow runs it, one day at a time
    python platform/scoring/score.py --lake C:/path/to/local/lake     # local test copy
"""
import argparse
import io
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from lake import Lake, read_parquet_prefix  # noqa: E402

WORK = HERE / ".work"
STEPS = ["build_graph.py", "build_features.py", "train_models.py", "detect_rings.py"]

SCORE_SCHEMA = pa.schema([
    ("run_date", pa.date32()), ("account_id", pa.string()), ("score", pa.float64()),
    ("rank", pa.int32()), ("rule_score", pa.float64()), ("rules_fired", pa.string()),
    ("top_reasons", pa.string()), ("detected_ring", pa.string()), ("is_alert", pa.bool_()),
])
RING_SCHEMA = pa.schema([
    ("run_date", pa.date32()), ("ring_id", pa.string()), ("account_id", pa.string()),
    ("is_hub", pa.bool_()), ("pattern", pa.string()), ("ring_size", pa.int32()),
    ("money_moved", pa.float64()), ("mean_score", pa.float64()),
])


def parquet_bytes(df, schema):
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pandas(df, schema=schema, preserve_index=False), buf, compression="snappy")
    return buf.getvalue()


def rebuild_inputs(lake, raw_dir, as_of=None):
    """Write transactions.csv, accounts.csv, devices.csv in the format MuleNet's pipeline reads.
    With as_of, only payments up to and including that date are used: a daily run never sees the future."""
    fact = read_parquet_prefix(lake, "curated/fact_transactions/")
    if as_of:
        fact = fact[fact["dt"] <= as_of]
        if fact.empty:
            raise SystemExit(f"No payments on or before {as_of}")
    acc = read_parquet_prefix(lake, "curated/dim_accounts/")
    dev = read_parquet_prefix(lake, "curated/dim_devices/")
    txl = pd.read_csv(io.BytesIO(lake.get("labels/transactions/txn_labels.csv")),
                      dtype={"ring_id": str, "typology": str}, keep_default_na=False)
    accl = pd.read_csv(io.BytesIO(lake.get("labels/accounts/account_labels.csv")),
                       dtype={"ring_id": str, "mule_role": str}, keep_default_na=False)

    tx = (fact.rename(columns={"src_account_id": "src", "dst_account_id": "dst"})
              .merge(txl, on="txn_id", how="left"))
    tx["is_laundering"] = tx.is_laundering.fillna(0).astype(int)
    tx[["ring_id", "typology"]] = tx[["ring_id", "typology"]].fillna("")
    tx["ts"] = pd.to_datetime(tx.ts).dt.strftime("%Y-%m-%d %H:%M:%S")
    tx["amount"] = tx.amount.astype(float)
    tx = tx.sort_values(["ts", "txn_id"])[["txn_id", "ts", "src", "dst", "amount", "channel",
                                           "is_laundering", "ring_id", "typology"]]

    acc = acc.merge(accl, on="account_id", how="left")
    acc["open_date"] = pd.to_datetime(acc.open_date).dt.strftime("%Y-%m-%d")
    acc = acc[["account_id", "kind", "customer_type", "kyc_tier", "bank", "city", "open_date",
               "is_mule", "mule_role", "ring_id"]].sort_values("account_id")
    dev["first_seen"] = pd.to_datetime(dev.first_seen).dt.strftime("%Y-%m-%d")
    dev = dev[["device_id", "account_id", "first_seen"]].sort_values(["device_id", "account_id"])

    raw_dir.mkdir(parents=True, exist_ok=True)
    tx.to_csv(raw_dir / "transactions.csv", index=False)
    acc.to_csv(raw_dir / "accounts.csv", index=False)
    dev.to_csv(raw_dir / "devices.csv", index=False)
    return len(tx), len(acc), len(dev), fact["dt"].max()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=None, help="default: s3://mulenet-lake-<account>")
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--run-date", default=None, help="default: the latest date in the fact table")
    ap.add_argument("--as-of", default=None,
                    help="score using payments up to this date only (YYYY-MM-DD); also the run date. Airflow passes {{ ds }}")
    ap.add_argument("--alerts", type=int, default=200, help="top N accounts become alerts")
    a = ap.parse_args()
    t0 = time.time()
    lake = Lake.open(a.lake, a.profile)

    # 1. fresh workspace with MuleNet's pipeline code
    if WORK.exists():
        shutil.rmtree(WORK)
    shutil.copytree(ROOT / "pipeline", WORK / "pipeline", ignore=shutil.ignore_patterns("__pycache__"))
    n_tx, n_acc, n_dev, last_dt = rebuild_inputs(lake, WORK / "data" / "raw", a.as_of)
    run_date = a.as_of or a.run_date or str(last_dt)[:10]
    print(f"\n  lake: {lake.uri}\n  inputs rebuilt from curated/: {n_tx:,} payments, {n_acc:,} accounts, "
          f"{n_dev:,} device links  ({time.time() - t0:.0f} s)\n")

    # 2. MuleNet's own steps, unchanged
    for step in STEPS:
        t = time.time()
        p = subprocess.run([sys.executable, str(WORK / "pipeline" / step)], cwd=WORK,
                           capture_output=True, text=True)
        if p.returncode != 0:
            print(p.stdout[-3000:], p.stderr[-3000:])
            sys.exit(f"  {step} failed")
        print(f"  {step:<20} done  ({time.time() - t:.0f} s)")

    # 3. outputs -> Parquet -> lake
    proc = WORK / "data" / "processed"
    S = pd.read_csv(proc / "scores.csv", keep_default_na=False)
    rings = json.load(open(proc / "rings.json"))
    metrics = json.load(open(proc / "metrics.json"))

    def reason_text(js):
        try:
            return " | ".join(r["text"] for r in json.loads(js))
        except (ValueError, TypeError):
            return ""

    def rule_text(js):
        try:
            return ", ".join(json.loads(js))
        except (ValueError, TypeError):
            return ""

    rd = pd.Timestamp(run_date).date()
    scores = pd.DataFrame({
        "run_date": rd, "account_id": S.account_id, "score": S.score.astype(float),
        "rank": S["rank"].astype("int32"), "rule_score": pd.to_numeric(S.rule_score, errors="coerce").fillna(0.0),
        "rules_fired": S.rules_fired.map(rule_text), "top_reasons": S.reasons.map(reason_text),
        "detected_ring": S.detected_ring.replace("", None), "is_alert": S["rank"] <= a.alerts,
    })
    ring_rows = [{"run_date": rd, "ring_id": r["ring_id"], "account_id": m, "is_hub": m == r.get("hub"),
                  "pattern": r.get("pattern", ""), "ring_size": int(r["size"]),
                  "money_moved": float(r.get("money_moved", 0.0)), "mean_score": float(r.get("mean_score", 0.0))}
                 for r in rings for m in r["members"]]
    ring_df = pd.DataFrame(ring_rows, columns=[f.name for f in RING_SCHEMA])

    for table, df, schema in [("model_scores", scores, SCORE_SCHEMA), ("ring_membership", ring_df, RING_SCHEMA)]:
        prefix = f"curated/{table}/run_date={run_date}/"
        lake.delete_prefix(prefix)                       # rerun = replace, never append
        lake.put(prefix + "part-0.snappy.parquet", parquet_bytes(df, schema))
    metrics.update({"run_date": run_date, "input_payments": n_tx, "alerts": int(scores.is_alert.sum())})
    lake.put(f"curated/_runs/model/run_date={run_date}/metrics.json", json.dumps(metrics, indent=2), "application/json")

    m = metrics["model"]
    print(f"\n  run_date {run_date}: {len(scores):,} accounts scored, {int(scores.is_alert.sum())} alerts, "
          f"{len(rings)} rings ({len(ring_df)} members)")
    print(f"  model PR-AUC {m['pr_auc']}, precision@200 {m['precision@200']}, recall@200 {m['recall@200']}  "
          f"(rules: {metrics['rules']['alerts']} alerts at {metrics['rules']['precision']:.1%} precision)")
    print(f"  written to {lake.uri}/curated/model_scores/ and ring_membership/  ({time.time() - t0:.0f} s total)\n")


if __name__ == "__main__":
    main()
