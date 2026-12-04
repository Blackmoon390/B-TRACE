"""analytics.py - financial analytics over confirmed Ganache transactions."""
from collections import defaultdict
from decimal import Decimal

from blockchain import PROV_ONCHAIN, banner, fmt_eth, section
from transaction_tracker import value_transfers


def compute_analytics(txs):
    transfers = value_transfers(txs)
    total = sum((t["value"] for t in transfers), Decimal(0))
    per = defaultdict(lambda: {"in": Decimal(0), "out": Decimal(0), "in_n": 0, "out_n": 0})
    for t in transfers:
        per[t["from"]]["out"] += t["value"]
        per[t["from"]]["out_n"] += 1
        per[t["to"]]["in"] += t["value"]
        per[t["to"]]["in_n"] += 1
    return {
        "total_transactions": len(txs),
        "failed_transactions": len([t for t in txs if t["status"] != 1]),
        "transfer_count": len(transfers),
        "total_eth": total,
        "average": (total / len(transfers)) if transfers else Decimal(0),
        "largest": max(transfers, key=lambda t: t["value"]) if transfers else None,
        "total_fees": sum((t["fee"] for t in txs), Decimal(0)),
        "per_wallet": dict(per),
    }


def analytics_menu(conn, txs):
    banner("FINANCIAL ANALYTICS   [%s]" % PROV_ONCHAIN)
    a = compute_analytics(txs)
    print("  Total transactions on-chain   : %d (%d failed/reverted)" % (a["total_transactions"], a["failed_transactions"]))
    print("  Successful ETH transfers      : %d" % a["transfer_count"])
    if not a["transfer_count"]:
        print("\n  No ETH transfers yet. Use [3] Transfer ETH first.")
        return
    print("  Total ETH transferred         : %s ETH" % fmt_eth(a["total_eth"]))
    print("  Average transaction value     : %s ETH" % fmt_eth(a["average"]))
    print("  Total gas fees paid           : %s ETH" % fmt_eth(a["total_fees"], 8))
    big = a["largest"]
    print("\n  Largest transaction           : %s ETH" % fmt_eth(big["value"]))
    print("      tx   %s" % big["hash"])
    print("      from %s" % conn.full(big["from"]))
    print("      to   %s" % conn.full(big["to"]))
    print("      block %d, %s" % (big["block"], big["time"]))

    per = a["per_wallet"]

    def rank(title, key, money=True):
        section(title)
        ordered = sorted(per.items(), key=lambda kv: -kv[1][key])
        for pos, (addr, d) in enumerate(ordered, 1):
            val = fmt_eth(d[key]) + " ETH" if money else str(d[key])
            print("  %2d. %-8s %s   %s" % (pos, conn.label(addr), addr, val))

    section("Incoming / outgoing values per wallet")
    for addr, d in sorted(per.items(), key=lambda kv: -(kv[1]["in"] + kv[1]["out"])):
        print("  %-8s IN  %14s ETH (%d tx)   OUT %14s ETH (%d tx)" %
              (conn.label(addr), fmt_eth(d["in"]), d["in_n"], fmt_eth(d["out"]), d["out_n"]))
    section("Most active wallet ranking (transactions in + out)")
    ordered = sorted(per.items(), key=lambda kv: -(kv[1]["in_n"] + kv[1]["out_n"]))
    for pos, (addr, d) in enumerate(ordered, 1):
        print("  %2d. %-8s %s   %d tx" % (pos, conn.label(addr), addr, d["in_n"] + d["out_n"]))
    rank("Ranking by total ETH sent", "out")
    rank("Ranking by total ETH received", "in")
