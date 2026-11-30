"""The learning center must never show a pattern the engine disagrees with."""

from signals.examples import EXAMPLES, build_examples, learn_payload
from signals.patterns import PATTERN_LIBRARY, Candle, detect_patterns


def test_every_library_pattern_has_an_example():
    assert set(EXAMPLES) == set(PATTERN_LIBRARY)


def test_each_example_triggers_its_own_detector():
    for key, rows in EXAMPLES.items():
        candles = [Candle(**row) for row in rows]
        hits = detect_patterns(candles)
        final = {h["pattern"] for h in hits if h["index"] == len(candles) - 1}
        assert key in final, f"{key} example does not fire its own detector"


def test_examples_are_serialisable_and_complete():
    payload = build_examples()
    for key, rows in payload.items():
        assert len(rows) >= 2
        for row in rows:
            assert set(row) == {"open", "high", "low", "close"}
            assert row["high"] >= row["low"]


def test_learn_payload_shape():
    payload = learn_payload()
    assert payload["patterns"]
    keys = {p["key"] for p in payload["patterns"]}
    assert keys == set(PATTERN_LIBRARY)

    for pattern in payload["patterns"]:
        assert pattern["name"]
        assert pattern["explanation"]
        assert pattern["rule"]
        assert pattern["bias"] in {"bullish", "bearish", "neutral"}
        assert pattern["candles"]
