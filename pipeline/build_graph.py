"""
MuleNet - build the transaction graph.

    python pipeline/build_graph.py

Nodes  = accounts (customers + employers, merchants, exchanges, ATM)
Edges  = src -> dst, aggregated over all payments between the pair:
         total amount, count, first/last time.
Outputs (data/processed/):
    edges.csv   aggregated edge list (used by features and by the UI's money-flow graph)
    graph.pkl   networkx DiGraph with node + edge attributes
"""
import os
import pickle

import networkx as nx

from common import PROCESSED, load_raw


def main():
    acc, dev, tx = load_raw()
    os.makedirs(PROCESSED, exist_ok=True)

    edges = (tx.groupby(["src", "dst"])
               .agg(amount=("amount", "sum"), count=("amount", "size"),
                    first_t=("t", "min"), last_t=("t", "max"),
                    laundering=("is_laundering", "max"))
               .reset_index())
    edges.to_csv(os.path.join(PROCESSED, "edges.csv"), index=False)

    G = nx.DiGraph()
    for r in acc.itertuples(index=False):
        G.add_node(r.account_id, kind=r.kind, customer_type=r.customer_type)
    G.add_edges_from((r.src, r.dst, {"amount": r.amount, "count": int(r.count),
                                     "first_t": int(r.first_t), "last_t": int(r.last_t)})
                     for r in edges.itertuples(index=False))
    with open(os.path.join(PROCESSED, "graph.pkl"), "wb") as f:
        pickle.dump(G, f)

    cust = acc[acc.kind == "customer"].account_id
    Gc = G.subgraph(cust)
    print(f"graph: {G.number_of_nodes():,} nodes, {G.number_of_edges():,} edges "
          f"(customer-to-customer: {Gc.number_of_edges():,})")
    print(f"written to {PROCESSED}")


if __name__ == "__main__":
    main()
