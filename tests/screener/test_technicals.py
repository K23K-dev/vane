from __future__ import annotations

from math import cos, isfinite, sin

import pytest

from backend.screener.technicals import _oscillator_score, technicals


def bars(n: int):
    closes = [round(120 + 0.012 * i + 3 * sin(i / 5) + 6 * cos(i / 19) + sin(i * 2.3), 2) for i in range(n)]
    highs = [p + 1 + (i % 5) / 5 for i, p in enumerate(closes)]
    lows = [p - 2 + (i % 7) / 7 for i, p in enumerate(closes)]
    volumes = [100000 + (i * 421) % 37 * 124 for i in range(n)]
    return highs, lows, closes, closes, volumes


def test_reference_outputs_and_complete_coverage():
    values = technicals(*bars(512))
    primary = {k for k in values if "." not in k}
    assert primary == {f"S{i:03}" for i in range(66, 105) if i not in (75, 102)}
    assert len(values) == 100
    assert all(isfinite(v) for v in values.values())

    # TA-Lib 0.8.4 primitives on the same synthetic candles. MACD uses two
    # independently seeded EMAs. HMA uses WMA(4), WMA(9), then WMA(3).
    expected = {
        "S066": 85.714285714, "S066.down": 0, "S067": 2.971428571, "S069": 11.935147607,
        "S070": 3.132460224, "S071": 2.441321973, "S072": -1.158815126,
        "S073": 127.468, "S073.upper": 129.553862891, "S073.lower": 125.382137109,
        "S074": -0.325319601, "S076": 0.053370676, "S077": 50.113479545,
        "S078": 20.054646017, "S078.minus": 19.903212135, "S079.upper": 131.15,
        "S079.lower": 123.94, "S080": 128.241665361, "S081": 128.335777778,
        "S082": 128.341428571, "S082.base": 128.705, "S082.leadingB": 130.655,
        "S083.upper": 134.494959328, "S083.lower": 121.988371394, "S084": 0.68,
        "S085": 56.988929262, "S086": -0.340427587, "S086.signal": -0.557030576,
        "S086.histogram": 0.216602990, "S089": 131.15, "S095": 0.532790096,
        "S096": 49.617575178, "S097": 127.468, "S098": 60.914758235, "S098.d": 63.498416425,
        "S099": 77.506381170, "S099.d": 79.420011129, "S101": 52.399099348,
        "S103": 127.464572959, "S104": -39.585822382,
    }
    assert {k: values[k] for k in expected} == pytest.approx(expected, abs=1e-8)
    assert values["S087"] == pytest.approx(4 / 15)
    assert values["S088"] == pytest.approx(2 / 11)
    assert values["S100"] == pytest.approx((4 / 15 + 2 / 11) / 2)


@pytest.mark.parametrize(("key", "required"), [
    ("S066", 15), ("S067", 14), ("S069", 28), ("S070", 15), ("S072", 34), ("S077", 20),
    ("S078", 15), ("S080.10", 10), ("S080.200", 200), ("S081", 11), ("S082.a", 52),
    ("S082.b", 78), ("S085", 15), ("S086", 34), ("S087", 200), ("S088", 36),
    ("S089", 2), ("S094", 2), ("S096", 15), ("S097.50", 50), ("S098.d", 18),
    ("S099.d", 32), ("S100", 200), ("S101", 29), ("S103", 20), ("S104", 14),
])
def test_windows_begin_independently(key, required):
    assert technicals(*bars(required - 1))[key] is None
    assert technicals(*bars(required))[key] is not None


def test_flat_and_volume_free_bars_keep_price_metrics():
    flat = [50.0] * 205
    values = technicals(flat, flat, flat, flat, [0] * len(flat))
    for key in ("S069", "S076", "S077", "S078", "S085", "S087", "S088", "S096", "S098",
                "S099", "S100", "S101", "S103", "S104"):
        assert values[key] is None
    assert values["S070"] == values["S067"] == 0
    assert values["S073.lower"] == values["S080.200"] == values["S097"] == 50
    assert values["S066"] == values["S066.down"] == 100  # Most recent tied high and low.
    assert all(v is None for v in technicals([], [], [], [], []).values())
    with pytest.raises(ValueError, match="aligned"):
        technicals(flat, flat, flat, flat, [0])


