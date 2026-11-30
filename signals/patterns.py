"""Candlestick pattern detection.

Pure predicates over a single ``Candle`` (or a pair of candles for the
engulfing patterns). Nothing here talks to a network, reads a file, or
knows about money. That is deliberate:

* the signal engine calls these to produce trade signals
* the dashboard learning center calls the same functions to show a
  worked example of every pattern

One implementation, two surfaces. If a pattern is wrong, it is wrong in
both places, which is the only way to keep them honest with each other.

Every threshold is a named constant so the learning center can explain
the rule in words that match the code exactly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

# --- Thresholds ------------------------------------------------------------
# A doji body must be at most this fraction of the candle's total range.
DOJI_BODY_RATIO = 0.10
# A "long" shadow must be at least this fraction of the total range.
LONG_SHADOW_RATIO = 0.60
# The opposite shadow on a hammer / shooting star must be small.
SMALL_SHADOW_RATIO = 0.20


@dataclass(frozen=True)
class Candle:
    """One OHLC bar.

    ``timestamp`` is optional and opaque: whatever the caller uses, kept
    only so output can be traced back to the input.
    """

    open: float
    high: float
    low: float
    close: float
    timestamp: object | None = None

    def __post_init__(self) -> None:
        if self.high < self.low:
            raise ValueError(f"high ({self.high}) is below low ({self.low})")
        if not (self.low <= self.open <= self.high):
            raise ValueError(f"open ({self.open}) is outside low/high")
        if not (self.low <= self.close <= self.high):
            raise ValueError(f"close ({self.close}) is outside low/high")

    # --- geometry ---------------------------------------------------------
    @property
    def body(self) -> float:
        """Absolute distance between open and close."""
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        """High minus low. The denominator for every ratio below."""
        return self.high - self.low

    @property
    def upper_shadow(self) -> float:
        return self.high - max(self.open, self.close)

    @property
    def lower_shadow(self) -> float:
        return min(self.open, self.close) - self.low

    @property
    def bullish(self) -> bool:
        return self.close > self.open

    @property
    def bearish(self) -> bool:
        return self.close < self.open

    @property
    def midpoint(self) -> float:
        """Midpoint of the body, used for doji "where did it close" checks."""
        return (self.open + self.close) / 2.0

    def body_ratio(self) -> float:
        """Body size as a fraction of total range.

        A candle with high == low (a perfect flat bar, which happens on
        illiquid or stale feeds) has zero range. We return 0.0 rather than
        dividing by zero; a zero-range candle is a doji by definition
        anyway, so that is the honest answer.
        """
        if self.range == 0:
            return 0.0
        return self.body / self.range

    def is_flat(self) -> bool:
        return self.range == 0


# --- single-candle detectors ----------------------------------------------
def doji(candle: Candle) -> bool:
    """Body is tiny relative to the range: indecision."""
    return candle.body_ratio() <= DOJI_BODY_RATIO


def dragonfly_doji(candle: Candle) -> bool:
    """Doji that opens and closes near the high, with a long lower shadow.

    Reads as: sellers pushed price down hard, buyers rejected it entirely.
    Bullish reversal signal when it appears after a decline.
    """
    if not doji(candle):
        return False
    if candle.is_flat():
        return False
    return (
        candle.lower_shadow >= LONG_SHADOW_RATIO * candle.range
        and candle.upper_shadow <= SMALL_SHADOW_RATIO * candle.range
    )


def gravestone_doji(candle: Candle) -> bool:
    """The mirror image: long upper shadow, no lower shadow.

    Buyers pushed up, sellers rejected it. Bearish reversal signal.
    """
    if not doji(candle):
        return False
    if candle.is_flat():
        return False
    return (
        candle.upper_shadow >= LONG_SHADOW_RATIO * candle.range
        and candle.lower_shadow <= SMALL_SHADOW_RATIO * candle.range
    )


def hammer(candle: Candle) -> bool:
    """Small real body near the top, long lower shadow, small upper shadow.

    Not a doji: the body has to be meaningful, otherwise it is a dragonfly.
    """
    if candle.is_flat():
        return False
    if candle.body_ratio() <= DOJI_BODY_RATIO:
        return False
    return (
        candle.lower_shadow >= 2.0 * candle.body
        and candle.upper_shadow <= SMALL_SHADOW_RATIO * candle.range
        and candle.body_ratio() <= 0.35
    )


def shooting_star(candle: Candle) -> bool:
    """Small body near the bottom, long upper shadow, small lower shadow."""
    if candle.is_flat():
        return False
    if candle.body_ratio() <= DOJI_BODY_RATIO:
        return False
    return (
        candle.upper_shadow >= 2.0 * candle.body
        and candle.lower_shadow <= SMALL_SHADOW_RATIO * candle.range
        and candle.body_ratio() <= 0.35
    )


# --- two-candle detectors -------------------------------------------------
def bullish_engulfing(previous: Candle, current: Candle) -> bool:
    """A down candle followed by an up candle whose body covers it entirely."""
    if not previous.bearish or not current.bullish:
        return False
    return (
        current.open <= previous.close
        and current.close >= previous.open
        and current.body > previous.body
    )


def bearish_engulfing(previous: Candle, current: Candle) -> bool:
    """An up candle followed by a down candle whose body covers it entirely."""
    if not previous.bullish or not current.bearish:
        return False
    return (
        current.open >= previous.close
        and current.close <= previous.open
        and current.body > previous.body
    )


# --- library --------------------------------------------------------------
# Single source of truth for names, bias, and the plain-English explanation
# shown in the learning center. Keep the explanation in sync with the code
# above; that is the whole point of having the library.
PATTERN_LIBRARY: dict[str, dict] = {
    "doji": {
        "name": "Doji",
        "bias": "neutral",
        "detector": doji,
        "needs_previous": False,
        "explanation": (
            "Open and close land almost on top of each other. Buyers and "
            "sellers fought to a draw. On its own a doji says 'pause', not "
            "'reversal' — the next candle decides."
        ),
        "rule": f"body / range <= {DOJI_BODY_RATIO:.0%}",
    },
    "dragonfly_doji": {
        "name": "Dragonfly Doji",
        "bias": "bullish",
        "detector": dragonfly_doji,
        "needs_previous": False,
        "explanation": (
            "A doji with a long lower shadow and no upper shadow. Sellers "
            "drove price down, buyers took it all back before the close. "
            "Strongest after an extended decline, at support."
        ),
        "rule": (
            f"doji + lower shadow >= {LONG_SHADOW_RATIO:.0%} of range "
            f"+ upper shadow <= {SMALL_SHADOW_RATIO:.0%} of range"
        ),
    },
    "gravestone_doji": {
        "name": "Gravestone Doji",
        "bias": "bearish",
        "detector": gravestone_doji,
        "needs_previous": False,
        "explanation": (
            "The mirror of the dragonfly: long upper shadow, no lower "
            "shadow. Buyers pushed up, sellers rejected the high. Most "
            "meaningful at resistance after a rally."
        ),
        "rule": (
            f"doji + upper shadow >= {LONG_SHADOW_RATIO:.0%} of range "
            f"+ lower shadow <= {SMALL_SHADOW_RATIO:.0%} of range"
        ),
    },
    "hammer": {
        "name": "Hammer",
        "bias": "bullish",
        "detector": hammer,
        "needs_previous": False,
        "explanation": (
            "A small body near the top with a long lower shadow. Same story "
            "as the dragonfly but with a real body: the rejection of lower "
            "prices was decisive. Needs a prior downtrend to matter."
        ),
        "rule": "lower shadow >= 2x body, upper shadow <= 20% of range",
    },
    "shooting_star": {
        "name": "Shooting Star",
        "bias": "bearish",
        "detector": shooting_star,
        "needs_previous": False,
        "explanation": (
            "A small body near the bottom with a long upper shadow. Price "
            "spiked up and was sold back down inside one bar. Needs a prior "
            "uptrend to matter."
        ),
        "rule": "upper shadow >= 2x body, lower shadow <= 20% of range",
    },
    "bullish_engulfing": {
        "name": "Bullish Engulfing",
        "bias": "bullish",
        "detector": bullish_engulfing,
        "needs_previous": True,
        "explanation": (
            "A down candle, then an up candle whose body swallows the "
            "previous body completely. The second bar erases the first — "
            "that is a shift in control, not just a bounce."
        ),
        "rule": "prev bearish, current bullish, current body engulfs prev body",
    },
    "bearish_engulfing": {
        "name": "Bearish Engulfing",
        "bias": "bearish",
        "detector": bearish_engulfing,
        "needs_previous": True,
        "explanation": (
            "An up candle, then a down candle that swallows it. Buyers were "
            "in control and then were not. Watch for it at the top of a run."
        ),
        "rule": "prev bullish, current bearish, current body engulfs prev body",
    },
}


def detect_patterns(candles: Iterable[Candle]) -> list[dict]:
    """Return every pattern hit, in candle order.

    Each hit is a plain dict so it serialises straight to JSON for the
    dashboard without a second conversion layer.
    """
    series = list(candles)
    hits: list[dict] = []

    for index, candle in enumerate(series):
        previous = series[index - 1] if index > 0 else None

        for key, entry in PATTERN_LIBRARY.items():
            detector: Callable = entry["detector"]
            if entry["needs_previous"]:
                if previous is None:
                    continue
                matched = detector(previous, candle)
            else:
                matched = detector(candle)

            if not matched:
                continue

            hits.append(
                {
                    "index": index,
                    "pattern": key,
                    "name": entry["name"],
                    "bias": entry["bias"],
                    "explanation": entry["explanation"],
                    "rule": entry["rule"],
                    "close": candle.close,
                    "timestamp": candle.timestamp,
                }
            )

    return hits
