"""
MuleNet - sanity checks on generated data. Run after pipeline/generate_data.py:

    python scripts/check_data.py

Prints a summary, a sample ring trace, and PASS/FAIL for the properties the
rest of the pipeline relies on.
"""
import os
import sys

import numpy as np
import pandas as pd

RAW = os.path.join(os.path.dirname(__file__), "..", "data", "raw")
results = []


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def forward_24h(tx, customers):
    """Share of each account's inflow that leaves again within 24 hours (amount-weighted)."""
    t = pd.to_datetime(tx.ts).values.astype("datetime64[s]").astype(np.int64)
    tx = tx.assign(t=t)
    ins = tx[tx.dst.isin(customers)].groupby("dst")
    outs = {k: g.sort_values("t") for k, g in tx[tx.src.isin(customers)].groupby("src")}
    res = {}
    for acc, g in ins:
        if acc not in outs:
            res[acc] = 0.0
            continue
        o = outs[acc]
        ot, cum = o.t.values, np.concatenate([[0], o.amount.values.cumsum()])
        lo = np.searchsorted(ot, g.t.values, side="right")
        hi = np.searchsorted(ot, g.t.values + 86_400, side="right")
        fwd = np.minimum(cum[hi] - cum[lo], g.amount.values)
        res[acc] = fwd.sum() / g.amount.sum()
    return pd.Series(res)


def main():
    acc = pd.read_csv(os.path.join(RAW, "accounts.csv"))
    dev = pd.read_csv(os.path.join(RAW, "devices.csv"))
    tx = pd.read_csv(os.path.join(RAW, "transactions.csv"),
                     dtype={"ring_id": str, "typology": str}, keep_default_na=False)
    rings = pd.read_csv(os.path.join(RAW, "rings.csv"))
    cust = acc[acc.kind == "customer"]
    mules = set(cust[cust.is_mule == 1].account_id)
    normals = set(cust[cust.is_mule == 0].account_id)

    print("=== SUMMARY ===")
    print(f"customers {len(cust):,} | mules {len(mules)} ({len(mules)/len(cust):.1%}) | "
          f"transactions {len(tx):,} | laundering txns {int(tx.is_laundering.sum()):,}")
    print("\nrings by typology:")
    print(rings.groupby("typology").agg(rings=("ring_id", "count"), herded=("herded", "sum"),
                                         dormant=("dormant", "sum"), accounts=("n_accounts", "sum"),
                                         victim_payments=("victim_payments", "sum"),
                                         total_in_inr=("total_in", "sum")).round(0).to_string())
    print("\nmule roles:", cust[cust.is_mule == 1].mule_role.value_counts().to_dict())

    r0 = rings[rings.typology == "fan_in_fan_out"].ring_id.iloc[0] if (rings.typology == "fan_in_fan_out").any() else rings.ring_id.iloc[0]
    print(f"\n=== SAMPLE TRACE: ring {r0} (first 12 laundering txns) ===")
    print(tx[tx.ring_id == r0].head(12)[["ts", "src", "dst", "amount", "channel"]].to_string(index=False))

    print("\n=== CHECKS ===")
    share = len(mules) / len(cust)
    check("mule share between 1% and 10%", 0.01 <= share <= 0.10, f"{share:.1%}")
    check("every ring has victim payments", (rings.victim_payments > 0).all())
    check("every ring has >= 3 accounts", (rings.n_accounts >= 3).all(), f"min {rings.n_accounts.min()}")

    fwd = forward_24h(tx, normals | mules)
    m_fwd = fwd.reindex(list(mules)).median()
    n_fwd = fwd.reindex(list(normals)).median()
    check("mules forward most money within 24h (median >= 0.7)", m_fwd >= 0.7, f"mules {m_fwd:.2f}")
    check("normal accounts don't (median <= 0.4)", n_fwd <= 0.4, f"normal {n_fwd:.2f}")
    hard = (fwd.reindex(list(normals)) >= 0.7).sum()
    check("some normal accounts look mule-like (hard negatives exist)", hard > 0, f"{hard} accounts")

    per_dev = dev.groupby("device_id").account_id.nunique()
    shared = dev[dev.device_id.isin(per_dev[per_dev >= 3].index)].account_id
    herded_members = set(cust[cust.ring_id.isin(rings[rings.herded == 1].ring_id)].account_id)
    check("herded rings share devices (>=3 accounts on one device)",
          len(herded_members & set(shared)) > 0, f"{len(set(shared) & mules)} mules on shared devices")
    n_shared_normal = len(set(shared) & normals)
    check("a few normal households share devices too (hard negative, < 2%)",
          0 < n_shared_normal < 0.02 * len(normals), f"{n_shared_normal} normal accounts")

    ts = pd.to_datetime(tx.ts)
    check("timestamps sorted", ts.is_monotonic_increasing)
    check("no self-transfers", (tx.src != tx.dst).all())
    check("all amounts positive", (tx.amount > 0).all())

    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
