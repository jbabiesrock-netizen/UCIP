import json
import tempfile
import unittest
from pathlib import Path

from core.analytics import build_unified_report


ADDRESS = "0x" + "1" * 40
POOL = "0x" + "2" * 40


def configuration_snapshot():
    return {
        "chain_id": 137,
        "pool_address": POOL,
        "block_number": 100,
        "block_hash": "0x" + "a" * 64,
        "read_only": True,
        "wallet_used": False,
        "transaction_sent": False,
        "reserve_count": 1,
        "reserves": [{
            "symbol": "TEST",
            "address": ADDRESS,
            "configuration": {
                "active": True,
                "frozen": False,
                "paused": False,
                "ltv_bps": 7500,
                "liquidation_threshold_bps": 8000,
                "liquidation_bonus_bps": 10500,
                "borrowing_enabled": True,
                "decimals": 18,
            },
        }],
    }


def utilization_snapshot():
    return {
        "chain_id": 137,
        "pool_address": POOL,
        "block_number": 100,
        "block_hash": "0x" + "a" * 64,
        "read_only": True,
        "wallet_used": False,
        "transaction_sent": False,
        "reserve_count": 1,
        "reserves": [{
            "symbol": "TEST",
            "underlying_token_address": ADDRESS,
            "decimals": 18,
            "supplied_raw": "500000000000000000",
            "supply_cap_whole_tokens": 100,
            "variable_debt_raw": "200000000000000000",
            "borrow_cap_whole_tokens": 100,
            "active": True,
            "frozen": False,
            "paused": False,
            "borrowing_enabled": True,
        }],
    }


class TestUnifiedAnalytics(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)

        self.configuration_path = root / "configuration.json"
        self.utilization_path = root / "utilization.json"

        self.config = configuration_snapshot()
        self.utilization = utilization_snapshot()

        self.write_snapshots()

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_snapshots(self):
        self.configuration_path.write_text(
            json.dumps(self.config), encoding="utf-8"
        )
        self.utilization_path.write_text(
            json.dumps(self.utilization), encoding="utf-8"
        )

    def build(self):
        return build_unified_report(
            self.configuration_path,
            self.utilization_path,
        )

    def test_builds_report_from_matching_snapshots(self):
        report = self.build()

        self.assertEqual(report["reserve_count"], 1)
        self.assertTrue(
            report["data_quality"]["all_datasets_same_block"]
        )

    def test_matches_reserves_by_address(self):
        report = self.build()

        self.assertEqual(
            report["reserves"][0]["underlying_token_address"],
            ADDRESS,
        )

    def test_marks_different_blocks_as_historical_comparison(self):
        self.utilization["block_number"] = 101
        self.utilization["block_hash"] = "0x" + "b" * 64
        self.write_snapshots()

        report = self.build()

        self.assertFalse(
            report["data_quality"]["all_datasets_same_block"]
        )
        self.assertTrue(
            report["data_quality"]["historical_comparison_warning"]
        )
        self.assertFalse(report["reserves"][0]["same_block"])

    def test_rejects_wrong_chain(self):
        self.config["chain_id"] = 1
        self.write_snapshots()

        with self.assertRaises(ValueError):
            self.build()

    def test_rejects_snapshot_with_transaction(self):
        self.utilization["transaction_sent"] = True
        self.write_snapshots()

        with self.assertRaises(ValueError):
            self.build()

    def test_rejects_mismatched_reserve_inventory(self):
        self.utilization["reserves"][0][
            "underlying_token_address"
        ] = "0x" + "3" * 40
        self.write_snapshots()

        with self.assertRaises(ValueError):
            self.build()

    def test_rejects_different_pools(self):
        self.utilization["pool_address"] = "0x" + "4" * 40
        self.write_snapshots()

        with self.assertRaises(ValueError):
            self.build()


if __name__ == "__main__":
    unittest.main()
