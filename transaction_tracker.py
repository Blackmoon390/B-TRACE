"""transaction_tracker.py - read real blocks/transactions, search, and send ETH."""
from decimal import Decimal, InvalidOperation

from blockchain import (PROV_ONCHAIN, WEI_PER_ETH, banner, describe_rpc_error, fmt_eth, fmt_time,
                        pause, section, to_hex, wei_to_eth)

PAGE_SIZE = 10


def fetch_all_transactions(conn):
    """Scan every block from genesis to latest. Returns a list of dicts sorted chain-order."""
    w3 = conn.require()
    latest = w3.eth.block_number
    txs = []
    for number in range(0, latest + 1):
        block = w3.eth.get_block(number, full_transactions=True)
        ts = int(block["timestamp"])
        for position, tx in enumerate(block["transactions"]):
            receipt = w3.eth.get_transaction_receipt(tx["hash"])
            creation = tx["to"] is None
            to_addr = receipt.get("contractAddress") if creation else tx["to"]
            price = receipt.get("effectiveGasPrice") or tx.get("gasPrice") or 0
            gas_used = int(receipt["gasUsed"])
            status = int(receipt.get("status", 1))
            txs.append({
                "hash": to_hex(tx["hash"]),
                "from": tx["from"],
                "to": to_addr,
                "value_wei": int(tx["value"]),
                "value": wei_to_eth(tx["value"]),
                "gas_used": gas_used,
                "gas_price_wei": int(price),
                "fee": wei_to_eth(gas_used * int(price)),
                "block": number,
                "index": int(tx.get("transactionIndex", position)),
                "timestamp": ts,
                "time": fmt_time(ts),
                "status": status,
                "confirmations": latest - number + 1,
                "contract_creation": creation,
                "provenance": PROV_ONCHAIN,  # exists in a confirmed Ganache block
            })
    txs.sort(key=lambda t: (t["block"], t["index"]))
    return txs


def value_transfers(txs):
    """Successful transactions that actually moved ETH to a destination."""
    return [t for t in txs if t["status"] == 1 and t["to"] and t["value_wei"] > 0]


def tx_key(t):
    return (t["block"], t["index"])


# -------------------------------------------------------------------- display
def print_transaction(conn, t, number=None):
    print("-" * 100)
    head = "TX #%d" % number if number is not None else "TX"
    print("%s   [%s]" % (head, t["provenance"]))
    print("  Hash       : %s" % t["hash"])
    print("  Sender     : %s" % conn.full(t["from"]))
    to_txt = conn.full(t["to"]) if t["to"] else "(none)"
    if t["contract_creation"]:
        to_txt += "  (contract creation)"
    print("  Receiver   : %s" % to_txt)
    print("  ETH moved  : %s ETH" % fmt_eth(t["value"]))
    print("  Gas used   : {:,}   (fee {} ETH)".format(t["gas_used"], fmt_eth(t["fee"], 8)))
    print("  Block      : %d (tx index %d)" % (t["block"], t["index"]))
    print("  Timestamp  : %s" % t["time"])
    if t["status"] == 1:
        print("  Status     : CONFIRMED - success (%d confirmation%s)" %
              (t["confirmations"], "" if t["confirmations"] == 1 else "s"))
    else:
        print("  Status     : CONFIRMED IN BLOCK BUT FAILED/REVERTED - no ETH moved")


def print_transactions(conn, txs):
    if not txs:
        print("\n  No transactions found.")
        return
    for start in range(0, len(txs), PAGE_SIZE):
        for i, t in enumerate(txs[start:start + PAGE_SIZE], start + 1):
            print_transaction(conn, t, i)
        if start + PAGE_SIZE < len(txs):
            if input("\n  -- Enter for next page, q to stop: ").strip().lower() == "q":
                break
    print("-" * 100)


