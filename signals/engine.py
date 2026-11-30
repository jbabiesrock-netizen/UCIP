"""Turn candlestick patterns into trade signals.

The pattern library tells you *what happened*. This module decides whether
that is worth acting on, and if so, where the stop and target go.

Three rules keep this honest:

1. **A pattern alone is not a signal.** Every pattern here is a reversal
   or indecision pattern, and reversal patterns are only meaningful when
   there is something to reverse. So a bullish pattern in a downtrend is
   the setup we want; a bullish pattern in a strong uptrend is noise.
2. **Risk is defined before reward.** Every signal carries a stop derived
   from ATR. If the stop is wider than the caller's tolerance, the signal
   is dropped rather than widened.
3. **Confidence is explainable.** It is a function of how many patterns
   agree and whether the trend agrees. No black box, no fitted weights.

Nothing here places an order. Output is data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from signals.patterns import Candle, detect_patterns


@dataclass(frozen=True)
class SignalConfig:
    """Tunables. Defaults are deliberately conservative."""

    ema_period: int = 20
    atr_period: int = 14
    stop_atr_multiple: float = 1.5
    target_atr_multiple: float = 3.0
    min_confidence: float = 0.5
    max_stop_pct: float = 0.05  # reject setups needing a stop wider than 5%


@dataclass(frozen=True)
class Signal:
    """One actionable idea. Serializable, no live objects inside."""

    index: int
    timestamp: object | None
    action: str  # "long" | "short"
    price: float
    stop_loss: float
    take_profit: float
    confidence: float
    patterns: tuple[str, ...]
    trend: str  # "up" | "down" | "flat"
    atr: float
    note: str = ""

    @property
    def risk_per_unit(self) -> float:
        return abs(self.price - self.stop_loss)

    @property
    def reward_per_unit(self) -> float:
        return abs(self.take_profit - self.price)

    @property
    def risk_reward(self) -> float:
        if self.risk_per_unit == 0:
            return 0.0
        return self.reward_per_unit / self.risk_per_unit

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "action": self.action,
            "price": self.price,
            "stop_loss": self.stop_loss,
            "take_profit": self.take_profit,
            "confidence": round(self.confidence, 3),
            "patterns": list(self.patterns),
            "trend": self.trend,
            "atr": self.atr,
            "risk_reward": round(self.risk_reward, 2),
            "note": self.note,
        }


# --- indicators -----------------------------------------------------------
def exponential_moving_average(values: Sequence[float], period: int) -> list[float | None]:
    """EMA with ``None`` until the first full window is available.

    Seeded with a simple average so the first value is not an artefact of
    a single close.
    """
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        return [None] * len(values)

    multiplier = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    out: list[float | None] = [None] * (period - 1) + [seed]

    previous = seed
    for value in values[period:]:
        previous = (value - previous) * multiplier + previous
        out.append(previous)

    return out


def true_ranges(candles: Sequence[Candle]) -> list[float]:
    """True range per candle. First bar uses high-low only."""
    if not candles:
        return []
    ranges = [candles[0].high - candles[0].low]
    for previous, current in zip(candles, candles[1:]):
        ranges.append(
            max(
                current.high - current.low,
                abs(current.high - previous.close),
                abs(current.low - previous.close),
            )
        )
    return ranges


def average_true_range(candles: Sequence[Candle], period: int) -> list[float | None]:
    """Simple average of true range over ``period`` bars."""
    if period <= 0:
        raise ValueError("period must be positive")
    ranges = true_ranges(candles)
    out: list[float | None] = []
    for index in range(len(ranges)):
        if index + 1 < period:
            out.append(None)
        else:
            window = ranges[index + 1 - period : index + 1]
            out.append(sum(window) / period)
    return out


def trend_at(close: float, ema: float | None) -> str:
    """Classify trend by price versus EMA.

    A flat band of 0.1% around the EMA avoids flipping between up and down
    on noise when price hugs the average.
    """
    if ema is None or ema == 0:
        return "flat"
    distance = (close - ema) / ema
    if distance > 0.001:
        return "up"
    if distance < -0.001:
        return "down"
    return "flat"


# --- signal generation ----------------------------------------------------
def _bias_score(hits: Iterable[dict]) -> tuple[int, list[str]]:
    """Sum bullish (+1) / bearish (-1) hits. Neutral patterns score 0."""
    score = 0
    names: list[str] = []
    for hit in hits:
        bias = hit["bias"]
        if bias == "bullish":
            score += 1
        elif bias == "bearish":
            score -= 1
        names.append(hit["pattern"])
    return score, names


def _confidence(score: int, agreement: bool, trend: str, action: str) -> float:
    """Explainable confidence in [0, 1].

    Base 0.35 for having any directional pattern at all, +0.15 per
    additional agreeing pattern (capped), +0.25 if the trend agrees, and a
    penalty if the trend is flat (no context to reverse from).
    """
    strength = min(abs(score), 3)
    confidence = 0.35 + 0.15 * (strength - 1)
    if agreement:
        confidence += 0.25
    if trend == "flat":
        confidence -= 0.15
    return max(0.0, min(1.0, confidence))


def generate_signals(
    candles: Sequence[Candle],
    config: SignalConfig | None = None,
) -> list[Signal]:
    """Produce signals for a candle series.

    A signal requires all of:

    * at least one directional pattern on the bar
    * the pattern bias to *oppose* the prevailing trend (reversal logic)
    * a stop within ``config.max_stop_pct`` of entry
    * confidence at or above ``config.min_confidence``
    """
    config = config or SignalConfig()
    series = list(candles)
    if len(series) < max(config.ema_period, config.atr_period) + 1:
        return []

    closes = [c.close for c in series]
    emas = exponential_moving_average(closes, config.ema_period)
    atrs = average_true_range(series, config.atr_period)
    hits = detect_patterns(series)

    by_index: dict[int, list[dict]] = {}
    for hit in hits:
        by_index.setdefault(hit["index"], []).append(hit)

    signals: list[Signal] = []
    for index, bar_hits in sorted(by_index.items()):
        candle = series[index]
        ema = emas[index]
        atr = atrs[index]
        if atr is None or atr <= 0:
            continue

        score, names = _bias_score(bar_hits)
        if score == 0:
            continue  # only neutral patterns (doji) — no direction

        trend = trend_at(candle.close, ema)
        action = "long" if score > 0 else "short"

        # Reversal logic: a long wants a downtrend or at least not an uptrend.
        agreement = (action == "long" and trend != "up") or (
            action == "short" and trend != "down"
        )
        if not agreement:
            continue

        confidence = _confidence(score, agreement, trend, action)
        if confidence < config.min_confidence:
            continue

        stop_distance = config.stop_atr_multiple * atr
        if stop_distance / candle.close > config.max_stop_pct:
            continue

        if action == "long":
            stop = candle.close - stop_distance
            target = candle.close + config.target_atr_multiple * atr
        else:
            stop = candle.close + stop_distance
            target = candle.close - config.target_atr_multiple * atr

        signals.append(
            Signal(
                index=index,
                timestamp=candle.timestamp,
                action=action,
                price=candle.close,
                stop_loss=round(stop, 8),
                take_profit=round(target, 8),
                confidence=confidence,
                patterns=tuple(names),
                trend=trend,
                atr=atr,
                note=f"{len(names)} pattern(s) against {'an' if trend == 'up' else 'a'} {trend} trend",
            )
        )

    return signals


def latest_signal(
    candles: Sequence[Candle],
    config: SignalConfig | None = None,
) -> Signal | None:
    """Convenience for dashboards: the most recent signal, if any."""
    signals = generate_signals(candles, config)
    return signals[-1] if signals else None
