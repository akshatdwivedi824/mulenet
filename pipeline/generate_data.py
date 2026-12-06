"""
MuleNet - synthetic UPI-style payments generator with planted money-mule rings.

Usage:
    python pipeline/generate_data.py                      # defaults
    python pipeline/generate_data.py --customers 6000 --rings 30 --days 30 --seed 42

Outputs (data/raw/):
    accounts.csv      one row per account (customers + employers, merchants, exchanges, ATM sink)
    devices.csv       device <-> account links (shared devices = herder signal)
    transactions.csv  every payment, with is_laundering label and ring/typology tags
    rings.csv         ground-truth metadata for each planted mule ring

Design notes:
    * Normal customers have realistic routines (salary, rent, shopping, friends, ATM).
    * Hard negatives are planted on purpose so the model can't win trivially:
        - "forwarders": salaried people who send most of their salary to family within a day
        - self-employed people with many small incoming payments (high in-degree)
        - families sharing one phone (2 accounts on a device)
        - scam victims (they send money to mules but are NOT mules)
    * Mule rings follow four typologies (fan_in_fan_out, chain, scatter_gather, cycle),
      optionally "herded" (accounts share a controller's device) and/or "dormant"
      (old quiet accounts that suddenly burst).
"""
import argparse
import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

START = datetime(2026, 11, 1)
CITIES = ["Jaipur", "Udaipur", "Kota", "Jodhpur", "Delhi", "Mumbai", "Bengaluru",
          "Lucknow", "Patna", "Kolkata", "Hyderabad", "Ahmedabad", "Indore", "Pune"]
BANKS = ["SBI", "HDFC", "ICICI", "PNB", "BoB", "Axis", "Kotak", "Canara", "UBI", "IDFC"]

NORMAL_TYPES = {"salaried": 0.45, "student": 0.18, "self_employed": 0.2,
                "senior": 0.1, "homemaker": 0.07}
MULE_TYPES = {"student": 0.45, "salaried": 0.2, "self_employed": 0.2, "homemaker": 0.15}
TYPOLOGIES = {"fan_in_fan_out": 0.35, "chain": 0.25, "scatter_gather": 0.2, "cycle": 0.2}

UPI_LIMIT = 100_000      # per-transaction UPI P2P limit (INR)
ATM_LIMIT = 20_000       # per-withdrawal cap used for cash-outs


class World:
    def __init__(self, seed: int, days: int):
        self.rng = np.random.default_rng(seed)
        self.days = days
        self.accounts, self.devices, self.txns, self.rings = [], [], [], []
        self._acc = 0
        self._dev = 0

    # ---------- entity helpers ----------
    def pick(self, weights: dict):
        keys = list(weights)
        return keys[self.rng.choice(len(keys), p=np.array(list(weights.values())))]

    def old_date(self):
        return START - timedelta(days=int(self.rng.integers(365, 3650)))

    def new_date(self):
        return START - timedelta(days=int(self.rng.integers(5, 60)))

    def new_account(self, kind, ctype, open_date, kyc="full", is_mule=0, role="none", ring_id=""):
        aid = f"A{self._acc:06d}"
        self._acc += 1
        self.accounts.append(dict(
            account_id=aid, kind=kind, customer_type=ctype, kyc_tier=kyc,
            bank=self.rng.choice(BANKS), city=self.rng.choice(CITIES),
            open_date=open_date.date().isoformat(), is_mule=is_mule,
            mule_role=role, ring_id=ring_id))
        return aid

    def new_device(self, account_ids, first_seen):
        did = f"D{self._dev:06d}"
        self._dev += 1
        for a in account_ids:
            self.devices.append(dict(device_id=did, account_id=a,
                                     first_seen=first_seen.date().isoformat()))
        return did

    # ---------- time + payment helpers ----------
    def ts(self, day, daytime=True):
        hour = int(np.clip(self.rng.normal(14, 4), 7, 23)) if daytime else int(self.rng.integers(0, 24))
        return START + timedelta(days=int(day), hours=hour,
                                 minutes=int(self.rng.integers(0, 60)),
                                 seconds=int(self.rng.integers(0, 60)))

    @staticmethod
    def channel_for(amount):
        return "IMPS" if amount > UPI_LIMIT else "UPI_P2P"

    def tx(self, ts, src, dst, amount, channel, label=0, ring_id="", typology=""):
        if amount < 1 or src == dst:
            return
        self.txns.append(dict(ts=ts, src=src, dst=dst, amount=round(float(amount), 2),
                              channel=channel, is_laundering=label,
                              ring_id=ring_id, typology=typology))


