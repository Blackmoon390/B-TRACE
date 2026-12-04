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


def _write_transactions_csv(out_dir, txs):
    """Write confirmed transaction ledger CSV and return its path."""
    tx_path = os.path.join(out_dir, "transactions.csv")
    with open(tx_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "tx_hash", "block_number", "timestamp_utc", "sender", "receiver",
            "value_eth", "value_wei", "gas_used", "gas_price_wei", "fee_eth",
            "status", "confirmations", "type", "provenance",
        ])
        for t in txs:
            w.writerow([
                t["hash"], t["block"], fmt_time(t["timestamp"]), t["from"], t["to"] or "",
                t["value"], t["value_wei"], t["gas_used"], t["gas_price_wei"], t["fee"],
                "success" if t["status"] == 1 else "failed", t["confirmations"],
                "contract_creation" if t["contract_creation"] else "transfer", t["provenance"],
            ])
    return tx_path


def _write_wallet_csv(out_dir, stats, gm):
    """Write per-wallet balance and flow summary CSV and return its path."""
    wa_path = os.path.join(out_dir, "wallet_analysis.csv")
    with open(wa_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "label", "address", "balance_eth", "incoming_txs", "outgoing_txs",
            "received_eth", "sent_eth", "net_flow_eth", "gas_fees_paid_eth",
            "connected_wallets", "provenance",
        ])
        for r in stats:
            w.writerow([
                r["label"], r["address"], r["balance"], r["in_count"], r["out_count"],
                r["received"], r["sent"], r["received"] - r["sent"], r["fees_paid"],
                gm["wallets"][r["address"]]["connected"], PROV_ONCHAIN,
            ])
    return wa_path


def _write_json_snapshot(out_dir, now, st, txs):
    """Write machine-readable investigation JSON snapshot and return its path."""
    js_path = os.path.join(out_dir, "investigation_data.json")
    with open(js_path, "w", encoding="utf-8") as f:
        json.dump({
            "generated": now,
            "rpc": st["url"],
            "chain_id": st["chain_id"],
            "latest_block": st["latest_block"],
            "transactions": [
                {k: (str(v) if k in ("value", "fee") else v) for k, v in t.items()}
                for t in txs
            ],
        }, f, indent=2)
    return js_path


