"""
MuleNet - rules baseline vs LightGBM, with plain-language explanations.

    python pipeline/train_models.py

How it's evaluated (no cheating):
    5-fold cross-validation, grouped by ring. A whole ring is always in the same
    fold, so the model is never scored on a ring it trained on - it must recognise
    the *pattern*, not memorise the accounts. Every account gets an out-of-fold
    score from a model that never saw it.

Outputs:
    data/processed/scores.csv    risk score, rank, rules fired, top-3 reasons per account
    data/processed/metrics.json  rules vs model comparison (used by the UI metrics page)
    models/lgbm.txt              final model trained on all data
"""
import json
import os

import lightgbm as lgb
import numpy as np
import pandas as pd
import shap
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.model_selection import StratifiedGroupKFold

from common import PROCESSED, ROOT

SEED = 42
PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=15, min_child_samples=20,
              subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
              scale_pos_weight=5, random_state=SEED, verbose=-1)


# ---------------------------------------------------------------- rules
RULES = {  # what a typical bank rulebook looks like
    "R1 fast pass-through": lambda F: (F.fwd_24h >= 0.7) & (F.log_amount_in >= np.log1p(50_000)),
    "R2 short dwell": lambda F: F.median_dwell_hrs <= 2,
    "R3 round amounts": lambda F: F.round_amount_share >= 0.3,
    "R4 shared device (3+ accounts)": lambda F: F.max_device_share >= 3,
    "R5 new account, big inflow": lambda F: (F.account_age_days < 90) & (F.log_amount_in >= np.log1p(100_000)),
    "R6 named in complaint": lambda F: F.is_reported == 1,
}


def apply_rules(F):
    fired = pd.DataFrame({name: rule(F) for name, rule in RULES.items()})
    score = fired.sum(axis=1) + F.fwd_24h * 0.01          # tiebreak inside same rule count
    names = fired.apply(lambda r: [n for n, v in r.items() if v], axis=1)
    return score, names


# ---------------------------------------------------------------- explanations
def money(x):
    return f"Rs {x:,.0f}"


TEXT = {  # feature -> (sentence for this account, typical value)
    "fwd_24h": lambda v, n: (f"Forwarded {v:.0%} of incoming money within 24 hours", f"typical {n:.0%}"),
    "median_dwell_hrs": lambda v, n: (f"Money stays only {v:.1f} hours before moving on", f"typical {n:.0f} h"),
    "one_time_cp_share": lambda v, n: (f"Pays the same few accounts again and again ({v:.0%} of payees are one-off)", f"typical {n:.0%}"),
    "log_amount_in": lambda v, n: (f"Received {money(np.expm1(v))} in 30 days", f"typical {money(np.expm1(n))}"),
    "pagerank": lambda v, n: (f"Sits at a busy junction of money flows (PageRank {v:.1f})", f"typical {n:.1f}"),
    "out_counterparties": lambda v, n: (f"Paid {v:.0f} different accounts", f"typical {n:.0f}"),
    "round_amount_share": lambda v, n: (f"{v:.0%} of transfers are round amounts", f"typical {n:.0%}"),
    "account_age_days": lambda v, n: (f"Account is {v:.0f} days old", f"typical {n:.0f} days"),
    "community_fwd24": lambda v, n: (f"Part of a cluster where money moves fast (avg {v:.0%} forwarded in 24h)", f"typical {n:.0%}"),
    "max_device_share": lambda v, n: (f"Its device is shared by {v:.0f} accounts", f"typical {n:.0f}"),
    "community_size": lambda v, n: (f"In a cluster of {v:.0f} accounts", f"typical {n:.0f}"),
    "n_out": lambda v, n: (f"Made {v:.0f} outgoing payments", f"typical {n:.0f}"),
    "betweenness": lambda v, n: (f"Bridges otherwise separate groups (betweenness {v:.2f})", f"typical {n:.2f}"),
    "burst_1h": lambda v, n: (f"Up to {v:.0f} transactions in a single hour", f"typical {n:.0f}"),
    "pass_through": lambda v, n: (f"Sent out {v:.0%} of what it received", f"typical {n:.0%}"),
    "in_counterparties": lambda v, n: (f"Received money from {v:.0f} different accounts", f"typical {n:.0f}"),
    "first_big_in_day": lambda v, n: (f"First large inflow on day {v:.0f} of the month", f"typical day {n:.0f}"),
    "night_share": lambda v, n: (f"{v:.0%} of activity between midnight and 6 am", f"typical {n:.0%}"),
    "n_devices": lambda v, n: (f"Used from {v:.0f} devices", f"typical {n:.0f}"),
    "cashout_share": lambda v, n: (f"{v:.0%} of outflow went to ATM or crypto", f"typical {n:.0%}"),
    "kyc_min": lambda v, n: ("Opened with minimal KYC" if v else "Full KYC", "typical: full KYC"),
    "hops_to_reported": lambda v, n: (f"{v:.0f} hops from an account named in a victim complaint", f"typical {n:.0f}"),
    "n_in": lambda v, n: (f"Received {v:.0f} payments", f"typical {n:.0f}"),
    "is_reported": lambda v, n: ("Named in a victim complaint (1930 / NCRP)" if v else "Not named in any complaint", "typical: not named"),
    "p2m_share": lambda v, n: (f"{v:.0%} of payments are to merchants", f"typical {n:.0%}"),
}


