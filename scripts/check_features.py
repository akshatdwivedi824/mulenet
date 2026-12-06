"""
MuleNet - do the features actually separate mules from normal accounts?

    python scripts/check_features.py

For every feature: median for mules vs normal accounts, and its single-feature
AUC (0.5 = useless, 1.0 = perfect, below 0.5 = signal points the other way).
Also reports separability for the hard target: unreported L2/L3 mules.
"""
import json
import os
import sys

import pandas as pd
from sklearn.metrics import roc_auc_score

P = os.path.join(os.path.dirname(__file__), "..", "data", "processed")
results = []


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def main():
    F = pd.read_csv(os.path.join(P, "features.csv"), keep_default_na=False, na_values=[""])
    meta = json.load(open(os.path.join(P, "feature_list.json")))
    feats, groups = meta["features"], meta["groups"]
    y = F.is_mule

    rows = []
    for f in feats:
        auc = roc_auc_score(y, F[f])
        rows.append(dict(feature=f, group=groups[f], mule_median=F.loc[y == 1, f].median(),
                         normal_median=F.loc[y == 0, f].median(), auc=auc,
                         strength=abs(auc - 0.5) * 2))
    T = pd.DataFrame(rows).sort_values("strength", ascending=False)
    print("=== FEATURE SEPARATION (sorted by strength; strength = |AUC-0.5|*2) ===")
    print(T.round(3).to_string(index=False))

    hidden = F[(F.is_mule == 0) | (F.mule_role.isin(["L2", "L3"]) & (F.is_reported == 0))]
    print(f"\n=== HARD TARGET: unreported L2/L3 mules ({int(hidden.is_mule.sum())}) vs normal ===")
    hid = sorted(((abs(roc_auc_score(hidden.is_mule, hidden[f]) - 0.5) * 2, f) for f in feats), reverse=True)[:8]
    for s, f in hid:
        print(f"  {f:22s} strength {s:.3f}")

    print("\n=== CHECKS ===")
    check("one row per customer, no missing values", F[feats].notna().all().all(), f"{len(F):,} rows")
    check("label columns are not in the feature list",
          not set(feats) & {"is_mule", "mule_role", "ring_id", "community_id"})
    check("fwd_24h is a strong signal (strength >= 0.6)",
          T.set_index("feature").loc["fwd_24h", "strength"] >= 0.6)
    check("at least 6 features with strength >= 0.4", (T.strength >= 0.4).sum() >= 6,
          f"{(T.strength >= 0.4).sum()} features")
    check("no single feature is perfect (strength < 0.98) - data isn't trivially easy",
          T.strength.max() < 0.98, f"max {T.strength.max():.3f} ({T.iloc[0].feature})")
    check("unreported L2/L3 still detectable (best strength >= 0.6)", hid[0][0] >= 0.6,
          f"best {hid[0][1]} {hid[0][0]:.3f}")

    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
