"""graph_analysis.py - directed wallet graph built with NetworkX.

Nodes = wallets, directed edges = transfers (sender -> receiver),
edge weight = total ETH transferred on that edge (parallel transfers are summed).
Graph structure is derived from on-chain data; metrics derived from it are INFERRED
relationships, not statements about wallet ownership or purpose.
"""
import os
from decimal import Decimal

import networkx as nx

from blockchain import PROV_INFERRED, PROV_ONCHAIN, banner, fmt_eth, section
from transaction_tracker import value_transfers


def build_graph(txs, accounts=None):
    g = nx.DiGraph()
    if accounts:
        g.add_nodes_from(accounts)
    for t in value_transfers(txs):
        u, v = t["from"], t["to"]
        if g.has_edge(u, v):
            d = g[u][v]
            d["weight"] += t["value"]
            d["tx_count"] += 1
            d["tx_hashes"].append(t["hash"])
        else:
            g.add_edge(u, v, weight=t["value"], tx_count=1, tx_hashes=[t["hash"]])
    return g


def largest_path(g):
    """Simple path with the greatest total ETH weight (ignores timing -> INFERRED)."""
    active = [n for n in g.nodes if g.degree(n) > 0]
    cutoff = 6 if g.number_of_edges() <= 60 else 3
    best_total, best_path = Decimal(0), []
    for s in active:
        for t in active:
            if s == t:
                continue
            for p in nx.all_simple_paths(g, s, t, cutoff=cutoff):
                total = sum((g[a][b]["weight"] for a, b in zip(p, p[1:])), Decimal(0))
                if total > best_total:
                    best_total, best_path = total, p
    return best_path, best_total


def graph_metrics(g):
    wallets = {}
    for n in g.nodes:
        inc = sum((d["weight"] for _, _, d in g.in_edges(n, data=True)), Decimal(0))
        out = sum((d["weight"] for _, _, d in g.out_edges(n, data=True)), Decimal(0))
        activity = sum(d["tx_count"] for _, _, d in g.in_edges(n, data=True)) + \
            sum(d["tx_count"] for _, _, d in g.out_edges(n, data=True))
        wallets[n] = {
            "incoming": inc, "outgoing": out, "activity": activity,
            "connected": len(set(g.predecessors(n)) | set(g.successors(n))),
        }
    active = {n: w for n, w in wallets.items() if w["activity"] > 0}
    pick = lambda key: max(active, key=lambda n: active[n][key]) if active else None
    path, total = largest_path(g)
    return {
        "wallets": wallets,
        "most_active": pick("activity"),
        "top_incoming": pick("incoming"),
        "top_outgoing": pick("outgoing"),
        "path": path, "path_total": total,
        "node_count": g.number_of_nodes(), "edge_count": g.number_of_edges(),
        "connected_nodes": len(active),
    }


def render_text_graph(conn, g):
    section("Text network graph (wallet --[total ETH | tx count]--> wallet)")
    senders = [n for n in g.nodes if g.out_degree(n) > 0]
    if not senders:
        print("  (no edges)")
    for n in senders:
        print("  %s (%s)" % (conn.label(n), n))
        for _, v, d in sorted(g.out_edges(n, data=True), key=lambda e: -e[2]["weight"]):
            print("      +--[%s ETH | %d tx]--> %s (%s)" % (fmt_eth(d["weight"]), d["tx_count"], conn.label(v), v))
    idle = [n for n in g.nodes if g.degree(n) == 0]
    if idle:
        print("\n  No transfers: " + ", ".join(conn.label(n) for n in idle))

    nodes = [n for n in g.nodes if g.degree(n) > 0]
    if 0 < len(nodes) <= 10:
        print("\n  Adjacency matrix (row sends to column, ETH):")
        names = [conn.label(n) for n in nodes]
        print("  " + " " * 9 + "".join("%-10s" % nm[:9] for nm in names))
        for u, nm in zip(nodes, names):
            cells = ""
            for v in nodes:
                cells += "%-10s" % (fmt_eth(g[u][v]["weight"], 3) if g.has_edge(u, v) else ".")
            print("  %-9s%s" % (nm[:8], cells))


