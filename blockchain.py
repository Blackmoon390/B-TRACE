"""blockchain.py - Ganache connection layer and shared helpers.

All data in this project is read from the live Ganache node. Nothing is mocked.
"""
import os
from datetime import datetime, timezone
from decimal import Decimal, getcontext

from web3 import Web3

getcontext().prec = 60

GANACHE_URL = "http://127.0.0.1:7545"
WEI_PER_ETH = Decimal(10) ** 18

PROV_ONCHAIN = "ON-CHAIN VERIFIED"
PROV_SOURCE = "SOURCE VERIFIED"
PROV_INFERRED = "INFERRED"

LINE_WIDTH = 100


class GanacheConnectionError(Exception):
    """Raised when the Ganache RPC endpoint cannot be reached."""


# ----------------------------------------------------------------- formatting
def wei_to_eth(wei):
    return Decimal(int(wei)) / WEI_PER_ETH


def fmt_eth(value, places=6):
    return "{:,.{p}f}".format(Decimal(value), p=places)


def short_addr(addr):
    return addr[:8] + "..." + addr[-6:]


def to_hex(value):
    """Return a 0x-prefixed hex string for HexBytes/bytes/str (hexbytes-version safe)."""
    text = value.hex() if hasattr(value, "hex") else str(value)
    return text if text.startswith("0x") else "0x" + text


def fmt_time(ts):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def clear_screen():
    os.system("cls" if os.name == "nt" else "clear")


def banner(title):
    print()
    print("=" * LINE_WIDTH)
    print("  " + title)
    print("=" * LINE_WIDTH)


def section(title):
    print()
    print("-" * LINE_WIDTH)
    print("  " + title)
    print("-" * LINE_WIDTH)


def pause():
    input("\nPress Enter to continue...")


def describe_rpc_error(exc):
    """Extract a readable message from Web3/RPC exceptions."""
    if exc.args and isinstance(exc.args[0], dict):
        return str(exc.args[0].get("message", exc.args[0]))
    return str(exc) or exc.__class__.__name__


# ----------------------------------------------------------------- connection
class GanacheConnection:
    def __init__(self, url=GANACHE_URL):
        self.url = url
        self.w3 = None

    def connect(self):
        try:
            w3 = Web3(Web3.HTTPProvider(self.url, request_kwargs={"timeout": 15}))
            if not w3.is_connected():
                self.w3 = None
                return False
            w3.eth.block_number  # force one real RPC call
            self.w3 = w3
            return True
        except Exception:
            self.w3 = None
            return False

    def require(self):
        """Return a live Web3 instance or raise GanacheConnectionError."""
        if self.w3 is None and not self.connect():
            raise GanacheConnectionError(
                "Cannot reach Ganache at %s. Is Ganache running and is the RPC port 7545?" % self.url)
        try:
            self.w3.eth.block_number
        except Exception as exc:
            self.w3 = None
            raise GanacheConnectionError(
                "Lost connection to Ganache at %s (%s)" % (self.url, describe_rpc_error(exc))) from exc
        return self.w3

    # ---- accounts / labels
    def accounts(self):
        return [Web3.to_checksum_address(a) for a in self.require().eth.accounts]

    def label(self, addr):
        """Local Ganache index label only. It says nothing about who owns the wallet."""
        if addr is None:
            return "None"
        try:
            accts = self.accounts()
        except GanacheConnectionError:
            accts = []
        for i, a in enumerate(accts):
            if a.lower() == str(addr).lower():
                return "Acct#%d" % i
        return short_addr(addr)

    def full(self, addr):
        lab = self.label(addr)
        return addr if lab == short_addr(addr) else "%s  %s" % (lab, addr)

    def resolve_wallet(self, text):
        """Accept an account index (0,1,..) or a full address; return checksum address or None."""
        text = text.strip()
        accts = self.accounts()
        if text.isdigit() and int(text) < len(accts):
            return accts[int(text)]
        if Web3.is_address(text):
            return Web3.to_checksum_address(text)
        return None

    # ---- status
    def get_status(self):
        w3 = self.require()
        latest = w3.eth.block_number
        first = w3.eth.get_block(0)
        last = w3.eth.get_block(latest)
        try:
            net_id = w3.net.version
        except Exception:
            net_id = "n/a"
        try:
            gas_price = w3.eth.gas_price
        except Exception:
            gas_price = 0
        accts = []
        for i, a in enumerate(self.accounts()):
            accts.append({"index": i, "address": a, "balance_wei": w3.eth.get_balance(a)})
        return {
            "url": self.url,
            "client": w3.client_version,
            "chain_id": w3.eth.chain_id,
            "network_id": net_id,
            "latest_block": latest,
            "genesis_timestamp": int(first["timestamp"]),
            "latest_timestamp": int(last["timestamp"]),
            "gas_price_wei": gas_price,
            "accounts": accts,
        }

    def print_status(self):
        banner("BLOCKCHAIN CONNECTION STATUS")
        st = self.get_status()
        print("  Status            : CONNECTED")
        print("  RPC endpoint      : %s" % st["url"])
        print("  Node client       : %s" % st["client"])
        print("  Chain ID          : %s" % st["chain_id"])
        print("  Network ID        : %s" % st["network_id"])
        print("  Latest block      : %s" % st["latest_block"])
        print("  Genesis timestamp : %s" % fmt_time(st["genesis_timestamp"]))
        print("  Latest block time : %s" % fmt_time(st["latest_timestamp"]))
        print("  Gas price         : %s wei" % st["gas_price_wei"])
        print("  Ganache accounts  : %d" % len(st["accounts"]))
        section("Accounts and balances")
        for a in st["accounts"]:
            print("  Acct#%-2d %s  %18s ETH" % (a["index"], a["address"], fmt_eth(wei_to_eth(a["balance_wei"]), 4)))