def reasons_for(row_shap, row_vals, feats, typical, k=3):
    order = np.argsort(-row_shap)
    out = []
    for i in order[:k]:
        if row_shap[i] <= 0:
            break
        f = feats[i]
        text, typ = TEXT[f](row_vals[i], typical[f])
        out.append(dict(feature=f, text=text, typical=typ, impact=round(float(row_shap[i]), 3)))
    return out


# ---------------------------------------------------------------- metrics
def metrics_for(y, score, ks=(50, 100, 200)):
    order = np.argsort(-score.values)
    ys = y.values[order]
    m = {"pr_auc": round(float(average_precision_score(y, score)), 4)}
    for k in ks:
        m[f"precision@{k}"] = round(float(ys[:k].mean()), 4)
        m[f"recall@{k}"] = round(float(ys[:k].sum() / y.sum()), 4)
    return m


def main():
    F = pd.read_csv(os.path.join(PROCESSED, "features.csv"), keep_default_na=False, na_values=[""]).set_index("account_id")
    feats = json.load(open(os.path.join(PROCESSED, "feature_list.json")))["features"]
    X, y = F[feats], F.is_mule.astype(int)
    groups = np.where(F.ring_id.astype(str).str.len() > 0, F.ring_id.astype(str), F.index)
    typical = F[feats].median()

    # ---- rules baseline
    rule_score, rule_names = apply_rules(F)
    rule_alert = rule_score >= 1

    # ---- model, out-of-fold
    oof = pd.Series(0.0, index=F.index)
    shap_vals = np.zeros(X.shape)
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    for fold, (tr, te) in enumerate(cv.split(X, y, groups)):
        m = lgb.LGBMClassifier(**PARAMS).fit(X.iloc[tr], y.iloc[tr])
        oof.iloc[te] = m.predict_proba(X.iloc[te])[:, 1]
        sv = shap.TreeExplainer(m).shap_values(X.iloc[te])
        shap_vals[te] = sv[1] if isinstance(sv, list) else sv
        print(f"fold {fold + 1}/5 done ({int(y.iloc[te].sum())} mules in test)")

    # ---- final model on everything (for scoring new data later)
    os.makedirs(os.path.join(ROOT, "models"), exist_ok=True)
    lgb.LGBMClassifier(**PARAMS).fit(X, y).booster_.save_model(os.path.join(ROOT, "models", "lgbm.txt"))

    # ---- metrics
    m_rules, m_model = metrics_for(y, rule_score), metrics_for(y, oof)
    n_rule_alerts = int(rule_alert.sum())
    rule_recall = float(y[rule_alert].sum() / y.sum())
    order = oof.sort_values(ascending=False)
    caught = y.loc[order.index].cumsum().values
    need = int(np.searchsorted(caught, rule_recall * y.sum()) + 1)       # model alerts for same recall
    roles = F.mule_role.where(F.is_mule == 1, "normal")
    hidden = (F.mule_role.isin(["L2", "L3"])) & (F.is_reported == 0)
    top200 = set(order.index[:200])
    by_role = {r: round(float(F.index[roles == r].isin(top200).mean()), 4) for r in ["L1", "L2", "L3"]}
    rule_by_role = {r: round(float(rule_alert[roles == r].mean()), 4) for r in ["L1", "L2", "L3"]}
    p, r, _ = precision_recall_curve(y, oof)
    pr, rr, _ = precision_recall_curve(y, rule_score)
    idx = np.linspace(0, len(p) - 1, 60).astype(int)
    idr = np.linspace(0, len(pr) - 1, 60).astype(int)
    imp = pd.Series(np.abs(shap_vals).mean(axis=0), index=feats).sort_values(ascending=False)

    metrics = dict(
        accounts=int(len(F)), mules=int(y.sum()), prevalence=round(float(y.mean()), 4),
        rules=dict(**m_rules, alerts=n_rule_alerts, recall=round(rule_recall, 4),
                   precision=round(float(y[rule_alert].mean()), 4), recall_by_role=rule_by_role),
        model=dict(**m_model, alerts_for_rule_recall=need, recall_by_role_top200=by_role,
                   hidden_l2l3_recall_top200=round(float(F.index[hidden].isin(top200).mean()), 4)),
        alert_reduction=round(1 - need / n_rule_alerts, 4) if n_rule_alerts else None,
        pr_curve=dict(model=[dict(precision=round(float(p[i]), 4), recall=round(float(r[i]), 4)) for i in idx],
                      rules=[dict(precision=round(float(pr[i]), 4), recall=round(float(rr[i]), 4)) for i in idr]),
        feature_importance=[dict(feature=f, importance=round(float(v), 4)) for f, v in imp.items()],
        rules_list=list(RULES),
    )
    json.dump(metrics, open(os.path.join(PROCESSED, "metrics.json"), "w"), indent=2)

    # ---- per-account output
    vals = X.values
    S = pd.DataFrame(index=F.index)
    S["score"] = oof.round(4)
    S["rank"] = oof.rank(ascending=False, method="first").astype(int)
    S["rule_score"] = rule_score.round(3)
    S["rules_fired"] = rule_names.apply(lambda v: json.dumps(v))
    S["reasons"] = [json.dumps(reasons_for(shap_vals[i], vals[i], feats, typical)) for i in range(len(F))]
    S.sort_values("rank").to_csv(os.path.join(PROCESSED, "scores.csv"))

    # ---- printout
    print("\n=== RULES vs MODEL (out-of-fold, grouped by ring) ===")
    print(f"{'metric':<22}{'rules':>10}{'model':>10}")
    for k in ["pr_auc", "precision@50", "precision@100", "precision@200", "recall@200"]:
        print(f"{k:<22}{m_rules[k]:>10.3f}{m_model[k]:>10.3f}")
    print(f"\nrules raise {n_rule_alerts} alerts and catch {rule_recall:.0%} of mules "
          f"(precision {y[rule_alert].mean():.0%})")
    print(f"model catches the same share with {need} alerts -> {metrics['alert_reduction']:.0%} fewer alerts")
    print(f"top-200 recall by role (model): {by_role} | rules: {rule_by_role}")
    print(f"unreported L2/L3 mules caught in model top-200: {metrics['model']['hidden_l2l3_recall_top200']:.0%}")
    print("top features:", ", ".join(imp.index[:6]))


if __name__ == "__main__":
    main()
