"""Signal generation from OHLCV candles.

Pure functions over plain lists of candles. No exchange client, no network.
This keeps the logic testable and lets the same code drive:

- live trading signals (Crypto.com perps, later)
- the dashboard learning center, which explains each pattern
"""

from signals.patterns import (
    Candle,
    detect_patterns,
    PATTERN_LIBRARY,
    dragonfly_doji,
    gravestone_doji,
    hammer,
    shooting_star,
    bullish_engulfing,
    bearish_engulfing,
    doji,
)
from signals.engine import Signal, generate_signals

__all__ = [
    "Candle",
    "detect_patterns",
    "PATTERN_LIBRARY",
    "dragonfly_doji",
    "gravestone_doji",
    "hammer",
    "shooting_star",
    "bullish_engulfing",
    "bearish_engulfing",
    "doji",
    "Signal",
    "generate_signals",
]
