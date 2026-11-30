"""Profit-and-loss analytics derived from the paper ledger.

The ledger stores raw trades. This module turns them into the numbers a
person actually wants to look at: an equity curve, drawdown, per-strategy
and per-day breakdowns, and the gap between what a scan claimed and what
settlement actually credited.

Design rules, same as everywhere else in this project:

- Money is ``Decimal`` internally and a string in the output. Floats are
  only used where a ratio is genuinely a ratio (win rate, drawdown).
- Nothing here is stored. Every figure is recomputed from the ledger, so a
  number can always be traced back to the trades that produced it.
- Empty input is a valid input. A brand-new install must render a page that
  says "nothing yet" rather than raising.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable, Sequence

ZERO = Decimal("0")


def _dec(value, name: str = "value") -> Decimal:
    """Parse a money-ish value, refusing anything that is not finite."""

    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be numeric, got {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def _money(value: Decimal) -> str:
    """Quantise to six places and strip trailing zeros, for display."""

    quantised = value.quantize(Decimal("0.000001"))
    text = format(quantised, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _ratio(numerator: int, denominator: int) -> float:
    if not denominator:
        return 0.0
    return float(Decimal(numerator) / Decimal(denominator))


def _day_of(timestamp: str) -> str:
    """Calendar day in UTC, or ``"unknown"`` if the stamp is unreadable."""

    if not timestamp:
        return "unknown"
    try:
        parsed = datetime.fromisoformat(timestamp)
    except ValueError:
        return "unknown"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date().isoformat()


def build_equity_curve(trades: Sequence) -> list[dict]:
    """Cumulative net profit after each executed trade, in ledger order."""

    curve: list[dict] = []
    running = ZERO
    for index, trade in enumerate(trades, start=1):
        net = trade.net_profit
        running += net
        curve.append(
            {
                "index": index,
                "at": trade.recorded_at,
                "day": _day_of(trade.recorded_at),
                "strategy": trade.strategy,
                "net": _money(net),
                "cumulative": _money(running),
            }
        )
    return curve


def compute_drawdown(curve: Sequence[dict]) -> dict:
    """Peak-to-trough drawdown on the cumulative curve.

    Measured against the running peak, and only when the peak is positive.
    A curve that never rises above zero has no meaningful drawdown, so it
    reports zero rather than dividing by a non-positive peak.
    """

    peak = ZERO
    worst = ZERO
    worst_at = None
    worst_peak = ZERO
    worst_value = ZERO

    for point in curve:
        value = _dec(point["cumulative"], "cumulative")
        peak = max(peak, value)
        if peak > ZERO:
            drawdown = (peak - value) / peak
            if drawdown > worst:
                worst = drawdown
                worst_at = point["at"]
                worst_peak = peak
                worst_value = value

    return {
        "max_drawdown": float(worst),
        "peak": _money(worst_peak),
        "trough": _money(worst_value),
        "at": worst_at,
        "peak_equity": _money(max((_dec(p["cumulative"]) for p in curve), default=ZERO)),
    }


def _group(trades: Sequence) -> dict:
    buckets: dict[str, list] = {}
    for trade in trades:
        buckets.setdefault(trade.strategy, []).append(trade)
    return buckets


def build_strategy_breakdown(trades: Sequence) -> list[dict]:
    rows = []
    for strategy, group in sorted(_group(trades).items()):
        net = sum((t.net_profit for t in group), ZERO)
        gas = sum((_dec(t.gas_cost) for t in group), ZERO)
        realized = sum((_dec(t.realized_profit) for t in group), ZERO)
        wins = sum(1 for t in group if t.net_profit > ZERO)
        rows.append(
            {
                "strategy": strategy,
                "trades": len(group),
                "wins": wins,
                "losses": len(group) - wins,
                "win_rate": _ratio(wins, len(group)),
                "realized_profit": _money(realized),
                "gas_paid": _money(gas),
                "net_profit": _money(net),
            }
        )
    return rows


def build_daily_breakdown(trades: Sequence) -> list[dict]:
    buckets: dict[str, list] = {}
    for trade in trades:
        buckets.setdefault(_day_of(trade.recorded_at), []).append(trade)

    rows = []
    for day, group in sorted(buckets.items()):
        net = sum((t.net_profit for t in group), ZERO)
        wins = sum(1 for t in group if t.net_profit > ZERO)
        rows.append(
            {
                "day": day,
                "trades": len(group),
                "wins": wins,
                "net_profit": _money(net),
            }
        )
    return rows


def build_pnl_payload(
    trades: Iterable,
    *,
    predictions: dict | None = None,
    recent_limit: int = 25,
) -> dict:
    """Full P&L view for the dashboard and the ``paper pnl`` command.

    ``trades`` is anything with ``strategy``, ``net_profit``, ``gas_cost``,
    ``realized_profit``, ``expected_profit``, ``status`` and ``recorded_at``
    — normally ``PaperTrade`` objects from the ledger.
    """

    trades = list(trades)
    executed = [t for t in trades if t.status == "simulated"]
    failed = [t for t in trades if t.status == "failed"]
    skipped = [t for t in trades if t.status == "skipped"]

    curve = build_equity_curve(executed)
    drawdown = compute_drawdown(curve)

    net = sum((t.net_profit for t in executed), ZERO)
    gas = sum((_dec(t.gas_cost) for t in executed), ZERO)
    realized = sum((_dec(t.realized_profit) for t in executed), ZERO)
    expected = sum((_dec(t.expected_profit) for t in executed), ZERO)

    wins = [t for t in executed if t.net_profit > ZERO]
    losses = [t for t in executed if t.net_profit <= ZERO]

    best = max(executed, key=lambda t: t.net_profit, default=None)
    worst = min(executed, key=lambda t: t.net_profit, default=None)

    # How much the original claims over-stated reality. Positive means the
    # scans were optimistic, which is the normal and expected direction.
    overclaim = expected - realized

    summary = {
        "trades": len(executed),
        "failed_trades": len(failed),
        "skipped_trades": len(skipped),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": _ratio(len(wins), len(executed)),
        "realized_profit": _money(realized),
        "gas_paid": _money(gas),
        "net_profit": _money(net),
        "expected_profit": _money(expected),
        "overclaim": _money(overclaim),
        "average_net": _money(net / len(executed)) if executed else "0",
        "best_trade": _money(best.net_profit) if best else "0",
        "worst_trade": _money(worst.net_profit) if worst else "0",
        "max_drawdown": drawdown["max_drawdown"],
        "days_covered": len({_day_of(t.recorded_at) for t in trades if t.recorded_at}),
    }

    recent = []
    for trade in executed[-recent_limit:][::-1]:
        recent.append(
            {
                "trade_id": trade.trade_id,
                "at": trade.recorded_at,
                "strategy": trade.strategy,
                "symbol": trade.symbol,
                "notional": _money(_dec(trade.notional)),
                "expected_profit": _money(_dec(trade.expected_profit)),
                "realized_profit": _money(_dec(trade.realized_profit)),
                "gas_cost": _money(_dec(trade.gas_cost)),
                "net_profit": _money(trade.net_profit),
                "prediction_id": trade.prediction_id,
                "note": trade.note,
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": summary,
        "drawdown": drawdown,
        "equity_curve": curve,
        "by_strategy": build_strategy_breakdown(executed),
        "by_day": build_daily_breakdown(executed),
        "recent_trades": recent,
        "predictions": predictions,
        "safety": {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "transaction_sent": False,
            "execution_enabled": False,
        },
    }
