"""Settle predictions into paper trades.

This is the module that decides what counts. It is deliberately the most
conservative code in the project, because it is the one place where a guess
could be turned into a number that looks like profit.

The rules
---------
Given a prediction (recorded at some earlier block) and a fresh look at the
same wallet:

* **Health factor recovered to >= 1.0** -> ``missed``.
  The opportunity is gone. Nothing is credited.

* **Still below 1.0 but no longer profitable after costs** -> ``missed``.
  The bonus shrank, or the position shrank, and the edge disappeared.
  Nothing is credited.

* **Still below 1.0 and still profitable** -> ``confirmed``.
  Credited at the profit *observed now*, not the profit predicted then.
  If the position improved, the credit is smaller. It is never larger.

Gas on a miss
-------------
A real bot that sees an opportunity and submits a transaction pays gas whether
or not it wins the race. So a miss is recorded as a trade with zero realized
profit and the predicted gas cost, giving a net loss of exactly the gas. This
is the conservative assumption: it makes the results worse than a fantasy
version would be, which is the point.

It is a *modelled* assumption, not an observed fact, so every such trade
carries a note saying so. Set ``charge_gas_on_miss=False`` to disable it and
the misses will settle at exactly zero instead.

Expiry
------
A prediction whose wallet cannot be re-read is ``expired`` and produces no
trade at all. It stays visible in the prediction stats so unresolved claims
can never quietly inflate the record.
"""

from __future__ import annotations

from decimal import Decimal

from engines.liquidation.scoring import (
    LiquidationConfig,
    score_position,
)
from paper.ledger import PaperLedger, PaperTrade
from paper.predictions import (
    CONFIRMED,
    EXPIRED,
    MISSED,
    Observation,
    Prediction,
    PredictionLedger,
    PredictionState,
    _dec,
    _money,
)


def _account_health_factor(account: dict) -> str:
    """Pull a health factor out of a normalised account dict."""
    return str(account.get("health_factor", "0"))


def resolve(
    state: PredictionState,
    account: dict | None,
    *,
    config: LiquidationConfig | None = None,
) -> Observation:
    """Decide what happened to one prediction, given a fresh account view.

    ``account`` is a normalised dict with ``health_factor``, ``debt_usd`` and
    ``collateral_usd`` - the same shape ``scanner.account_from_verification``
    produces. Pass ``None`` when the wallet could not be re-read.
    """
    config = config or LiquidationConfig()
    prediction = state.prediction

    if account is None:
        return Observation(
            prediction_id=prediction.prediction_id,
            status=EXPIRED,
            observed_block=None,
            observed_health_factor=None,
            realized_gross_usd="0",
            note="no fresh account data available; prediction left unresolved",
        )

    observed_hf = _dec(_account_health_factor(account), "health_factor")
    observed_block = account.get("block_number")

    # Case 1: the position healed. There was never anything to take.
    if observed_hf >= Decimal("1"):
        return Observation(
            prediction_id=prediction.prediction_id,
            status=MISSED,
            observed_block=observed_block,
            observed_health_factor=str(observed_hf),
            realized_gross_usd="0",
            note=(
                f"health factor recovered to {_money(observed_hf)}; "
                "opportunity no longer existed"
            ),
        )

    # Re-score against the observed position. Note we do NOT reuse the
    # predicted numbers here - that is the whole point.
    rescored = score_position(
        wallet=prediction.wallet,
        health_factor=observed_hf,
        debt_usd=account.get("debt_usd", "0"),
        collateral_usd=account.get("collateral_usd", "0"),
        config=config,
    )

    if not rescored.profitable:
        return Observation(
            prediction_id=prediction.prediction_id,
            status=MISSED,
            observed_block=observed_block,
            observed_health_factor=str(observed_hf),
            realized_gross_usd="0",
            note=(
                "still below 1.0 but no longer profitable after costs "
                f"({rescored.reason or 'edge gone'})"
            ),
        )

    # Case 3: real, still-profitable opportunity. Credit the observed gross
    # (bonus minus slippage); gas is charged separately when the trade is built.
    gross = rescored.bonus_usd - rescored.slippage_usd
    if gross < 0:
        gross = Decimal("0")

    return Observation(
        prediction_id=prediction.prediction_id,
        status=CONFIRMED,
        observed_block=observed_block,
        observed_health_factor=str(observed_hf),
        realized_gross_usd=_money(gross),
        note=(
            f"still liquidatable at {_money(observed_hf)}; credited observed "
            f"gross, not predicted {prediction.expected_net_profit_usd}"
        ),
    )