def export_png(conn, g, path):
    """Save the wallet graph as a PNG image file (no window is opened)."""
    import matplotlib
    matplotlib.use("Agg")  # file output only, never opens a GUI window
    import matplotlib.pyplot as plt

    h = g.subgraph([n for n in g.nodes if g.degree(n) > 0]).copy()
    if h.number_of_edges() == 0:
        return None
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    pos = nx.circular_layout(h)
    labels = {n: conn.label(n) for n in h.nodes}
    weights = [float(d["weight"]) for _, _, d in h.edges(data=True)]
    top = max(weights) or 1.0
    widths = [1.0 + 5.0 * w / top for w in weights]
    edge_labels = {(u, v): "%s ETH" % fmt_eth(d["weight"], 4).rstrip("0").rstrip(".")
                   for u, v, d in h.edges(data=True)}

    fig, ax = plt.subplots(figsize=(11, 8))
    nx.draw_networkx_nodes(h, pos, ax=ax, node_size=2200, node_color="#cfe8ff", edgecolors="#1f4e79")
    nx.draw_networkx_labels(h, pos, labels=labels, ax=ax, font_size=9)
    nx.draw_networkx_edges(h, pos, ax=ax, width=widths, arrows=True, arrowstyle="-|>", arrowsize=18,
                           node_size=2200, edge_color="#555555")
    nx.draw_networkx_edge_labels(h, pos, edge_labels=edge_labels, ax=ax, font_size=8, label_pos=0.3)
    ax.set_title("Wallet relationship graph (arrow = sender -> receiver, label = total ETH)\n"
                 "Edges: ON-CHAIN VERIFIED transfers | Layout/analysis: INFERRED. Acct#N = Ganache index, not identity.",
                 fontsize=9)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def graph_menu(conn, txs):
    banner("WALLET RELATIONSHIP ANALYSIS")
    g = build_graph(txs, conn.accounts())
    m = graph_metrics(g)
    w = m["wallets"]
    print("  Graph: %d wallet nodes, %d directed edges  [structure: %s]" %
          (m["node_count"], m["edge_count"], PROV_ONCHAIN))
    if not m["most_active"]:
        print("\n  No ETH transfers on-chain yet. Use [3] Transfer ETH first.")
        return
    section("Metrics  [%s - derived from transaction patterns]" % PROV_INFERRED)
    a, i, o = m["most_active"], m["top_incoming"], m["top_outgoing"]
    print("  Most active wallet    : %s  (%d transactions in+out)" % (conn.full(a), w[a]["activity"]))
    print("  Highest incoming value: %s  (%s ETH)" % (conn.full(i), fmt_eth(w[i]["incoming"])))
    print("  Highest outgoing value: %s  (%s ETH)" % (conn.full(o), fmt_eth(w[o]["outgoing"])))
    print("  Wallets with activity : %d" % m["connected_nodes"])
    print("\n  Connected wallets per wallet:")
    for n in g.nodes:
        if w[n]["connected"]:
            print("    %-8s -> %d connected" % (conn.label(n), w[n]["connected"]))
    if m["path"]:
        print("\n  Largest transaction path (greatest total ETH along a simple path, timing ignored):")
        print("    " + "  -->  ".join(conn.label(n) for n in m["path"]))
        print("    Total ETH along path: %s" % fmt_eth(m["path_total"]))
        for a_, b_ in zip(m["path"], m["path"][1:]):
            d = g[a_][b_]
            print("      %s -> %s : %s ETH" % (conn.label(a_), conn.label(b_), fmt_eth(d["weight"])))
            for h in d["tx_hashes"]:
                print("          tx %s" % h)
    render_text_graph(conn, g)
    if input("\n  Save graph as PNG image to reports/wallet_graph.png? (y/n): ").strip().lower() == "y":
        try:
            out = export_png(conn, g, os.path.join("reports", "wallet_graph.png"))
            print("  Saved: %s" % os.path.abspath(out))
        except ImportError:
            print("  matplotlib is not installed. Run: pip install -r requirements.txt")
