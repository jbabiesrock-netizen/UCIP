"""Canonical worked examples for the learning center.

Each example is a short candle series whose *final* bar is a textbook
instance of the pattern. ``build_examples()`` asserts that the real
detector in ``signals.patterns`` fires on every one of them, so the
learning center can never drift out of sync with the trading logic.

If someone tightens a threshold and an example stops matching, this module
raises at import time instead of quietly showing a wrong picture.
"""

from __future__ import annotations

from signals.patterns import Candle, PATTERN_LIBRARY, detect_patterns

# Hand-built series. Context candles set the trend; the last bar is the
# pattern. Prices are round numbers so the diagrams read clearly.
_EXAMPLE_CANDLES: dict[str, list[Candle]] = {
    "doji": [
        Candle(104.0, 105.0, 103.0, 104.2),
        Candle(104.2, 105.2, 103.2, 104.0),
        Candle(104.0, 105.0, 103.0, 104.1),
        Candle(104.1, 105.1, 103.1, 104.3),
        Candle(104.3, 106.0, 102.6, 104.4),
    ],
    "dragonfly_doji": [
        Candle(112.0, 113.0, 111.0, 111.4),
        Candle(111.4, 112.0, 109.8, 110.2),
        Candle(110.2, 111.0, 108.6, 109.0),
        Candle(109.0, 109.8, 107.4, 107.8),
        Candle(107.8, 108.2, 103.0, 108.0),
    ],
    "gravestone_doji": [
        Candle(100.0, 101.0, 99.0, 100.6),
        Candle(100.6, 102.0, 100.2, 101.6),
        Candle(101.6, 103.0, 101.2, 102.6),
        Candle(102.6, 104.0, 102.2, 103.6),
        Candle(103.6, 108.6, 103.4, 103.8),
    ],
    "hammer": [
        Candle(118.0, 119.0, 117.0, 117.4),
        Candle(117.4, 118.0, 115.6, 116.0),
        Candle(116.0, 116.8, 114.2, 114.6),
        Candle(114.6, 115.4, 112.8, 113.2),
        Candle(113.2, 114.4, 108.0, 114.0),
    ],
    "shooting_star": [
        Candle(96.0, 97.0, 95.0, 96.6),
        Candle(96.6, 98.0, 96.2, 97.6),
        Candle(97.6, 99.0, 97.2, 98.6),
        Candle(98.6, 100.0, 98.2, 99.6),
        Candle(99.6, 105.4, 99.4, 101.4),
    ],
    "bullish_engulfing": [
        Candle(120.0, 121.0, 119.0, 119.4),
        Candle(119.4, 120.0, 117.6, 118.0),
        Candle(118.0, 118.8, 116.2, 116.6),
        Candle(116.6, 117.4, 115.0, 115.4),
        Candle(115.4, 118.4, 115.2, 118.0),
    ],
    "bearish_engulfing": [
        Candle(100.0, 101.0, 99.0, 100.6),
        Candle(100.6, 102.0, 100.2, 101.6),
        Candle(101.6, 103.0, 101.2, 102.6),
        Candle(102.6, 104.0, 102.2, 103.6),
        Candle(103.6, 103.8, 100.8, 101.0),
    ],
}


def _candle_payload(candle: Candle) -> dict:
    return {
        "open": candle.open,
        "high": candle.high,
        "low": candle.low,
        "close": candle.close,
    }


def build_examples() -> dict[str, list[dict]]:
    """Return serialisable examples, verifying each one against the detector.

    Raises ``AssertionError`` at import if an example no longer matches,
    which is exactly the failure we want: loud, immediate, and impossible
    to ship.
    """
    payload: dict[str, list[dict]] = {}
    for key, candles in _EXAMPLE_CANDLES.items():
        hits = detect_patterns(candles)
        matched = {hit["pattern"] for hit in hits if hit["index"] == len(candles) - 1}
        if key not in matched:
            raise AssertionError(
                f"learning-center example for '{key}' does not trigger its own "
                f"detector (matched: {sorted(matched) or 'nothing'})"
            )
        payload[key] = [_candle_payload(candle) for candle in candles]
    return payload


def learn_payload() -> dict:
    """Everything the learning-center page needs, in one JSON object."""
    examples = build_examples()
    patterns = []
    for key, entry in PATTERN_LIBRARY.items():
        patterns.append(
            {
                "key": key,
                "name": entry["name"],
                "bias": entry["bias"],
                "rule": entry["rule"],
                "explanation": entry["explanation"],
                "needs_previous": entry["needs_previous"],
                "candles": examples[key],
            }
        )
    return {
        "title": "Candle Learning Center",
        "note": (
            "Every diagram below is rendered from real candle data and "
            "checked against the same detector that produces live signals. "
            "If a pattern looks wrong here, it is wrong in the engine too."
        ),
        "patterns": patterns,
    }


EXAMPLES = build_examples()
