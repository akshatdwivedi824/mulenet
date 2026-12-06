"""
MuleNet API - serves the analyst workbench.

    uvicorn api.main:app --reload --port 8000
    then open http://localhost:8000/docs for interactive docs

Everything is precomputed by the pipeline and loaded into memory at startup.
Ground-truth labels are never returned unless ?reveal=true (demo only).
"""
import json
import os
from datetime import datetime

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RAW, PROC = os.path.join(ROOT, "data", "raw"), os.path.join(ROOT, "data", "processed")
DECISIONS_FILE = os.path.join(PROC, "decisions.json")
INFRA_LABEL = {"merchant": "Merchant", "employer": "Employer", "exchange": "Crypto exchange", "atm_cash": "ATM cash"}
LABEL_COLS = ["is_mule", "mule_role", "ring_id"]


# ------------------------------------------------------------------ load
def _load():
    acc = pd.read_csv(os.path.join(RAW, "accounts.csv"), dtype={"ring_id": str}, keep_default_na=False).set_index("account_id")
    tx = pd.read_csv(os.path.join(RAW, "transactions.csv"), dtype={"ring_id": str, "typology": str}, keep_default_na=False)
    dev = pd.read_csv(os.path.join(RAW, "devices.csv"))
    F = pd.read_csv(os.path.join(PROC, "features.csv"), keep_default_na=False, na_values=[""]).set_index("account_id")
    S = pd.read_csv(os.path.join(PROC, "scores.csv"), keep_default_na=False, na_values=[""]).set_index("account_id")
    S["detected_ring"] = S["detected_ring"].fillna("").astype(str)
    E = pd.read_csv(os.path.join(PROC, "edges.csv")).rename(columns={"count": "n"})
    rings = {r["ring_id"]: r for r in json.load(open(os.path.join(PROC, "rings.json")))}
    metrics = json.load(open(os.path.join(PROC, "metrics.json")))
    meta = json.load(open(os.path.join(PROC, "feature_list.json")))
    reported = set(pd.read_csv(os.path.join(PROC, "reports.csv")).account_id)
    return acc, tx, dev, F, S, E, rings, metrics, meta, reported


ACC, TX, DEV, F, S, E, RINGS, METRICS, META, REPORTED = _load()
FEATS, GROUPS = META["features"], META["groups"]
TX_BY_SRC = TX.groupby("src").indices
TX_BY_DST = TX.groupby("dst").indices
E_BY_SRC = E.groupby("src").indices
E_BY_DST = E.groupby("dst").indices
DEV_BY_ACC = DEV.groupby("account_id").device_id.apply(list).to_dict()
ACC_BY_DEV = DEV.groupby("device_id").account_id.apply(list).to_dict()
TYPICAL = F[FEATS].median()
KIND = ACC.kind.to_dict()
CASHOUT = {a for a, k in KIND.items() if k in ("atm_cash", "exchange")}
E["dst_kind"] = E.dst.map(KIND)
DECISIONS = json.load(open(DECISIONS_FILE)) if os.path.exists(DECISIONS_FILE) else {}

app = FastAPI(title="MuleNet API", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ------------------------------------------------------------------ helpers
def _num(x):
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating,)):
        return None if np.isnan(x) else float(x)
    return x


def _score(a):
    return float(S.score[a]) if a in S.index else None


def _kind(a):
    return KIND.get(a, "unknown")


def _inr(x):
    """Indian digit grouping: 22,81,640."""
    s = f"{int(round(x)):d}"
    if len(s) <= 3:
        return "Rs " + s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "Rs " + ",".join(groups + [tail])


def _when(ts):
    return pd.Timestamp(ts).strftime("%d %b %Y, %H:%M")


def _node(a, center=False):
    k = _kind(a)
    return dict(id=a, label=INFRA_LABEL.get(k, a), kind=k, score=_score(a),
                ring=S.detected_ring[a] if a in S.index else "",
                customer_type=ACC.customer_type[a] if k == "customer" else "",
                reported=a in REPORTED, center=center)


def _account_txns(a):
    idx = np.concatenate([TX_BY_SRC.get(a, np.array([], int)), TX_BY_DST.get(a, np.array([], int))])
    return TX.iloc[np.sort(idx)]


def _need(a):
    if a not in S.index:
        raise HTTPException(404, f"account {a} not found or not a customer")


