import unittest

from engines.liquidation.health_factor_verifier import (
    UINT256_MAX,
    classify_account,
)


class TestHealthFactorClassification(unittest.TestCase):

    def test_healthy_account(self):
        self.assertEqual(
            classify_account(100, 2 * 10**18),
            "healthy",
        )

    def test_watchlist_account(self):
        self.assertEqual(
            classify_account(100, int(1.03 * 10**18)),
            "watchlist",
        )

    def test_potentially_liquidatable_account(self):
        self.assertEqual(
            classify_account(100, int(0.95 * 10**18)),
            "potentially_liquidatable",
        )

    def test_account_with_no_debt(self):
        self.assertEqual(
            classify_account(0, UINT256_MAX),
            "no_debt",
        )

    def test_unexpected_max_health_factor_with_debt(self):
        self.assertEqual(
            classify_account(100, UINT256_MAX),
            "manual_review_unexpected_max_health_factor",
        )


if __name__ == "__main__":
    unittest.main()