# =====================================================================
# Normal population
# =====================================================================
def build_population(w: World, n_customers: int):
    rng = w.rng
    infra = dict(
        employers=[w.new_account("employer", "employer", w.old_date(), "corporate") for _ in range(60)],
        merchants=[w.new_account("merchant", "merchant", w.old_date(), "corporate") for _ in range(400)],
        exchanges=[w.new_account("exchange", "crypto_exchange", w.old_date(), "corporate") for _ in range(6)],
        atm=w.new_account("atm_cash", "atm", w.old_date(), "corporate"),
    )

    customers, profiles = [], {}
    for _ in range(n_customers):
        ctype = w.pick(NORMAL_TYPES)
        aid = w.new_account("customer", ctype, w.old_date(),
                            kyc="full" if rng.random() < 0.9 else "min")
        customers.append(aid)
        profiles[aid] = dict(type=ctype, pay_day=int(rng.integers(0, 5)))

    by_type = {t: [a for a in customers if profiles[a]["type"] == t] for t in NORMAL_TYPES}
    ctx = dict(customers=customers, by_type=by_type, infra=infra,
               landlords=by_type["senior"] + by_type["self_employed"])
    for aid in customers:
        fill_profile(w, aid, profiles[aid], ctx)

    # Devices: own phone; 10% changed phones (2 devices); 5% share a family phone (hard negative)
    for aid in customers:
        w.new_device([aid], w.old_date())
        if rng.random() < 0.10:
            w.new_device([aid], START - timedelta(days=int(rng.integers(30, 300))))
    for aid in rng.choice(customers, size=int(0.05 * n_customers), replace=False):
        w.new_device([aid, rng.choice(customers)], w.old_date())
    # A few households share one tablet across 3-4 accounts (hard negative for the device signal)
    for _ in range(int(0.004 * n_customers)):
        w.new_device(list(rng.choice(customers, size=int(rng.integers(3, 5)), replace=False)), w.old_date())

    return customers, profiles, ctx


def fill_profile(w: World, aid, p, ctx):
    """Give an account a life: income source, friends, landlord, spending habits."""
    rng, by_type, infra = w.rng, ctx["by_type"], ctx["infra"]
    others = rng.choice(ctx["customers"], size=int(rng.integers(3, 9)), replace=False)
    p["friends"] = [o for o in others if o != aid]
    p["spend_rate"] = {"salaried": 1.0, "student": 0.7, "self_employed": 0.8,
                       "senior": 0.4, "homemaker": 0.6}[p["type"]]
    if p["type"] == "salaried":
        p["income"] = float(np.clip(rng.lognormal(np.log(45_000), 0.5), 15_000, 300_000))
        p["employer"] = rng.choice(infra["employers"])
        p["landlord"] = rng.choice(ctx["landlords"]) if rng.random() < 0.55 else None
        p["forwarder"] = rng.random() < 0.08          # hard negative: sends salary to family fast
        p["family"] = rng.choice(by_type["senior"] or ctx["customers"])
    elif p["type"] == "student":
        p["payer"] = rng.choice(by_type["salaried"])
        p["income"] = float(rng.uniform(4_000, 15_000))
    elif p["type"] == "self_employed":
        p["trader"] = rng.random() < 0.3              # hard negative: big in, supplier out same day
    elif p["type"] == "senior":
        p["employer"] = rng.choice(infra["employers"])  # pension
        p["income"] = float(rng.uniform(15_000, 50_000))
    elif p["type"] == "homemaker":
        p["payer"] = rng.choice(by_type["salaried"])
        p["income"] = float(rng.uniform(5_000, 20_000))
    # hard negative: CSP / banking-correspondent agent - takes migrants' cash, remits it to their families
    if p["type"] == "self_employed" and rng.random() < 0.04:
        p["csp_agent"] = True
    # hard negative: chit-fund / society collector - many small payments in, bulk out to an organiser
    if p["type"] in ("salaried", "self_employed") and rng.random() < 0.02:
        p["collector"] = dict(organiser=rng.choice(ctx["customers"]),
                              members=list(rng.choice(ctx["customers"], size=int(rng.integers(15, 41)), replace=False)))
    return p


def simulate_normal(w: World, customers, profiles, ctx):
    for aid in customers:
        simulate_life(w, aid, profiles[aid], ctx)


