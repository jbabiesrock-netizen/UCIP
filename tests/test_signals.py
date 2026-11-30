"""Tests for candlestick patterns and signal generation."""

import pytest

from signals import (
    Candle,
    bearish_engulfing,
    bullish_engulfing,
    detect_patterns,
    dragonfly_doji,
    doji,
    generate_signals,
    gravestone_doji,
    hammer,
    shooting_star,
)
from signals.engine import (
    SignalConfig,
    average_true_range,
    exponential_moving_average,
    trend_at,
)


# --- candle geometry ------------------------------------------------------
def test_candle_rejects_high_below_low():
    with pytest.raises(ValueError):
        Candle(open=10, high=9, low=11, close=10)


def test_candle_rejects_open_outside_range():
    with pytest.raises(ValueError):
        Candle(open=20, high=11, low=9, close=10)


def test_candle_geometry():
    candle = Candle(open=100, high=105, low=95, close=102)
    assert candle.body == 2
    assert candle.range == 10
    assert candle.upper_shadow == 3
    assert candle.lower_shadow == 5
    assert candle.bullish is True
    assert candle.body_ratio() == pytest.approx(0.2)


def test_flat_candle_has_zero_range_and_no_division_error():
    candle = Candle(open=100, high=100, low=100, close=100)
    assert candle.is_flat() is True
    assert candle.body_ratio() == 0.0


# --- single-candle patterns ----------------------------------------------
def test_doji_detected():
    assert doji(Candle(100, 101, 99, 100.1)) is True


def test_large_body_is_not_doji():
    assert doji(Candle(100, 105, 99, 104)) is False


def test_dragonfly_doji_detected():
    candle = Candle(open=100, high=100.5, low=95, close=100.2)
    assert dragonfly_doji(candle) is True
    assert gravestone_doji(candle) is False


def test_gravestone_doji_detected():
    candle = Candle(open=100, high=105, low=99.8, close=99.9)
    assert gravestone_doji(candle) is True
    assert dragonfly_doji(candle) is False


def test_hammer_detected():
    candle = Candle(open=99, high=100.6, low=95, close=100.4)
    assert hammer(candle) is True
    assert shooting_star(candle) is False


def test_shooting_star_detected():
    candle = Candle(open=100.4, high=105, low=98.8, close=99)
    assert shooting_star(candle) is True
    assert hammer(candle) is False


def test_doji_is_not_a_hammer():
    # A dragonfly doji has a long lower shadow but no meaningful body.
    candle = Candle(open=100, high=100.5, low=95, close=100.2)
    assert hammer(candle) is False


# --- two-candle patterns -------------------------------------------------
def test_bullish_engulfing_detected():
    previous = Candle(open=101, high=101.2, low=99.5, close=99.8)
    current = Candle(open=99.5, high=102.5, low=99.4, close=102.2)
    assert bullish_engulfing(previous, current) is True
    assert bearish_engulfing(previous, current) is False


def test_bearish_engulfing_detected():
    previous = Candle(open=99.8, high=101.2, low=99.5, close=101)
    current = Candle(open=101.2, high=101.4, low=98.5, close=98.8)
    assert bearish_engulfing(previous, current) is True
    assert bullish_engulfing(previous, current) is False


def test_engulfing_requires_body_to_cover_previous():
    previous = Candle(open=101, high=101.2, low=99.5, close=99.8)
    current = Candle(open=99.9, high=101.5, low=99.5, close=100.4)
    assert bullish_engulfing(previous, current) is False


# --- detect_patterns -----------------------------------------------------
def test_detect_patterns_reports_index_and_library_metadata():
    candles = [
        Candle(100, 101, 99, 100.5),
        Candle(100.5, 100.6, 95, 100.4),
        Candle(100.4, 103, 100.2, 102.8),
    ]
    hits = detect_patterns(candles)
    keys = {(hit["index"], hit["pattern"]) for hit in hits}
    assert (1, "dragonfly_doji") in keys
    assert (2, "bullish_engulfing") in keys

    for hit in hits:
        assert hit["explanation"]
        assert hit["rule"]
        assert hit["bias"] in {"bullish", "bearish", "neutral"}


