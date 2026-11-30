import unittest

from core.analytics import (
    DEFAULT_CONFIGURATION,
    DEFAULT_UTILIZATION,
    build_unified_report,
)


class TestUnifiedPressureIntegration(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.report = build_unified_report(
            DEFAULT_CONFIGURATION,
            DEFAULT_UTILIZATION,
        )

    def test_every_reserve_has_pressure_assessment(self):
        self.assertEqual(
            len(self.report["reserves"]),
            self.report["reserve_count"],
        )

        for reserve in self.report["reserves"]:
            self.assertIn("pressure", reserve)
            self.assertIn("supply", reserve["pressure"])
            self.assertIn("borrowing", reserve["pressure"])

    def test_different_source_blocks_exclude_all_rankings(self):
        self.assertFalse(
            self.report["data_quality"]["all_datasets_same_block"]
        )

        for reserve in self.report["reserves"]:
            for activity in ("supply", "borrowing"):
                pressure = reserve["pressure"][activity]

                self.assertEqual(
                    pressure["new_activity_assessment"],
                    "HISTORICAL_COMPARISON_ONLY",
                )
                self.assertFalse(pressure["ranking_eligible"])

    def test_both_usdc_contracts_remain_separate(self):
        usdc_reserves = [
            reserve
            for reserve in self.report["reserves"]
            if reserve["symbol"] == "USDC"
        ]

        self.assertEqual(len(usdc_reserves), 2)

        addresses = {
            reserve["underlying_token_address"].lower()
            for reserve in usdc_reserves
        }

        self.assertEqual(
            addresses,
            {
                "0x2791bca1f2de4661ed88a30c99a7a9449aa84174",
                "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359",
            },
        )

    def test_original_capacity_results_remain_available(self):
        for reserve in self.report["reserves"]:
            self.assertIn("capacity", reserve)
            self.assertIn(
                "supply_capacity",
                reserve["capacity"],
            )
            self.assertIn(
                "borrow_capacity",
                reserve["capacity"],
            )

    def test_configuration_results_remain_available(self):
        for reserve in self.report["reserves"]:
            self.assertIn("configuration", reserve)
            self.assertIsInstance(
                reserve["configuration"],
                dict,
            )

    def test_report_safety_flags_remain_read_only(self):
        safety = self.report["safety"]

        self.assertTrue(safety["read_only"])
        self.assertFalse(safety["wallet_used"])
        self.assertFalse(safety["private_keys_used"])
        self.assertFalse(safety["network_requests_made"])
        self.assertFalse(safety["transaction_sent"])
        self.assertFalse(safety["execution_eligibility_determined"])

    def test_link_preserves_above_cap_comparison(self):
        link = next(
            reserve
            for reserve in self.report["reserves"]
            if reserve["underlying_token_address"].lower()
            == "0x53e0bca35ec356bd5dddfebbd1fc0fd03fabad39"
        )

        self.assertEqual(
            link["capacity"]["borrow_capacity"]["status"],
            "ABOVE_CONFIGURED_CAP",
        )

        self.assertEqual(
            link["pressure"]["borrowing"]["configured_cap_comparison"],
            "ABOVE_CONFIGURED_CAP",
        )

        self.assertFalse(
            link["pressure"]["borrowing"]["ranking_eligible"]
        )


if __name__ == "__main__":
    unittest.main()
