"""
MuleNet - group suspicious accounts into rings. Run after train_models.py:

    python pipeline/detect_rings.py

Idea: running community detection on the whole graph mixes rings into big
friend networks. So we first keep only suspicious accounts (high risk score or
named in a complaint), connect them by money flows and shared devices, and find
the connected groups. Large groups are split with Louvain.

Outputs (data/processed/):
    rings.json   detected rings with members, money moved, shared devices, pattern
    scores.csv   updated with a detected_ring column
"""
import json
import os

import networkx as nx
import numpy as np
import pandas as pd

from common import PROCESSED, RAW

RISK_THRESHOLD = 0.5
MIN_RING = 3
MAX_RING = 30


def guess_pattern(D):
    """Rough typology label from the shape of the ring's internal money graph."""
    if D.number_of_edges() == 0:
        return "device cluster"
    try:
        if any(len(c) >= 3 for c in nx.simple_cycles(D, length_bound=6)):
            return "cycle"
    except TypeError:                                   # older networkx without length_bound
        if any(len(c) >= 3 for c in nx.simple_cycles(D)):
            return "cycle"
    ind, outd = dict(D.in_degree()), dict(D.out_degree())
    if max(ind.values()) >= 3 and max(outd.values()) >= 3 and max(ind, key=ind.get) != max(outd, key=outd.get):
        return "scatter-gather"
    if max(outd.values()) >= 3:
        return "fan-out"
    if max(ind.values()) >= 3:
        return "fan-in"
    return "chain"


def main():
    S = pd.read_csv(os.path.join(PROCESSED, "scores.csv")).set_index("account_id")
    F = pd.read_csv(os.path.join(PROCESSED, "features.csv"), keep_default_na=False, na_values=[""]).set_index("account_id")
    E = pd.read_csv(os.path.join(PROCESSED, "edges.csv"))
    dev = pd.read_csv(os.path.join(RAW, "devices.csv"))

    suspicious = set(S.index[(S.score >= RISK_THRESHOLD) | (F.is_reported.reindex(S.index) == 1)])
    money = E[E.src.isin(suspicious) & E.dst.isin(suspicious)]
    shared = dev[dev.account_id.isin(suspicious)].groupby("device_id").account_id.apply(list)
    shared = shared[shared.apply(len) >= 2]

    U = nx.Graph()
    U.add_nodes_from(suspicious)
    for r in money.itertuples(index=False):
        U.add_edge(r.src, r.dst, w=np.log1p(r.amount))
    for d, accs in shared.items():
        for i in range(len(accs)):
            for j in range(i + 1, len(accs)):
                U.add_edge(accs[i], accs[j], w=5.0)       # shared device = strong link

    groups = []
    for comp in nx.connected_components(U):
        if len(comp) < MIN_RING:
            continue
        if len(comp) > MAX_RING:
            groups += [c for c in nx.community.louvain_communities(U.subgraph(comp), weight="w", seed=1) if len(c) >= MIN_RING]
        else:
            groups.append(comp)

    rings, member_of = [], {}
    for i, g in enumerate(sorted(groups, key=lambda g: -S.score.reindex(list(g)).mean())):
        rid = f"DR{i + 1:03d}"
        g = sorted(g, key=lambda a: -S.score.get(a, 0))
        internal = money[money.src.isin(g) & money.dst.isin(g)]
        D = nx.DiGraph()
        D.add_nodes_from(g)
        D.add_edges_from(zip(internal.src, internal.dst))
        devs = {d: [a for a in accs if a in g] for d, accs in shared.items()}
        devs = {d: a for d, a in devs.items() if len(a) >= 2}
        herder = max(devs.items(), key=lambda kv: len(kv[1]), default=(None, []))
        rings.append(dict(
            ring_id=rid, size=len(g), members=g,
            mean_score=round(float(S.score.reindex(g).mean()), 4),
            max_score=round(float(S.score.reindex(g).max()), 4),
            money_moved=round(float(internal.amount.sum()), 2),
            internal_txns=int(internal["count"].sum()),
            shared_devices=[dict(device_id=d, accounts=a) for d, a in devs.items()],
            herder_device=herder[0] if len(herder[1]) >= 3 else None,
            reported_members=[a for a in g if F.is_reported.get(a, 0) == 1],
            pattern=guess_pattern(D),
            hub=max(g, key=lambda a: D.degree(a)),
        ))
        for a in g:
            member_of[a] = rid

    S["detected_ring"] = [member_of.get(a, "") for a in S.index]
    S.to_csv(os.path.join(PROCESSED, "scores.csv"))
    json.dump(rings, open(os.path.join(PROCESSED, "rings.json"), "w"), indent=2)

    # ---- evaluation against ground truth (never used above)
    truth = F[F.is_mule == 1].groupby("ring_id").apply(lambda g: set(g.index)).to_dict()
    purity = [F.is_mule.reindex(r["members"]).mean() for r in rings]
    covered = 0
    for tid, members in truth.items():
        best = max((len(members & set(r["members"])) / len(members) for r in rings), default=0)
        covered += best >= 0.5
    in_rings = F.index.isin(list(member_of))
    ev = dict(detected_rings=len(rings), true_rings=len(truth),
              true_rings_recovered=int(covered),
              mean_purity=round(float(np.mean(purity)), 4) if purity else 0,
              mules_in_detected_rings=round(float(F.is_mule[in_rings].sum() / F.is_mule.sum()), 4))
    m = json.load(open(os.path.join(PROCESSED, "metrics.json")))
    m["rings"] = ev
    json.dump(m, open(os.path.join(PROCESSED, "metrics.json"), "w"), indent=2)

    print(f"suspicious accounts: {len(suspicious)} | detected rings: {len(rings)}")
    print(f"true rings recovered (>=50% of members in one detected ring): {covered}/{len(truth)}")
    print(f"mean ring purity (share of members that are real mules): {ev['mean_purity']:.0%}")
    print(f"share of all mules placed in a ring: {ev['mules_in_detected_rings']:.0%}")
    print("patterns:", pd.Series([r["pattern"] for r in rings]).value_counts().to_dict())


if __name__ == "__main__":
    main()