def test_detect_patterns_skips_two_candle_patterns_on_first_bar():
    hits = detect_patterns([Candle(100, 105, 99, 104)])
    assert all(hit["index"] == 0 for hit in hits)
    assert all("engulfing" not in hit["pattern"] for hit in hits)


# --- indicators ----------------------------------------------------------
def test_ema_returns_none_before_window():
    values = exponential_moving_average([1, 2, 3, 4, 5], 3)
    assert values[0] is None
    assert values[1] is None
    assert values[2] == pytest.approx(2.0)
    assert values[3] == pytest.approx(3.0)


def test_ema_rejects_bad_period():
    with pytest.raises(ValueError):
        exponential_moving_average([1, 2], 0)


def test_atr_uses_true_range_across_gaps():
    candles = [
        Candle(100, 101, 99, 100),
        Candle(110, 111, 109, 110),  # gap up: true range 11
    ]
    ranges = average_true_range(candles, 2)
    assert ranges[0] is None
    assert ranges[1] == pytest.approx((2 + 11) / 2)


def test_trend_classification():
    assert trend_at(101, 100) == "up"
    assert trend_at(99, 100) == "down"
    assert trend_at(100, 100) == "flat"
    assert trend_at(100, None) == "flat"


# --- signal generation ---------------------------------------------------
DOWNTREND_THEN_HAMMER = [
    Candle(112, 113, 109, 110),
    Candle(110, 111, 107, 108),
    Candle(108, 109, 105, 106),
    Candle(106, 107, 103, 104),
    Candle(104, 105, 101, 102),
    Candle(102, 103, 99, 100),
    Candle(99, 100.6, 95, 100.4),
]

PERMISSIVE = SignalConfig(
    ema_period=5, atr_period=5, min_confidence=0.3, max_stop_pct=0.20
)


def test_too_few_candles_yields_no_signals():
    assert generate_signals(DOWNTREND_THEN_HAMMER[:3], PERMISSIVE) == []


def test_hammer_in_downtrend_generates_long_signal():
    signals = generate_signals(DOWNTREND_THEN_HAMMER, PERMISSIVE)
    assert len(signals) == 1
    signal = signals[0]
    assert signal.index == 6
    assert signal.action == "long"
    assert signal.trend == "down"
    assert "hammer" in signal.patterns
    assert signal.stop_loss < signal.price < signal.take_profit
    assert signal.risk_reward == pytest.approx(2.0)


def test_bullish_pattern_in_uptrend_is_rejected():
    uptrend = [
        Candle(100, 101, 99, 100),
        Candle(100, 102, 99, 101),
        Candle(101, 103, 100, 102),
        Candle(102, 104, 101, 103),
        Candle(103, 105, 102, 104),
        Candle(104, 106, 103, 105),
        Candle(105, 106.6, 101, 106.4),  # hammer shape, but trend is up
    ]
    assert generate_signals(uptrend, PERMISSIVE) == []


def test_neutral_only_pattern_produces_no_signal():
    # A plain doji with no directional bias must not create a trade.
    series = [
        Candle(110, 111, 109, 110),
        Candle(110, 111, 109, 110),
        Candle(110, 111, 109, 110),
        Candle(110, 111, 109, 110),
        Candle(110, 111, 109, 110),
        Candle(110, 111, 109, 110),
        Candle(110, 111, 109, 110),
    ]
    assert generate_signals(series, PERMISSIVE) == []


def test_wide_stop_is_rejected():
    tight = SignalConfig(
        ema_period=5, atr_period=5, min_confidence=0.3, max_stop_pct=0.01
    )
    assert generate_signals(DOWNTREND_THEN_HAMMER, tight) == []


def test_signal_to_dict_is_json_safe():
    import json

    signal = generate_signals(DOWNTREND_THEN_HAMMER, PERMISSIVE)[0]
    payload = json.loads(json.dumps(signal.to_dict()))
    assert payload["action"] == "long"
    assert payload["patterns"] == ["hammer"]
