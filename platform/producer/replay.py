"""Replay MuleNet's simulated payments into AWS, one simulated day at a time.

Reads data/raw/transactions.csv, drops the ground-truth label columns (a real
payment stream would not carry them), injects a small, seeded share of broken
events so both quality layers have something real to catch (0.5% the Lambda
must reject, 0.1% only the Spark ETL can catch), and invokes the
ingestion Lambda in micro-batches.

Run from the repo root:
    python platform/producer/replay.py --dry-run            # plan only, no AWS calls
    python platform/producer/replay.py --days 2026-11-01    # one day
    python platform/producer/replay.py                      # all 31 days

Writes platform/producer/out/manifest.json, which check_ingest.py compares
against what actually landed in S3. Same seed = same events, so a rerun
overwrites the same S3 objects instead of adding new ones.
"""
import argparse
import csv
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "data" / "raw" / "transactions.csv"
OUT = Path(__file__).resolve().parent / "out"
KEEP = ["txn_id", "ts", "src", "dst", "amount", "channel"]   # labels are dropped
CORRUPTIONS = ["missing_amount", "bad_timestamp", "duplicate_txn_id", "self_transfer"]


def load_days(path):
    days = defaultdict(list)
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            ev = {k: r[k] for k in KEEP}
            ev["amount"] = float(ev["amount"])
            days[ev["ts"][:10]].append(ev)
    return dict(sorted(days.items()))


def corrupt_batch(batch, rate, rng):
    """Break about `rate` of the events. Returns (events, {reason: count})."""
    n = sum(1 for _ in batch if rng.random() < rate)
    if n == 0:
        return batch, {}
    batch = [dict(e) for e in batch]
    picks = rng.sample(range(len(batch)), min(n, len(batch)))
    reasons = defaultdict(int)
    dup_sources = []
    for i in picks:
        kind = rng.choice(CORRUPTIONS)
        if kind == "missing_amount":
            batch[i]["amount"] = None
        elif kind == "bad_timestamp":
            batch[i]["ts"] = batch[i]["ts"].replace(" ", "T").replace(":", "-") + "Z"
        elif kind == "self_transfer":
            batch[i]["dst"] = batch[i]["src"]
        else:
            dup_sources.append(i)
            continue
        reasons[kind] += 1
    # duplicates: copy clean events and append them, so the copy arrives second
    broken = set(picks) - set(dup_sources)
    for i in dup_sources:
        if i in broken:          # never duplicate an event that is already broken
            continue
        batch.append(dict(batch[i]))
        reasons["duplicate_txn_id"] += 1
    return batch, dict(reasons)


ETL_CORRUPTIONS = ["unknown_account", "duplicate_txn_id_cross_batch"]


