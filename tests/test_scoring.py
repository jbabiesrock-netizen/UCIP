"""Tests for liquidation scoring economics."""

from decimal import Decimal

import pytest

from engines.liquidation.scoring import (
    LiquidationConfig,
    close_factor_for,
    rank,
    score_position,
)


def test_healthy_account_is_not_liquidatable():
    opportunity = score_position("0xabc", "1.25", "10000", "20000")
    assert opportunity.liquidatable is False
    assert opportunity.profitable is False
    assert opportunity.reason == "healthy"
    assert opportunity.net_profit_usd == Decimal("0")


def test_zero_debt_is_not_liquidatable():
    opportunity = score_position("0xabc", "0.5", "0", "20000")
    assert opportunity.liquidatable is False
    assert opportunity.reason == "no_debt"


def test_close_factor_is_full_below_095():
    assert close_factor_for(Decimal("0.94")) == Decimal("1")
    assert close_factor_for(Decimal("0.95")) == Decimal("0.5")
    assert close_factor_for(Decimal("0.99")) == Decimal("0.5")


def test_deep_underwater_position_repays_full_debt():
    opportunity = score_position("0xabc", "0.90", "1000", "5000")
    assert opportunity.liquidatable is True
    assert opportunity.close_factor == Decimal("1")
    assert opportunity.repay_usd == Decimal("1000")
    # 5% bonus - 1% slippage - $0.50 gas
    assert opportunity.bonus_usd == Decimal("50.0")
    assert opportunity.slippage_usd == Decimal("10.0")
    assert opportunity.net_profit_usd == Decimal("39.50")
    assert opportunity.profitable is True


def test_shallow_position_uses_half_close_factor():
    opportunity = score_position("0xabc", "0.98", "1000", "5000")
    assert opportunity.close_factor == Decimal("0.5")
    assert opportunity.repay_usd == Decimal("500")


def test_repay_is_capped_by_position_value():
    opportunity = score_position("0xabc", "0.90", "100000", "300")
    assert opportunity.repay_usd == Decimal("300")


def test_repay_respects_max_position_config():
    config = LiquidationConfig(max_position_usd=Decimal("1000"))
    opportunity = score_position("0xabc", "0.90", "50000", "90000", config)
    assert opportunity.repay_usd == Decimal("1000")


def test_dust_is_not_profitable():
    config = LiquidationConfig(min_net_profit_usd=Decimal("5"))
    # repay 100 -> bonus 5 - slippage 1 - gas 0.5 = 3.5 < 5
    opportunity = score_position("0xabc", "0.90", "100", "5000", config)
    assert opportunity.profitable is False
    assert opportunity.reason == "below_min_net_profit"


def test_negative_debt_rejected():
    with pytest.raises(ValueError):
        score_position("0xabc", "0.9", "-1", "100")


def test_config_rejects_out_of_range_bonus():
    with pytest.raises(ValueError):
        LiquidationConfig(liquidation_bonus=Decimal("1.5"))


def test_score_scales_with_urgency():
    near = score_position("0xa", "0.90", "1000", "5000")
    far = score_position("0xb", "0.99", "1000", "5000")
    assert near.score > far.score


def test_unprofitable_scores_zero():
    config = LiquidationConfig(min_net_profit_usd=Decimal("1000"))
    opportunity = score_position("0xa", "0.90", "1000", "5000", config)
    assert opportunity.score == Decimal("0")


def test_rank_puts_profitable_first():
    profitable = score_position("0xa", "0.90", "1000", "5000")
    unprofitable = score_position("0xb", "0.90", "100", "5000")
    healthy = score_position("0xc", "1.5", "1000", "5000")

    ordered = rank([healthy, unprofitable, profitable])
    assert ordered[0].wallet == "0xa"
    assert ordered[-1].profitable is False
    assert ordered[-1].wallet == "0xc"


def test_to_dict_is_json_safe():
    import json

    opportunity = score_position("0xa", "0.90", "1000", "5000")
    payload = opportunity.to_dict()
    assert json.loads(json.dumps(payload))["net_profit_usd"] == "39.5"
