import unittest

from analytics.polygon_aave_reserve_eligibility import classify_reserve


def make_reserve(
    symbol="TEST",
    active=True,
    frozen=False,
    paused=False,
    ltv=0,
    threshold=7700,
    bonus=10500,
    borrowing=True,
):
    return {
        "symbol": symbol,
        "address": "0x" + "1" * 40,
        "configuration": {
            "active": active,
            "frozen": frozen,
            "paused": paused,
            "ltv_bps": ltv,
            "liquidation_threshold_bps": threshold,
            "liquidation_bonus_bps": bonus,
            "borrowing_enabled": borrowing,
            "decimals": 18,
        },
    }


class ReserveEligibilityTests(unittest.TestCase):

    def test_zero_ltv_does_not_disable_debt_borrowing(self):
        result = classify_reserve(make_reserve(ltv=0, borrowing=True))
        self.assertTrue(result["new_borrowing"]["allowed_by_configuration"])
        self.assertFalse(result["collateral"]["can_support_new_borrowing"])

    def test_frozen_reserve_restricts_new_supply_and_borrow(self):
        result = classify_reserve(make_reserve(frozen=True))
        self.assertFalse(result["new_supply"]["allowed_by_configuration"])
        self.assertFalse(result["new_borrowing"]["allowed_by_configuration"])

    def test_frozen_reserve_with_threshold_remains_potential_collateral(self):
        result = classify_reserve(
            make_reserve(frozen=True, threshold=5)
        )
        self.assertTrue(
            result["collateral"]["potential_existing_collateral"]
        )

    def test_zero_threshold_is_not_potential_collateral(self):
        result = classify_reserve(make_reserve(threshold=0))
        self.assertFalse(
            result["collateral"]["potential_existing_collateral"]
        )

    def test_inactive_reserve_is_not_potential_collateral(self):
        result = classify_reserve(make_reserve(active=False))
        self.assertFalse(
            result["collateral"]["potential_existing_collateral"]
        )

    def test_paused_reserve_is_not_potential_collateral(self):
        result = classify_reserve(make_reserve(paused=True))
        self.assertFalse(
            result["collateral"]["potential_existing_collateral"]
        )

    def test_zero_bonus_requires_manual_review(self):
        result = classify_reserve(make_reserve(bonus=0))
        self.assertEqual(
            result["liquidation"]["bonus_status"],
            "manual_review",
        )

    def test_execution_is_never_approved_by_configuration_alone(self):
        result = classify_reserve(make_reserve())
        self.assertEqual(
            result["liquidation"]["execution_eligibility"],
            "not_determined",
        )


if __name__ == "__main__":
    unittest.main()
