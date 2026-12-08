"""Day 2 check: is the curated zone complete, correct and safe to load into Redshift?

Runs inside the Spark container, from the repo root (/work):
    python platform/checks/check_etl.py
    python platform/checks/check_etl.py --lake /work/tmp/lake        # local test lake

Compares raw/ (what landed), curated/ (what the ETL wrote), quarantine/etl/
(what it rejected) and the producer's manifest (what was broken on purpose).
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "platform" / "spark"))
from etl import build_spark, exists, raw_days, raw_path, RAW_SCHEMA  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

MANIFEST = ROOT / "platform" / "producer" / "out" / "manifest.json"
LABELS = {"is_mule", "mule_role", "ring_id", "is_laundering", "typology"}
FACT_SCHEMA = [("txn_id", "string"), ("ts", "timestamp"), ("date_key", "int"), ("src_account_id", "string"),
               ("dst_account_id", "string"), ("amount", "decimal(14,2)"), ("channel", "string"),
               ("hour", "int"), ("dt", "date")]

results = []


def row(name, ok, detail="", warn=False):
    results.append((name, "PASS" if ok else ("WARN" if warn else "FAIL"), detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=None)
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--region", default="ap-southeast-2")
    a = ap.parse_args()

    lake = a.lake
    if lake is None:
        import boto3
        acct = boto3.Session(profile_name=a.profile).client("sts").get_caller_identity()["Account"]
        lake = f"s3a://mulenet-lake-{acct}"
    lake = lake.rstrip("/")
    spark = build_spark(lake, a.profile, a.region)
    cur = f"{lake}/curated"

    days = raw_days(spark, lake)
    fact = spark.read.parquet(f"{cur}/fact_transactions")
    feats = spark.read.parquet(f"{cur}/account_features_daily")
    dim_acc = spark.read.parquet(f"{cur}/dim_accounts")
    dim_date = spark.read.parquet(f"{cur}/dim_date")
    dim_dev = spark.read.parquet(f"{cur}/dim_devices")

    # 1. Every raw day was processed
    missing = [d for d in days if not exists(spark, f"{cur}/fact_transactions/dt={d}")
               or not exists(spark, f"{cur}/_runs/dt={d}/report.json")]
    row(f"Every raw day has a fact partition and run report ({len(days)} days)", not missing,
        "missing: " + ", ".join(missing[:5]) if missing else "")

    # 2. Schema: exactly what Redshift's COPY will expect
    got = [(f.name, f.dataType.simpleString()) for f in fact.schema.fields]
    row("fact_transactions schema matches the contract", got == FACT_SCHEMA,
        "" if got == FACT_SCHEMA else f"got {got}")

    # 3. Reconciliation per day: raw in = fact out + rejected
    raw_counts = {d: spark.read.schema(RAW_SCHEMA).json(raw_path(lake, d)).count() for d in days}
    fact_counts = {r["dt"].isoformat(): r["n"] for r in fact.groupBy("dt").agg(F.count("*").alias("n")).collect()}
    rej = None
    if exists(spark, f"{lake}/quarantine/etl"):
        rej = spark.read.parquet(f"{lake}/quarantine/etl")
        rej_counts = {r["dt"]: r["n"] for r in rej.groupBy(F.col("dt").cast("string").alias("dt"))
                      .agg(F.count("*").alias("n")).collect()}
    else:
        rej_counts = {}
    off = [f"{d}: raw {raw_counts[d]}, fact {fact_counts.get(d, 0)}, rejected {rej_counts.get(d, 0)}"
           for d in days if raw_counts[d] != fact_counts.get(d, 0) + rej_counts.get(d, 0)]
    tot_raw, tot_fact, tot_rej = sum(raw_counts.values()), sum(fact_counts.values()), sum(rej_counts.values())
    row("Raw = fact + rejected, every day", not off,
        "; ".join(off[:3]) if off else f"{tot_raw:,} raw = {tot_fact:,} fact + {tot_rej} rejected")

    # 4. Spark caught exactly what was broken for it
    if MANIFEST.exists():
        man = json.loads(MANIFEST.read_text())["days"]
        if all("expected_etl_reasons" in m for m in man.values()):
            got_r = {}
            if rej is not None:
                for r in rej.groupBy(F.col("dt").cast("string").alias("dt"), "_reject_reason").agg(F.count("*").alias("n")).collect():
                    got_r.setdefault(r["dt"], {})[r["_reject_reason"]] = r["n"]
            bad = [d for d in days if got_r.get(d, {}) != man.get(d, {}).get("expected_etl_reasons", {})]
            row("Spark rejects = events broken for Spark, per reason", not bad,
                "mismatch on " + ", ".join(bad[:5]) if bad else
                f"{sum(m['expected_etl_rejected'] for m in man.values())} expected, {tot_rej} rejected")
        else:
            row("Spark rejects = events broken for Spark, per reason", False,
                "manifest is from Day 1; rerun replay.py with the Day 2 producer", warn=True)
    else:
        row("Spark rejects = events broken for Spark, per reason", False, "no manifest found", warn=True)

    # 5. Keys
    dups = fact.groupBy("txn_id").count().filter("count > 1").count()
    row("No duplicate txn_id in fact_transactions", dups == 0, f"{dups} duplicated" if dups else "")
    acc = dim_acc.select(F.col("account_id").alias("a"))
    orphans = (fact.join(acc, fact.src_account_id == acc.a, "left_anti").count()
               + fact.join(acc, fact.dst_account_id == acc.a, "left_anti").count())
    row("Every fact account exists in dim_accounts", orphans == 0, f"{orphans} orphan keys" if orphans else "")
    bad_dates = fact.join(dim_date.select("date_key"), "date_key", "left_anti").count()
    row("Every fact date_key exists in dim_date", bad_dates == 0, f"{bad_dates} orphan dates" if bad_dates else "")
    fdup = feats.groupBy("account_id", "dt").count().filter("count > 1").count()
    row("account_features_daily: one row per account per day", fdup == 0, f"{fdup} duplicates" if fdup else "")

    # 6. Features agree with the fact table
    f_tot = feats.agg(F.sum("out_cnt").alias("o"), F.sum("in_cnt").alias("i")).first()
    row("Feature counts add up to fact rows", f_tot["o"] == tot_fact and f_tot["i"] == tot_fact,
        f"out {f_tot['o']:,}, in {f_tot['i']:,}, fact {tot_fact:,}")
    neg = feats.filter((F.col("pass_through_ratio") < 0) | (F.col("min_dwell_min") < 0)).count()
    row("No negative ratios or dwell times", neg == 0, f"{neg} rows" if neg else "")

    # 7. Labels never reach the curated zone
    leaks = [name for name, df in [("fact", fact), ("features", feats), ("dim_accounts", dim_acc), ("dim_devices", dim_dev)]
             if LABELS & set(df.columns)]
    row("No label columns in curated/", not leaks, "found in: " + ", ".join(leaks) if leaks else "")

    # 8. File format
    jvm = spark._jvm
    p = jvm.org.apache.hadoop.fs.Path(f"{cur}/fact_transactions/dt=*/part-*")
    files = [s.getPath().getName() for s in (p.getFileSystem(spark._jsc.hadoopConfiguration()).globStatus(p) or [])]
    snappy = all(n.endswith(".snappy.parquet") for n in files)
    row("Fact files are Snappy Parquet, one per day", snappy and len(files) == len(days),
        f"{len(files)} files")

    spark.stop()
    w = max(len(r[0]) for r in results)
    print()
    for name, status, detail in results:
        print(f"  {status:<4}  {name:<{w}}  {detail}")
    fails = sum(1 for r in results if r[1] == "FAIL")
    print(f"\n  {sum(r[1] == 'PASS' for r in results)} PASS, {sum(r[1] == 'WARN' for r in results)} WARN, {fails} FAIL")
    print("  Day 2 done: start Day 3.\n" if fails == 0 else "  Fix the FAIL rows, then rerun.\n")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
