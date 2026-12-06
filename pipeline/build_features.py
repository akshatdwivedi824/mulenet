"""
MuleNet - per-account features. Run after build_graph.py:

    python pipeline/build_features.py

Output (data/processed/):
    features.csv       one row per customer: features + label columns
    feature_list.json  the columns a model may use (labels excluded)
    reports.csv        simulated victim complaints (1930 / NCRP) naming L1 accounts

No feature uses the mule labels. The only "outside knowledge" is the simulated
complaints: in real life victims report the account they paid (L1), so ~60% of
L1 mules are reported, plus a few wrong reports against honest accounts.
The hard part MuleNet targets is finding the unreported L2/L3 accounts.
"""
import json
import os
import pickle

import networkx as nx
import numpy as np
import pandas as pd

from common import DAY, PROCESSED, WINDOW_START, load_raw

REPORT_RATE = 0.6       # share of L1 mules a victim reports
FALSE_REPORTS = 10      # honest accounts wrongly reported
SEED = 7

GROUPS = {  # feature -> group, used by the UI and explanations
    "pass_through": "flow", "fwd_24h": "flow", "median_dwell_hrs": "flow",
    "cashout_share": "flow", "p2m_share": "flow",
    "in_counterparties": "shape", "out_counterparties": "shape", "one_time_cp_share": "shape",
    "n_in": "shape", "n_out": "shape",
    "night_share": "timing", "burst_1h": "timing", "first_big_in_day": "timing",
    "account_age_days": "timing",
    "round_amount_share": "amounts", "log_amount_in": "amounts",
    "pagerank": "network", "betweenness": "network", "community_size": "network",
    "community_fwd24": "network", "hops_to_reported": "network", "is_reported": "network",
    "max_device_share": "identity", "n_devices": "identity", "kyc_min": "identity",
}


def flow_features(tx, customers):
    """fwd_24h: amount-weighted share of inflow sent onward within 24h.
    median_dwell_hrs: median time from a meaningful inflow (>= Rs 1,000) to the next outflow."""
    ins = {k: g for k, g in tx[tx.dst.isin(customers)].groupby("dst")}
    outs = {k: g.sort_values("t") for k, g in tx[tx.src.isin(customers)].groupby("src")}
    rows = {}
    for a in customers:
        g_in, g_out = ins.get(a), outs.get(a)
        if g_in is None:
            rows[a] = (0.0, 720.0)
            continue
        if g_out is None:
            rows[a] = (0.0, 720.0)
            continue
        ot = g_out.t.values
        cum = np.concatenate([[0], g_out.amount.values.cumsum()])
        it, ia = g_in.t.values, g_in.amount.values
        lo = np.searchsorted(ot, it, side="right")
        hi = np.searchsorted(ot, it + DAY, side="right")
        fwd = np.minimum(cum[hi] - cum[lo], ia).sum() / ia.sum()
        big = ia >= 1000
        if big.any():
            nxt = lo[big]
            dwell = np.where(nxt < len(ot), ot[np.minimum(nxt, len(ot) - 1)] - it[big], 30 * DAY)
            med = float(np.median(dwell)) / 3600
        else:
            med = 720.0
        rows[a] = (fwd, min(med, 720.0))
    return pd.DataFrame.from_dict(rows, orient="index", columns=["fwd_24h", "median_dwell_hrs"])


