from decimal import Decimal
from pathlib import Path
import tempfile
import unittest

from analytics import compute_analytics
from blockchain import PROV_ONCHAIN, fmt_eth, fmt_time, short_addr, to_hex, wei_to_eth
from fund_flow import find_paths, top_chains, trace, tree_chains
from graph_analysis import build_graph, export_png, graph_metrics, largest_path
from report_generator import generate_report
from transaction_tracker import value_transfers
from wallet_explorer import wallet_stats

ADDR0 = "0x1000000000000000000000000000000000000001"
ADDR1 = "0x2000000000000000000000000000000000000002"
ADDR2 = "0x3000000000000000000000000000000000000003"
ADDR3 = "0x4000000000000000000000000000000000000004"


def _tx(tx_hash, src, dst, eth, block, index, status=1):
    return {
        "hash": tx_hash,
        "from": src,
        "to": dst,
        "value_wei": int(Decimal(eth) * 10**18),
        "value": Decimal(eth),
        "gas_used": 21000,
        "gas_price_wei": 10**9,
        "fee": Decimal("0.000021"),
        "block": block,
        "index": index,
        "timestamp": 1700000000 + block * 10,
        "time": fmt_time(1700000000 + block * 10),
        "status": status,
        "confirmations": 5 - block,
        "contract_creation": False,
        "provenance": PROV_ONCHAIN,
    }


class _StubEth:
    def get_balance(self, addr):
        return 100 * 10**18


class _StubW3:
    eth = _StubEth()


class _StubConn:
    def __init__(self):
        self.w3 = _StubW3()
        self._accts = [ADDR0, ADDR1, ADDR2, ADDR3]

    def require(self):
        return self.w3

    def accounts(self):
        return list(self._accts)

    def label(self, addr):
        if addr in self._accts:
            return "Acct#%d" % self._accts.index(addr)
        return short_addr(addr)

    def full(self, addr):
        return "%s  %s" % (self.label(addr), addr)

    def get_status(self):
        return {
            "url": "http://127.0.0.1:7545",
            "client": "Ganache/Test",
            "chain_id": 1337,
            "network_id": "5777",
            "latest_block": 4,
            "genesis_timestamp": 1700000000,
            "latest_timestamp": 1700000040,
            "gas_price_wei": 10**9,
            "accounts": [
                {"index": i, "address": a, "balance_wei": 100 * 10**18}
                for i, a in enumerate(self._accts)
            ],
        }


class CoreAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.txs = [
            _tx("0x01", ADDR0, ADDR1, "10", 1, 0, status=1),
            _tx("0x02", ADDR1, ADDR2, "6", 2, 0, status=1),
            _tx("0x03", ADDR2, ADDR3, "2", 3, 0, status=1),
            _tx("0x04", ADDR3, ADDR1, "0.5", 4, 0, status=1),  # cycle back to ADDR1
            _tx("0x05", ADDR0, ADDR3, "99", 4, 1, status=0),   # failed tx must be excluded from value flows
        ]
        self.conn = _StubConn()

    def test_blockchain_formatting_helpers(self):
        self.assertEqual(wei_to_eth(10**18), Decimal(1))
        self.assertEqual(fmt_eth(Decimal("1.5"), 2), "1.50")
        self.assertEqual(short_addr(ADDR0), "0x100000...000001")
        self.assertEqual(to_hex(b"\xab\xcd"), "0xabcd")
        self.assertIn("UTC", fmt_time(1700000000))

    def test_fund_flow_time_ordering_and_cycles(self):
        transfers = value_transfers(self.txs)
        self.assertEqual(len(transfers), 4)

        fwd = trace(self.txs, ADDR0, direction="forward", max_depth=6)
        chains = tree_chains(fwd)
        self.assertEqual(len(chains), 1)
        self.assertEqual([t["hash"] for t in chains[0]], ["0x01", "0x02", "0x03", "0x04"])

        bwd = trace(self.txs, ADDR3, direction="backward", max_depth=6)
        bwd_chains = tree_chains(bwd)
        self.assertEqual([t["hash"] for t in bwd_chains[0]], ["0x03", "0x02", "0x01"])

        paths = find_paths(self.txs, ADDR0, ADDR3, max_depth=6)
        self.assertEqual(len(paths), 1)
        self.assertEqual(len(paths[0]), 3)
        self.assertTrue(len(top_chains(self.txs, limit=3)) >= 1)

    def test_graph_metrics_analytics_wallets_and_reports(self):
        g = build_graph(self.txs, self.conn.accounts())
        self.assertEqual(g.number_of_nodes(), 4)
        self.assertEqual(g.number_of_edges(), 4)
        path, total = largest_path(g)
        self.assertEqual(path, [ADDR0, ADDR1, ADDR2, ADDR3])
        self.assertEqual(total, Decimal("18"))

        gm = graph_metrics(g)
        self.assertEqual(gm["most_active"], ADDR1)
        self.assertEqual(gm["top_incoming"], ADDR1)
        self.assertEqual(gm["top_outgoing"], ADDR0)

        ana = compute_analytics(self.txs)
        self.assertEqual(ana["total_transactions"], 5)
        self.assertEqual(ana["failed_transactions"], 1)
        self.assertEqual(ana["transfer_count"], 4)
        self.assertEqual(ana["total_eth"], Decimal("18.5"))
        self.assertEqual(ana["largest"]["hash"], "0x01")

        stats = wallet_stats(self.conn, self.txs)
        self.assertEqual(stats[0]["sent"], Decimal("10"))
        self.assertEqual(stats[0]["fees_paid"], Decimal("0.000042"))

        with tempfile.TemporaryDirectory() as tmp:
            files = generate_report(self.conn, self.txs, out_dir=tmp)
            names = {Path(p).name for p in files}
            self.assertTrue(
                {"transactions.csv", "wallet_analysis.csv", "investigation_report.txt", "investigation_data.json"}
                <= names
            )
            png = export_png(self.conn, g, str(Path(tmp) / "custom_graph.png"))
            self.assertTrue(Path(png).is_file())


if __name__ == "__main__":
    unittest.main()
