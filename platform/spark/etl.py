"""MuleNet ETL: raw JSON in S3 -> curated Parquet star schema + account features.

For each run date D it:
  1. reads raw/transactions for D (and D-1, so 24-hour windows are complete
     for payments made just after midnight),
  2. enforces the schema, drops cross-batch duplicates, rejects payments whose
     accounts are not in the account master (written to quarantine/etl/),
  3. writes fact_transactions/dt=D and account_features_daily/dt=D,
  4. writes a run report to curated/_runs/dt=D/report.json.
Dimensions (accounts, devices, date) are rebuilt from reference/ on every run.

Each date overwrites only its own partition, so reruns and backfills never
duplicate rows, and dates can run in any order.

Run inside the Spark container (see platform/DAY2.md):
    python platform/spark/etl.py --date 2026-11-01
    python platform/spark/etl.py --all                 # backfill, all dates in one pass
    python platform/spark/etl.py --all --daily-loop    # same result, one date at a time
    python platform/spark/etl.py --lake /work/tmp/lake --all      # local folder instead of S3
"""
import argparse
import json
import time
from datetime import date, timedelta

from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, StringType, StructField, StructType

RAW_SCHEMA = StructType([
    StructField("txn_id", StringType()),
    StructField("ts", StringType()),
    StructField("src", StringType()),
    StructField("dst", StringType()),
    StructField("amount", DoubleType()),
    StructField("channel", StringType()),
])
DAY = 86_400


# ---------------------------------------------------------------- setup

def build_spark(lake, profile, region):
    b = (SparkSession.builder.appName("mulenet-etl").master("local[*]")
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.sql.shuffle.partitions", "8")
         .config("spark.sql.parquet.compression.codec", "snappy")
         .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
         .config("spark.hadoop.mapreduce.fileoutputcommitter.algorithm.version", "2")
         .config("spark.hadoop.fs.s3a.connection.maximum", "64")
         .config("spark.hadoop.fs.s3a.threads.max", "32")
         .config("spark.ui.enabled", "false")
         .config("spark.ui.showConsoleProgress", "false"))
    if lake.startswith("s3a://"):
        import boto3
        creds = boto3.Session(profile_name=profile).get_credentials().get_frozen_credentials()
        b = (b.config("spark.hadoop.fs.s3a.access.key", creds.access_key)
              .config("spark.hadoop.fs.s3a.secret.key", creds.secret_key)
              .config("spark.hadoop.fs.s3a.endpoint", f"s3.{region}.amazonaws.com")
              .config("spark.hadoop.fs.s3a.fast.upload", "true"))
        if creds.token:
            b = (b.config("spark.hadoop.fs.s3a.session.token", creds.token)
                  .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                          "org.apache.hadoop.fs.s3a.TemporaryAWSCredentialsProvider"))
    spark = b.getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def fs_for(spark, path):
    jvm = spark._jvm
    p = jvm.org.apache.hadoop.fs.Path(path)
    return p.getFileSystem(spark._jsc.hadoopConfiguration()), p


def exists(spark, path):
    fs, p = fs_for(spark, path)
    return fs.exists(p)


def write_text(spark, path, text):
    fs, p = fs_for(spark, path)
    out = fs.create(p, True)
    out.write(bytearray(text.encode("utf-8")))
    out.close()


def raw_days(spark, lake):
    """All dates that have a raw partition, sorted."""
    fs, p = fs_for(spark, f"{lake}/raw/transactions/year=*/month=*/day=*")
    found = []
    for st in fs.globStatus(p) or []:
        parts = dict(seg.split("=") for seg in st.getPath().toString().split("/")[-3:])
        found.append(f"{parts['year']}-{parts['month']}-{parts['day']}")
    return sorted(found)


def raw_path(lake, d):
    y, m, dd = d.split("-")
    return f"{lake}/raw/transactions/year={y}/month={m}/day={dd}"


# ---------------------------------------------------------------- dimensions

def build_dimensions(spark, lake):
    accounts = (spark.read.option("header", True).csv(f"{lake}/reference/accounts/")
                .select("account_id", "kind", "customer_type", "kyc_tier", "bank", "city",
                        F.to_date("open_date").alias("open_date")))
    devices = (spark.read.option("header", True).csv(f"{lake}/reference/devices/")
               .select("device_id", "account_id", F.to_date("first_seen").alias("first_seen")))
    dates = (spark.sql("SELECT explode(sequence(DATE'2026-01-01', DATE'2026-12-31', INTERVAL 1 DAY)) AS date")
             .select(F.date_format("date", "yyyyMMdd").cast("int").alias("date_key"), "date",
                     F.date_format("date", "EEEE").alias("day_name"),
                     F.dayofweek("date").isin(1, 7).alias("is_weekend"),
                     F.weekofyear("date").alias("week_of_year"),
                     F.month("date").alias("month"), F.year("date").alias("year")))

    for name, df in [("dim_accounts", accounts), ("dim_devices", devices), ("dim_date", dates)]:
        df.coalesce(1).write.mode("overwrite").parquet(f"{lake}/curated/{name}")
    return spark.read.parquet(f"{lake}/curated/dim_accounts").select("account_id").cache()


