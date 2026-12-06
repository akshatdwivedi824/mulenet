"""
MuleNet - checks on the models and ring detection. Run after detect_rings.py:

    python scripts/check_models.py
"""
import json
import os
import sys

import pandas as pd

P = os.path.join(os.path.dirname(__file__), "..", "data", "processed")
results = []


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


m = json.load(open(os.path.join(P, "metrics.json")))
S = pd.read_csv(os.path.join(P, "scores.csv"), keep_default_na=False)
R, M = m["rules"], m["model"]

print("=== RULES vs MODEL ===")
print(f"{'':22}{'rules':>9}{'model':>9}")
for k in ["pr_auc", "precision@100", "precision@200", "recall@200"]:
    print(f"{k:22}{R[k]:>9.3f}{M[k]:>9.3f}")
print(f"\nrule alerts: {R['alerts']} (precision {R['precision']:.0%}) | model alerts for same recall: "
      f"{M['alerts_for_rule_recall']} | reduction {m['alert_reduction']:.0%}")
print(f"unreported L2/L3 caught in top 200: {M['hidden_l2l3_recall_top200']:.0%}")
print(f"rings: {m['rings']}")

print("\n=== CHECKS ===")
check("model beats rules on PR-AUC", M["pr_auc"] > R["pr_auc"], f"{M['pr_auc']:.3f} vs {R['pr_auc']:.3f}")
check("model beats rules on precision@200", M["precision@200"] > R["precision@200"])
check("at least 50% fewer alerts than rules at the same recall", m["alert_reduction"] >= 0.5, f"{m['alert_reduction']:.0%}")
check("unreported L2/L3 mules: >= 70% caught in top 200", M["hidden_l2l3_recall_top200"] >= 0.7)
check(">= 80% of true rings recovered", m["rings"]["true_rings_recovered"] >= 0.8 * m["rings"]["true_rings"],
      f"{m['rings']['true_rings_recovered']}/{m['rings']['true_rings']}")
check("detected rings are >= 80% real mules", m["rings"]["mean_purity"] >= 0.8, f"{m['rings']['mean_purity']:.0%}")
top = S.sort_values("rank").head(200)
check("every top-200 alert has at least one reason", top.reasons.apply(lambda r: len(json.loads(r)) > 0).all())
check("scores are between 0 and 1", S.score.between(0, 1).all())
print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
