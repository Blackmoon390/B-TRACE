"""wallet_explorer.py - per-account balances and transaction totals."""
from decimal import Decimal

from blockchain import PROV_ONCHAIN, banner, fmt_eth, wei_to_eth


def wallet_stats(conn, txs):
    w3 = conn.require()
    rows = []
    for i, addr in enumerate(conn.accounts()):
        ok = [t for t in txs if t["status"] == 1]
        incoming = [t for t in ok if t["to"] == addr]
        outgoing = [t for t in ok if t["from"] == addr]
        rows.append({
            "index": i,
            "label": "Acct#%d" % i,
            "address": addr,
            "balance": wei_to_eth(w3.eth.get_balance(addr)),
            "in_count": len(incoming),
            "out_count": len(outgoing),
            "received": sum((t["value"] for t in incoming), Decimal(0)),
            "sent": sum((t["value"] for t in outgoing), Decimal(0)),
            "fees_paid": sum((t["fee"] for t in txs if t["from"] == addr), Decimal(0)),
        })
    return rows


def wallet_explorer_menu(conn, txs):
    banner("WALLET EXPLORER   [%s]" % PROV_ONCHAIN)
    print("  Counts/values use confirmed, successful transactions. Labels (Acct#N) are Ganache")
    print("  account indexes only; they do not identify who controls a wallet.\n")
    for r in wallet_stats(conn, txs):
        print("  %s  %s" % (r["label"], r["address"]))
        print("      Balance           : %s ETH" % fmt_eth(r["balance"]))
        print("      Incoming txs      : %-5d  Total received : %s ETH" % (r["in_count"], fmt_eth(r["received"])))
        print("      Outgoing txs      : %-5d  Total sent     : %s ETH" % (r["out_count"], fmt_eth(r["sent"])))
        print("      Gas fees paid     : %s ETH" % fmt_eth(r["fees_paid"], 8))
        print()
