import tempfile
import unittest
from pathlib import Path

from storage import Storage, StorageError


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage = Storage(Path(self.temp_dir.name) / "data")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_json_round_trip_and_missing_default(self):
        self.assertEqual(self.storage.read_json("missing.json", default=[]), [])
        self.storage.write_json("nested/records.json", [{"name": "alpha"}])
        self.assertEqual(self.storage.read_json("nested/records.json"), [{"name": "alpha"}])

    def test_upsert_replaces_and_removes_duplicate_keys(self):
        self.storage.write_json(
            "wallets.json",
            [{"address": "0xabc", "label": "old"}, {"address": "0xabc", "label": "duplicate"}],
        )
        inserted = self.storage.upsert_record(
            "wallets.json", {"address": "0xabc", "label": "new"}, "address"
        )
        self.assertFalse(inserted)
        self.assertEqual(
            self.storage.read_records("wallets.json"),
            [{"address": "0xabc", "label": "new"}],
        )

    def test_upsert_inserts_new_record(self):
        inserted = self.storage.upsert_record(
            "wallets.json", {"address": "0xdef", "label": "new"}, "address"
        )
        self.assertTrue(inserted)
        self.assertEqual(len(self.storage.read_records("wallets.json")), 1)

    def test_csv_round_trip(self):
        rows = [{"package": "alpha", "version": "1.0"}, {"package": "beta", "version": "2.0"}]
        self.storage.write_csv("imports/packages.csv", rows)
        self.assertEqual(self.storage.read_csv("imports/packages.csv"), rows)

    def test_rejects_paths_outside_data_directory(self):
        with self.assertRaises(ValueError):
            self.storage.read_json("../outside.json")

    def test_invalid_json_is_reported(self):
        path = Path(self.temp_dir.name) / "data" / "invalid.json"
        path.write_text("{", encoding="utf-8")
        with self.assertRaises(StorageError):
            self.storage.read_json("invalid.json")

    def test_rejects_non_record_json_collections(self):
        self.storage.write_json("invalid-records.json", [1])
        with self.assertRaises(StorageError):
            self.storage.read_records("invalid-records.json")


if __name__ == "__main__":
    unittest.main()