# ---------------------------------------------------------------- one day

def read_raw(spark, lake, d):
    return spark.read.schema(RAW_SCHEMA).json(raw_path(lake, d))


def typed(df):
    return (df.withColumn("ts", F.to_timestamp("ts", "yyyy-MM-dd HH:mm:ss"))
              .withColumn("amount", F.col("amount").cast("decimal(14,2)")))


def dedupe(df):
    """Keep the first copy of each txn_id; return (kept, duplicates)."""
    w = Window.partitionBy("txn_id").orderBy("ts")
    ranked = df.withColumn("_rn", F.row_number().over(w))
    return ranked.filter("_rn = 1").drop("_rn"), ranked.filter("_rn > 1").drop("_rn")


def clean_frame(raw, accounts):
    """Typed, de-duplicated payments between known accounts, plus the rejects with a reason."""
    df = typed(raw)
    bad_ts = df.filter(F.col("ts").isNull()).withColumn("_reject_reason", F.lit("bad_timestamp"))
    df = df.filter(F.col("ts").isNotNull())
    df, dups = dedupe(df)
    dups = dups.withColumn("_reject_reason", F.lit("duplicate_txn_id_cross_batch"))

    known = accounts.withColumnRenamed("account_id", "_acc")
    unknown = (df.join(known, df.src == known._acc, "left_anti")
                 .unionByName(df.join(known, df.dst == known._acc, "left_anti"))
                 .dropDuplicates(["txn_id"])
                 .withColumn("_reject_reason", F.lit("unknown_account")))
    clean = df.join(unknown.select("txn_id"), "txn_id", "left_anti")
    return clean, bad_ts.unionByName(dups).unionByName(unknown)


def fact_frame(clean):
    """date_key is stored in the file (Redshift COPY reads files, not folder names); dt is the folder."""
    return clean.select("txn_id", "ts",
                        F.date_format("ts", "yyyyMMdd").cast("int").alias("date_key"),
                        F.col("src").alias("src_account_id"), F.col("dst").alias("dst_account_id"),
                        "amount", "channel", F.hour("ts").alias("hour"),
                        F.to_date("ts").alias("dt"))


def run_day(spark, lake, d, accounts):
    t0 = time.time()
    raw = read_raw(spark, lake, d).cache()
    n_raw = raw.count()

    clean, rejects = clean_frame(raw, accounts)
    clean, rejects = clean.cache(), rejects.cache()
    reasons = {r["_reject_reason"]: r["n"] for r in rejects.groupBy("_reject_reason").agg(F.count("*").alias("n")).collect()}

    fact_frame(clean).drop("dt").coalesce(1).write.mode("overwrite").parquet(f"{lake}/curated/fact_transactions/dt={d}")

    q_path = f"{lake}/quarantine/etl/dt={d}"
    if rejects.limit(1).count():
        rejects.coalesce(1).write.mode("overwrite").parquet(q_path)
    elif exists(spark, q_path):                       # a rerun that now has no rejects clears old ones
        fs, p = fs_for(spark, q_path)
        fs.delete(p, True)

    # features need the previous day too, so a 00:05 payment sees the 23:50 one
    prev = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
    lookback = exists(spark, raw_path(lake, prev))
    hist = clean
    if lookback:
        p_clean, _ = clean_frame(read_raw(spark, lake, prev), accounts)
        hist = clean.unionByName(p_clean)
    feats = account_features(hist).filter(F.col("dt") == F.lit(d).cast("date")).cache()
    n_feat = feats.count()
    feats.drop("dt").coalesce(1).write.mode("overwrite").parquet(f"{lake}/curated/account_features_daily/dt={d}")
    feats.unpersist()

    n_fact = clean.count()
    report = {"date": d, "raw_in": n_raw, "fact_rows": n_fact, "rejected": sum(reasons.values()),
              "reject_reasons": reasons, "feature_rows": n_feat, "lookback_day": prev if lookback else None,
              "seconds": round(time.time() - t0, 1)}
    write_text(spark, f"{lake}/curated/_runs/dt={d}/report.json", json.dumps(report, indent=2))
    for c in (raw, clean, rejects):
        c.unpersist()
    return report


