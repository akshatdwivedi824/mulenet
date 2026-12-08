"""Replay MuleNet's simulated payments into AWS, one simulated day at a time.

Reads data/raw/transactions.csv, drops the ground-truth label columns (a real
payment stream would not carry them), injects a small, seeded share of broken
events so the quality checks have something real to catch, and invokes the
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", default="all", help="'all' or comma-separated YYYY-MM-DD")
    ap.add_argument("--batch-size", type=int, default=2000)
    ap.add_argument("--corrupt-rate", type=float, default=0.005)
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
                     "function": a.function})

    t0 = time.time()
    total_sent = total_bad = 0
    for day, events in days.items():
        rng = random.Random(f"{a.seed}-{day}")            # per-day seed: rerunning one day is reproducible
        entry = {"source_rows": len(events), "sent": 0, "batches": 0,
                 "expected_rejected": 0, "expected_reasons": defaultdict(int),
                 "lambda_accepted": 0, "lambda_rejected": 0}
        for b, start in enumerate(range(0, len(events), a.batch_size)):
            batch, reasons = corrupt_batch(events[start:start + a.batch_size], a.corrupt_rate, rng)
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
        manifest["days"][day] = entry
        total_sent += entry["sent"]
        total_bad += entry["expected_rejected"]
        tag = "planned" if a.dry_run else f"accepted {entry['lambda_accepted']:>5}, rejected {entry['lambda_rejected']:>3}"
        print(f"  {day}  {entry['batches']} batches, {entry['sent']:>5} events, "
              f"{entry['expected_rejected']:>2} broken on purpose  ->  {tag}")

    if not a.dry_run:
        manifest_path.write_text(json.dumps(manifest, indent=2))
    print(f"\n  {len(days)} day(s), {total_sent:,} events, {total_bad} broken on purpose, "
          f"{time.time() - t0:.0f} s" + ("  (dry run: nothing sent, manifest not written)" if a.dry_run else
                                          f"\n  Manifest: {manifest_path}"))


if __name__ == "__main__":
    main()
