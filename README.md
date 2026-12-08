# MuleNet

**Graph-based money-mule detection for UPI-style payments.** MuleNet finds the accounts that launder scam money, groups them into rings, explains every flag in plain language, and drafts the suspicious-transaction report, in an analyst workbench built for fast triage.

![MuleNet demo: triaging the alert queue, then replaying a mule ring's payments in order](docs/demo.gif)

> Live demo: > **Live demo:** https://mulenet-teal.vercel.app · **API docs:** https://mulenet-api-kj1q.onrender.com/docs

**Data platform (AWS):** S3 lakehouse, Spark ETL, Athena/Iceberg warehouse and Airflow orchestration. See [platform/README.md](platform/README.md).
---

## The problem

When a scam victim pays out, the money lands in a **mule account**: a real person's account, rented, sold or used without them understanding what's happening. Within minutes it is split and passed through more mules (layers 2 and 3), then withdrawn at ATMs or turned into crypto. Mule accounts are the supply line behind digital-arrest, investment and job scams alike, which is why the RBI Innovation Hub built [MuleHunter.ai](https://rbihub.in/?p=17343) and why I4C shares mule identifiers with banks through its Suspect Registry.

Banks struggle for three reasons:

| Today | Why it fails |
|---|---|
| KYC at onboarding | A rented account passes KYC: the owner is real |
| Victim complaints (1930 / NCRP) | Arrive after the money has moved, and only name the first account |
| Rule-based monitoring | Fixed thresholds are easy to stay under, and most alerts are false positives |

**MuleNet's target is the hard part: the layer-2 and layer-3 mules that no victim has reported yet.**

## Results

Measured with 5-fold cross-validation **grouped by ring**, so every account is scored by a model that never saw its ring.

| | Bank-style rules | MuleNet |
|---|---|---|
| Alerts needed to catch 92% of mules | 1,531 | **195** (87% fewer) |
| Alerts that are real mules, top 200 | 55% | **98.5%** |
| Mules caught in the top 200 | 52% | **93%** |
| PR-AUC | 0.60 | **0.99** |
| Unreported layer-2/3 mules in the top 200 | n/a | **94%** |
| Planted rings recovered | n/a | **30 of 30**, 98% of members are real mules |

These numbers come from a synthetic dataset (see [Data](#data)). Expect lower absolute numbers on real bank data; the gap between rules and the model is the result that carries over.

## What the analyst gets

**Alert queue and account.** A risk-ranked queue you drive from the keyboard (`j` `k` move, `e` escalate, `d` dismiss, `c` case file, `g` ring), the account's money-flow graph in the centre, and an inspector with the verdict, plain-language reasons and the most unusual signals.

![Alert queue and account view](docs/queue.png)

**Ledger.** Every payment, with how long the money was held before moving on: the clearest sign of a mule.

![Ledger with hold times](docs/ledger.png)

**Ring view and replay.** The whole ring on one canvas. Money particles flow along each line, gold where cash leaves the bank, and Replay plays the payments in the order they happened. One click escalates every member.

![Ring DR016](docs/ring.png)

**Case file.** An STR-style draft modelled on FIU-IND reporting fields, with an auto-written narrative, linked accounts and the suspicious transactions. Prints to PDF.

![Case file](docs/case-file.png)

**Model performance.** Rules vs. model, the precision-recall curve and feature importance.

![Model performance](docs/performance.png)

A command bar (`:`) jumps anywhere: `open A006657`, `ring DR016`, `case A006657`.

## How it works

```mermaid
flowchart LR
    A[Synthetic UPI data<br/>accounts, devices,<br/>224k payments] --> B[Money-flow graph<br/>NetworkX]
    B --> C[25 features per account<br/>flow, timing, network,<br/>identity]
    C --> D[Rules baseline]
    C --> E[LightGBM<br/>ring-grouped CV]
    E --> F[SHAP reasons<br/>in plain language]
    E --> G[Ring detection<br/>suspicious subgraph +<br/>shared devices]
    F --> H[FastAPI]
    G --> H
    H --> I[React workbench<br/>React Flow graph,<br/>replay, case file]
```

**Signals that matter most** (by model importance): share of money forwarded within 24 hours, median time money is held, share of one-off payees, how fast money moves in the account's cluster, total inflow, and how late in the month the first large deposit arrives.

**Ring detection.** Community detection on the whole payment graph merges everything into large friend networks. MuleNet first keeps only suspicious accounts, links them by money and by shared phones, then splits large groups with Louvain. Each ring gets a pattern label (chain, fan-out, scatter-gather, cycle) and a "controller phone" flag when several accounts run on one device.

## Data

Real bank data with mule labels is not public, and real labels are incomplete. MuleNet uses a simulator (`pipeline/generate_data.py`) grounded in documented mule typologies and Indian payment rules (UPI's ₹1 lakh limit, IMPS above it, ATM and crypto cash-outs):

- **6,000+ customers** with ordinary routines: salary, rent, shopping, friends, ATM. Mules live these routines too, with the laundering on top.
- **30 mule rings** across four patterns. Some are *herded* (accounts share a controller's phone), some *dormant* (old quiet accounts that suddenly burst), and some *patient* (they wait 6–48 hours between hops to slip past 24-hour rules).
- **Hard negatives** so the problem is not trivial: CSP/banking-correspondent agents remitting migrants' cash, traders who pay suppliers the same day, chit-fund collectors, people who forward their salary to family, households sharing a tablet, and the scam victims themselves.
- **Victim complaints** are simulated: about 60% of first-hop mules get reported, plus a few honest accounts by mistake.

Each stage has a check script that prints PASS/FAIL (`scripts/check_*.py`).

## Run it locally

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run_pipeline.py                      # data -> graph -> features -> models -> rings, with checks (1–2 min)
uvicorn api.main:app --reload --port 8000   # API, docs at http://localhost:8000/docs

# second terminal
cd web
npm install
npm run dev                                 # http://localhost:5173
```

## Project structure

```
pipeline/   generate_data, build_graph, build_features, train_models, detect_rings
api/        FastAPI: alerts, accounts, graphs, rings, case files, metrics, decisions
web/        React + TypeScript + Vite; React Flow for the graph
scripts/    PASS/FAIL checks for every stage
docs/       screenshots and demo
```

## Limits and next steps

- The model only learns patterns the simulator contains; real fraud adapts. Next: benchmark on the public [IBM AML dataset](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml).
- Labels in the real world arrive late. Next: an analyst feedback loop, where escalate/dismiss decisions retrain the model.
- A graph neural network (GraphSAGE) to learn from neighbourhoods directly; streaming scores as payments arrive.
- MuleNet flags accounts for human review. It does not make final decisions.

---

*All data is synthetic. No real customers, accounts or transactions.*