def simulate_life(w: World, aid, p, ctx, from_day=0):
    rng, customers, infra = w.rng, ctx["customers"], ctx["infra"]
    for d in range(from_day, w.days):
        dom = d % 30
        if dom == p["pay_day"]:
            t = w.ts(d)
            if p["type"] == "salaried":
                w.tx(t, p["employer"], aid, p["income"], "NEFT")
                if p["landlord"]:
                    w.tx(t + timedelta(days=float(rng.uniform(1, 4))), aid, p["landlord"],
                         round(p["income"] * rng.uniform(0.2, 0.35), -2), "UPI_P2P")
                if p["forwarder"]:
                    amt = p["income"] * rng.uniform(0.6, 0.85)
                    w.tx(t + timedelta(hours=float(rng.uniform(1, 20))), aid, p["family"],
                         amt, w.channel_for(amt))
            elif p["type"] == "senior":
                w.tx(t, p["employer"], aid, p["income"], "NEFT")
            elif p["type"] in ("student", "homemaker"):
                w.tx(t, p["payer"], aid, round(p["income"], -2), "UPI_P2P")

        if p["type"] == "self_employed":
            for _ in range(rng.poisson(0.6)):       # small customer payments in
                w.tx(w.ts(d), rng.choice(customers), aid, round(rng.uniform(100, 1500), -1), "UPI_P2P")
            if d % 7 == p["pay_day"]:                # weekly supplier payment out
                amt = rng.uniform(10_000, 80_000)
                w.tx(w.ts(d), aid, rng.choice(infra["merchants"]), amt, w.channel_for(amt))

        if p.get("trader"):
            for _ in range(rng.poisson(0.5)):
                t, amt = w.ts(d), float(rng.uniform(20_000, 150_000))   # business client pays
                w.tx(t, rng.choice(infra["merchants"] + infra["employers"]), aid, amt, w.channel_for(amt))
                pay = round(amt * rng.uniform(0.85, 0.97), -3)
                w.tx(t + timedelta(hours=float(rng.uniform(1, 8))), aid, rng.choice(infra["merchants"]), pay, w.channel_for(pay))

        if p.get("csp_agent"):
            for _ in range(rng.poisson(3)):
                t, amt = w.ts(d), float(rng.choice([2000, 3000, 5000, 7000, 10000, 15000, 20000]))
                sender, family = rng.choice(customers, size=2, replace=False)
                w.tx(t, sender, aid, amt, "UPI_P2P")
                w.tx(t + timedelta(minutes=float(rng.uniform(10, 360))), aid, family, amt * 0.99, "IMPS")

        if p.get("collector") and rng.random() < 0.25:
            c, total, t = p["collector"], 0.0, w.ts(d)
            for m in rng.choice(c["members"], size=int(rng.integers(2, 8)), replace=False):
                amt = float(rng.choice([1000, 2000, 5000]))
                w.tx(t, m, aid, amt, "UPI_P2P")
                t += timedelta(minutes=float(rng.uniform(5, 120)))
                total += amt
            w.tx(t + timedelta(hours=float(rng.uniform(1, 10))), aid, c["organiser"], total * 0.98, w.channel_for(total))

        for _ in range(rng.poisson(0.9 * p["spend_rate"])):   # shopping
            amt = float(np.clip(rng.lognormal(np.log(350), 0.9), 20, 25_000))
            w.tx(w.ts(d), aid, rng.choice(infra["merchants"]), amt, "UPI_P2M")
        if p["friends"] and rng.random() < 0.12:              # friends / splitting bills
            w.tx(w.ts(d), aid, rng.choice(p["friends"]), round(rng.uniform(100, 3000), -1), "UPI_P2P")
        if rng.random() < 0.05:                               # cash
            w.tx(w.ts(d), aid, infra["atm"], 500 * int(rng.integers(2, 21)), "ATM")


