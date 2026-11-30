import json
from decimal import Decimal

import pytest

from paper.gate import GateCriteria, GraduationGate
from paper.ledger import PaperLedger, PaperTrade


def make_trade(**overrides):
    base = dict(
        strategy="liquidation",
        symbol="WETH",
        notional="1000",
        expected_profit="12",
        realized_profit="10",
        gas_cost="2",
    )
    base.update(overrides)
    return PaperTrade(**base)


def test_net_profit_is_realized_minus_gas():
    trade = make_trade(realized_profit="10", gas_cost="3.5")
    assert trade.net_profit == Decimal("6.5")


def test_rejects_negative_amounts():
    with pytest.raises(ValueError):
        make_trade(gas_cost="-1")


def test_rejects_unknown_status():
    with pytest.raises(ValueError):
        make_trade(status="live")


def test_rejects_blank_strategy():
    with pytest.raises(ValueError):
        make_trade(strategy="   ")


def test_ledger_roundtrip(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.jsonl")
    ledger.record(make_trade())
    ledger.record(make_trade(realized_profit="4", gas_cost="1"))

    trades = ledger.trades()
    assert len(trades) == 2
    assert trades[0].symbol == "WETH"
    assert ledger.metrics()["total_trades"] == 2


def test_ledger_is_append_only_lines(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = PaperLedger(path)
    ledger.record(make_trade())
    ledger.record(make_trade())
    lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
    assert len(lines) == 2
    assert all(json.loads(ln)["strategy"] == "liquidation" for ln in lines)


def test_metrics_win_rate_and_drawdown(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.jsonl")
    ledger.record(make_trade(realized_profit="10", gas_cost="2"))  # +8
    ledger.record(make_trade(realized_profit="0", gas_cost="5"))   # -5
    ledger.record(make_trade(realized_profit="20", gas_cost="2"))  # +18

    metrics = ledger.metrics()
    assert metrics["total_trades"] == 3
    assert metrics["wins"] == 2
    assert metrics["win_rate"] == pytest.approx(2 / 3)
    assert metrics["gross_net_profit"] == pytest.approx(21.0)
    # equity: 8 -> 3 -> 21 ; peak 8, trough 3 => dd 5/8
    assert metrics["max_drawdown"] == pytest.approx(5 / 8)


def test_failed_trades_excluded_from_executed(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.jsonl")
    ledger.record(make_trade())
    ledger.record(make_trade(status="failed", realized_profit="0"))
    metrics = ledger.metrics()
    assert metrics["total_trades"] == 1
    assert metrics["failed_trades"] == 1
    assert metrics["failed_ratio"] == pytest.approx(0.5)


def test_gate_fails_on_empty_ledger(tmp_path):
    ledger = PaperLedger(tmp_path / "ledger.jsonl")
    result = GraduationGate().evaluate(ledger.metrics())
    assert result.passed is False
    # An empty ledger has nothing to fail on drawdown/failed-ratio, but it can
    # never satisfy the activity, profitability, or diversity criteria.
    failing = {c.name for c in result.failures}
    assert failing == {
        "Days of paper trading",
        "Executed paper trades",
        "Win rate",
        "Net profit after gas",
        "Distinct strategies tested",
    }


def test_gate_passes_when_all_criteria_met():
    metrics = {
        "days_covered": 30,
        "total_trades": 200,
        "win_rate": 0.62,
        "gross_net_profit": 150.0,
        "max_drawdown": 0.08,
        "failed_ratio": 0.02,
        "strategies": ["liquidation"],
    }
    result = GraduationGate().evaluate(metrics)
    assert result.passed is True
    assert result.failures == []


def test_gate_blocks_on_drawdown():
    metrics = {
        "days_covered": 30,
        "total_trades": 200,
        "win_rate": 0.62,
        "gross_net_profit": 150.0,
        "max_drawdown": 0.40,
        "failed_ratio": 0.02,
        "strategies": ["liquidation"],
    }
    result = GraduationGate(GateCriteria(max_drawdown=0.15)).evaluate(metrics)
    assert result.passed is False
    assert [c.name for c in result.failures] == ["Max drawdown"]


def test_criteria_validation():
    with pytest.raises(ValueError):
        GateCriteria(max_drawdown=1.5)
    with pytest.raises(ValueError):
        GateCriteria(min_days=-1)


def test_corrupt_ledger_line_raises(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"strategy": "x", "symbol": "y"}\n')
    with pytest.raises(ValueError):
        PaperLedger(path).trades()
