import unittest

from analytics.polygon_aave_reserve_summary import (
    summarize_reserve,
    build_reserve_summary,
)


def sample_reserve(**overrides):
    reserve = {
        "symbol": "TEST",
        "underlying_token_address": (
            "0x1234567890123456789012345678901234567890"
        ),
        "capacity": {
            "supply_capacity": {"status": "WITHIN_CONFIGURED_CAP"},
            "borrow_capacity": {"status": "WITHIN_CONFIGURED_CAP"},
        },
        "pressure": {
            "supply": {
                "new_activity_allowed_by_configuration": True,
                "same_source_block": False,
                "ranking_eligible": False,
            },
            "borrowing": {
                "new_activity_allowed_by_configuration": True,
                "same_source_block": False,
                "ranking_eligible": False,
            },
        },
    }

    reserve.update(overrides)
    return reserve


def sample_report(reserves=None):
    if reserves is None:
        reserves = [sample_reserve()]

    return {
        "report_type": "read_only_unified_reserve_intelligence",
        "network": "Polygon Mainnet",
        "chain_id": 137,
        "pool_address": "0x" + "1" * 40,
        "reserve_count": len(reserves),
        "source_snapshots": {
            "configuration": {"block_number": 100},
            "utilization": {"block_number": 101},
        },
        "data_quality": {
            "all_datasets_same_block": False,
            "historical_comparison_warning": True,
        },
        "safety": {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "network_requests_made": False,
            "transaction_sent": False,
            "execution_eligibility_determined": False,
        },
        "reserves": reserves,
    }


class TestReserveSummary(unittest.TestCase):

    def test_within_cap_category(self):
        result = summarize_reserve(sample_reserve())

        self.assertIn(
            "WITHIN_CONFIGURED_CAPS",
            result["categories"],
        )

    def test_above_cap_category(self):
        reserve = sample_reserve()
        reserve["capacity"]["borrow_capacity"]["status"] = (
            "ABOVE_CONFIGURED_CAP"
        )

        result = summarize_reserve(reserve)

        self.assertIn(
            "ABOVE_CONFIGURED_CAPS",
            result["categories"],
        )

    def test_uncapped_category(self):
        reserve = sample_reserve()
        reserve["capacity"]["supply_capacity"]["status"] = "UNCAPPED"

        result = summarize_reserve(reserve)

        self.assertIn("UNCAPPED", result["categories"])

    def test_restricted_activity_category(self):
        reserve = sample_reserve()
        reserve["pressure"]["borrowing"][
            "new_activity_allowed_by_configuration"
        ] = False

        result = summarize_reserve(reserve)

        self.assertIn("RESTRICTED_ACTIVITY", result["categories"])

    def test_historical_category(self):
        result = summarize_reserve(sample_reserve())

        self.assertIn(
            "HISTORICAL_COMPARISON_ONLY",
            result["categories"],
        )

    def test_categories_can_overlap(self):
        reserve = sample_reserve()
        reserve["capacity"]["supply_capacity"]["status"] = "UNCAPPED"
        reserve["capacity"]["borrow_capacity"]["status"] = (
            "ABOVE_CONFIGURED_CAP"
        )
        reserve["pressure"]["borrowing"][
            "new_activity_allowed_by_configuration"
        ] = False

        result = summarize_reserve(reserve)

        self.assertIn("UNCAPPED", result["categories"])
        self.assertIn("ABOVE_CONFIGURED_CAPS", result["categories"])
        self.assertIn("RESTRICTED_ACTIVITY", result["categories"])
        self.assertIn(
            "HISTORICAL_COMPARISON_ONLY",
            result["categories"],
        )

    def test_invalid_capacity_status_rejected(self):
        reserve = sample_reserve()
        reserve["capacity"]["supply_capacity"]["status"] = "UNKNOWN"

        with self.assertRaises(ValueError):
            summarize_reserve(reserve)

    def test_inconsistent_block_alignment_rejected(self):
        reserve = sample_reserve()
        reserve["pressure"]["borrowing"]["same_source_block"] = True

        with self.assertRaises(ValueError):
            summarize_reserve(reserve)

    def test_duplicate_addresses_rejected(self):
        first = sample_reserve()
        second = sample_reserve()
        second["symbol"] = "OTHER"

        with self.assertRaises(ValueError):
            build_reserve_summary(sample_report([first, second]))

    def test_unsafe_report_rejected(self):
        report = sample_report()
        report["safety"]["transaction_sent"] = True

        with self.assertRaises(ValueError):
            build_reserve_summary(report)

    def test_summary_preserves_read_only_safety(self):
        result = build_reserve_summary(sample_report())

        self.assertTrue(result["safety"]["read_only"])
        self.assertFalse(result["safety"]["wallet_used"])
        self.assertFalse(result["safety"]["transaction_sent"])

    def test_different_blocks_do_not_create_rankings(self):
        result = build_reserve_summary(sample_report())

        self.assertFalse(result["ranking"]["ranking_performed"])
        self.assertEqual(
            result["ranking"]["ranking_eligible_reserve_count"],
            0,
        )

    def test_preserves_configuration_details(self):
        reserve = sample_reserve()
        reserve["configuration"] = {
            "reserve_status": {"active": True},
            "collateral": {"ltv_bps": 7500},
        }

        result = summarize_reserve(reserve)

        self.assertEqual(
            result["configuration"],
            reserve["configuration"],
        )

    def test_preserves_capacity_measurements(self):
        reserve = sample_reserve()
        reserve["capacity"]["supply_capacity"].update({
            "balance_raw": "1000",
            "configured_cap_whole_tokens": 2000,
            "remaining_raw": "1000",
        })

        result = summarize_reserve(reserve)

        self.assertEqual(
            result["capacity"],
            reserve["capacity"],
        )

    def test_preserves_pressure_details(self):
        reserve = sample_reserve()
        reserve["pressure"]["supply"][
            "new_activity_assessment"
        ] = "HISTORICAL_COMPARISON_ONLY"

        result = summarize_reserve(reserve)

        self.assertEqual(
            result["pressure"],
            reserve["pressure"],
        )

if __name__ == "__main__":
    unittest.main()
