"""MuleNet ingestion Lambda.

Receives one micro-batch of payment events from the replay producer:

    {"day": "2026-11-01", "batch_id": "2026-11-01-0003", "events": [{...}, ...]}

Valid events go to   raw/transactions/year=YYYY/month=MM/day=DD/<batch_id>.json
Rejected events go to quarantine/transactions/year=YYYY/month=MM/day=DD/<batch_id>.json
(both JSON Lines; each rejected line carries a `_reject_reason`).

The object key depends only on the batch_id, so resending a batch overwrites
the same objects: ingestion is idempotent.
"""
import json
import os
from datetime import datetime

import boto3

s3 = boto3.client("s3")
BUCKET = os.environ["BUCKET"]

CHANNELS = {"UPI_P2P", "UPI_P2M", "IMPS", "NEFT", "ATM"}
MAX_AMOUNT = 10_000_000  # Rs. 1 crore; anything larger is treated as a data error
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def validate(ev, seen_ids):
    """Return None if the event is valid, else a short reason code."""
    txn_id = ev.get("txn_id")
    if not isinstance(txn_id, str) or not txn_id.startswith("T"):
        return "bad_txn_id"
    if txn_id in seen_ids:
        return "duplicate_txn_id"

    try:
        datetime.strptime(str(ev.get("ts")), TS_FORMAT)
    except ValueError:
        return "bad_timestamp"

    src, dst = ev.get("src"), ev.get("dst")
    if not (isinstance(src, str) and src.startswith("A")) or not (isinstance(dst, str) and dst.startswith("A")):
        return "bad_account_id"
    if src == dst:
        return "self_transfer"

    amount = ev.get("amount")
    if amount is None or amount == "":
        return "missing_amount"
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return "bad_amount"
    if not (0 < amount <= MAX_AMOUNT):
        return "amount_out_of_range"

    if ev.get("channel") not in CHANNELS:
        return "bad_channel"
    return None


def partition(day):
    y, m, d = day.split("-")
    return f"year={y}/month={m}/day={d}"


def put_jsonl(key, rows):
    body = "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n"
    s3.put_object(Bucket=BUCKET, Key=key, Body=body.encode("utf-8"), ContentType="application/x-ndjson")


def handler(event, context):
    day = event["day"]
    batch_id = event["batch_id"]
    events = event["events"]

    good, bad, seen = [], [], set()
    for ev in events:
        reason = validate(ev, seen)
        if reason is None:
            seen.add(ev["txn_id"])
            ev["amount"] = float(ev["amount"])
            good.append(ev)
        else:
            bad.append({**ev, "_reject_reason": reason})

    part = partition(day)
    if good:
        put_jsonl(f"raw/transactions/{part}/{batch_id}.json", good)
    if bad:
        put_jsonl(f"quarantine/transactions/{part}/{batch_id}.json", bad)

    reasons = {}
    for b in bad:
        reasons[b["_reject_reason"]] = reasons.get(b["_reject_reason"], 0) + 1

    result = {"batch_id": batch_id, "received": len(events), "accepted": len(good),
              "rejected": len(bad), "reasons": reasons}
    print(json.dumps(result))  # one log line per batch in CloudWatch
    return result