def test_decimal_rounding_cannot_create_a_vote_or_deviation_on_flat_prices():
    flat = [7.11] * 210
    values = technicals(flat, flat, flat, flat, [100] * len(flat))
    assert values["S077"] is None
    assert values["S087"] == values["S086"] == 0


def test_incomplete_volume_uses_different_windows_for_mfi_and_vwma():
    high, low, close, opening, volume = bars(250)
    full = technicals(high, low, close, opening, volume)
    volume[-15] = None
    partial = technicals(high, low, close, opening, volume)
    missing = {"S076", "S087", "S100", "S103"}
    assert all(partial[key] is None for key in missing)
    assert all(partial[key] == value for key, value in full.items() if key not in missing)
    volume[-14] = None
    assert technicals(high, low, close, opening, volume)["S085"] is None


def test_gaps_and_wilder_seed_include_exactly_fourteen_intervals():
    prices = [100.0] * 14 + [110.0]
    highs, lows = [p + 1 for p in prices], [p - 1 for p in prices]
    values = technicals(highs, lows, prices, prices, [100] * len(prices))
    assert values["S067"] == 2
    assert values["S068"] == pytest.approx(200 / 110)
    assert values["S070"] == pytest.approx((13 * 2 + 11) / 14)
    assert values["S078"] == pytest.approx(1000 / (13 * 2 + 11))
    assert values["S078.minus"] == 0
    assert values["S096"] == values["S085"] == 100
    assert values["S099"] is None
    prices.reverse()
    values = technicals(highs[::-1], lows[::-1], prices, prices, [100] * len(prices))
    assert values["S096"] == values["S085"] == 0


def test_cloud_uses_projection_from_twenty_six_sessions_earlier():
    current = technicals(*bars(100))
    earlier = technicals(*bars(74))
    assert current["S082.a"] == earlier["S082.leadingA"]
    assert current["S082.b"] == earlier["S082.leadingB"]
    assert current["S082.a"] != current["S082.leadingA"]


def test_pivot_families_respect_previous_ohlc_and_current_open():
    values = technicals([110, 140], [90, 95], [100, 125], [104, 104], [100, 200])
    assert values["S090"] == values["S091"] == values["S093"] == 100
    assert values["S090.r1"] == pytest.approx(100 + 22 / 12)
    assert values["S090.r5"] == pytest.approx(11000 / 90)
    assert values["S090.s5"] == pytest.approx(200 - 11000 / 90)
    assert (values["S091.r4"], values["S091.s4"]) == (160, 40)
    assert (values["S092"], values["S092.r1"], values["S092.s1"]) == (97.5, 105, 85)
    assert values["S093.r2"] == pytest.approx(112.36)
    assert (values["S094"], values["S094.r4"], values["S094.s4"]) == (102, 154, 54)


@pytest.mark.parametrize("direction", [1, -1])
def test_rating_conditions_and_trend_restrictions(direction):
    # Ten votes agree. EMA13 trend allows either Stoch RSI or bull/bear power,
    # but the two cannot both vote in this direction at once.
    sign = direction
    values = {
        "S096": 50 - 25 * sign, "S077": -110 * sign, "S069": 25, "S072": sign,
        "S078": 20 + sign, "S078.minus": 20 - sign, "S098": 50 - 35 * sign,
        "S098.d": 50 - 40 * sign, "S099": 50 - 35 * sign, "S099.d": 50 - 40 * sign,
        "S084": sign, "S086.histogram": sign, "S104": -50 - 35 * sign, "S101": 50 + 25 * sign,
        "S074.bull": 1, "S074.bear": -1,
    }

    def score(trend: int):
        return _oscillator_score(
            values, prev_rsi=50 - 26 * sign, prev_cci=-120 * sign, prev_adx=25 - sign,
            prev_ao=0, older_ao=0, prev_momentum=0, prev_wr=-50 - 40 * sign,
            trend=trend, prev_bull=2 if sign < 0 else 1, prev_bear=-2 if sign > 0 else -1,
        )

    assert score(sign) == score(-sign) == pytest.approx(10 * sign / 11)
    assert score(0) == pytest.approx(9 * sign / 11)
    values["S069"] = 20  # ADX must be strictly above 20.
    assert score(0) == pytest.approx(8 * sign / 11)
