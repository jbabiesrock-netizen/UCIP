"""Tests for the prediction -> observation -> settlement loop.

These tests exist to pin down the one property that matters: a prediction can
never become profit without a later observation that says the opportunity was
still real. If any of these fail, the platform can lie about its own record.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from engines.liquidation.scoring import LiquidationConfig, score_position
from paper.ledger import PaperLedger, PaperTrade
from paper.predictions import (
    CONFIRMED,
    EXPIRED,
    MISSED,
    PENDING,
    Observation,
    Prediction,
    PredictionLedger,
    PredictionState,
)
from paper.settlement import (
    latest_accounts_by_wallet,
    record_predictions,
    resolve,
    settle_pending,
    to_trade,
)

WALLET = "0xaaaa000000000000000000000000000000000001"


def make_prediction(**overrides) -> Prediction:
    data = dict(
        wallet=WALLET,
        health_factor="0.96",
        debt_usd="120000",
        collateral_usd="118000",
        repay_usd="50000",
        expected_net_profit_usd="1999.5",
        gas_cost_usd="0.5",
        block_number=1000,
        source="test",
    )
    data.update(overrides)
    return Prediction(**data)


def make_state(**overrides) -> PredictionState:
    return PredictionState(prediction=make_prediction(**overrides))


def account(hf: str, debt: str = "120000", collateral: str = "118000", block=1100):
    return {
        "wallet": WALLET,
        "health_factor": hf,
        "debt_usd": debt,
        "collateral_usd": collateral,
        "block_number": block,
    }


# ---------------------------------------------------------------------------
# Prediction record
# ---------------------------------------------------------------------------


def test_prediction_rejects_empty_wallet():
    with pytest.raises(ValueError, match="wallet"):
        Prediction(wallet="  ")


def test_prediction_rejects_negative_money():
    with pytest.raises(ValueError, match="debt_usd"):
        Prediction(wallet=WALLET, debt_usd="-1")


def test_prediction_rejects_non_numeric():
    with pytest.raises(ValueError, match="health_factor"):
        Prediction(wallet=WALLET, health_factor="not-a-number")


def test_prediction_roundtrips_through_dict():
    original = make_prediction()
    restored = Prediction.from_dict(original.to_dict())
    assert restored == original


def test_from_opportunity_accepts_object():
    opportunity = score_position(
        wallet=WALLET,
        health_factor="0.96",
        debt_usd="120000",
        collateral_usd="118000",
        config=LiquidationConfig(),
    )
    prediction = Prediction.from_opportunity(opportunity, block_number=1000)
    assert prediction.wallet == WALLET
    assert Decimal(prediction.expected_net_profit_usd) == opportunity.net_profit_usd
    assert prediction.block_number == 1000


def test_from_opportunity_accepts_dict():
    opportunity = score_position(
        wallet=WALLET,
        health_factor="0.96",
        debt_usd="120000",
        collateral_usd="118000",
        config=LiquidationConfig(),
    )
    prediction = Prediction.from_opportunity(opportunity.to_dict())
    assert prediction.wallet == WALLET
    assert Decimal(prediction.expected_net_profit_usd) == opportunity.net_profit_usd


# ---------------------------------------------------------------------------
# Event log
# ---------------------------------------------------------------------------


def test_ledger_records_pending_prediction(tmp_path):
    ledger = PredictionLedger(tmp_path / "p.jsonl")
    ledger.record_prediction(make_prediction())

    states = ledger.states()
    assert len(states) == 1
    assert states[0].status == PENDING
    assert states[0].settled is False
    assert len(ledger.pending()) == 1


def test_observation_folds_onto_prediction(tmp_path):
    ledger = PredictionLedger(tmp_path / "p.jsonl")
    prediction = ledger.record_prediction(make_prediction())
    ledger.record_observation(
        Observation(
            prediction_id=prediction.prediction_id,
            status=CONFIRMED,
            realized_gross_usd="2000",
        )
    )

    states = ledger.states()
    assert states[0].status == CONFIRMED
    assert states[0].realized_gross == Decimal("2000")
    assert ledger.pending() == []


def test_log_is_append_only_two_lines(tmp_path):
    path = tmp_path / "p.jsonl"
    ledger = PredictionLedger(path)
    prediction = ledger.record_prediction(make_prediction())
    ledger.record_observation(
        Observation(prediction_id=prediction.prediction_id, status=MISSED)
    )

    lines = [line for line in path.read_text().splitlines() if line.strip()]
    assert len(lines) == 2
    assert json.loads(lines[0])["event"] == "prediction"
    assert json.loads(lines[1])["event"] == "observation"


def test_observation_for_unknown_prediction_is_rejected(tmp_path):
    ledger = PredictionLedger(tmp_path / "p.jsonl")
    ledger.record_observation(Observation(prediction_id="ghost", status=MISSED))
    with pytest.raises(ValueError, match="unknown prediction_id"):
        ledger.states()


def test_unknown_event_type_is_rejected(tmp_path):
    path = tmp_path / "p.jsonl"
    path.write_text(json.dumps({"event": "mystery"}) + "\n")
    with pytest.raises(ValueError, match="unknown prediction-log event"):
        PredictionLedger(path).states()


def test_stats_computes_hit_rate_over_resolved_only(tmp_path):
    ledger = PredictionLedger(tmp_path / "p.jsonl")
    a = ledger.record_prediction(make_prediction())
    b = ledger.record_prediction(make_prediction())
    ledger.record_prediction(make_prediction())  # stays pending
    ledger.record_observation(
        Observation(prediction_id=a.prediction_id, status=CONFIRMED, realized_gross_usd="2000")
    )
    ledger.record_observation(
        Observation(prediction_id=b.prediction_id, status=MISSED)
    )

    stats = ledger.stats()
    assert stats["predictions"] == 3
    assert stats["pending"] == 1
    assert stats["resolved"] == 2
    assert stats["hit_rate"] == pytest.approx(0.5)


def test_stats_with_nothing_resolved_has_zero_hit_rate(tmp_path):
    ledger = PredictionLedger(tmp_path / "p.jsonl")
    ledger.record_prediction(make_prediction())
    assert ledger.stats()["hit_rate"] == 0.0


# ---------------------------------------------------------------------------
# Resolution rules
# ---------------------------------------------------------------------------


def test_recovered_health_factor_is_a_miss():
    observation = resolve(make_state(), account("1.062"))
    assert observation.status == MISSED
    assert Decimal(observation.realized_gross_usd) == 0
    assert "recovered" in observation.note


def test_still_liquidatable_and_profitable_confirms():
    observation = resolve(make_state(), account("0.941"))
    assert observation.status == CONFIRMED
    assert Decimal(observation.realized_gross_usd) > 0


def test_confirmed_credit_uses_observed_not_predicted_profit():
    # Predicted against a $120k debt; by observation the borrower has repaid
    # most of it, so the liquidatable slice is much smaller. The credit must
    # follow the observed position, not the prediction.
    state = make_state(debt_usd="120000", expected_net_profit_usd="1999.5")
    observation = resolve(state, account("0.96", debt="30000", collateral="29000"))

    assert observation.status == CONFIRMED
    credited = Decimal(observation.realized_gross_usd)
    assert credited > 0
    assert credited < Decimal("1999.5")
    assert "credited observed gross" in observation.note


def test_credit_tracks_observed_position_size():
    # Same health factor, two different position sizes: the credit must scale
    # with the position that was actually observed.
    small = resolve(make_state(), account("0.96", debt="30000", collateral="29000"))
    large = resolve(make_state(), account("0.96", debt="120000", collateral="118000"))
    assert Decimal(small.realized_gross_usd) < Decimal(large.realized_gross_usd)


def test_still_liquidatable_but_unprofitable_is_a_miss():
    # Tiny debt: the 5% bonus cannot cover the $0.50 gas.
    state = make_state(debt_usd="120000")
    observation = resolve(state, account("0.95", debt="5", collateral="4"))
    assert observation.status == MISSED
    assert Decimal(observation.realized_gross_usd) == 0
    assert "no longer profitable" in observation.note


def test_missing_account_expires():
    observation = resolve(make_state(), None)
    assert observation.status == EXPIRED
    assert Decimal(observation.realized_gross_usd) == 0


# ---------------------------------------------------------------------------
# Trade construction
# ---------------------------------------------------------------------------


def test_confirmed_trade_credits_observed_gross_and_gas():
    state = make_state()
    observation = Observation(
        prediction_id=state.prediction.prediction_id,
        status=CONFIRMED,
        realized_gross_usd="2000",
    )
    trade = to_trade(state, observation)
    assert trade is not None
    assert trade.realized_profit == "2000"
    assert trade.gas_cost == "0.5"
    assert trade.net_profit == Decimal("1999.5")
    assert trade.prediction_id == state.prediction.prediction_id


def test_missed_trade_is_a_small_real_loss():
    state = make_state()
    observation = Observation(
        prediction_id=state.prediction.prediction_id, status=MISSED
    )
    trade = to_trade(state, observation)
    assert trade is not None
    assert trade.realized_profit == "0"
    assert trade.net_profit == Decimal("-0.5")
    assert "modelled" in trade.note


def test_missed_trade_can_skip_gas():
    state = make_state()
    observation = Observation(
        prediction_id=state.prediction.prediction_id, status=MISSED
    )
    trade = to_trade(state, observation, charge_gas_on_miss=False)
    assert trade.net_profit == Decimal("0")


def test_expired_prediction_produces_no_trade():
    state = make_state()
    observation = Observation(
        prediction_id=state.prediction.prediction_id, status=EXPIRED
    )
    assert to_trade(state, observation) is None


# ---------------------------------------------------------------------------
# Settlement runner
# ---------------------------------------------------------------------------


def test_record_predictions_only_takes_profitable_opportunities(tmp_path):
    good = score_position(
        wallet="0xgood",
        health_factor="0.96",
        debt_usd="120000",
        collateral_usd="118000",
        config=LiquidationConfig(),
    )
    bad = score_position(
        wallet="0xbad",
        health_factor="1.5",
        debt_usd="120000",
        collateral_usd="200000",
        config=LiquidationConfig(),
    )
    report = {
        "source": "test",
        "block_number": 1000,
        "opportunities": [good.to_dict(), bad.to_dict()],
    }

    ledger = PredictionLedger(tmp_path / "p.jsonl")
    recorded = record_predictions(report, ledger)

    assert len(recorded) == 1
    assert recorded[0].wallet == "0xgood"
    assert recorded[0].block_number == 1000


def test_settle_pending_writes_one_trade_per_resolved_prediction(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    a = prediction_ledger.record_prediction(make_prediction(wallet="0xaaa"))
    b = prediction_ledger.record_prediction(make_prediction(wallet="0xbbb"))

    accounts = {
        "0xaaa": account("0.941"),
        "0xbbb": account("1.062"),
    }
    summary = settle_pending(prediction_ledger, paper_ledger, accounts)

    assert summary["confirmed"] == 1
    assert summary["missed"] == 1
    assert summary["trades_written"] == 2
    assert len(paper_ledger.trades()) == 2
    assert {t.prediction_id for t in paper_ledger.trades()} == {
        a.prediction_id,
        b.prediction_id,
    }


def test_settle_pending_cannot_double_credit(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    prediction_ledger.record_prediction(make_prediction(wallet="0xaaa"))
    accounts = {"0xaaa": account("0.941")}

    settle_pending(prediction_ledger, paper_ledger, accounts)
    first = paper_ledger.metrics()["total_trades"]

    # Force a second pass by re-appending the same prediction event.
    settle_pending(prediction_ledger, paper_ledger, accounts)
    assert paper_ledger.metrics()["total_trades"] == first == 1


def test_settle_pending_skips_already_credited_prediction(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    prediction = prediction_ledger.record_prediction(make_prediction(wallet="0xaaa"))
    paper_ledger.record(
        PaperTrade(
            strategy="liquidation",
            symbol="USD",
            notional="50000",
            expected_profit="1999.5",
            realized_profit="2000",
            gas_cost="0.5",
            prediction_id=prediction.prediction_id,
        )
    )

    summary = settle_pending(
        prediction_ledger, paper_ledger, {"0xaaa": account("0.941")}
    )
    assert summary["skipped_already_credited"] == 1
    assert summary["trades_written"] == 0
    assert len(paper_ledger.trades()) == 1


def test_settle_pending_refuses_stale_observation(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    prediction_ledger.record_prediction(make_prediction(wallet="0xaaa", block_number=1100))
    # Same block as the prediction: proves nothing about what happened next.
    summary = settle_pending(
        prediction_ledger,
        paper_ledger,
        {"0xaaa": account("0.941", block=1100)},
        require_newer_block=True,
    )

    assert summary["skipped_stale"] == 1
    assert summary["trades_written"] == 0
    assert len(prediction_ledger.pending()) == 1


def test_settle_pending_accepts_newer_observation(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    prediction_ledger.record_prediction(make_prediction(wallet="0xaaa", block_number=1000))
    summary = settle_pending(
        prediction_ledger,
        paper_ledger,
        {"0xaaa": account("0.941", block=1100)},
        require_newer_block=True,
    )

    assert summary["skipped_stale"] == 0
    assert summary["trades_written"] == 1


def test_dry_run_writes_nothing(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    prediction_ledger.record_prediction(make_prediction(wallet="0xaaa"))
    summary = settle_pending(
        prediction_ledger,
        paper_ledger,
        {"0xaaa": account("0.941")},
        dry_run=True,
    )

    assert summary["dry_run"] is True
    assert summary["trades_written"] == 0
    assert paper_ledger.trades() == []
    assert len(prediction_ledger.pending()) == 1


def test_unreadable_wallet_expires_and_writes_no_trade(tmp_path):
    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")

    prediction_ledger.record_prediction(make_prediction(wallet="0xaaa"))
    summary = settle_pending(prediction_ledger, paper_ledger, {})

    assert summary["expired"] == 1
    assert summary["trades_written"] == 0
    assert paper_ledger.trades() == []


# ---------------------------------------------------------------------------
# Fixture-driven end-to-end
# ---------------------------------------------------------------------------


def test_fixture_loop_confirms_one_and_misses_one(tmp_path):
    """The shipped fixture must produce exactly one win and one loss."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "data" / "samples" / "paper_loop"
    prediction_dir = root / "prediction"
    observation_dir = root / "observation"
    assert prediction_dir.exists(), "paper_loop fixture is missing"

    from engines.liquidation.scanner import scan_from_local_snapshots

    report, _ = scan_from_local_snapshots(
        persist=False, snapshots_dir=prediction_dir
    )
    assert report["counts"]["profitable"] == 2

    prediction_ledger = PredictionLedger(tmp_path / "p.jsonl")
    paper_ledger = PaperLedger(tmp_path / "l.jsonl")
    record_predictions(report, prediction_ledger)
    assert len(prediction_ledger.pending()) == 2

    accounts = latest_accounts_by_wallet(observation_dir)
    summary = settle_pending(
        prediction_ledger, paper_ledger, accounts, require_newer_block=True
    )

    assert summary["confirmed"] == 1
    assert summary["missed"] == 1
    assert summary["trades_written"] == 2

    metrics = paper_ledger.metrics()
    assert metrics["total_trades"] == 2
    assert metrics["wins"] == 1
    assert metrics["losses"] == 1
    assert metrics["win_rate"] == pytest.approx(0.5)
    # The predicted total was 3599; reality must deliver less than that.
    assert metrics["gross_net_profit"] < 3599


def test_latest_accounts_by_wallet_keeps_highest_block(tmp_path):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "data" / "samples" / "paper_loop"
    accounts = latest_accounts_by_wallet(root / "prediction")
    assert len(accounts) == 2
    assert all(a["block_number"] == 1000 for a in accounts.values())


# ---------------------------------------------------------------------------
# Regression: score must appear in the serialised opportunity
# ---------------------------------------------------------------------------


def test_opportunity_to_dict_includes_score():
    opportunity = score_position(
        wallet=WALLET,
        health_factor="0.96",
        debt_usd="120000",
        collateral_usd="118000",
        config=LiquidationConfig(),
    )
    data = opportunity.to_dict()
    assert "score" in data
    assert Decimal(data["score"]) == opportunity.score