def etl_corrupt(batch, original, prev_clean, rate, rng):
    """Break events in ways the Lambda CANNOT see but the Spark ETL must catch:
    a payment to an account that is not in the account master, and a resend of a
    payment from the previous batch (a cross-batch duplicate).
    Returns (events, {reason: count}, clean events usable by the next batch)."""
    batch = [dict(e) for e in batch]                   # never mutate the source events
    untouched = [i for i, ev in enumerate(original) if batch[i] == ev]
    clean_idx = set(untouched)
    reasons = defaultdict(int)
    extra = []
    for i in untouched:
        if rng.random() >= rate:
            continue
        if prev_clean and rng.random() < 0.5:
            extra.append(dict(prev_clean.pop(rng.randrange(len(prev_clean)))))
            reasons["duplicate_txn_id_cross_batch"] += 1
        else:
            batch[i]["dst"] = f"A9{rng.randrange(100000):05d}"   # well-formed, but no such account
            clean_idx.discard(i)
            reasons["unknown_account"] += 1
    batch = batch + extra
    return batch, dict(reasons), [batch[i] for i in sorted(clean_idx)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", default="all", help="'all' or comma-separated YYYY-MM-DD")
    ap.add_argument("--batch-size", type=int, default=2000)
    ap.add_argument("--corrupt-rate", type=float, default=0.005, help="share broken for the Lambda to catch")
    ap.add_argument("--etl-corrupt-rate", type=float, default=0.001, help="share broken for the Spark ETL to catch")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--function", default="mulenet-ingest")
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if not CSV.exists():
        sys.exit(f"Not found: {CSV}. Run the MuleNet pipeline first (python run_pipeline.py).")

    days = load_days(CSV)
    if a.days != "all":
        wanted = [d.strip() for d in a.days.split(",")]
        missing = [d for d in wanted if d not in days]
        if missing:
            sys.exit(f"No payments on: {', '.join(missing)}. Available: {next(iter(days))} to {list(days)[-1]}")
        days = {d: days[d] for d in wanted}

    lam = None
    if not a.dry_run:
        import boto3
        from botocore.config import Config
        session = boto3.Session(profile_name=a.profile)
        lam = session.client("lambda", config=Config(retries={"max_attempts": 5, "mode": "standard"},
                                                     read_timeout=60))

    OUT.mkdir(exist_ok=True)
    manifest_path = OUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"days": {}}
    manifest.update({"seed": a.seed, "batch_size": a.batch_size, "corrupt_rate": a.corrupt_rate,
                     "etl_corrupt_rate": a.etl_corrupt_rate,
                     "function": a.function})

    t0 = time.time()
    total_sent = total_bad = total_etl = 0
    for day, events in days.items():
        rng = random.Random(f"{a.seed}-{day}")            # per-day seed: rerunning one day is reproducible
        etl_rng = random.Random(f"{a.seed}-{day}-etl")    # separate stream, so Day 1's Lambda results are unchanged
        prev_clean = []
        entry = {"source_rows": len(events), "sent": 0, "batches": 0,
                 "expected_rejected": 0, "expected_reasons": defaultdict(int),
                 "expected_etl_rejected": 0, "expected_etl_reasons": defaultdict(int),
                 "lambda_accepted": 0, "lambda_rejected": 0}
        for b, start in enumerate(range(0, len(events), a.batch_size)):
            original = events[start:start + a.batch_size]
            batch, reasons = corrupt_batch(original, a.corrupt_rate, rng)
            batch, etl_reasons, prev_clean = etl_corrupt(batch, original, prev_clean, a.etl_corrupt_rate, etl_rng)
            for k, v in etl_reasons.items():
                entry["expected_etl_reasons"][k] += v
                entry["expected_etl_rejected"] += v
            batch_id = f"{day}-{b:04d}"
            entry["sent"] += len(batch)
            entry["batches"] += 1
            for k, v in reasons.items():
                entry["expected_reasons"][k] += v
                entry["expected_rejected"] += v
            if lam is not None:
                payload = json.dumps({"day": day, "batch_id": batch_id, "events": batch}).encode()
                resp = lam.invoke(FunctionName=a.function, InvocationType="RequestResponse", Payload=payload)
                body = json.loads(resp["Payload"].read())
                if resp.get("FunctionError"):
                    sys.exit(f"Lambda failed on {batch_id}: {body}")
                entry["lambda_accepted"] += body["accepted"]
                entry["lambda_rejected"] += body["rejected"]
        entry["expected_reasons"] = dict(entry["expected_reasons"])
        entry["expected_etl_reasons"] = dict(entry["expected_etl_reasons"])
        manifest["days"][day] = entry
        total_sent += entry["sent"]
        total_bad += entry["expected_rejected"]
        total_etl += entry["expected_etl_rejected"]
        tag = "planned" if a.dry_run else f"accepted {entry['lambda_accepted']:>5}, rejected {entry['lambda_rejected']:>3}"
        print(f"  {day}  {entry['batches']} batches, {entry['sent']:>5} events, "
              f"{entry['expected_rejected']:>2} + {entry['expected_etl_rejected']} broken on purpose  ->  {tag}")

    if not a.dry_run:
        manifest_path.write_text(json.dumps(manifest, indent=2))
    print(f"\n  {len(days)} day(s), {total_sent:,} events, broken on purpose: {total_bad} for the Lambda, {total_etl} for Spark, "
          f"{time.time() - t0:.0f} s" + ("  (dry run: nothing sent, manifest not written)" if a.dry_run else
                                          f"\n  Manifest: {manifest_path}"))


if __name__ == "__main__":
    main()
