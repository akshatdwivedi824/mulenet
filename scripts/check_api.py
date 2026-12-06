"""
MuleNet - checks every API endpoint without starting a server.

    python scripts/check_api.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402

c = TestClient(app)
results = []


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


print("=== API CHECKS ===")
r = c.get("/api/health")
check("GET /api/health", r.status_code == 200, r.json())

s = c.get("/api/summary").json()
check("GET /api/summary", s["alerts"] > 0, f"{s['alerts']} alerts, {s['rings']} rings, Rs {s['money_at_risk']:,.0f} at risk")

al = c.get("/api/alerts?limit=20").json()
top = al["items"][0]
check("GET /api/alerts returns ranked items", al["total"] > 0 and top["rank"] == 1,
      f"top: {top['account_id']} score {top['score']:.2f} - {top['top_reason']}")

acc = c.get(f"/api/accounts/{top['account_id']}").json()
check("GET /api/accounts/{id} has reasons, features, transactions",
      len(acc["reasons"]) > 0 and len(acc["features"]) == 25 and len(acc["transactions"]) > 0)
check("labels hidden unless ?reveal=true", "ground_truth" not in acc and
      "ground_truth" in c.get(f"/api/accounts/{top['account_id']}?reveal=true").json())

g = c.get(f"/api/accounts/{top['account_id']}/graph?hops=2").json()
check("GET /api/accounts/{id}/graph", len(g["nodes"]) > 1 and len(g["edges"]) > 0,
      f"{len(g['nodes'])} nodes, {len(g['edges'])} edges")

rings = c.get("/api/rings").json()
rd = c.get(f"/api/rings/{rings[0]['ring_id']}").json()
check("GET /api/rings and /api/rings/{id}", len(rings) > 0 and len(rd["nodes"]) >= 3,
      f"{rings[0]['ring_id']}: {rd['size']} accounts, pattern {rd['pattern']}, Rs {rd['money_moved']:,.0f} moved")

case = c.get(f"/api/cases/{top['account_id']}").json()
check("GET /api/cases/{id}", len(case["transactions"]) > 0 and case["narrative"],
      f"{case['totals']['count']} suspicious txns")

check("GET /api/metrics", "pr_auc" in c.get("/api/metrics").json()["model"])
check("unknown account -> 404", c.get("/api/accounts/NOPE").status_code == 404)

d = c.post(f"/api/alerts/{top['account_id']}/decision", json={"status": "escalated", "note": "check test"})
check("POST decision", d.status_code == 200 and d.json()["status"] == "escalated")
c.post(f"/api/alerts/{top['account_id']}/decision", json={"status": "open"})   # reset

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
