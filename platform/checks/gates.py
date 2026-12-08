"""Quality gates for ONE day, called by the Airflow DAG between steps.

A gate is a check that must pass before the next step may run. A failed gate
stops the day's run, so bad data never reaches the warehouse.

    python platform/checks/gates.py ingest --date 2026-11-25   # after replay, before Spark
    python platform/checks/gates.py etl    --date 2026-11-25   # after Spark, before scoring

Exit code 0 = pass, 1 = fail (Airflow marks the task failed).
"""
import argparse
import json
import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLATFORM / "scoring"))
from lake import Lake  # noqa: E402

MANIFEST = PLATFORM / "producer" / "out" / "manifest.json"
MAX_REJECT_RATE = 0.02          # more than 2% rejected = something upstream is broken ...
MIN_REJECTS_FOR_RATE = 10       # ... but only judged once there are enough rejects for a rate to mean
                                # something: 1 bad event on a 49-payment day is 2.04%, not a broken feed


def too_many_rejects(rejected, total):
    return total > 0 and rejected / total > MAX_REJECT_RATE and rejected > MIN_REJECTS_FOR_RATE


def lines(lake, prefix):
    return sum(lake.get(k).count(b"\n") for k, s in lake.list(prefix) if s > 0)


def part(d):
    y, m, dd = d.split("-")
    return f"year={y}/month={m}/day={dd}"


def gate_ingest(lake, d):
    """Every event sent for day d landed in raw/ or quarantine/, and the reject rate is sane."""
    if not MANIFEST.exists():
        return False, "no manifest: run the replay first"
    m = json.loads(MANIFEST.read_text()).get("days", {}).get(d)
    if m is None:
        return False, f"{d} is not in the manifest: was it replayed?"
    raw = lines(lake, f"raw/transactions/{part(d)}/")
    quar = lines(lake, f"quarantine/transactions/{part(d)}/")
    rate = quar / m["sent"] if m["sent"] else 0
    ok = raw > 0 and raw + quar == m["sent"] and not too_many_rejects(quar, m["sent"])
    return ok, (f"sent {m['sent']}, landed {raw} raw + {quar} quarantine, reject rate {rate:.2%} "
                f"(limit {MAX_REJECT_RATE:.0%} once over {MIN_REJECTS_FOR_RATE} rejects)")


def gate_etl(lake, d):
    """Spark processed day d completely: raw in = fact out + rejected, reject rate sane, features written."""
    key = f"curated/_runs/dt={d}/report.json"
    try:
        r = json.loads(lake.get(key))
    except Exception:
        return False, f"no run report at {key}: did the ETL run for {d}?"
    rate = r["rejected"] / r["raw_in"] if r["raw_in"] else 0
    has_fact = any(k.endswith(".parquet") for k, _ in lake.list(f"curated/fact_transactions/dt={d}/"))
    ok = (r["raw_in"] == r["fact_rows"] + r["rejected"] and not too_many_rejects(r["rejected"], r["raw_in"])
          and r["feature_rows"] > 0 and has_fact)
    return ok, (f"raw {r['raw_in']} = fact {r['fact_rows']} + rejected {r['rejected']} "
                f"({rate:.2%}, limit {MAX_REJECT_RATE:.0%} once over {MIN_REJECTS_FOR_RATE} rejects), "
                f"features {r['feature_rows']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gate", choices=["ingest", "etl"])
    ap.add_argument("--date", required=True)
    ap.add_argument("--profile", default="mulenet")
    ap.add_argument("--lake", default=None, help="default: s3://mulenet-lake-<account>; a folder for local tests")
    a = ap.parse_args()
    lake = Lake.open(a.lake, a.profile)
    ok, detail = (gate_ingest if a.gate == "ingest" else gate_etl)(lake, a.date)
    print(f"  {'PASS' if ok else 'FAIL'}  {a.gate} gate {a.date}: {detail}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
