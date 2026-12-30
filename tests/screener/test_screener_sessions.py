from datetime import date, datetime, timedelta

import pytest

from backend.market.sessions import EASTERN, previous_trading_day
from backend.screener.sessions import STEP, candle, regular_slots, session_metrics

DAY = date(2026, 12, 28)
NOW = datetime(2026, 12, 29, 7, tzinfo=EASTERN)


def chart(day=DAY, *, slot_gap=False):
    regular = list(regular_slots(day))
    start = regular[0]
    end = regular[-1] + STEP
    bars = {}
    prior = day
    for _ in range(11):
        prior = previous_trading_day(prior)
        for t in regular_slots(prior):
            bars[t] = (100, 102, 99, 101, 200)
    for i, t in enumerate(regular):
        if not (slot_gap and i == 8):
            bars[t] = (100, 102, 99, 101, 500)
    # Ignore any out-of-session bars the provider happens to return.
    bars[start - STEP] = (95, 96, 94, 96, 100000)
    bars[end] = (102, 104, 101, 103, 100000)
    # The unmatched last quote and an unfinished next-day slot must stay out.
    bars[end + timedelta(seconds=2)] = (103, 999, 10, 103, 12345)
    bars[end + timedelta(days=1)] = (104, 999, 90, 111, 123)
    return {
        "meta": {"symbol": "TEST", "instrumentType": "EQUITY", "currency": "USD",
                 "dataGranularity": "5m", "regularMarketTime": end.timestamp()},
        "timestamp": [int(t.timestamp()) for t in bars],
        "indicators": {"quote": [dict(zip(("open", "high", "low", "close", "volume"), map(list, zip(*bars.values()))))]},
    }


def calculate(data, day=DAY):
    return session_metrics(data, "TEST", "stock", day, NOW)


def test_session_and_slot_boundaries():
    metrics = calculate(chart())
    assert metrics["S032"] == 16 * 3600
    assert metrics["S044"] == pytest.approx(2.5)
    assert metrics["S102"] == pytest.approx((102 + 99 + 101) / 3)
    assert set(metrics) == {"S032", "S044", "S102"}  # Constant prices make Wilder RSI undefined.


def test_gap_preserves_only_the_regular_print_and_closing_volume():
    assert calculate(chart(slot_gap=True)) == {"S032": 16 * 3600, "S044": 2.5}


def test_regular_rsi_uses_only_regular_closes_even_if_a_provider_returns_extra_bars():
    data = chart()
    closes = data["indicators"]["quote"][0]["close"]
    for i, slot in enumerate(regular_slots(DAY)):
        closes[data["timestamp"].index(slot.timestamp())] = 100 + i / 100
    assert calculate(data)["S909"] == 100


@pytest.mark.parametrize("hour", [8, 17])
def test_out_of_session_timestamp_is_not_a_regular_print(hour):
    data = chart()
    data["meta"]["regularMarketTime"] = datetime(2026, 12, 28, hour, tzinfo=EASTERN).timestamp()
    assert "S032" not in calculate(data)


def test_half_day_stops_regular_prices_at_one():
    early = date(2026, 12, 24)
    metrics = calculate(chart(early), early)
    assert metrics["S032"] == 13 * 3600
    assert set(metrics) == {"S032", "S044", "S102"}
    assert metrics["S102"] == pytest.approx((102 + 99 + 101) / 3)
    assert metrics["S044"] == 2.5


def test_mismatch_is_rejected():
    with pytest.raises(ValueError):
        session_metrics(chart(), "ABC", "stock", DAY, NOW)


def test_daily_shapes_and_breakouts():
    assert candle([90], [100], [80], [91]) == "Doji"
    assert candle([98, 89], [100, 102], [87, 88], [90, 101]) == "Bullish engulfing"
    assert candle([98, 105], [105, 106], [94, 85], [103, 88]) == "Bearish engulfing"
    assert candle([100], [104], [80], [103]) == "Hammer shape"
    assert candle([100], [118], [99], [103]) == "Shooting star shape"
    assert candle([100], [100], [100], [100]) == "Flat"
