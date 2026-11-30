"""Append-only prediction ledger.

The paper ledger records *trades*. This module records *predictions* - the
thing that has to exist before a trade can honestly be counted.

Why this is a separate file
---------------------------
A scanner produces an opportunity: "at block B, wallet W is liquidatable and
liquidating it would net $X". That is a claim about the future, not a result.
The mistake every optimistic bot makes is to write $X straight into the P&L,
which turns a guess into a number that looks like evidence.

So the flow is deliberately three steps:

1. ``scan --paper`` writes a **prediction** with status ``pending``.
2. ``paper observe`` re-reads the same wallet later and writes an
   **observation**: confirmed, missed, or expired.
3. Only then does anything reach the paper ledger, and only at the profit
   *actually observed* - never the profit originally hoped for.

Design rules, same as the rest of the platform:

- Money is Decimal, never float.
- The log is append-only. Observations are new events, never edits, so a
  prediction's history stays auditable even after it is resolved.
- Unknown statuses are rejected at construction time.
- No network, no wallet, no keys.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

PENDING = "pending"
CONFIRMED = "confirmed"
MISSED = "missed"
EXPIRED = "expired"

TERMINAL_STATUSES = (CONFIRMED, MISSED, EXPIRED)
ALL_STATUSES = (PENDING,) + TERMINAL_STATUSES

EVENT_PREDICTION = "prediction"
EVENT_OBSERVATION = "observation"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dec(value, name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric, got {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def _money(value: Decimal) -> str:
    """Fixed-point text with no trailing-zero noise, for stable diffs."""
    text = format(value.quantize(Decimal("0.000001")), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


@dataclass(frozen=True)
class Prediction:
    """A claim that an opportunity exists, recorded before the outcome."""

    wallet: str
    strategy: str = "liquidation"
    symbol: str = "USD"
    block_number: int | None = None
    health_factor: str = "0"
    debt_usd: str = "0"
    collateral_usd: str = "0"
    repay_usd: str = "0"
    expected_net_profit_usd: str = "0"
    gas_cost_usd: str = "0"
    source: str = "unknown"
    predicted_at: str = field(default_factory=_utc_now)
    prediction_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def __post_init__(self) -> None:
        if not self.wallet.strip():
            raise ValueError("wallet must not be empty")
        if not self.strategy.strip():
            raise ValueError("strategy must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        for name in (
            "health_factor",
            "debt_usd",
            "collateral_usd",
            "repay_usd",
            "expected_net_profit_usd",
            "gas_cost_usd",
        ):
            value = _dec(getattr(self, name), name)
            if value < 0:
                raise ValueError(f"{name} must not be negative")

    @property
    def expected_net_profit(self) -> Decimal:
        return _dec(self.expected_net_profit_usd, "expected_net_profit_usd")

    def to_dict(self) -> dict:
        return {
            "prediction_id": self.prediction_id,
            "wallet": self.wallet,
            "strategy": self.strategy,
            "symbol": self.symbol,
            "block_number": self.block_number,
            "health_factor": self.health_factor,
            "debt_usd": self.debt_usd,
            "collateral_usd": self.collateral_usd,
            "repay_usd": self.repay_usd,
            "expected_net_profit_usd": self.expected_net_profit_usd,
            "gas_cost_usd": self.gas_cost_usd,
            "source": self.source,
            "predicted_at": self.predicted_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Prediction":
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})

    @classmethod
    def from_opportunity(
        cls, opportunity, *, source: str = "scan", block_number: int | None = None
    ) -> "Prediction":
        """Build a prediction from a LiquidationOpportunity or its dict form.

        Accepting both matters: the scanner hands back objects, but a persisted
        report hands back dicts, and a prediction must be recordable from
        either without a second code path.
        """

        def field(name: str, default: str = "0"):
            if isinstance(opportunity, dict):
                return opportunity.get(name, default)
            return getattr(opportunity, name, default)

        return cls(
            wallet=str(field("wallet", "")),
            strategy="liquidation",
            symbol="USD",
            block_number=block_number,
            health_factor=str(field("health_factor")),
            debt_usd=str(field("debt_usd")),
            collateral_usd=str(field("collateral_usd")),
            repay_usd=str(field("repay_usd")),
            expected_net_profit_usd=str(field("net_profit_usd")),
            gas_cost_usd=str(field("gas_usd")),
            source=source,
        )


@dataclass(frozen=True)
class Observation:
    """What actually happened to a prediction when it was re-checked."""

    prediction_id: str
    status: str
    observed_at: str = field(default_factory=_utc_now)
    observed_block: int | None = None
    observed_health_factor: str | None = None
    realized_gross_usd: str = "0"
    note: str = ""

    def __post_init__(self) -> None:
        if not self.prediction_id.strip():
            raise ValueError("prediction_id must not be empty")
        if self.status not in TERMINAL_STATUSES:
            raise ValueError(
                f"observation status must be one of {TERMINAL_STATUSES}, "
                f"got {self.status!r}"
            )
        value = _dec(self.realized_gross_usd, "realized_gross_usd")
        if value < 0:
            raise ValueError("realized_gross_usd must not be negative")

    def to_dict(self) -> dict:
        return {
            "prediction_id": self.prediction_id,
            "status": self.status,
            "observed_at": self.observed_at,
            "observed_block": self.observed_block,
            "observed_health_factor": self.observed_health_factor,
            "realized_gross_usd": self.realized_gross_usd,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Observation":
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class PredictionState:
    """A prediction plus its most recent observation, if any."""

    prediction: Prediction
    observation: Observation | None = None

    @property
    def status(self) -> str:
        return self.observation.status if self.observation else PENDING

    @property
    def settled(self) -> bool:
        return self.observation is not None

    @property
    def realized_gross(self) -> Decimal:
        if not self.observation:
            return Decimal("0")
        return _dec(self.observation.realized_gross_usd, "realized_gross_usd")

    def to_dict(self) -> dict:
        data = self.prediction.to_dict()
        data["status"] = self.status
        data["observation"] = (
            self.observation.to_dict() if self.observation else None
        )
        return data


class PredictionLedger:
    """JSON-lines event log of predictions and their observations."""

    def __init__(self, path: str | Path = "data/paper/predictions.jsonl"):
        self.path = Path(path)

    # ---- writing ---------------------------------------------------------

    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")

    def record_prediction(self, prediction: Prediction) -> Prediction:
        self._append(
            {"event": EVENT_PREDICTION, "prediction": prediction.to_dict()}
        )
        return prediction

    def record_observation(self, observation: Observation) -> Observation:
        self._append(
            {"event": EVENT_OBSERVATION, "observation": observation.to_dict()}
        )
        return observation

    def record_predictions(
        self, predictions: Iterable[Prediction]
    ) -> list[Prediction]:
        return [self.record_prediction(p) for p in predictions]

    # ---- reading ---------------------------------------------------------

    def events(self) -> list[dict]:
        if not self.path.exists():
            return []
        events = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Corrupt prediction log at {self.path}:{line_no}: {exc}"
                    ) from exc
        return events

    def states(self) -> list[PredictionState]:
        """Fold the event log into current state, one entry per prediction."""
        ordered: list[PredictionState] = []
        by_id: dict[str, PredictionState] = {}

        for event in self.events():
            kind = event.get("event")
            if kind == EVENT_PREDICTION:
                try:
                    prediction = Prediction.from_dict(event["prediction"])
                except (KeyError, ValueError, TypeError) as exc:
                    raise ValueError(f"Corrupt prediction event: {exc}") from exc
                state = PredictionState(prediction=prediction)
                ordered.append(state)
                by_id[prediction.prediction_id] = state
            elif kind == EVENT_OBSERVATION:
                try:
                    observation = Observation.from_dict(event["observation"])
                except (KeyError, ValueError, TypeError) as exc:
                    raise ValueError(f"Corrupt observation event: {exc}") from exc
                state = by_id.get(observation.prediction_id)
                if state is None:
                    # An observation for a prediction we never saw. Ignoring it
                    # would silently drop data, so fail loudly instead.
                    raise ValueError(
                        "observation references unknown prediction_id "
                        f"{observation.prediction_id!r}"
                    )
                state.observation = observation
            else:
                raise ValueError(f"unknown prediction-log event type: {kind!r}")

        return ordered

    def pending(self) -> list[PredictionState]:
        return [s for s in self.states() if not s.settled]

    def settled_ids(self) -> set[str]:
        return {s.prediction.prediction_id for s in self.states() if s.settled}

    def reset(self) -> None:
        if self.path.exists():
            self.path.unlink()

    # ---- derived stats ---------------------------------------------------

    def stats(self) -> dict:
        states = self.states()
        confirmed = [s for s in states if s.status == CONFIRMED]
        missed = [s for s in states if s.status == MISSED]
        expired = [s for s in states if s.status == EXPIRED]
        pending = [s for s in states if s.status == PENDING]

        resolved = len(confirmed) + len(missed)
        hit_rate = (
            Decimal(len(confirmed)) / Decimal(resolved) if resolved else Decimal("0")
        )

        expected = sum(
            (s.prediction.expected_net_profit for s in states), Decimal("0")
        )
        realized = sum((s.realized_gross for s in confirmed), Decimal("0"))

        return {
            "predictions": len(states),
            "pending": len(pending),
            "confirmed": len(confirmed),
            "missed": len(missed),
            "expired": len(expired),
            "resolved": resolved,
            "hit_rate": float(hit_rate),
            "expected_net_profit_usd": _money(expected),
            "realized_gross_usd": _money(realized),
        }
