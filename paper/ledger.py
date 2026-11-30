"""Append-only paper-trading ledger.

Every simulated trade is recorded with its expected edge, the gas that would
have been paid, and the outcome. Metrics are derived from the ledger rather
than stored, so the numbers can always be recomputed from raw records.

Design rules:
- Money is handled with Decimal, never float.
- The ledger is append-only: records are never mutated after write.
- A trade must declare its status up front; unknown statuses are rejected.
- No network, no wallet, no keys.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Iterable

VALID_STATUSES = ("simulated", "failed", "skipped")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dec(value, field_name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:  # noqa: BLE001 - surface a clear error
        raise ValueError(f"{field_name} must be numeric, got {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"{field_name} must be finite, got {value!r}")
    return result


@dataclass(frozen=True)
class PaperTrade:
    """A single simulated opportunity and its outcome."""

    strategy: str
    symbol: str
    notional: str
    expected_profit: str
    realized_profit: str
    gas_cost: str
    status: str = "simulated"
    note: str = ""
    recorded_at: str = field(default_factory=_utc_now)
    trade_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    # Set when this trade came from settling a prediction. Used to guarantee a
    # prediction can never be credited twice, even if `observe` is re-run.
    prediction_id: str = ""

    def __post_init__(self) -> None:
        if not self.strategy.strip():
            raise ValueError("strategy must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if self.status not in VALID_STATUSES:
            raise ValueError(
                f"status must be one of {VALID_STATUSES}, got {self.status!r}"
            )
        for name in ("notional", "expected_profit", "realized_profit", "gas_cost"):
            value = _dec(getattr(self, name), name)
            if value < 0:
                raise ValueError(f"{name} must not be negative")

    @property
    def net_profit(self) -> Decimal:
        """Realized profit minus gas actually paid."""
        return _dec(self.realized_profit, "realized_profit") - _dec(
            self.gas_cost, "gas_cost"
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["net_profit"] = str(self.net_profit)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "PaperTrade":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        payload = {k: v for k, v in data.items() if k in known}
        return cls(**payload)


class PaperLedger:
    """JSON-lines backed ledger of paper trades."""

    def __init__(self, path: str | Path = "data/paper/ledger.jsonl"):
        self.path = Path(path)

    def record(self, trade: PaperTrade) -> PaperTrade:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(trade.to_dict(), sort_keys=True) + "\n")
        return trade

    def add(self, **kwargs) -> PaperTrade:
        """Convenience wrapper: build a trade and append it."""
        return self.record(PaperTrade(**kwargs))

    def trades(self) -> list[PaperTrade]:
        if not self.path.exists():
            return []
        records = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(PaperTrade.from_dict(json.loads(line)))
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError(
                        f"Corrupt ledger record at {self.path}:{line_no}: {exc}"
                    ) from exc
        return records

    def extend(self, trades: Iterable[PaperTrade]) -> None:
        for trade in trades:
            self.record(trade)

    def reset(self) -> None:
        if self.path.exists():
            self.path.unlink()

    def prediction_ids(self) -> set[str]:
        """Prediction ids already credited, so none can be settled twice."""
        return {t.prediction_id for t in self.trades() if t.prediction_id}

    # ---- derived metrics -------------------------------------------------

    def metrics(self) -> dict:
        trades = self.trades()
        executed = [t for t in trades if t.status == "simulated"]
        failed = [t for t in trades if t.status == "failed"]

        wins = [t for t in executed if t.net_profit > 0]
        losses = [t for t in executed if t.net_profit <= 0]

        gross = sum((t.net_profit for t in executed), Decimal("0"))
        gas = sum((_dec(t.gas_cost, "gas_cost") for t in executed), Decimal("0"))
        realized = sum(
            (_dec(t.realized_profit, "realized_profit") for t in executed),
            Decimal("0"),
        )

        # Equity curve on cumulative net profit, for max drawdown.
        equity = Decimal("0")
        peak = Decimal("0")
        max_dd = Decimal("0")
        for trade in executed:
            equity += trade.net_profit
            peak = max(peak, equity)
            if peak > 0:
                drawdown = (peak - equity) / peak
                max_dd = max(max_dd, drawdown)

        total = len(executed)
        win_rate = (Decimal(len(wins)) / Decimal(total)) if total else Decimal("0")

        timestamps = sorted(t.recorded_at for t in trades if t.recorded_at)
        days = 0
        if timestamps:
            first = datetime.fromisoformat(timestamps[0])
            last = datetime.fromisoformat(timestamps[-1])
            days = max((last - first).days, 0)

        return {
            "total_trades": total,
            "failed_trades": len(failed),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": float(win_rate),
            "gross_net_profit": float(gross),
            "realized_profit": float(realized),
            "gas_paid": float(gas),
            "max_drawdown": float(max_dd),
            "days_covered": days,
            "failed_ratio": float(
                Decimal(len(failed)) / Decimal(len(trades)) if trades else Decimal("0")
            ),
            "strategies": sorted({t.strategy for t in trades}),
        }