def _alert_row(a):
    r = S.loc[a]
    reasons = json.loads(r.reasons)
    return dict(account_id=a, score=float(r.score), rank=int(r["rank"]),
                customer_type=ACC.customer_type[a], city=ACC.city[a], bank=ACC.bank[a],
                ring=r.detected_ring, reported=a in REPORTED,
                amount_in=round(float(np.expm1(F.log_amount_in[a])), 2),
                top_reason=reasons[0]["text"] if reasons else "",
                rules_fired=len(json.loads(r.rules_fired)),
                status=DECISIONS.get(a, {}).get("status", "open"))


# ------------------------------------------------------------------ endpoints
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home():
    """Landing page for the API's root URL."""
    m = METRICS
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>MuleNet API</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{{margin:0;background:#061a1c;color:#e3f2f1;font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}}
main{{max-width:560px;padding:32px}}
h1{{margin:0 0 6px;font-size:28px}} p{{color:#8fb3b0;line-height:1.6}}
.ok{{display:inline-block;background:rgba(45,212,191,.12);color:#2dd4bf;border-radius:6px;padding:3px 10px;font-weight:600;font-size:13px}}
ul{{padding:0;list-style:none}} li{{margin:8px 0}}
a{{color:#2dd4bf}} code{{font-family:ui-monospace,Consolas,monospace;color:#e3f2f1}}
</style></head><body><main>
<span class="ok">API running</span>
<h1>MuleNet API</h1>
<p>Graph-based money-mule detection on synthetic UPI-style payments: {len(S):,} customers, {len(TX):,} payments,
{len(RINGS)} rings detected, {m.get("alert_reduction", 0):.0%} fewer alerts than bank rules at the same catch rate.</p>
<ul>
<li><a href="/docs">Interactive API docs</a></li>
<li><a href="/api/health">Health check</a> <code>/api/health</code></li>
<li><a href="/api/metrics">Model metrics</a> <code>/api/metrics</code></li>
<li><a href="/api/alerts?limit=10">Top 10 alerts</a> <code>/api/alerts</code></li>
<li><a href="https://github.com/akshatdwivedi824/mulenet">Source code on GitHub</a></li>
</ul>
<p>All data is synthetic. No real customers or transactions.</p>
</main></body></html>"""


@app.get("/api/health")
def health():
    return {"status": "ok", "accounts": int(len(S)), "transactions": int(len(TX))}


@app.get("/api/summary")
def summary(threshold: float = 0.5):
    alerts = S.index[S.score >= threshold]
    at_risk = float(np.expm1(F.log_amount_in.reindex(alerts)).sum())
    statuses = pd.Series([DECISIONS.get(a, {}).get("status", "open") for a in alerts]).value_counts().to_dict()
    return dict(customers=int(len(S)), alerts=int(len(alerts)), rings=len(RINGS),
                money_at_risk=round(at_risk, 2), reported_accounts=len(REPORTED),
                rule_alerts=METRICS["rules"]["alerts"], alert_reduction=METRICS.get("alert_reduction"),
                statuses=statuses, window="2026-11-01 to 2026-11-30")


@app.get("/api/alerts")
def alerts(limit: int = Query(50, le=500), offset: int = 0, min_score: float = 0.5,
           ring: str = "", search: str = "", status: str = ""):
    q = S[S.score >= min_score].sort_values("rank")
    if ring:
        q = q[q.detected_ring == ring]
    if search:
        q = q[q.index.str.contains(search.strip(), case=False)]
    rows = [_alert_row(a) for a in q.index]
    if status:
        rows = [r for r in rows if r["status"] == status]
    return dict(total=len(rows), items=rows[offset: offset + limit])


class Decision(BaseModel):
    status: str           # open | escalated | dismissed | reported
    note: str = ""


@app.post("/api/alerts/{account_id}/decision")
def decide(account_id: str, d: Decision):
    _need(account_id)
    if d.status not in {"open", "escalated", "dismissed", "reported"}:
        raise HTTPException(400, "status must be open, escalated, dismissed or reported")
    DECISIONS[account_id] = dict(status=d.status, note=d.note, at=datetime.now().isoformat(timespec="seconds"))
    json.dump(DECISIONS, open(DECISIONS_FILE, "w"), indent=2)
    return DECISIONS[account_id]


@app.get("/api/accounts/{account_id}")
def account(account_id: str, reveal: bool = False):
    a = account_id
    _need(a)
    r, prof = S.loc[a], ACC.loc[a]
    t = _account_txns(a)
    ins, outs = t[t.dst == a], t[t.src == a]
    ts = pd.to_datetime(t.ts)
    daily = (t.assign(day=ts.dt.strftime("%Y-%m-%d"),
                      inflow=np.where(t.dst == a, t.amount, 0.0), outflow=np.where(t.src == a, t.amount, 0.0))
               .groupby("day")[["inflow", "outflow"]].sum().round(2).reset_index())
    pct = F[FEATS].rank(pct=True).loc[a]
    features = [dict(feature=f, group=GROUPS[f], value=_num(F.loc[a, f]), typical=_num(TYPICAL[f]),
                     percentile=round(float(pct[f]), 3)) for f in FEATS]
    devices = [dict(device_id=d, shared_with=[x for x in ACC_BY_DEV[d] if x != a]) for d in DEV_BY_ACC.get(a, [])]
    recent = t.sort_values("ts", ascending=False).head(60)
    txns = [dict(txn_id=x.txn_id, ts=x.ts, direction="in" if x.dst == a else "out",
                 counterparty=x.src if x.dst == a else x.dst, counterparty_kind=_kind(x.src if x.dst == a else x.dst),
                 counterparty_score=_score(x.src if x.dst == a else x.dst),
                 amount=float(x.amount), channel=x.channel) for x in recent.itertuples(index=False)]
    out = dict(
        account_id=a, score=float(r.score), rank=int(r["rank"]), ring=r.detected_ring,
        reported=a in REPORTED, status=DECISIONS.get(a, {"status": "open"}),
        profile=dict(customer_type=prof.customer_type, bank=prof.bank, city=prof.city,
                     open_date=prof.open_date, kyc_tier=prof.kyc_tier),
        reasons=json.loads(r.reasons), rules_fired=json.loads(r.rules_fired),
        stats=dict(total_in=round(float(ins.amount.sum()), 2), total_out=round(float(outs.amount.sum()), 2),
                   n_in=int(len(ins)), n_out=int(len(outs))),
        features=features, devices=devices, daily=daily.to_dict("records"), transactions=txns)
    if reveal:
        out["ground_truth"] = {c: _num(ACC.loc[a, c]) for c in LABEL_COLS}
    return out


@app.get("/api/accounts/{account_id}/graph")
def account_graph(account_id: str, hops: int = Query(1, ge=1, le=2), per_node: int = Query(10, le=30)):
    """Money-flow neighbourhood in Cytoscape format. Infra nodes (merchants, ATM...) are shown but not expanded."""
    a = account_id
    _need(a)
    nodes, edges, frontier = {a: _node(a, True)}, {}, [a]
    for hop in range(hops):
        nxt = []
        for n in frontier:
            idx = np.concatenate([E_BY_SRC.get(n, np.array([], int)), E_BY_DST.get(n, np.array([], int))])
            sub = E.iloc[idx].copy()
            sub["other"] = np.where(sub.src == n, sub.dst, sub.src)
            sub["prio"] = sub.amount * (1 + 10 * sub.other.map(lambda o: _score(o) or 0))
            if hop > 0:      # on the second hop only follow suspicious money
                sub = sub[sub.other.map(lambda o: (_score(o) or 0) >= 0.3 or _kind(o) in ("atm_cash", "exchange"))]
            for e in sub.sort_values("prio", ascending=False).head(per_node).itertuples(index=False):
                if e.other not in nodes:
                    nodes[e.other] = _node(e.other)
                    if _kind(e.other) == "customer":
                        nxt.append(e.other)
                edges[(e.src, e.dst)] = dict(id=f"{e.src}>{e.dst}", source=e.src, target=e.dst,
                                             amount=float(e.amount), count=int(e.n),
                                             first_t=int(e.first_t), last_t=int(e.last_t))
        frontier = nxt
    return dict(nodes=list(nodes.values()), edges=list(edges.values()))


@app.get("/api/rings")
def rings():
    return [{k: v for k, v in r.items() if k != "members"} | {"members": r["members"][:5]} for r in RINGS.values()]


@app.get("/api/rings/{ring_id}")
def ring(ring_id: str):
    if ring_id not in RINGS:
        raise HTTPException(404, "ring not found")
    r = RINGS[ring_id]
    members = set(r["members"])
    internal = E[E.src.isin(members) & E.dst.isin(members)]
    nodes = [_node(a) | {"hub": a == r["hub"]} for a in r["members"]]
    edges = [dict(id=f"{e.src}>{e.dst}", source=e.src, target=e.dst, amount=float(e.amount), count=int(e.n),
                  first_t=int(e.first_t), last_t=int(e.last_t), type="money")
             for e in internal.itertuples(index=False)]
    for d in r["shared_devices"]:
        nodes.append(dict(id=d["device_id"], label="Shared device", kind="device", score=None, ring=ring_id,
                          herder=d["device_id"] == r["herder_device"]))
        edges += [dict(id=f"{d['device_id']}-{x}", source=d["device_id"], target=x, type="device") for x in d["accounts"]]
    # where the money left the ring: show ATM / exchanges as exit nodes on the graph
    exits = E[E.src.isin(members) & E.dst.isin(CASHOUT)]
    cash_out = exits.groupby("dst").amount.sum().round(2)
    for d in exits.dst.unique():
        nodes.append(_node(d))
    edges += [dict(id=f"{e.src}>{e.dst}", source=e.src, target=e.dst, amount=float(e.amount), count=int(e.n),
                   first_t=int(e.first_t), last_t=int(e.last_t), type="money")
              for e in exits.itertuples(index=False)]
    return r | dict(nodes=nodes, edges=edges,
                    cash_out=[dict(to=INFRA_LABEL[_kind(k)], account=k, amount=float(v)) for k, v in cash_out.items()],
                    member_details=[_alert_row(a) for a in r["members"]])


@app.get("/api/cases/{account_id}")
def case_file(account_id: str):
    """STR-style case file draft (fields modelled on FIU-IND reporting formats)."""
    a = account_id
    _need(a)
    acct = account(a)
    ring_id = acct["ring"]
    ring_members = set(RINGS[ring_id]["members"]) if ring_id else set()
    t = _account_txns(a)
    t = t.assign(cp=np.where(t.dst == a, t.src, t.dst))
    hot = set(S.index[S.score >= 0.5])
    flag = t.cp.isin(ring_members) | t.cp.isin(CASHOUT) | t.cp.isin(hot)
    sus = t[flag & (t.amount >= 1000)].sort_values("ts")
    sus_in, sus_out = sus[sus.dst == a].amount.sum(), sus[sus.src == a].amount.sum()
    reasons = [r["text"] for r in acct["reasons"]]
    pattern = RINGS[ring_id]["pattern"] if ring_id else "individual account"
    narrative = (
        f"Account {a} ({acct['profile']['customer_type']}, {acct['profile']['bank']}, {acct['profile']['city']}) "
        f"received {_inr(sus_in)} and sent out {_inr(sus_out)} in {len(sus)} transactions linked to suspected mule activity "
        + (f"between {_when(sus.ts.min())} and {_when(sus.ts.max())}. " if len(sus) else ". ")
        + (f"It belongs to detected ring {ring_id} ({len(ring_members)} accounts, pattern: {pattern}). " if ring_id else "")
        + "Grounds: " + "; ".join(reasons).lower() + ". "
        + ("The account is named in a victim complaint. " if acct["reported"] else "")
        + "The pattern is consistent with use of the account as a money mule to layer proceeds of cyber fraud."
    )
    return dict(
        case_id=f"CASE-{datetime.now():%Y%m%d}-{a}", generated_at=datetime.now().isoformat(timespec="seconds"),
        reporting_entity="MuleNet Demo Bank (synthetic data)", report_type="Suspicious Transaction Report (draft)",
        subject=dict(account_id=a, **acct["profile"], devices=[d["device_id"] for d in acct["devices"]]),
        risk=dict(score=acct["score"], rank=acct["rank"], rules_fired=acct["rules_fired"]),
        grounds_of_suspicion=reasons, typology=f"Money mule - {pattern}",
        linked_accounts=[_alert_row(m) for m in sorted(ring_members - {a}, key=lambda m: -(_score(m) or 0))],
        transactions=[dict(txn_id=x.txn_id, ts=x.ts, direction="in" if x.dst == a else "out", counterparty=x.cp,
                           counterparty_kind=_kind(x.cp), amount=float(x.amount), channel=x.channel)
                      for x in sus.itertuples(index=False)],
        totals=dict(suspicious_in=round(float(sus_in), 2), suspicious_out=round(float(sus_out), 2), count=int(len(sus))),
        narrative=narrative,
        recommended_actions=["Place a debit freeze pending review",
                             "File STR with FIU-IND within the PML Rules timeline",
                             "Share identifiers with I4C via the NCRP / Suspect Registry channel",
                             "Review all linked accounts in the ring"],
        disclaimer="Generated from synthetic data for demonstration. Not a real report.")


@app.get("/api/metrics")
def metrics():
    return METRICS