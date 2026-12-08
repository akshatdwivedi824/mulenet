"""Upload MuleNet's reference data (accounts, devices) and its labels to S3.

Reference data is what a bank's core system would hand over in a nightly batch:
account master and device registrations. The ground-truth labels (who is a
mule, which ring) are uploaded to a SEPARATE prefix, labels/, which the ETL
never reads; only the Day 3 evaluation uses them. That keeps the answers out of
the features.

Run from the repo root:
    python platform/producer/upload_reference.py
"""
import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"

ACCOUNT_COLS = ["account_id", "kind", "customer_type", "kyc_tier", "bank", "city", "open_date"]
ACCOUNT_LABELS = ["account_id", "is_mule", "mule_role", "ring_id"]
DEVICE_COLS = ["device_id", "account_id", "first_seen"]
TXN_LABELS = ["txn_id", "is_laundering", "ring_id", "typology"]


def project(path, cols):
    """Read a CSV and return (csv text with only `cols`, row count)."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    n = 0
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            w.writerow([r[c] for c in cols])
            n += 1
    return buf.getvalue(), n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="mulenet")
    a = ap.parse_args()

    for f in ["accounts.csv", "devices.csv", "transactions.csv"]:
        if not (RAW / f).exists():
            sys.exit(f"Not found: {RAW / f}. Run the MuleNet pipeline first.")

    import boto3
    session = boto3.Session(profile_name=a.profile)
    bucket = f"mulenet-lake-{session.client('sts').get_caller_identity()['Account']}"
    s3 = session.client("s3")

    uploads = [
        ("reference/accounts/accounts.csv", RAW / "accounts.csv", ACCOUNT_COLS),
        ("reference/devices/devices.csv", RAW / "devices.csv", DEVICE_COLS),
        ("labels/accounts/account_labels.csv", RAW / "accounts.csv", ACCOUNT_LABELS),
        ("labels/transactions/txn_labels.csv", RAW / "transactions.csv", TXN_LABELS),
    ]
    for key, src, cols in uploads:
        body, n = project(src, cols)
        s3.put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"), ContentType="text/csv")
        print(f"  s3://{bucket}/{key:<40} {n:>7,} rows  ({', '.join(cols)})")


if __name__ == "__main__":
    main()