def main():
    acc, dev, tx = load_raw()
    rng = np.random.default_rng(SEED)
    with open(os.path.join(PROCESSED, "graph.pkl"), "rb") as f:
        G = pickle.load(f)

    cust_df = acc[acc.kind == "customer"].set_index("account_id")
    customers = list(cust_df.index)
    cust_set = set(customers)
    kind = acc.set_index("account_id").kind
    tx["dst_kind"] = tx.dst.map(kind)
    F = pd.DataFrame(index=customers)

    # ---- flow ----
    out_tx, in_tx = tx[tx.src.isin(cust_set)], tx[tx.dst.isin(cust_set)]
    amt_in = in_tx.groupby("dst").amount.sum()
    amt_out = out_tx.groupby("src").amount.sum()
    F["log_amount_in"] = np.log1p(amt_in.reindex(customers).fillna(0))
    F["pass_through"] = (amt_out.reindex(customers).fillna(0) /
                         amt_in.reindex(customers).fillna(0).clip(lower=1)).clip(0, 3)
    F = F.join(flow_features(tx, customers))
    cash = out_tx[out_tx.dst_kind.isin(["atm_cash", "exchange"])].groupby("src").amount.sum()
    F["cashout_share"] = (cash.reindex(customers).fillna(0) / amt_out.reindex(customers).clip(lower=1)).fillna(0)
    F["p2m_share"] = out_tx.assign(p2m=out_tx.channel.eq("UPI_P2M")).groupby("src").p2m.mean().reindex(customers).fillna(0)

    # ---- shape ----
    F["n_in"] = in_tx.groupby("dst").size().reindex(customers).fillna(0)
    F["n_out"] = out_tx.groupby("src").size().reindex(customers).fillna(0)
    F["in_counterparties"] = in_tx.groupby("dst").src.nunique().reindex(customers).fillna(0)
    F["out_counterparties"] = out_tx.groupby("src").dst.nunique().reindex(customers).fillna(0)
    pair = out_tx[~out_tx.dst_kind.isin(["merchant", "atm_cash"])].groupby(["src", "dst"]).size()
    once = (pair == 1).groupby(level=0).mean()
    F["one_time_cp_share"] = once.reindex(customers).fillna(0)

    # ---- timing ----
    both = pd.concat([out_tx[["src", "t", "ts"]].rename(columns={"src": "acc"}),
                      in_tx[["dst", "t", "ts"]].rename(columns={"dst": "acc"})])
    F["night_share"] = both.assign(n=both.ts.dt.hour < 6).groupby("acc").n.mean().reindex(customers).fillna(0)
    F["burst_1h"] = both.assign(h=both.t // 3600).groupby(["acc", "h"]).size().groupby(level=0).max().reindex(customers).fillna(0)
    big_in = in_tx[in_tx.amount >= 10_000].groupby("dst").t.min() / DAY
    F["first_big_in_day"] = big_in.reindex(customers).fillna(30)
    F["account_age_days"] = (WINDOW_START - pd.to_datetime(cust_df.open_date)).dt.days

    # ---- amounts ----
    p2p_out = out_tx[out_tx.channel.isin(["UPI_P2P", "IMPS"])]
    F["round_amount_share"] = p2p_out.assign(r=(p2p_out.amount % 500 == 0)).groupby("src").r.mean().reindex(customers).fillna(0)

    # ---- identity ----
    dev_size = dev.groupby("device_id").account_id.nunique()
    dev = dev.assign(size=dev.device_id.map(dev_size))
    F["max_device_share"] = dev.groupby("account_id")["size"].max().reindex(customers).fillna(1)
    F["n_devices"] = dev.groupby("account_id").device_id.nunique().reindex(customers).fillna(0)
    F["kyc_min"] = (cust_df.kyc_tier == "min").astype(int)

    # ---- simulated complaints (the only outside knowledge) ----
    l1 = cust_df[cust_df.mule_role == "L1"].index.to_numpy()
    reported = set(rng.choice(l1, size=int(REPORT_RATE * len(l1)), replace=False))
    honest = cust_df[cust_df.is_mule == 0].index.to_numpy()
    reported |= set(rng.choice(honest, size=FALSE_REPORTS, replace=False))
    pd.DataFrame({"account_id": sorted(reported)}).to_csv(os.path.join(PROCESSED, "reports.csv"), index=False)
    F["is_reported"] = F.index.isin(reported).astype(int)

    # ---- network ----
    print("network features: pagerank ...")
    pr = nx.pagerank(G, weight="amount")
    F["pagerank"] = pd.Series(pr).reindex(customers).fillna(0) * 1e4
    Gc = G.subgraph(customers).to_undirected()
    print("network features: betweenness (sampled) ...")
    bt = nx.betweenness_centrality(Gc, k=min(400, len(Gc)), seed=SEED)
    F["betweenness"] = pd.Series(bt).reindex(customers).fillna(0) * 1e3
    print("network features: communities (Louvain) ...")
    for u, v, d in Gc.edges(data=True):
        d["w"] = np.log1p(d.get("amount", 1))
    comms = nx.community.louvain_communities(Gc, weight="w", seed=SEED, resolution=1.0)
    cid = {n: i for i, c in enumerate(comms) for n in c}
    F["community_id"] = pd.Series(cid).reindex(customers).fillna(-1).astype(int)
    F["community_size"] = F.community_id.map(F.community_id.value_counts())
    F["community_fwd24"] = F.groupby("community_id").fwd_24h.transform("mean")
    dist = nx.multi_source_dijkstra_path_length(Gc, reported & cust_set, cutoff=3, weight=None) if reported else {}
    F["hops_to_reported"] = pd.Series(dist).reindex(customers).fillna(4)

    # ---- labels (never used as features) ----
    F["is_mule"] = cust_df.is_mule
    F["mule_role"] = cust_df.mule_role
    F["ring_id"] = cust_df.ring_id
    F["customer_type"] = cust_df.customer_type
    F.index.name = "account_id"
    F.round(5).to_csv(os.path.join(PROCESSED, "features.csv"))

    feats = list(GROUPS)
    with open(os.path.join(PROCESSED, "feature_list.json"), "w") as f:
        json.dump({"features": feats, "groups": GROUPS}, f, indent=2)
    print(f"features: {len(F):,} accounts x {len(feats)} features | "
          f"reported accounts: {len(reported)} | communities: {len(comms)}")
    print(f"written to {PROCESSED}")


if __name__ == "__main__":
    main()
