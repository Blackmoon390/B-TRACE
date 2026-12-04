"""report_generator.py - writes transactions.csv, wallet_analysis.csv, investigation_report.txt
(plus investigation_data.json) from live Ganache data."""
import csv
import json
import os
from datetime import datetime, timezone

from analytics import compute_analytics
from blockchain import (PROV_INFERRED, PROV_ONCHAIN, PROV_SOURCE, banner, fmt_eth, fmt_time)
from fund_flow import top_chains
from graph_analysis import build_graph, export_png, graph_metrics
from wallet_explorer import wallet_stats

OUTPUT_DIR = "reports"


def generate_report(conn, txs, out_dir=OUTPUT_DIR):
    os.makedirs(out_dir, exist_ok=True)
    st = conn.get_status()
    stats = wallet_stats(conn, txs)
    ana = compute_analytics(txs)
    g = build_graph(txs, conn.accounts())
    gm = graph_metrics(g)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # ---- transactions.csv
    tx_path = os.path.join(out_dir, "transactions.csv")
    with open(tx_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tx_hash", "block_number", "timestamp_utc", "sender", "receiver", "value_eth", "value_wei",
                    "gas_used", "gas_price_wei", "fee_eth", "status", "confirmations", "type", "provenance"])
        for t in txs:
            w.writerow([t["hash"], t["block"], fmt_time(t["timestamp"]), t["from"], t["to"] or "",
                        t["value"], t["value_wei"], t["gas_used"], t["gas_price_wei"], t["fee"],
                        "success" if t["status"] == 1 else "failed", t["confirmations"],
                        "contract_creation" if t["contract_creation"] else "transfer", t["provenance"]])

    # ---- wallet_analysis.csv
    wa_path = os.path.join(out_dir, "wallet_analysis.csv")
    with open(wa_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["label", "address", "balance_eth", "incoming_txs", "outgoing_txs", "received_eth",
                    "sent_eth", "net_flow_eth", "gas_fees_paid_eth", "connected_wallets", "provenance"])
        for r in stats:
            w.writerow([r["label"], r["address"], r["balance"], r["in_count"], r["out_count"], r["received"],
                        r["sent"], r["received"] - r["sent"], r["fees_paid"],
                        gm["wallets"][r["address"]]["connected"], PROV_ONCHAIN])

    # ---- investigation_data.json
    js_path = os.path.join(out_dir, "investigation_data.json")
    with open(js_path, "w", encoding="utf-8") as f:
        json.dump({
            "generated": now, "rpc": st["url"], "chain_id": st["chain_id"], "latest_block": st["latest_block"],
            "transactions": [{k: (str(v) if k in ("value", "fee") else v) for k, v in t.items()} for t in txs],
        }, f, indent=2)

    # ---- investigation_report.txt
    L = []
    bar = "=" * 100
    L += [bar, "TRANSACTION ARCHAEOLOGY - INVESTIGATION REPORT", bar, "Generated : %s" % now,
          "Source    : live Ganache node at %s (no mock data)" % st["url"],
          "Chain ID  : %s | Network ID: %s | Latest block: %s" % (st["chain_id"], st["network_id"], st["latest_block"]),
          "Client    : %s" % st["client"], "",
          "1. PROVENANCE CLASSIFICATION", "-" * 100,
          "  %-18s Transaction exists in a confirmed Ganache block." % PROV_ONCHAIN,
          "  %-18s Confirmed by an independent external trusted source (none used in this report)." % PROV_SOURCE,
          "  %-18s Relationships inferred from transaction patterns (graph paths, hop chaining)." % PROV_INFERRED,
          "  All transactions below are %s. No wallet ownership, identity or payment purpose is" % PROV_ONCHAIN,
          "  verified or assumed. Acct#N labels are Ganache account indexes only.", ""]
    L += ["2. FINANCIAL SUMMARY [%s]" % PROV_ONCHAIN, "-" * 100,
          "  Total transactions        : %d (%d failed)" % (ana["total_transactions"], ana["failed_transactions"]),
          "  Successful ETH transfers  : %d" % ana["transfer_count"],
          "  Total ETH transferred     : %s ETH" % fmt_eth(ana["total_eth"]),
          "  Average transfer value    : %s ETH" % fmt_eth(ana["average"]),
          "  Total gas fees            : %s ETH" % fmt_eth(ana["total_fees"], 8)]
    if ana["largest"]:
        b = ana["largest"]
        L += ["  Largest transaction       : %s ETH" % fmt_eth(b["value"]), "      tx   %s" % b["hash"],
              "      from %s" % b["from"], "      to   %s" % b["to"]]
    L.append("")
    L += ["3. WALLET SUMMARY [%s]" % PROV_ONCHAIN, "-" * 100]
    for r in stats:
        L += ["  %s %s" % (r["label"], r["address"]),
              "      Balance %s ETH | In %d tx (%s ETH) | Out %d tx (%s ETH)" %
              (fmt_eth(r["balance"]), r["in_count"], fmt_eth(r["received"]), r["out_count"], fmt_eth(r["sent"]))]
    L.append("")
    L += ["4. FINANCIAL FLOW SUMMARY (wallet -> wallet) [%s]" % PROV_ONCHAIN, "-" * 100]
    if not g.number_of_edges():
        L.append("  No ETH transfers recorded.")
    for u, v, d in sorted(g.edges(data=True), key=lambda e: -e[2]["weight"]):
        L.append("  %s -> %s : %s ETH in %d tx" % (conn.label(u), conn.label(v), fmt_eth(d["weight"]), d["tx_count"]))
        for h in d["tx_hashes"]:
            L.append("      tx %s" % h)
    L.append("")
    L += ["5. GRAPH METRICS [%s]" % PROV_INFERRED, "-" * 100]
    if gm["most_active"]:
        L += ["  Most active wallet     : %s (%d tx)" % (conn.full(gm["most_active"]), gm["wallets"][gm["most_active"]]["activity"]),
              "  Highest incoming value : %s (%s ETH)" % (conn.full(gm["top_incoming"]), fmt_eth(gm["wallets"][gm["top_incoming"]]["incoming"])),
              "  Highest outgoing value : %s (%s ETH)" % (conn.full(gm["top_outgoing"]), fmt_eth(gm["wallets"][gm["top_outgoing"]]["outgoing"]))]
        if gm["path"]:
            L.append("  Largest path           : " + " -> ".join(conn.label(n) for n in gm["path"]) +
                     "  (%s ETH total)" % fmt_eth(gm["path_total"]))
    else:
        L.append("  No graph edges.")
    L.append("")
    L += ["6. MULTI-HOP FUND FLOW CHAINS (time-ordered; each hop %s, chaining %s)" % (PROV_ONCHAIN, PROV_INFERRED), "-" * 100]
    chains = top_chains(txs)
    if not chains:
        L.append("  No multi-hop chains found.")
    for i, chain in enumerate(chains, 1):
        L.append("  Chain %d (%d hops)" % (i, len(chain)))
        L.append("    %s" % chain[0]["from"])
        for t in chain:
            L += ["      | %s ETH  tx %s (block %d)" % (fmt_eth(t["value"]), t["hash"], t["block"]),
                  "      v", "    %s" % t["to"]]
    L.append("")
    L += ["7. TRANSACTION LEDGER [%s]" % PROV_ONCHAIN, "-" * 100]
    for i, t in enumerate(txs, 1):
        L += ["  #%d %s" % (i, t["hash"]),
              "      %s -> %s | %s ETH | gas %d | block %d | %s | %s" %
              (t["from"], t["to"], fmt_eth(t["value"]), t["gas_used"], t["block"], t["time"],
               "success" if t["status"] == 1 else "FAILED")]
    L += ["", "Limitations: ETH is fungible; chained flows are inferences. Ganache is a local test chain.", bar]
    rp_path = os.path.join(out_dir, "investigation_report.txt")
    with open(rp_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    files = [tx_path, wa_path, rp_path, js_path]
    try:
        png = export_png(conn, g, os.path.join(out_dir, "wallet_graph.png"))
        if png:
            files.append(png)
    except ImportError:
        pass  # matplotlib optional for the report
    return files


def report_menu(conn, txs):
    banner("GENERATE INVESTIGATION REPORT")
    for p in generate_report(conn, txs):
        print("  Written: %s" % os.path.abspath(p))
