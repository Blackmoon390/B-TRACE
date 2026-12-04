import unittest

from transaction_tracker import fetch_all_transactions


class FakeEth:
    def __init__(self):
        self.chain_id = 1337
        self.blocks = {
            0: {"hash": "0x" + "00" * 32, "timestamp": 1700000000, "transactions": []},
            1: {
                "hash": "0x" + "11" * 32,
                "timestamp": 1700000010,
                "transactions": [
                    {
                        "hash": "0x" + "aa" * 32,
                        "from": "0x0000000000000000000000000000000000000001",
                        "to": "0x0000000000000000000000000000000000000002",
                        "value": 2 * 10**18,
                        "gasPrice": 10**9,
                        "transactionIndex": 0,
                    }
                ],
            },
        }
        self.receipts = {
            "0x" + "aa" * 32: {"gasUsed": 21000, "effectiveGasPrice": 10**9, "status": 1}
        }
        self.full_block_reads = []

    @property
    def block_number(self):
        return max(self.blocks.keys())

    def get_block(self, number, full_transactions=False):
        if full_transactions:
            self.full_block_reads.append(number)
        return self.blocks[number]

    def get_transaction_receipt(self, tx_hash):
        return self.receipts[tx_hash]


class FakeWeb3:
    def __init__(self):
        self.eth = FakeEth()


class FakeConn:
    def __init__(self):
        self.w3 = FakeWeb3()

    def require(self):
        return self.w3


class EfficiencyCacheTests(unittest.TestCase):
    def test_incremental_block_cache_hits_and_detects_new_blocks_or_resets(self):
        conn = FakeConn()
        txs1 = fetch_all_transactions(conn)
        self.assertEqual(len(txs1), 1)
        self.assertEqual(txs1[0]["confirmations"], 1)
        self.assertEqual(conn.w3.eth.full_block_reads, [0, 1])

        # Second call with no new blocks should not re-read full blocks
        conn.w3.eth.full_block_reads.clear()
        txs2 = fetch_all_transactions(conn)
        self.assertEqual(len(txs2), 1)
        self.assertEqual(conn.w3.eth.full_block_reads, [])
        self.assertEqual(conn._tx_cache.stats()["cache_hits"], 1)

        # Adding block 2 should only scan block 2
        conn.w3.eth.blocks[2] = {
            "hash": "0x" + "22" * 32,
            "timestamp": 1700000020,
            "transactions": [
                {
                    "hash": "0x" + "bb" * 32,
                    "from": "0x0000000000000000000000000000000000000002",
                    "to": "0x0000000000000000000000000000000000000003",
                    "value": 1 * 10**18,
                    "gasPrice": 10**9,
                    "transactionIndex": 0,
                }
            ],
        }
        conn.w3.eth.receipts["0x" + "bb" * 32] = {
            "gasUsed": 21000,
            "effectiveGasPrice": 10**9,
            "status": 1,
        }
        txs3 = fetch_all_transactions(conn)
        self.assertEqual(len(txs3), 2)
        self.assertEqual(conn.w3.eth.full_block_reads, [2])
        self.assertEqual(txs3[0]["confirmations"], 2)
        self.assertEqual(txs3[1]["confirmations"], 1)

        # Changing genesis hash (e.g. Ganache restart) invalidates cache
        conn.w3.eth.full_block_reads.clear()
        conn.w3.eth.blocks[0]["hash"] = "0x" + "ff" * 32
        txs4 = fetch_all_transactions(conn)
        self.assertEqual(len(txs4), 2)
        self.assertEqual(conn.w3.eth.full_block_reads, [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