def account_features(hist):
    """One row per (account, day) for every day in `hist`, from rolling 24-hour windows."""
    t = (hist.withColumn("secs", F.unix_timestamp("ts")).withColumn("amt", F.col("amount").cast("double"))
             .withColumn("dt", F.to_date("ts")))
    w_out = Window.partitionBy("src").orderBy("secs").rangeBetween(-(DAY - 1), 0)
    w_in = Window.partitionBy("dst").orderBy("secs").rangeBetween(-(DAY - 1), 0)
    t = (t.withColumn("src_out_cnt_24h", F.count("*").over(w_out))
          .withColumn("src_out_amt_24h", F.sum("amt").over(w_out))
          .withColumn("dst_in_cnt_24h", F.count("*").over(w_in))
          .withColumn("dst_in_amt_24h", F.sum("amt").over(w_in))
          .withColumn("dst_senders_24h", F.size(F.collect_set("src").over(w_in))))

    out_side = t.groupBy(F.col("src").alias("account_id"), "dt").agg(
        F.count("*").alias("out_cnt"), F.sum("amt").alias("out_amt"),
        F.countDistinct("dst").alias("out_receivers"),
        F.max("src_out_cnt_24h").alias("peak_out_cnt_24h"),
        F.max("src_out_amt_24h").alias("peak_out_amt_24h"))
    in_side = t.groupBy(F.col("dst").alias("account_id"), "dt").agg(
        F.count("*").alias("in_cnt"), F.sum("amt").alias("in_amt"),
        F.countDistinct("src").alias("in_senders"),
        F.max("dst_in_cnt_24h").alias("peak_in_cnt_24h"),
        F.max("dst_in_amt_24h").alias("peak_in_amt_24h"),
        F.max("dst_senders_24h").alias("peak_senders_24h"))

    # dwell time: minutes from the latest incoming payment to each outgoing one (mules pass money on fast)
    ev = (t.select(F.col("dst").alias("account_id"), "secs", F.lit(0).alias("dir"))
           .unionByName(t.select(F.col("src").alias("account_id"), "secs", F.lit(1).alias("dir"))))
    w_acc = Window.partitionBy("account_id").orderBy("secs", "dir").rowsBetween(Window.unboundedPreceding, 0)
    ev = ev.withColumn("last_in", F.last(F.when(F.col("dir") == 0, F.col("secs")), ignorenulls=True).over(w_acc))
    gaps = (ev.filter((F.col("dir") == 1) & F.col("last_in").isNotNull())
              .withColumn("gap_min", (F.col("secs") - F.col("last_in")) / 60.0)
              .filter(F.col("gap_min") <= DAY / 60)
              .withColumn("dt", F.to_date(F.from_unixtime("secs"))))
    dwell = gaps.groupBy("account_id", "dt").agg(
        F.min("gap_min").alias("min_dwell_min"),
        F.percentile_approx("gap_min", 0.5).alias("median_dwell_min"),
        F.sum((F.col("gap_min") <= 60).cast("int")).alias("fast_passthrough_cnt"))

    f = out_side.join(in_side, ["account_id", "dt"], "full").join(dwell, ["account_id", "dt"], "left")
    zero_cols = ["out_cnt", "out_amt", "out_receivers", "peak_out_cnt_24h", "peak_out_amt_24h",
                 "in_cnt", "in_amt", "in_senders", "peak_in_cnt_24h", "peak_in_amt_24h",
                 "peak_senders_24h", "fast_passthrough_cnt"]
    f = f.fillna(0, subset=zero_cols)
    return (f.withColumn("pass_through_ratio",
                         F.when(F.col("in_amt") > 0, F.round(F.col("out_amt") / F.col("in_amt"), 4)))
             .withColumn("out_amt", F.round("out_amt", 2)).withColumn("in_amt", F.round("in_amt", 2))
             .withColumn("peak_out_amt_24h", F.round("peak_out_amt_24h", 2))
             .withColumn("peak_in_amt_24h", F.round("peak_in_amt_24h", 2))
             .withColumn("date_key", F.date_format("dt", "yyyyMMdd").cast("int"))
             .select("account_id", "out_cnt", "out_amt", "out_receivers", "peak_out_cnt_24h",
                     "peak_out_amt_24h", "in_cnt", "in_amt", "in_senders", "peak_in_cnt_24h",
                     "peak_in_amt_24h", "peak_senders_24h", "min_dwell_min", "median_dwell_min",
                     "fast_passthrough_cnt", "pass_through_ratio", "date_key", "dt"))


