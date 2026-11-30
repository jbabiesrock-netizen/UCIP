import unittest

from analytics.polygon_aave_pressure import classify_pressure


def sample_capacity():
    return {
        "symbol": "TEST",
        "underlying_token_address": "0x1234",
        "supply_capacity": {"status": "WITHIN_CONFIGURED_CAP"},
        "borrow_capacity": {"status": "ABOVE_CONFIGURED_CAP"},
    }


def sample_status():
    return {
        "active": True,
        "frozen": False,
        "paused": False,
        "borrowing_enabled": True,
    }


def sample_permissions():
    return {
        "new_supply_allowed_by_configuration": True,
        "new_borrowing_allowed_by_configuration": True,
    }


class TestReservePressure(unittest.TestCase):
    def classify(self, **overrides):
        capacity = sample_capacity()
        status = sample_status()
        permissions = sample_permissions()
        same_block = True

        capacity.update(overrides.get("capacity", {}))
        status.update(overrides.get("reserve_status", {}))
        permissions.update(overrides.get("permissions", {}))
        same_block = overrides.get("same_block", same_block)

        return classify_pressure(
            capacity,
            status,
            permissions,
            same_block,
        )

    def test_active_reserve_keeps_raw_cap_comparison(self):
        result = self.classify()

        self.assertEqual(
            result["borrowing"]["configured_cap_comparison"],
            "ABOVE_CONFIGURED_CAP",
        )
        self.assertEqual(
            result["borrowing"]["new_activity_assessment"],
            "ABOVE_CONFIGURED_CAP",
        )
        self.assertTrue(result["borrowing"]["ranking_eligible"])

    def test_disabled_borrowing_excludes_pressure_ranking(self):
        result = self.classify(
            permissions={
                "new_borrowing_allowed_by_configuration": False,
            }
        )

        self.assertEqual(
            result["borrowing"]["configured_cap_comparison"],
            "ABOVE_CONFIGURED_CAP",
        )
        self.assertEqual(
            result["borrowing"]["new_activity_assessment"],
            "NEW_ACTIVITY_DISABLED",
        )
        self.assertFalse(result["borrowing"]["ranking_eligible"])

    def test_frozen_reserve_can_keep_supply_comparison(self):
        result = self.classify(
            permissions={
                "new_supply_allowed_by_configuration": False,
            }
        )

        self.assertEqual(
            result["supply"]["configured_cap_comparison"],
            "WITHIN_CONFIGURED_CAP",
        )
        self.assertEqual(
            result["supply"]["new_activity_assessment"],
            "NEW_ACTIVITY_DISABLED",
        )
        self.assertFalse(result["supply"]["ranking_eligible"])

    def test_different_blocks_are_historical_only(self):
        result = self.classify(same_block=False)

        self.assertEqual(
            result["borrowing"]["new_activity_assessment"],
            "HISTORICAL_COMPARISON_ONLY",
        )
        self.assertFalse(result["borrowing"]["ranking_eligible"])

    def test_uncapped_capacity_is_not_ranked(self):
        result = self.classify(
            capacity={
                "supply_capacity": {"status": "UNCAPPED"},
            }
        )

        self.assertEqual(
            result["supply"]["new_activity_assessment"],
            "UNCAPPED",
        )
        self.assertFalse(result["supply"]["ranking_eligible"])

    def test_invalid_capacity_status_is_rejected(self):
        with self.assertRaises(ValueError):
            self.classify(
                capacity={
                    "borrow_capacity": {"status": "UNKNOWN"},
                }
            )

    def test_missing_permission_is_rejected(self):
        permissions = sample_permissions()
        del permissions["new_borrowing_allowed_by_configuration"]

        with self.assertRaises(ValueError):
            classify_pressure(
                sample_capacity(),
                sample_status(),
                permissions,
                True,
            )


if __name__ == "__main__":
    unittest.main()
