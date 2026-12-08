"""Day 0 check: is this PC and AWS account ready to build the MuleNet data platform?

Run from the repo root:
    python platform/checks/check_setup.py
    python platform/checks/check_setup.py --profile mulenet --region ap-south-1

Every row prints PASS, WARN or FAIL. Day 1 can start when nothing says FAIL.
Uses only the Python standard library and the CLIs it checks.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # repo root (…/mulenet)
FOLDERS = ["terraform", "producer", "lambda", "spark", "sql", "airflow", "checks"]
GITIGNORE_NEEDS = ["*.tfstate", ".terraform/", ".env", "*.tfvars"]
MIN_DOCKER_GB = 6

results = []


def row(name, status, detail=""):
    results.append((name, status, detail))


def run(cmd):
    """Run a command; return (ok, stdout_or_error)."""
    exe = shutil.which(cmd[0])
    if exe is None:
        return False, f"'{cmd[0]}' not found on PATH"
    try:
        p = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, "timed out after 60 s"
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    return p.returncode == 0, out if p.returncode == 0 else (err or out)


def short(text, n=70):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 3] + "..."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--region", default=None, help="defaults to the profile's region")
    a = ap.parse_args()
    prof = ["--profile", a.profile]

    # 1. Tools installed
    ok, out = run(["aws", "--version"])
    row("AWS CLI v2 installed", "PASS" if ok and "aws-cli/2" in out else "FAIL", short(out))

    ok, out = run(["terraform", "version", "-json"])
    if ok:
        ver = json.loads(out).get("terraform_version", "?")
        row("Terraform installed", "PASS", f"v{ver}")
    else:
        row("Terraform installed", "FAIL", short(out))

    ok, out = run(["docker", "info", "--format", "{{json .}}"])
    if ok:
        info = json.loads(out)
        gb = info.get("MemTotal", 0) / 1024 ** 3
        row("Docker running", "PASS", f"server {info.get('ServerVersion', '?')}")
        row(f"Docker memory >= {MIN_DOCKER_GB} GB", "PASS" if gb >= MIN_DOCKER_GB - 0.3 else "FAIL",
            f"{gb:.1f} GB available to containers")
    else:
        row("Docker running", "FAIL", "start Docker Desktop, then rerun (" + short(out, 40) + ")")

    # 2. AWS identity: works, and is NOT the root user
    ok, out = run(["aws", "sts", "get-caller-identity", "--output", "json"] + prof)
    account = None
    if ok:
        ident = json.loads(out)
        account, arn = ident["Account"], ident["Arn"]
        if arn.endswith(":root"):
            row("Profile is not the root user", "FAIL", "these keys belong to root; create an IAM user")
        else:
            row("AWS profile works", "PASS", f"account {account}, {arn.split(':')[-1]}")
    else:
        row("AWS profile works", "FAIL", short(out))

    # 3. Region
    region = a.region
    if not region:
        ok, out = run(["aws", "configure", "get", "region"] + prof)
        region = out if ok and out else None
    row("Region set", "PASS" if region else "FAIL", region or "run: aws configure set region ap-south-1 --profile " + a.profile)

    if account:
        # 4. MFA on this IAM user
        ok, out = run(["aws", "iam", "list-mfa-devices", "--output", "json"] + prof)
        if ok:
            n = len(json.loads(out).get("MFADevices", []))
            row("MFA on your IAM user", "PASS" if n else "WARN", f"{n} device(s)" if n else "add MFA in IAM > Users")
        else:
            row("MFA on your IAM user", "WARN", short(out))

        # 5. Budget alarm exists
        ok, out = run(["aws", "budgets", "describe-budgets", "--account-id", account, "--output", "json"] + prof)
        if ok:
            budgets = json.loads(out).get("Budgets", [])
            if budgets:
                b = budgets[0]
                amt = b.get("BudgetLimit", {})
                row("Budget alarm exists", "PASS", f"{b['BudgetName']}: {amt.get('Amount')} {amt.get('Unit')}")
            else:
                row("Budget alarm exists", "FAIL", "create one in Billing > Budgets before Day 1")
        else:
            row("Budget alarm exists", "FAIL", short(out))

        # 6. Services the build uses, in this region
        if region:
            for svc, cmd in [
                ("S3 reachable", ["aws", "s3api", "list-buckets", "--output", "json"]),
                ("Lambda reachable", ["aws", "lambda", "list-functions", "--max-items", "1", "--region", region, "--output", "json"]),
            ]:
                ok, out = run(cmd + prof)
                row(svc, "PASS" if ok else "FAIL", "" if ok else short(out))
            ok, out = run(["aws", "redshift-serverless", "list-workgroups", "--region", region, "--output", "json"] + prof)
            row("Redshift Serverless in region", "PASS" if ok else "WARN",
                "available" if ok else "expected on the Free plan; upgrade to Paid on Day 3 (" + short(out, 40) + ")")

    # 7. Repo layout and .gitignore
    missing = [f for f in FOLDERS if not (ROOT / "platform" / f).is_dir()]
    row("platform/ folders exist", "PASS" if not missing else "FAIL", "missing: " + ", ".join(missing) if missing else str(ROOT / "platform"))

    gi = ROOT / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    absent = [p for p in GITIGNORE_NEEDS if p not in text]
    row(".gitignore protects state and secrets", "PASS" if not absent else "FAIL",
        "missing: " + ", ".join(absent) if absent else "")

    # Report
    w = max(len(r[0]) for r in results)
    print()
    for name, status, detail in results:
        print(f"  {status:<4}  {name:<{w}}  {detail}")
    fails = sum(1 for r in results if r[1] == "FAIL")
    warns = sum(1 for r in results if r[1] == "WARN")
    print(f"\n  {len(results) - fails - warns} PASS, {warns} WARN, {fails} FAIL")
    print("  Day 0 done: start Day 1.\n" if fails == 0 else "  Fix the FAIL rows, then rerun.\n")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