def _build_text_report(conn, now, st, stats, ana, g, gm, txs):
    """Build lines for the human-readable 7-section investigation report."""
    lines = []
    bar = "=" * 100
    lines += [
        bar, "TRANSACTION ARCHAEOLOGY - INVESTIGATION REPORT", bar,
        "Generated : %s" % now,
        "Source    : live Ganache node at %s (no mock data)" % st["url"],
        "Chain ID  : %s | Network ID: %s | Latest block: %s" % (st["chain_id"], st["network_id"], st["latest_block"]),
        "Client    : %s" % st["client"], "",
        "1. PROVENANCE CLASSIFICATION", "-" * 100,
        "  %-18s Transaction exists in a confirmed Ganache block." % PROV_ONCHAIN,
        "  %-18s Confirmed by an independent external trusted source (none used in this report)." % PROV_SOURCE,
        "  %-18s Relationships inferred from transaction patterns (graph paths, hop chaining)." % PROV_INFERRED,
        "  All transactions below are %s. No wallet ownership, identity or payment purpose is" % PROV_ONCHAIN,
        "  verified or assumed. Acct#N labels are Ganache account indexes only.", "",
        "2. FINANCIAL SUMMARY [%s]" % PROV_ONCHAIN, "-" * 100,
        "  Total transactions        : %d (%d failed)" % (ana["total_transactions"], ana["failed_transactions"]),
        "  Successful ETH transfers  : %d" % ana["transfer_count"],
        "  Total ETH transferred     : %s ETH" % fmt_eth(ana["total_eth"]),
        "  Average transfer value    : %s ETH" % fmt_eth(ana["average"]),
        "  Total gas fees            : %s ETH" % fmt_eth(ana["total_fees"], 8),
    ]
    if ana["largest"]:
        b = ana["largest"]
        lines += [
            "  Largest transaction       : %s ETH" % fmt_eth(b["value"]),
            "      tx   %s" % b["hash"],
            "      from %s" % b["from"],
            "      to   %s" % b["to"],
        ]
    lines += ["", "3. WALLET SUMMARY [%s]" % PROV_ONCHAIN, "-" * 100]
    for r in stats:
        lines += [
            "  %s %s" % (r["label"], r["address"]),
            "      Balance %s ETH | In %d tx (%s ETH) | Out %d tx (%s ETH)" % (
                fmt_eth(r["balance"]), r["in_count"], fmt_eth(r["received"]), r["out_count"], fmt_eth(r["sent"])
            ),
        ]
    lines += ["", "4. FINANCIAL FLOW SUMMARY (wallet -> wallet) [%s]" % PROV_ONCHAIN, "-" * 100]
    if not g.number_of_edges():
        lines.append("  No ETH transfers recorded.")
    for u, v, d in sorted(g.edges(data=True), key=lambda e: -e[2]["weight"]):
        lines.append("  %s -> %s : %s ETH in %d tx" % (conn.label(u), conn.label(v), fmt_eth(d["weight"]), d["tx_count"]))
        for h in d["tx_hashes"]:
            lines.append("      tx %s" % h)
    lines += ["", "5. GRAPH METRICS [%s]" % PROV_INFERRED, "-" * 100]
    if gm["most_active"]:
        lines += [
            "  Most active wallet     : %s (%d tx)" % (conn.full(gm["most_active"]), gm["wallets"][gm["most_active"]]["activity"]),
            "  Highest incoming value : %s (%s ETH)" % (conn.full(gm["top_incoming"]), fmt_eth(gm["wallets"][gm["top_incoming"]]["incoming"])),
            "  Highest outgoing value : %s (%s ETH)" % (conn.full(gm["top_outgoing"]), fmt_eth(gm["wallets"][gm["top_outgoing"]]["outgoing"])),
        ]
        if gm["path"]:
            lines.append(
                "  Largest path           : " + " -> ".join(conn.label(n) for n in gm["path"]) +
                "  (%s ETH total)" % fmt_eth(gm["path_total"])
            )
    else:
        lines.append("  No graph edges.")
    lines += ["", "6. MULTI-HOP FUND FLOW CHAINS (time-ordered; each hop %s, chaining %s)" % (PROV_ONCHAIN, PROV_INFERRED), "-" * 100]
    chains = top_chains(txs)
    if not chains:
        lines.append("  No multi-hop chains found.")
    for i, chain in enumerate(chains, 1):
        lines += ["  Chain %d (%d hops)" % (i, len(chain)), "    %s" % chain[0]["from"]]
        for t in chain:
            lines += [
                "      | %s ETH  tx %s (block %d)" % (fmt_eth(t["value"]), t["hash"], t["block"]),
                "      v", "    %s" % t["to"],
            ]
    lines += ["", "7. TRANSACTION LEDGER [%s]" % PROV_ONCHAIN, "-" * 100]
    for i, t in enumerate(txs, 1):
        lines += [
            "  #%d %s" % (i, t["hash"]),
            "      %s -> %s | %s ETH | gas %d | block %d | %s | %s" % (
                t["from"], t["to"], fmt_eth(t["value"]), t["gas_used"], t["block"], t["time"],
                "success" if t["status"] == 1 else "FAILED",
            ),
        ]
    lines += ["", "Limitations: ETH is fungible; chained flows are inferences. Ganache is a local test chain.", bar]
    return "\n".join(lines) + "\n"


def generate_report(conn, txs, out_dir=OUTPUT_DIR):
    """Generate CSV, JSON, plain-text, and optional PNG investigation outputs."""
    os.makedirs(out_dir, exist_ok=True)
    st = conn.get_status()
    stats = wallet_stats(conn, txs)
    ana = compute_analytics(txs)
    g = build_graph(txs, conn.accounts())
    gm = graph_metrics(g)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    tx_path = _write_transactions_csv(out_dir, txs)
    wa_path = _write_wallet_csv(out_dir, stats, gm)
    js_path = _write_json_snapshot(out_dir, now, st, txs)
    rp_path = os.path.join(out_dir, "investigation_report.txt")
    with open(rp_path, "w", encoding="utf-8") as f:
        f.write(_build_text_report(conn, now, st, stats, ana, g, gm, txs))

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
