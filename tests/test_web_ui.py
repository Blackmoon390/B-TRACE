from email.parser import BytesParser
import io
import json
from pathlib import Path
import tempfile
import unittest

from blockchain import short_addr
from security import SecurityParameters, SecurityValidationError
from storage import Storage
from wallet_identity import WalletIdentityRegistry
from web_ui import AppContext, TransactionArchaeologyHandler, create_web_server

ACCT0 = "0x1000000000000000000000000000000000000001"
ACCT1 = "0x2000000000000000000000000000000000000002"
ACCT2 = "0x3000000000000000000000000000000000000003"


class FakeNet:
    version = "5777"


class FakeEth:
    def __init__(self):
        self.chain_id = 1337
        self.gas_price = 10**9
        self.accounts = [ACCT0, ACCT1, ACCT2]
        self.balances = {
            ACCT0: 95 * 10**18,
            ACCT1: 102 * 10**18,
            ACCT2: 103 * 10**18,
        }
        self.blocks = {
            0: {"hash": "0x" + "00" * 32, "timestamp": 1700000000, "transactions": []},
            1: {
                "hash": "0x" + "11" * 32,
                "timestamp": 1700000010,
                "transactions": [
                    {
                        "hash": "0x" + "aa" * 32,
                        "from": ACCT0,
                        "to": ACCT1,
                        "value": 5 * 10**18,
                        "gasPrice": 10**9,
                        "transactionIndex": 0,
                    }
                ],
            },
            2: {
                "hash": "0x" + "22" * 32,
                "timestamp": 1700000020,
                "transactions": [
                    {
                        "hash": "0x" + "bb" * 32,
                        "from": ACCT1,
                        "to": ACCT2,
                        "value": 3 * 10**18,
                        "gasPrice": 10**9,
                        "transactionIndex": 0,
                    }
                ],
            },
        }
        self.receipts = {
            "0x" + "aa" * 32: {"gasUsed": 21000, "effectiveGasPrice": 10**9, "status": 1},
            "0x" + "bb" * 32: {"gasUsed": 21000, "effectiveGasPrice": 10**9, "status": 1},
        }

    @property
    def block_number(self):
        return max(self.blocks.keys())

    def get_block(self, number, full_transactions=False):
        return self.blocks[number]

    def get_transaction_receipt(self, tx_hash):
        return self.receipts[tx_hash]

    def get_balance(self, addr):
        return self.balances[addr]

    def send_transaction(self, tx):
        new_hash = "0x" + "cc" * 32
        new_num = self.block_number + 1
        self.balances[tx["from"]] -= tx["value"] + 21000 * self.gas_price
        self.balances[tx["to"]] += tx["value"]
        self.blocks[new_num] = {
            "hash": "0x" + "33" * 32,
            "timestamp": 1700000030,
            "transactions": [
                {
                    "hash": new_hash,
                    "from": tx["from"],
                    "to": tx["to"],
                    "value": tx["value"],
                    "gasPrice": self.gas_price,
                    "transactionIndex": 0,
                }
            ],
        }
        self.receipts[new_hash] = {
            "transactionHash": new_hash,
            "blockNumber": new_num,
            "gasUsed": 21000,
            "effectiveGasPrice": self.gas_price,
            "status": 1,
        }
        return new_hash

    def wait_for_transaction_receipt(self, tx_hash, timeout=60):
        return self.receipts[tx_hash]


class FakeWeb3:
    def __init__(self):
        self.eth = FakeEth()
        self.net = FakeNet()
        self.client_version = "Ganache/FakeTest"


class FakeGanacheConn:
    def __init__(self):
        self.url = "http://127.0.0.1:7545"
        self.w3 = FakeWeb3()

    def connect(self):
        return True

    def require(self):
        return self.w3

    def accounts(self, refresh=False):
        return list(self.w3.eth.accounts)

    def label(self, addr):
        if addr is None:
            return "None"
        for idx, a in enumerate(self.w3.eth.accounts):
            if a.lower() == addr.lower():
                return "Acct#%d" % idx
        return short_addr(addr)

    def full(self, addr):
        lab = self.label(addr)
        return addr if lab == short_addr(addr) else "%s  %s" % (lab, addr)

    def resolve_wallet(self, text):
        t = text.strip()
        if t.isdigit() and int(t) < len(self.w3.eth.accounts):
            return self.w3.eth.accounts[int(t)]
        for a in self.w3.eth.accounts:
            if a.lower() == t.lower():
                return a
        return None

    def get_status(self):
        latest = self.w3.eth.block_number
        return {
            "url": self.url,
            "client": self.w3.client_version,
            "chain_id": self.w3.eth.chain_id,
            "network_id": self.w3.net.version,
            "latest_block": latest,
            "genesis_timestamp": self.w3.eth.blocks[0]["timestamp"],
            "latest_timestamp": self.w3.eth.blocks[latest]["timestamp"],
            "gas_price_wei": self.w3.eth.gas_price,
            "accounts": [
                {"index": i, "address": a, "balance_wei": self.w3.eth.get_balance(a)}
                for i, a in enumerate(self.w3.eth.accounts)
            ],
        }


