"""transaction_tracker.py - read real blocks/transactions, search, and send ETH."""
from decimal import Decimal
import threading

from blockchain import (PROV_ONCHAIN, banner, describe_rpc_error, fmt_eth, fmt_time,
                        section, to_hex, wei_to_eth)
from security import SecurityValidationError, validate_eth_amount

PAGE_SIZE = 10


class BlockTransactionCache:
    """Thread-safe incremental block cache for Ganache transactions."""

    def __init__(self):
        self._lock = threading.Lock()
        self.chain_id = None
        self.genesis_hash = None
        self.latest_block = -1
        self.block_hashes = {}
        self.blocks = {}
        self.cache_hits = 0
        self.cache_misses = 0

    def reset(self):
        self.chain_id = None
        self.genesis_hash = None
        self.latest_block = -1
        self.block_hashes.clear()
        self.blocks.clear()

    def stats(self):
        with self._lock:
            return {
                "cached_blocks": len(self.blocks),
                "latest_cached_block": self.latest_block,
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
            }

    @staticmethod
    def _block_hash_hex(block):
        raw = block.get("hash") if isinstance(block, dict) else getattr(block, "hash", None)
        return to_hex(raw) if raw is not None else None

    def get_transactions(self, conn, force_refresh=False):
        w3 = conn.require()
        with self._lock:
            latest = int(w3.eth.block_number)
            try:
                chain_id = int(w3.eth.chain_id)
            except Exception:
                chain_id = None
            genesis_block = w3.eth.get_block(0, full_transactions=False)
            genesis_hash = self._block_hash_hex(genesis_block)

            if (
                force_refresh
                or self.chain_id != chain_id
                or (genesis_hash is not None and self.genesis_hash != genesis_hash)
                or latest < self.latest_block
            ):
                self.reset()
                self.chain_id = chain_id
                self.genesis_hash = genesis_hash

            start_block = 0
            if self.latest_block >= 0:
                tip_hash = self.block_hashes.get(self.latest_block)
                if tip_hash is not None:
                    live_tip = w3.eth.get_block(self.latest_block, full_transactions=False)
                    if self._block_hash_hex(live_tip) == tip_hash:
                        start_block = self.latest_block + 1
                    else:
                        self.reset()
                        self.chain_id = chain_id
                        self.genesis_hash = genesis_hash
                else:
                    self.reset()
                    self.chain_id = chain_id
                    self.genesis_hash = genesis_hash

            if start_block > latest:
                self.cache_hits += 1
            else:
                self.cache_misses += 1
                for number in range(start_block, latest + 1):
                    block = w3.eth.get_block(number, full_transactions=True)
                    b_hash = self._block_hash_hex(block)
                    if b_hash is not None:
                        self.block_hashes[number] = b_hash
                    self.blocks[number] = _parse_block_transactions(w3, block, number)
                self.latest_block = latest

            txs = []
            for number in range(0, latest + 1):
                for t in self.blocks.get(number, ()):
                    item = dict(t)
                    item["confirmations"] = latest - number + 1
                    txs.append(item)
            txs.sort(key=lambda t: (t["block"], t["index"]))
            return txs


def _parse_block_transactions(w3, block, number):
    ts = int(block["timestamp"])
    parsed = []
    for position, tx in enumerate(block["transactions"]):
        receipt = w3.eth.get_transaction_receipt(tx["hash"])
        creation = tx["to"] is None
        to_addr = receipt.get("contractAddress") if creation else tx["to"]
        price = receipt.get("effectiveGasPrice") or tx.get("gasPrice") or 0
        gas_used = int(receipt["gasUsed"])
        status = int(receipt.get("status", 1))
        parsed.append({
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
            "confirmations": 1,
            "contract_creation": creation,
            "provenance": PROV_ONCHAIN,  # exists in a confirmed Ganache block
        })
    return parsed


def fetch_all_transactions(conn, force_refresh=False):
    """Scan blocks from genesis to latest using incremental block caching."""
    cache = getattr(conn, "_tx_cache", None)
    if cache is None:
        cache = BlockTransactionCache()
        try:
            conn._tx_cache = cache
        except Exception:
            pass
    return cache.get_transactions(conn, force_refresh=force_refresh)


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
def execute_transfer(conn, sender, receiver, raw_amount, max_eth=None):
    """Validate and submit an ETH transfer between two unlocked Ganache accounts."""
    w3 = conn.require()
    sender_addr = conn.resolve_wallet(str(sender))
    receiver_addr = conn.resolve_wallet(str(receiver))
    if not sender_addr or not receiver_addr:
        raise ValueError("Invalid sender or receiver wallet address/index.")
    accounts = conn.accounts()
    if sender_addr not in accounts:
        raise ValueError("Sender must be an unlocked Ganache account.")
    if sender_addr == receiver_addr:
        raise ValueError("Sender and receiver must be different accounts.")

    amount, value_wei = validate_eth_amount(raw_amount, max_eth=max_eth)
    balance = w3.eth.get_balance(sender_addr)
    needed = value_wei + 21000 * w3.eth.gas_price
    if balance < needed:
        raise ValueError(
            "Insufficient funds: balance %s ETH, need about %s ETH including gas."
            % (fmt_eth(wei_to_eth(balance)), fmt_eth(wei_to_eth(needed)))
        )

    tx_hash = w3.eth.send_transaction({"from": sender_addr, "to": receiver_addr, "value": value_wei})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
    return {
        "tx_hash": to_hex(receipt["transactionHash"]),
        "from": sender_addr,
        "to": receiver_addr,
        "amount_eth": str(amount),
        "block_number": int(receipt["blockNumber"]),
        "gas_used": int(receipt["gasUsed"]),
        "status": int(receipt.get("status", 1)),
        "sender_balance_eth": str(wei_to_eth(w3.eth.get_balance(sender_addr))),
        "receiver_balance_eth": str(wei_to_eth(w3.eth.get_balance(receiver_addr))),
        "provenance": PROV_ONCHAIN,
    }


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
        amount, value_wei = validate_eth_amount(input("  Amount in ETH: ").strip(), max_eth=None)
    except SecurityValidationError as exc:
        print("  %s" % exc)
        return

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
        result = execute_transfer(conn, sender, receiver, amount, max_eth=None)
    except ValueError as exc:
        print("  Transaction rejected by Ganache: %s" % describe_rpc_error(exc))
        return

    section("TRANSACTION RECEIPT  [%s]" % PROV_ONCHAIN)
    print("  Transaction hash : %s" % result["tx_hash"])
    print("  Block number     : %d" % result["block_number"])
    print("  Gas used         : {:,}".format(result["gas_used"]))
    print("  Status           : %s" % ("SUCCESS (1)" if result["status"] == 1 else "FAILED (0)"))
    print("  Sender balance   : %s ETH" % fmt_eth(Decimal(result["sender_balance_eth"])))
    print("  Receiver balance : %s ETH" % fmt_eth(Decimal(result["receiver_balance_eth"])))
