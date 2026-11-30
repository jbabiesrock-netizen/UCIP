import unittest

from analytics.polygon_aave_reserve_capacity import (
    classify_cap,
    classify_reserve,
)


def sample_reserve(**overrides):
    reserve = {
        "symbol": "TEST",
        "underlying_token_address": "0x1234",
        "decimals": 2,
        "supplied_raw": "5000",
        "variable_debt_raw": "3000",
        "supply_cap_whole_tokens": 100,
        "borrow_cap_whole_tokens": 100,
        "active": True,
        "frozen": False,
        "paused": False,
        "borrowing_enabled": True,
    }
    reserve.update(overrides)
    return reserve


class TestReserveCapacity(unittest.TestCase):

    def test_balance_below_cap(self):
        result = classify_cap("5000", 100, 2)
        self.assertEqual(
            result["status"], "WITHIN_CONFIGURED_CAP"
        )
        self.assertFalse(result["exceeded"])

    def test_balance_exactly_at_cap(self):
        result = classify_cap("10000", 100, 2)
        self.assertEqual(
            result["status"], "WITHIN_CONFIGURED_CAP"
        )
        self.assertFalse(result["exceeded"])

    def test_balance_above_cap(self):
        result = classify_cap("12000", 100, 2)
        self.assertEqual(
            result["status"], "ABOVE_CONFIGURED_CAP"
        )
        self.assertTrue(result["exceeded"])

    def test_zero_cap_is_uncapped(self):
        result = classify_cap("500000", 0, 2)
        self.assertEqual(result["status"], "UNCAPPED")
        self.assertIsNone(result["remaining_raw"])

    def test_frozen_reserve_disables_new_supply_and_borrowing(self):
        result = classify_reserve(
            sample_reserve(frozen=True)
        )
        self.assertFalse(
            result["permissions"]["new_supply_allowed_by_configuration"]
        )
        self.assertFalse(
            result["permissions"]["new_borrowing_allowed_by_configuration"]
        )
        self.assertIn("FROZEN", result["classification_flags"])

    def test_borrowing_disabled_independently(self):
        result = classify_reserve(
            sample_reserve(borrowing_enabled=False)
        )
        self.assertTrue(
            result["permissions"]["new_supply_allowed_by_configuration"]
        )
        self.assertFalse(
            result["permissions"]["new_borrowing_allowed_by_configuration"]
        )

    def test_paused_reserve_disables_new_activity(self):
        result = classify_reserve(
            sample_reserve(paused=True)
        )
        self.assertFalse(
            result["permissions"]["new_supply_allowed_by_configuration"]
        )
        self.assertFalse(
            result["permissions"]["new_borrowing_allowed_by_configuration"]
        )
        self.assertIn("PAUSED", result["classification_flags"])

    def test_inactive_reserve_disables_new_activity(self):
        result = classify_reserve(
            sample_reserve(active=False)
        )
        self.assertFalse(
            result["permissions"]["new_supply_allowed_by_configuration"]
        )
        self.assertFalse(
            result["permissions"]["new_borrowing_allowed_by_configuration"]
        )
        self.assertIn("INACTIVE", result["classification_flags"])

    def test_above_cap_flags_are_separate(self):
        result = classify_reserve(
            sample_reserve(
                supplied_raw="12000",
                variable_debt_raw="15000",
            )
        )
        self.assertIn(
            "SUPPLY_BALANCE_ABOVE_CONFIGURED_CAP",
            result["classification_flags"],
        )
        self.assertIn(
            "VARIABLE_DEBT_ABOVE_CONFIGURED_CAP",
            result["classification_flags"],
        )

    def test_zero_cap_does_not_flag_exceeded(self):
        result = classify_reserve(
            sample_reserve(
                supply_cap_whole_tokens=0,
                borrow_cap_whole_tokens=0,
            )
        )
        self.assertEqual(
            result["supply_capacity"]["status"], "UNCAPPED"
        )
        self.assertEqual(
            result["borrow_capacity"]["status"], "UNCAPPED"
        )
        self.assertNotIn(
            "SUPPLY_BALANCE_ABOVE_CONFIGURED_CAP",
            result["classification_flags"],
        )


if __name__ == "__main__":
    unittest.main()