# =====================================================================
# Mule rings
# =====================================================================
class Ring:
    def __init__(self, w: World, idx, ctx, victims, start_day):
        self.w, self.ctx, self.infra, self.victims = w, ctx, ctx["infra"], victims
        self.id = f"R{idx:03d}"
        self.typology = w.pick(TYPOLOGIES)
        self.herded = w.rng.random() < 0.6
        self.dormant = w.rng.random() < 0.3
        self.patient = w.rng.random() < 0.3   # waits 6-48 h between hops to dodge 24h rules
        self.start = start_day
        self.members = []
        self.types = {}
        self.n_victim_payments = 0
        self.total_in = 0.0

    # --- accounts ---
    def mules(self, n, role):
        rng = self.w.rng
        out = []
        for _ in range(int(n)):
            if self.dormant or rng.random() < 0.5:
                opened, kyc = self.w.old_date(), "full"
            else:
                opened, kyc = self.w.new_date(), ("min" if rng.random() < 0.6 else "full")
            ctype = self.w.pick(MULE_TYPES)
            aid = self.w.new_account("customer", ctype, opened, kyc,
                                     is_mule=1, role=role, ring_id=self.id)
            self.types[aid] = ctype
            out.append(aid)
        self.members += out
        return out

    def finish_accounts(self):
        """Devices + the account owner's ordinary life. Mules are ordinary people:
        the laundering sits on top of a normal routine. Dormant (rented/sold) accounts
        stay quiet until the ring starts, then show only light activity."""
        w, rng = self.w, self.w.rng
        for aid in self.members:
            if not self.herded or rng.random() < 0.7:     # rented accounts may lack owner phone
                w.new_device([aid], w.old_date())
        if self.herded:
            for _ in range(int(rng.integers(1, 3))):
                k = max(2, int(len(self.members) * rng.uniform(0.6, 1.0)))
                ctrl = list(rng.choice(self.members, size=min(k, len(self.members)), replace=False))
                w.new_device(ctrl, START + timedelta(days=max(0, self.start - 3)))
        for aid in self.members:
            if self.dormant:
                for d in range(self.start, w.days):
                    for _ in range(rng.poisson(0.25)):
                        amt = float(np.clip(rng.lognormal(np.log(300), 0.8), 20, 5000))
                        w.tx(w.ts(d), aid, rng.choice(self.infra["merchants"]), amt, "UPI_P2M")
            else:
                p = fill_profile(w, aid, dict(type=self.types[aid], pay_day=int(rng.integers(0, 5))), self.ctx)
                simulate_life(w, aid, p, self.ctx)

    # --- money movement ---
    def structure(self, amt):
        """Criminals like round-ish amounts just under limits."""
        r = self.w.rng.random()
        if r < 0.3:
            amt = np.floor(amt / 1000) * 1000 - self.w.rng.choice([0, 500, 1000])
        if UPI_LIMIT < amt < UPI_LIMIT * 1.2 and r < 0.5:
            amt = UPI_LIMIT - self.w.rng.choice([500, 1000, 2000])
        return max(amt, 100)

    def tx(self, ts, src, dst, amt, channel=None):
        self.w.tx(ts, src, dst, amt, channel or self.w.channel_for(amt), 1, self.id, self.typology)

    def victim_payment(self, l1):
        w, rng = self.w, self.w.rng
        victim = self.victims.pop()
        day = self.start + int(rng.integers(0, 4))
        t = w.ts(day)
        amt = float(np.clip(rng.lognormal(np.log(80_000), 0.8), 10_000, 500_000))
        self.tx(t, victim, l1, amt)
        self.n_victim_payments += 1
        self.total_in += amt
        return t, amt

    def forward(self, ts, src, amount, dsts, min_delay=3, max_delay=60):
        rng = self.w.rng
        pool = amount * (1 - rng.uniform(0.02, 0.08))     # mule keeps a commission
        shares = rng.dirichlet(np.ones(len(dsts)) * 2) * pool
        out = []
        for dst, a in zip(dsts, shares):
            a = self.structure(a)
            delay = rng.uniform(360, 2880) if self.patient else rng.uniform(min_delay, max_delay)
            t = ts + timedelta(minutes=float(delay))
            self.tx(t, src, dst, a)
            out.append((t, dst, a))
        return out

    def cashout(self, ts, src, amount):
        rng = self.w.rng
        amount *= 1 - rng.uniform(0.02, 0.06)
        method = rng.choice(["atm", "exchange", "merchant"], p=[0.45, 0.4, 0.15])
        t = ts
        if method == "atm":
            while amount >= 1000:
                chunk = min(ATM_LIMIT, 500 * int(amount // 500))
                t += timedelta(minutes=float(rng.uniform(10, 90)))
                self.tx(t, src, self.infra["atm"], chunk, "ATM")
                amount -= chunk
        elif method == "exchange":
            for part in rng.dirichlet([2, 2]) * amount if amount > 50_000 else [amount]:
                t += timedelta(minutes=float(rng.uniform(5, 120)))
                self.tx(t, src, rng.choice(self.infra["exchanges"]), self.structure(part))
        else:  # gold shop / shell merchant
            t += timedelta(minutes=float(rng.uniform(15, 180)))
            self.tx(t, src, rng.choice(self.infra["merchants"]), amount, "UPI_P2M" if amount <= UPI_LIMIT else "IMPS")

    # --- typologies ---
    def run(self):
        rng = self.w.rng
        sample = lambda pool, lo, hi: list(rng.choice(pool, size=min(len(pool), int(rng.integers(lo, hi + 1))), replace=False))

        if self.typology == "fan_in_fan_out":
            L1, L2, L3 = self.mules(rng.integers(1, 3), "L1"), self.mules(rng.integers(3, 7), "L2"), self.mules(rng.integers(2, 5), "L3")
            for _ in range(int(rng.integers(4, 13))):
                l1 = rng.choice(L1)
                t, amt = self.victim_payment(l1)
                for t2, l2, a2 in self.forward(t, l1, amt, sample(L2, 2, 4)):
                    if rng.random() < 0.6:
                        for t3, l3, a3 in self.forward(t2, l2, a2, sample(L3, 1, 2), 10, 180):
                            self.cashout(t3, l3, a3)
                    else:
                        self.cashout(t2, l2, a2)

        elif self.typology == "chain":
            n = int(rng.integers(4, 7))
            chain = self.mules(1, "L1") + self.mules(1, "L2") + self.mules(n - 2, "L3")
            for _ in range(int(rng.integers(2, 7))):
                t, amt = self.victim_payment(chain[0])
                for a, b in zip(chain, chain[1:]):
                    t, _, amt = self.forward(t, a, amt, [b], 5, 40)[0]
                self.cashout(t, chain[-1], amt)

        elif self.typology == "scatter_gather":
            L1, L2, agg = self.mules(1, "L1"), self.mules(rng.integers(5, 11), "L2"), self.mules(1, "L3")
            for _ in range(int(rng.integers(3, 9))):
                t, amt = self.victim_payment(L1[0])
                for t2, l2, a2 in self.forward(t, L1[0], amt, sample(L2, 3, len(L2))):
                    t3, _, a3 = self.forward(t2, l2, a2, agg, 30, 240)[0]
                    self.cashout(t3, agg[0], a3)

        else:  # cycle: money loops through the ring to look like business turnover
            ring = self.mules(1, "L1") + self.mules(rng.integers(2, 5), "L2")
            for _ in range(int(rng.integers(2, 5))):
                t, amt = self.victim_payment(ring[0])
                for _ in range(int(rng.integers(1, 4))):
                    for a, b in zip(ring, ring[1:] + ring[:1]):
                        t, _, amt = self.forward(t, a, amt, [b], 10, 120)[0]
                self.cashout(t, ring[0], amt)

        self.finish_accounts()
        self.w.rings.append(dict(ring_id=self.id, typology=self.typology, herded=int(self.herded),
                                 dormant=int(self.dormant), patient=int(self.patient), n_accounts=len(self.members),
                                 victim_payments=self.n_victim_payments,
                                 total_in=round(self.total_in, 2)))


# =====================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--customers", type=int, default=6000)
    ap.add_argument("--rings", type=int, default=30)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "data", "raw"))
    args = ap.parse_args()
    if args.days < 14:
        raise SystemExit("--days must be at least 14 so rings can complete")

    w = World(args.seed, args.days)
    customers, profiles, ctx = build_population(w, args.customers)
    simulate_normal(w, customers, profiles, ctx)

    victim_pool = [a for a in customers if profiles[a]["type"] in ("salaried", "senior", "self_employed")]
    w.rng.shuffle(victim_pool)
    for i in range(args.rings):
        Ring(w, i, ctx, victim_pool, start_day=int(w.rng.integers(3, args.days - 8))).run()

    os.makedirs(args.out, exist_ok=True)
    tx = pd.DataFrame(w.txns).sort_values("ts").reset_index(drop=True)
    tx.insert(0, "txn_id", [f"T{i:08d}" for i in range(len(tx))])
    tx["ts"] = tx["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    pd.DataFrame(w.accounts).to_csv(os.path.join(args.out, "accounts.csv"), index=False)
    pd.DataFrame(w.devices).to_csv(os.path.join(args.out, "devices.csv"), index=False)
    pd.DataFrame(w.rings).to_csv(os.path.join(args.out, "rings.csv"), index=False)
    tx.to_csv(os.path.join(args.out, "transactions.csv"), index=False)

    acc = pd.DataFrame(w.accounts)
    cust = acc[acc.kind == "customer"]
    print(f"accounts: {len(acc):,} ({len(cust):,} customers, {int(cust.is_mule.sum())} mules = "
          f"{cust.is_mule.mean():.1%})")
    print(f"devices links: {len(w.devices):,} | rings: {len(w.rings)} | transactions: {len(tx):,} "
          f"({int(tx.is_laundering.sum()):,} laundering)")
    print(f"written to {os.path.abspath(args.out)}")


if __name__ == "__main__":
    main()
