"""Day 1 check: did every replayed payment land in S3, in the right place?

Run from the repo root after `replay.py`:
    python platform/checks/check_ingest.py

Compares platform/producer/out/manifest.json (what was sent) with what is in
S3 (what landed), and checks the bucket and the Lambda's permissions.
Prints PASS / WARN / FAIL per row; exits 1 if anything fails.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "platform" / "producer" / "out" / "manifest.json"
LABELS = {"is_laundering", "ring_id", "typology"}

results = []


def row(name, ok, detail="", warn=False):
    results.append((name, "PASS" if ok else ("WARN" if warn else "FAIL"), detail))


def part(day):
    y, m, d = day.split("-")
    return f"year={y}/month={m}/day={d}"


def read_lines(s3, bucket, prefix):
    """Yield parsed JSON lines from every object under prefix."""
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    for page in pages:
        for obj in page.get("Contents", []):
            body = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read().decode("utf-8")
            for line in body.splitlines():
                if line.strip():
                    yield json.loads(line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--function", default="mulenet-ingest")
    a = ap.parse_args()

    if not MANIFEST.exists():
        sys.exit("No manifest yet. Run: python platform/producer/replay.py")
    manifest = json.loads(MANIFEST.read_text())

    session = boto3.Session(profile_name=a.profile)
    account = session.client("sts").get_caller_identity()["Account"]
    bucket = f"mulenet-lake-{account}"
    s3 = session.client("s3")

    # 1. Bucket safety
    try:
        pab = s3.get_public_access_block(Bucket=bucket)["PublicAccessBlockConfiguration"]
        row("Bucket blocks all public access", all(pab.values()), bucket)
    except Exception as e:
        row("Bucket blocks all public access", False, str(e)[:80])
    try:
        enc = s3.get_bucket_encryption(Bucket=bucket)["ServerSideEncryptionConfiguration"]["Rules"][0]
        algo = enc["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"]
        row("Bucket encrypted at rest", True, algo)
    except Exception as e:
        row("Bucket encrypted at rest", False, str(e)[:80])

    # 2. Per-day reconciliation
    days = manifest["days"]
    missing_part, count_bad, rej_bad, reason_bad, label_leak = [], [], [], [], 0
    total_sent = total_raw = total_q = 0
    seen_ids = Counter()
    for day, m in sorted(days.items()):
        raw = list(read_lines(s3, bucket, f"raw/transactions/{part(day)}/"))
        quar = list(read_lines(s3, bucket, f"quarantine/transactions/{part(day)}/"))
        total_sent += m["sent"]
        total_raw += len(raw)
        total_q += len(quar)
        if not raw:
            missing_part.append(day)
        if len(raw) + len(quar) != m["sent"]:
            count_bad.append(f"{day}: sent {m['sent']}, landed {len(raw) + len(quar)}")
        if len(quar) != m["expected_rejected"]:
            rej_bad.append(f"{day}: expected {m['expected_rejected']}, got {len(quar)}")
        got = Counter(q["_reject_reason"] for q in quar)
        if dict(got) != m["expected_reasons"]:
            reason_bad.append(day)
        label_leak += sum(1 for r in raw if LABELS & r.keys())
        seen_ids.update(r["txn_id"] for r in raw)

    row(f"Every day has a raw partition ({len(days)} days)", not missing_part,
        "missing: " + ", ".join(missing_part[:5]) if missing_part else "")
    row("Raw + quarantine = events sent, every day", not count_bad,
        "; ".join(count_bad[:3]) if count_bad else f"{total_raw:,} raw + {total_q:,} quarantine = {total_sent:,} sent")
    row("Quarantine count = events broken on purpose", not rej_bad,
        "; ".join(rej_bad[:3]) if rej_bad else f"{total_q} rejected")
    row("Reject reasons match what was broken", not reason_bad,
        "mismatch on " + ", ".join(reason_bad[:5]) if reason_bad else "")
    # The Lambda only sees one batch, so a resend in a LATER batch lands in raw/ on purpose;
    # Spark removes it on Day 2. raw/ must hold exactly the injected cross-batch copies.
    extra = sum(c - 1 for c in seen_ids.values() if c > 1)
    want = sum(m.get("expected_etl_reasons", {}).get("duplicate_txn_id_cross_batch", 0) for m in days.values())
    row("Duplicates in raw/ = cross-batch resends injected", extra == want,
        f"{extra} in raw/, {want} injected (Spark removes them)")
    row("Label columns never reach raw/", label_leak == 0, f"{label_leak} rows carry labels" if label_leak else "")

    # 3. The Lambda's role can write the landing zones and nothing else.
    #    Simulates the role's OWN policies (not the account-wide SCP, which the
    #    simulator cannot evaluate without a region and would report as a deny).
    try:
        lam = session.client("lambda")
        role_arn = lam.get_function(FunctionName=a.function)["Configuration"]["Role"]
        role_name = role_arn.split("/")[-1]
        iam = session.client("iam")
        attached = iam.list_attached_role_policies(RoleName=role_name)["AttachedPolicies"]
        docs = [json.dumps(iam.get_role_policy(RoleName=role_name, PolicyName=p)["PolicyDocument"])
                for p in iam.list_role_policies(RoleName=role_name)["PolicyNames"]]
        if attached:
            row("Lambda role has no managed policies attached", False,
                ", ".join(p["PolicyName"] for p in attached))
        checks = [
            ("s3:PutObject", f"arn:aws:s3:::{bucket}/raw/x.json", "allowed"),
            ("s3:PutObject", f"arn:aws:s3:::{bucket}/curated/x.json", "denied"),
            ("s3:GetObject", f"arn:aws:s3:::{bucket}/raw/x.json", "denied"),
            ("s3:DeleteObject", f"arn:aws:s3:::{bucket}/raw/x.json", "denied"),
        ]
        wrong = []
        for action, res, want in checks:
            r = iam.simulate_custom_policy(PolicyInputList=docs, ActionNames=[action],
                                           ResourceArns=[res])["EvaluationResults"][0]
            got = "allowed" if r["EvalDecision"] == "allowed" else "denied"
            if got != want:
                wrong.append(f"{action} on {res.split(':::')[1]} is {got}")
        row("Lambda role: write raw/ only (least privilege)", not wrong,
            "; ".join(wrong) if wrong else "write raw/ yes; write curated/, read, delete no")
    except Exception as e:
        row("Lambda role: write raw/ only (least privilege)", False, "could not simulate: " + str(e)[:60], warn=True)

    # Report
    w = max(len(r[0]) for r in results)
    print()
    for name, status, detail in results:
        print(f"  {status:<4}  {name:<{w}}  {detail}")
    fails = sum(1 for r in results if r[1] == "FAIL")
    print(f"\n  {sum(r[1] == 'PASS' for r in results)} PASS, {sum(r[1] == 'WARN' for r in results)} WARN, {fails} FAIL")
    print("  Day 1 done: start Day 2.\n" if fails == 0 else "  Fix the FAIL rows, then rerun.\n")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