def to_trade(
    state: PredictionState,
    observation: Observation,
    *,
    charge_gas_on_miss: bool = True,
) -> PaperTrade | None:
    """Convert a resolved prediction into a paper trade, or None.

    Confirmed -> a simulated trade with the observed gross and predicted gas.
    Missed    -> a simulated trade with zero gross and the predicted gas,
                 i.e. a small, real-looking loss.
    Expired   -> None. Nothing happened, so nothing is recorded.
    """
    prediction = state.prediction

    if observation.status == EXPIRED:
        return None

    if observation.status == CONFIRMED:
        # Gas for the observed attempt: the prediction's gas estimate is the
        # only figure we have, and Polygon gas is stable enough that this is a
        # fair model rather than a guess dressed up as data.
        return PaperTrade(
            strategy=prediction.strategy,
            symbol=prediction.symbol,
            notional=prediction.repay_usd,
            expected_profit=prediction.expected_net_profit_usd,
            realized_profit=observation.realized_gross_usd,
            gas_cost=prediction.gas_cost_usd,
            status="simulated",
            note=f"confirmed: {observation.note}",
            prediction_id=prediction.prediction_id,
        )

    # MISSED
    gas = prediction.gas_cost_usd if charge_gas_on_miss else "0"
    note = (
        f"missed: {observation.note}. "
        + (
            "gas charged as modelled cost of a submitted attempt"
            if charge_gas_on_miss
            else "no gas charged (charge_gas_on_miss=False)"
        )
    )
    return PaperTrade(
        strategy=prediction.strategy,
        symbol=prediction.symbol,
        notional=prediction.repay_usd,
        expected_profit=prediction.expected_net_profit_usd,
        realized_profit="0",
        gas_cost=gas,
        status="simulated",
        note=note,
        prediction_id=prediction.prediction_id,
    )


# ---------------------------------------------------------------------------
# Runners
# ---------------------------------------------------------------------------


def record_predictions(
    report: dict,
    prediction_ledger: PredictionLedger,
    *,
    source: str | None = None,
) -> list[Prediction]:
    """Write a prediction for every profitable opportunity in a scan report.

    Only *profitable* opportunities become predictions. A position that is
    liquidatable but loses money after gas is not an opportunity, and counting
    it as one would pad the trade count with things we would never have taken.
    """
    source = source or report.get("source", "scan")
    block_number = report.get("block_number")
    predictions = [
        Prediction.from_opportunity(
            opportunity, source=source, block_number=block_number
        )
        for opportunity in report.get("opportunities", [])
        if opportunity.get("profitable")
    ]
    return prediction_ledger.record_predictions(predictions)


def latest_accounts_by_wallet(directory=None) -> dict[str, dict]:
    """Newest normalised account per wallet, from local verification snapshots.

    Used by the offline observer. Because it keeps the highest block per
    wallet, an offline observation is a genuinely later look at the position
    rather than a replay of the same snapshot.
    """
    from engines.liquidation.scanner import (
        account_from_verification,
        load_verification_snapshots,
    )

    best: dict[str, dict] = {}
    for snapshot in load_verification_snapshots(directory):
        account = account_from_verification(snapshot)
        wallet = account.get("wallet") or ""
        if not wallet:
            continue
        block = account.get("block_number") or 0
        current = best.get(wallet)
        if current is None or block >= (current.get("block_number") or 0):
            best[wallet] = account
    return best


def settle_pending(
    prediction_ledger: PredictionLedger,
    paper_ledger: PaperLedger,
    accounts_by_wallet: dict[str, dict],
    *,
    config: LiquidationConfig | None = None,
    charge_gas_on_miss: bool = True,
    dry_run: bool = False,
    require_newer_block: bool = False,
) -> dict:
    """Observe every pending prediction and settle it.

    ``accounts_by_wallet`` maps a wallet to a fresh normalised account dict.
    Wallets absent from the map are treated as unreadable and expire.

    ``require_newer_block`` refuses to treat a snapshot at or below the
    prediction's own block as an observation. Re-reading the same block tells
    you nothing about what happened next, and accepting it would let every
    prediction confirm itself.

    Already-settled predictions are skipped, and so are predictions already
    present in the paper ledger, so running this twice cannot double-count.
    """
    already_credited = paper_ledger.prediction_ids()
    pending = prediction_ledger.pending()

    summary = {
        "considered": len(pending),
        "confirmed": 0,
        "missed": 0,
        "expired": 0,
        "skipped_already_credited": 0,
        "skipped_stale": 0,
        "trades_written": 0,
        "realized_gross_usd": Decimal("0"),
        "net_usd": Decimal("0"),
        "dry_run": dry_run,
    }

    for state in pending:
        prediction_id = state.prediction.prediction_id

        if prediction_id in already_credited:
            summary["skipped_already_credited"] += 1
            continue

        account = accounts_by_wallet.get(state.prediction.wallet)

        if require_newer_block and account is not None:
            predicted_block = state.prediction.block_number
            observed_block = account.get("block_number")
            if (
                predicted_block is not None
                and observed_block is not None
                and int(observed_block) <= int(predicted_block)
            ):
                summary["skipped_stale"] += 1
                continue

        observation = resolve(state, account, config=config)

        if not dry_run:
            prediction_ledger.record_observation(observation)

        summary[observation.status] += 1

        trade = to_trade(
            state, observation, charge_gas_on_miss=charge_gas_on_miss
        )
        if trade is None:
            continue

        summary["realized_gross_usd"] += _dec(
            observation.realized_gross_usd, "realized_gross_usd"
        )
        summary["net_usd"] += trade.net_profit

        if not dry_run:
            paper_ledger.record(trade)
            summary["trades_written"] += 1

    summary["realized_gross_usd"] = _money(summary["realized_gross_usd"])
    summary["net_usd"] = _money(summary["net_usd"])
    return summary