def run_bulk(spark, lake, dates, accounts):
    """Backfill: every date in one pass. Same output as running run_day per date,
    but one read and one write per table instead of one per day (far fewer S3 round trips)."""
    t0 = time.time()
    ymd = r"year=(\d{4})/month=(\d{2})/day=(\d{2})"
    raw = (spark.read.schema(RAW_SCHEMA).json([raw_path(lake, d) for d in dates])
           .withColumn("_f", F.input_file_name())
           .withColumn("_dt", F.concat_ws("-", *[F.regexp_extract("_f", ymd, i) for i in (1, 2, 3)]))
           .drop("_f").cache())
    raw_counts = {r["_dt"]: r["n"] for r in raw.groupBy("_dt").agg(F.count("*").alias("n")).collect()}

    clean, rejects = clean_frame(raw, accounts)
    clean, rejects = clean.drop("_dt").cache(), rejects.cache()

    (fact_frame(clean).repartition("dt").write.mode("overwrite").partitionBy("dt")
        .parquet(f"{lake}/curated/fact_transactions"))

    rej_counts = {}
    for r in rejects.groupBy("_dt", "_reject_reason").agg(F.count("*").alias("n")).collect():
        rej_counts.setdefault(r["_dt"], {})[r["_reject_reason"]] = r["n"]
    if rej_counts:
        (rejects.withColumnRenamed("_dt", "dt").repartition("dt").write.mode("overwrite")
            .partitionBy("dt").parquet(f"{lake}/quarantine/etl"))
    for d in dates:                                   # dates that now have no rejects lose any old ones
        q = f"{lake}/quarantine/etl/dt={d}"
        if d not in rej_counts and exists(spark, q):
            fs, p = fs_for(spark, q)
            fs.delete(p, True)

    feats = account_features(clean).cache()
    (feats.repartition("dt").write.mode("overwrite").partitionBy("dt")
        .parquet(f"{lake}/curated/account_features_daily"))

    fact_counts = {r["dt"].isoformat(): r["n"] for r in clean.groupBy(F.to_date("ts").alias("dt")).agg(F.count("*").alias("n")).collect()}
    feat_counts = {r["dt"].isoformat(): r["n"] for r in feats.groupBy("dt").agg(F.count("*").alias("n")).collect()}
    secs = round((time.time() - t0) / len(dates), 1)
    reports = []
    for d in dates:
        prev = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
        r = {"date": d, "raw_in": raw_counts.get(d, 0), "fact_rows": fact_counts.get(d, 0),
             "rejected": sum(rej_counts.get(d, {}).values()), "reject_reasons": rej_counts.get(d, {}),
             "feature_rows": feat_counts.get(d, 0), "lookback_day": prev if prev in raw_counts else None,
             "seconds": secs, "mode": "bulk"}
        write_text(spark, f"{lake}/curated/_runs/dt={d}/report.json", json.dumps(r, indent=2))
        reports.append(r)
    for c in (raw, clean, rejects, feats):
        c.unpersist()
    return reports


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--date", help="one date, YYYY-MM-DD (Airflow passes {{ ds }})")
    g.add_argument("--all", action="store_true", help="every date that has a raw partition")
    ap.add_argument("--lake", default=None, help="s3a://bucket or a local folder; default s3a://mulenet-lake-<account>")
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--region", default="ap-southeast-2")
    ap.add_argument("--daily-loop", action="store_true", help="with --all: run date by date instead of in bulk")
    a = ap.parse_args()

    lake = a.lake
    if lake is None:
        import boto3
        acct = boto3.Session(profile_name=a.profile).client("sts").get_caller_identity()["Account"]
        lake = f"s3a://mulenet-lake-{acct}"
    lake = lake.rstrip("/")

    spark = build_spark(lake, a.profile, a.region)
    dates = raw_days(spark, lake) if a.all else [a.date]
    if not dates:
        raise SystemExit(f"No raw partitions under {lake}/raw/transactions")

    t0 = time.time()
    accounts = build_dimensions(spark, lake)
    print(f"\n  lake: {lake}\n  dimensions rebuilt from reference/\n")
    if a.all and not a.daily_loop:
        reports = run_bulk(spark, lake, dates, accounts)
    else:
        reports = (run_day(spark, lake, d, accounts) for d in dates)
    for r in reports:
        d = r["date"]
        print(f"  {d}  raw {r['raw_in']:>5}  ->  fact {r['fact_rows']:>5}, rejected {r['rejected']:>2}, "
              f"features {r['feature_rows']:>5}  ({r['seconds']} s)")
    print(f"\n  {len(dates)} day(s) in {time.time() - t0:.0f} s\n")
    spark.stop()


if __name__ == "__main__":
    main()