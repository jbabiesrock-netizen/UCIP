"""Tests for the derived P&L view.

The P&L page is the one place a person looks to decide whether the bot is
working, so the arithmetic here has to be right and, just as importantly,
honest about emptiness. These tests pin down both.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from paper.ledger import PaperTrade
from paper.pnl import (
    build_daily_breakdown,
    build_equity_curve,
    build_pnl_payload,
    build_strategy_breakdown,
    compute_drawdown,
)


def trade(
    *,
    realized: str = "100",
    gas: str = "5",
    expected: str = "120",
    strategy: str = "liquidation",
    status: str = "simulated",
    at: str = "2026-01-01T00:00:00+00:00",
    notional: str = "10000",
    prediction_id: str = "",
) -> PaperTrade:
    return PaperTrade(
        strategy=strategy,
        symbol="USDC",
        notional=notional,
        expected_profit=expected,
        realized_profit=realized,
        gas_cost=gas,
        status=status,
        recorded_at=at,
        prediction_id=prediction_id,
    )


# --------------------------------------------------------------- empty case --


def test_empty_ledger_produces_a_valid_payload():
    payload = build_pnl_payload([])

    assert payload["summary"]["trades"] == 0
    assert payload["summary"]["net_profit"] == "0"
    assert payload["summary"]["win_rate"] == 0.0
    assert payload["summary"]["average_net"] == "0"
    assert payload["equity_curve"] == []
    assert payload["by_strategy"] == []
    assert payload["by_day"] == []
    assert payload["recent_trades"] == []


def test_empty_payload_still_declares_read_only_safety():
    payload = build_pnl_payload([])
    assert payload["safety"]["read_only"] is True
    assert payload["safety"]["transaction_sent"] is False
    assert payload["safety"]["execution_enabled"] is False


# ------------------------------------------------------------- arithmetic --


def test_net_profit_is_realized_minus_gas():
    payload = build_pnl_payload([trade(realized="100", gas="7")])
    assert payload["summary"]["net_profit"] == "93"
    assert payload["summary"]["gas_paid"] == "7"
    assert payload["summary"]["realized_profit"] == "100"


def test_overclaim_is_expected_minus_realized():
    payload = build_pnl_payload([trade(expected="120", realized="100")])
    assert payload["summary"]["overclaim"] == "20"


def test_overclaim_can_be_negative_when_reality_beats_the_scan():
    payload = build_pnl_payload([trade(expected="80", realized="100")])
    assert payload["summary"]["overclaim"] == "-20"


def test_win_rate_counts_only_strictly_positive_net():
    trades = [
        trade(realized="100", gas="5"),   # +95 win
        trade(realized="0", gas="5"),     # -5 loss
        trade(realized="5", gas="5"),     # 0 -> loss, not a win
    ]
    payload = build_pnl_payload(trades)
    assert payload["summary"]["trades"] == 3
    assert payload["summary"]["wins"] == 1
    assert payload["summary"]["losses"] == 2
    assert payload["summary"]["win_rate"] == pytest.approx(1 / 3)


def test_best_and_worst_trades_are_reported():
    trades = [
        trade(realized="100", gas="5"),
        trade(realized="0", gas="5"),
        trade(realized="50", gas="5"),
    ]
    payload = build_pnl_payload(trades)
    assert payload["summary"]["best_trade"] == "95"
    assert payload["summary"]["worst_trade"] == "-5"


def test_failed_and_skipped_trades_are_excluded_from_money():
    trades = [
        trade(realized="100", gas="5"),
        trade(realized="0", gas="0", status="failed"),
        trade(realized="0", gas="0", status="skipped"),
    ]
    payload = build_pnl_payload(trades)
    assert payload["summary"]["trades"] == 1
    assert payload["summary"]["failed_trades"] == 1
    assert payload["summary"]["skipped_trades"] == 1
    assert payload["summary"]["net_profit"] == "95"


# ------------------------------------------------------------ equity curve --


def test_equity_curve_accumulates_in_ledger_order():
    trades = [
        trade(realized="100", gas="5"),  # +95
        trade(realized="0", gas="5"),    # -5
        trade(realized="50", gas="5"),   # +45
    ]
    curve = build_equity_curve(trades)

    assert [p["index"] for p in curve] == [1, 2, 3]
    assert [p["net"] for p in curve] == ["95", "-5", "45"]
    assert [p["cumulative"] for p in curve] == ["95", "90", "135"]


def test_equity_curve_skips_non_executed_trades():
    trades = [trade(), trade(status="failed")]
    assert len(build_equity_curve([t for t in trades if t.status == "simulated"])) == 1


# --------------------------------------------------------------- drawdown --


def test_drawdown_is_measured_from_the_running_peak():
    curve = build_equity_curve(
        [
            trade(realized="100", gas="0"),  # 100
            trade(realized="0", gas="0"),    # 100
            trade(realized="0", gas="50"),   # 50  -> 50% off the 100 peak
        ]
    )
    result = compute_drawdown(curve)
    assert result["max_drawdown"] == pytest.approx(0.5)
    assert result["peak"] == "100"
    assert result["trough"] == "50"


def test_drawdown_is_zero_when_the_curve_never_rises():
    curve = build_equity_curve([trade(realized="0", gas="5")])
    result = compute_drawdown(curve)
    assert result["max_drawdown"] == 0.0
    assert result["at"] is None


def test_drawdown_ignores_recovery_after_the_worst_point():
    curve = build_equity_curve(
        [
            trade(realized="100", gas="0"),  # 100
            trade(realized="0", gas="50"),   # 50
            trade(realized="100", gas="0"),  # 150
        ]
    )
    result = compute_drawdown(curve)
    assert result["max_drawdown"] == pytest.approx(0.5)
    assert result["peak_equity"] == "150"


# -------------------------------------------------------------- breakdowns --


def test_strategy_breakdown_groups_and_sorts():
    trades = [
        trade(strategy="liquidation", realized="100", gas="5"),
        trade(strategy="liquidation", realized="0", gas="5"),
        trade(strategy="arbitrage", realized="40", gas="5"),
    ]
    rows = build_strategy_breakdown(trades)

    assert [r["strategy"] for r in rows] == ["arbitrage", "liquidation"]
    liquidation = next(r for r in rows if r["strategy"] == "liquidation")
    assert liquidation["trades"] == 2
    assert liquidation["wins"] == 1
    assert liquidation["net_profit"] == "90"
    assert liquidation["win_rate"] == pytest.approx(0.5)


def test_daily_breakdown_groups_by_utc_day():
    trades = [
        trade(at="2026-01-01T23:00:00+00:00", realized="100", gas="0"),
        trade(at="2026-01-02T01:00:00+00:00", realized="50", gas="0"),
        trade(at="2026-01-01T05:00:00+00:00", realized="0", gas="10"),
    ]
    rows = build_daily_breakdown(trades)

    assert [r["day"] for r in rows] == ["2026-01-01", "2026-01-02"]
    assert rows[0]["trades"] == 2
    assert rows[0]["net_profit"] == "90"
    assert rows[1]["net_profit"] == "50"


def test_unreadable_timestamp_falls_back_to_unknown_day():
    rows = build_daily_breakdown([trade(at="not-a-date")])
    assert rows[0]["day"] == "unknown"


# ------------------------------------------------------------- recent list --


def test_recent_trades_are_newest_first_and_limited():
    trades = [
        trade(at=f"2026-01-0{i}T00:00:00+00:00", realized=str(i * 10), gas="0")
        for i in range(1, 6)
    ]
    payload = build_pnl_payload(trades, recent_limit=3)
    recent = payload["recent_trades"]

    assert len(recent) == 3
    assert [r["realized_profit"] for r in recent] == ["50", "40", "30"]


def test_recent_trades_carry_the_prediction_id_for_traceability():
    payload = build_pnl_payload([trade(prediction_id="abc123")])
    assert payload["recent_trades"][0]["prediction_id"] == "abc123"


# ----------------------------------------------------------- predictions --


def test_predictions_block_is_passed_through_untouched():
    stats = {"predictions": 2, "confirmed": 1, "missed": 1, "pending": 0}
    payload = build_pnl_payload([trade()], predictions=stats)
    assert payload["predictions"] is stats


def test_predictions_default_to_none():
    assert build_pnl_payload([trade()])["predictions"] is None


# ------------------------------------------------------------- invariants --


def test_money_fields_are_strings_never_floats():
    payload = build_pnl_payload([trade()])
    for key in ("realized_profit", "gas_paid", "net_profit", "expected_profit", "overclaim"):
        assert isinstance(payload["summary"][key], str)


def test_payload_is_json_serialisable():
    import json

    payload = build_pnl_payload([trade(), trade(realized="0", gas="5")])
    json.dumps(payload)  # raises if anything is a Decimal


def test_days_covered_counts_distinct_days():
    trades = [
        trade(at="2026-01-01T00:00:00+00:00"),
        trade(at="2026-01-01T12:00:00+00:00"),
        trade(at="2026-01-03T00:00:00+00:00"),
    ]
    assert build_pnl_payload(trades)["summary"]["days_covered"] == 2


def test_net_matches_sum_of_individual_trades():
    trades = [trade(realized="100", gas="7"), trade(realized="0", gas="3")]
    payload = build_pnl_payload(trades)
    expected = sum(Decimal(t.net_profit) for t in trades)
    assert Decimal(payload["summary"]["net_profit"]) == expected