class _FakeSocket:
    def __init__(self, raw_request: bytes):
        self._rbuf = io.BytesIO(raw_request)
        self.wbuf = io.BytesIO()

    def makefile(self, mode, *args, **kwargs):
        if "r" in mode:
            return self._rbuf
        return self.wbuf

    def sendall(self, data):
        self.wbuf.write(data)

    def close(self):
        pass


class _FakeServer:
    def __init__(self, ctx):
        self.server_address = ("127.0.0.1", 8050)
        self.ctx = ctx


class WebUITests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        base = Path(self.temp_dir.name)
        storage = Storage(base / "data")
        reports_dir = str(base / "reports")
        params = SecurityParameters(bind_host="127.0.0.1", port=8050)
        self.ctx = AppContext(
            conn=FakeGanacheConn(),
            security_params=params,
            registry=WalletIdentityRegistry(storage=storage),
            reports_dir=reports_dir,
            storage_dir=str(base / "data"),
        )
        self.fake_server = _FakeServer(self.ctx)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _request(self, method, path, body=None, headers=None):
        req_headers = {"Host": "127.0.0.1:8050", "Connection": "close"}
        if headers:
            req_headers.update(headers)
        raw_body = b""
        if body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
            req_headers["Content-Length"] = str(len(raw_body))

        head = "%s %s HTTP/1.1\r\n" % (method, path)
        for k, v in req_headers.items():
            head += "%s: %s\r\n" % (k, v)
        raw_req = (head + "\r\n").encode("utf-8") + raw_body

        sock = _FakeSocket(raw_req)
        TransactionArchaeologyHandler(sock, ("127.0.0.1", 55000), self.fake_server)
        raw_resp = sock.wbuf.getvalue()
        header_blob, _, body_bytes = raw_resp.partition(b"\r\n\r\n")
        status_line, _, header_lines = header_blob.partition(b"\r\n")
        status_code = int(status_line.split()[1])
        parsed_headers = BytesParser().parsebytes(header_lines)
        resp_headers = {k.lower(): v for k, v in parsed_headers.items()}
        return status_code, resp_headers, body_bytes

    def test_non_loopback_bind_is_blocked_by_default(self):
        with self.assertRaises(SecurityValidationError):
            create_web_server(host="0.0.0.0", port=8050)

    def test_static_ui_accessibility_and_security_headers(self):
        status, headers, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertIn("default-src 'self'", headers["content-security-policy"])
        html = body.decode("utf-8")
        self.assertIn('<html lang="en"', html)
        self.assertIn('href="#main-content"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('role="tablist"', html)
        self.assertIn('role="tabpanel"', html)

    def test_dns_rebinding_and_csrf_protection(self):
        status, _, _ = self._request("GET", "/api/session", headers={"Host": "evil.example.com"})
        self.assertEqual(status, 403)

        status, _, _ = self._request(
            "POST",
            "/api/identities",
            body={"address": ACCT0, "label": "No CSRF"},
        )
        self.assertEqual(status, 403)

        _, _, sess_bytes = self._request("GET", "/api/session")
        token = json.loads(sess_bytes)["csrf_token"]
        status, headers, resp_bytes = self._request(
            "POST",
            "/api/identities",
            body={
                "address": ACCT0,
                "organization": "Test Org",
                "verification_status": "verified",
                "evidence_urls": ["https://example.org/proof"],
            },
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(status, 201)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(json.loads(resp_bytes)["record"]["organization"], "Test Org")

    def test_api_endpoints_flow_graph_analytics_transfer_and_reports(self):
        _, _, sess_bytes = self._request("GET", "/api/session")
        token = json.loads(sess_bytes)["csrf_token"]

        status, _, data = self._request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["chain_id"], 1337)

        status, _, data = self._request("GET", "/api/fund-flow?mode=forward&start=0&depth=4")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["chain_count"], 1)

        status, _, data = self._request("GET", "/api/graph")
        self.assertEqual(status, 200)
        graph_json = json.loads(data)
        self.assertEqual(graph_json["edge_count"], 2)
        self.assertEqual(graph_json["largest_path_total"], "8")

        status, _, data = self._request("GET", "/api/analytics")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["total_eth"], "8")

        # Transfer requires explicit confirm=true
        status, _, _ = self._request(
            "POST",
            "/api/transfer",
            body={"from": "0", "to": "1", "amount": "1.0", "confirm": False},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(status, 400)

        status, _, data = self._request(
            "POST",
            "/api/transfer",
            body={"from": "0", "to": "1", "amount": "1.0", "confirm": True},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(data)["receipt"]["amount_eth"], "1.0")

        # Generate reports & test safe download
        status, _, data = self._request(
            "POST",
            "/api/reports",
            body={},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(status, 201)
        self.assertIn("investigation_report.txt", json.loads(data)["files"])

        status, _, data = self._request(
            "GET", "/api/reports/download?file=investigation_report.txt"
        )
        self.assertEqual(status, 200)
        self.assertIn(b"TRANSACTION ARCHAEOLOGY", data)

        status, _, _ = self._request("GET", "/api/reports/download?file=../main.py")
        self.assertEqual(status, 400)

        status, _, data = self._request("GET", "/api/security")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(data)["checks"]), 8)


if __name__ == "__main__":
    unittest.main()