def history_menu(conn):
    banner("TRANSACTION HISTORY (TRANSACTION ARCHAEOLOGY)")
    txs = fetch_all_transactions(conn)
    print("  Scanned blocks 0..%d  |  %d transaction(s) found on-chain" %
          (conn.require().eth.block_number, len(txs)))
    print("\n  [1] Show all transactions\n  [2] Search by wallet address / account number\n  [3] Back")
    choice = input("  Choice: ").strip()
    if choice == "1":
        print_transactions(conn, txs)
    elif choice == "2":
        addr = conn.resolve_wallet(input("  Wallet address (or account #): "))
        if not addr:
            print("  Invalid wallet address.")
            return
        hits = [t for t in txs if t["from"] == addr or (t["to"] and t["to"] == addr)]
        ok = [t for t in hits if t["status"] == 1]
        sent = sum((t["value"] for t in ok if t["from"] == addr), Decimal(0))
        recv = sum((t["value"] for t in ok if t["to"] == addr), Decimal(0))
        section("Search results for %s" % conn.full(addr))
        print("  Matching transactions: %d | ETH sent: %s | ETH received: %s" %
              (len(hits), fmt_eth(sent), fmt_eth(recv)))
        print_transactions(conn, hits)


# ------------------------------------------------------------------- transfer
def transfer_eth_menu(conn):
    """Send real ETH between unlocked Ganache accounts. No private keys are used or shown."""
    w3 = conn.require()
    banner("TRANSFER ETH")
    accounts = conn.accounts()
    for i, a in enumerate(accounts):
        print("  [%d] %s  %s ETH" % (i, a, fmt_eth(wei_to_eth(w3.eth.get_balance(a)), 4)))

    def pick(prompt):
        raw = input(prompt).strip()
        if not raw.isdigit() or int(raw) >= len(accounts):
            print("  Invalid selection.")
            return None
        return accounts[int(raw)]

    sender = pick("\n  Select SENDER account number: ")
    if not sender:
        return
    receiver = pick("  Select RECEIVER account number: ")
    if not receiver:
        return
    if sender == receiver:
        print("  Sender and receiver must be different accounts.")
        return
    try:
        amount = Decimal(input("  Amount in ETH: ").strip())
        if not amount.is_finite() or amount <= 0:
            raise InvalidOperation
    except InvalidOperation:
        print("  Invalid amount. Enter a positive number such as 1.5")
        return
    value_wei = amount * WEI_PER_ETH
    if value_wei != int(value_wei):
        print("  Amount has more than 18 decimal places.")
        return
    value_wei = int(value_wei)

    balance = w3.eth.get_balance(sender)
    needed = value_wei + 21000 * w3.eth.gas_price
    if balance < needed:
        print("  Insufficient funds: balance %s ETH, need about %s ETH including gas." %
              (fmt_eth(wei_to_eth(balance)), fmt_eth(wei_to_eth(needed))))
        return

    print("\n  About to send %s ETH from %s to %s" % (fmt_eth(amount), conn.label(sender), conn.label(receiver)))
    if input("  Confirm? (y/n): ").strip().lower() != "y":
        print("  Cancelled.")
        return

    try:
        tx_hash = w3.eth.send_transaction({"from": sender, "to": receiver, "value": value_wei})
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
    except ValueError as exc:
        print("  Transaction rejected by Ganache: %s" % describe_rpc_error(exc))
        return

    section("TRANSACTION RECEIPT  [%s]" % PROV_ONCHAIN)
    print("  Transaction hash : %s" % to_hex(receipt["transactionHash"]))
    print("  Block number     : %d" % receipt["blockNumber"])
    print("  Gas used         : {:,}".format(receipt["gasUsed"]))
    print("  Status           : %s" % ("SUCCESS (1)" if receipt.get("status", 1) == 1 else "FAILED (0)"))
    print("  Sender balance   : %s ETH" % fmt_eth(wei_to_eth(w3.eth.get_balance(sender))))
    print("  Receiver balance : %s ETH" % fmt_eth(wei_to_eth(w3.eth.get_balance(receiver))))
