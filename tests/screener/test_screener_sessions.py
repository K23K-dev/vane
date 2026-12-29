from datetime import date, datetime, timedelta

import pytest

from backend.market.sessions import EASTERN, previous_trading_day
from backend.screener.sessions import STEP, candle, regular_slots, session_metrics

DAY = date(2026, 12, 28)
NOW = datetime(2026, 12, 29, 7, tzinfo=EASTERN)


def chart(day=DAY, *, slot_gap=False, zero_after=False):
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
    for i in range(66):
        bars[start - (66 - i) * STEP] = (95, 96, 94, 96, 10)
    for i in range(48):
        bars[end + i * STEP] = (102, 104, 101, 103, 100000 if not i else (0 if zero_after else 20))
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
    return session_metrics(data, "TEST", "stock", day, 100, 101, NOW)


def test_session_and_slot_boundaries():
    metrics = calculate(chart())
    assert metrics["S032"] == 16 * 3600
    assert metrics["S044"] == pytest.approx(2.5)
    assert metrics["S102"] == pytest.approx((102 + 99 + 101) / 3)
    assert metrics["S049"] == pytest.approx(200 / 101)
    assert [metrics[f"S{i:03}"] for i in range(50, 56)] == [2, 104, 101, 102, 103, 47 * 20]
    assert metrics["S056"] == pytest.approx(-4)
    assert metrics["S058"] == pytest.approx(100 / 95)
    assert metrics["S060"] == pytest.approx(-5)
    assert metrics["S065"] == 66 * 10
    assert "S909" not in metrics  # Constant prices make Wilder RSI undefined.


def test_gap_preserves_price_windows_and_excludes_ambiguous_totals():
    data = chart(slot_gap=True, zero_after=True)
    data["indicators"]["quote"][0]["volume"][-51] = None
    values = calculate(data)
    assert "S102" not in values and "S909" not in values
    assert "S055" not in values and "S065" not in values
    assert values["S054"] == 103 and values["S057"] == -4


def test_half_day_stops_regular_prices_at_one():
    early = date(2026, 12, 24)
    metrics = calculate(chart(early), early)
    assert metrics["S032"] == 13 * 3600
    assert metrics["S055"] == 47 * 20
    assert metrics["S044"] == 2.5


def test_mismatch_is_rejected():
    with pytest.raises(ValueError):
        session_metrics(chart(), "ABC", "stock", DAY, 100, 101, NOW)


def test_daily_shapes_and_breakouts():
    assert candle([90], [100], [80], [91]) == "Doji"
    assert candle([98, 89], [100, 102], [87, 88], [90, 101]) == "Bullish engulfing"
    assert candle([98, 105], [105, 106], [94, 85], [103, 88]) == "Bearish engulfing"
    assert candle([100], [104], [80], [103]) == "Hammer shape"
    assert candle([100], [118], [99], [103]) == "Shooting star shape"
    assert candle([100], [100], [100], [100]) == "Flat"
