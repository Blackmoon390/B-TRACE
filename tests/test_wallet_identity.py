import tempfile
import unittest
from pathlib import Path

from storage import Storage
from wallet_identity import WalletIdentityRegistry


ADDRESS = "0x00000000000000000000000000000000000000ab"
EVIDENCE = "https://example.org/project/treasury"


class WalletIdentityRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        storage = Storage(Path(self.temp_dir.name) / "data")
        self.registry = WalletIdentityRegistry(storage=storage)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_registers_and_finds_wallet_case_insensitively(self):
        created = self.registry.register_wallet(
            ADDRESS, organization="Example Org", project="Example Project", label="Treasury"
        )
        found = self.registry.get_wallet(ADDRESS.upper().replace("0X", "0x"))
        self.assertEqual(found["address"], created["address"])
        self.assertEqual(found["verification_status"], "unverified")
        self.assertEqual(found["organization"], "Example Org")

    def test_updates_existing_wallet_without_duplicate_records(self):
        self.registry.register_wallet(ADDRESS, organization="Example Org")
        self.registry.register_wallet(ADDRESS.upper().replace("0X", "0x"), label="Treasury")
        records = self.registry.list_wallets()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["organization"], "Example Org")
        self.assertEqual(records[0]["label"], "Treasury")

    def test_verified_record_requires_evidence(self):
        with self.assertRaises(ValueError):
            self.registry.register_wallet(ADDRESS, verification_status="verified")

        record = self.registry.register_wallet(
            ADDRESS, verification_status="verified", evidence_urls=[EVIDENCE]
        )
        self.assertEqual(record["evidence_urls"], [EVIDENCE])
        self.assertEqual(record["verification_status"], "verified")

    def test_rejects_invalid_addresses_and_evidence_urls(self):
        with self.assertRaises(ValueError):
            self.registry.register_wallet("not-an-address")
        with self.assertRaises(ValueError):
            self.registry.register_wallet(ADDRESS, evidence_urls=["javascript:alert(1)"])

    def test_rejects_unknown_verification_status(self):
        with self.assertRaises(ValueError):
            self.registry.register_wallet(ADDRESS, verification_status="confirmed")
        with self.assertRaises(ValueError):
            self.registry.register_wallet(ADDRESS, verification_status="")

    def test_duplicate_evidence_urls_are_not_repeated(self):
        record = self.registry.register_wallet(
            ADDRESS,
            evidence_urls=[EVIDENCE, " " + EVIDENCE + " "],
            verification_status="verified",
        )
        self.assertEqual(record["evidence_urls"], [EVIDENCE])


if __name__ == "__main__":
    unittest.main()
