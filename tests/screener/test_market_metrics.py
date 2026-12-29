"""Offline fixtures for the market fields in docs/screener/filters.csv."""

from datetime import date

import pytest

from backend.market.sessions import previous_trading_day
from backend.screener.metrics import market_metrics


def bars(n, end=date(2026, 12, 28)):
    dates = [end]
    for _ in range(n - 1):
        dates.append(previous_trading_day(dates[-1]))
    return dict(
        dates=dates[::-1], highs=[102.0] * n, lows=[100.0] * n, closes=[101.0] * n,
        opens=[100.0] * n, volumes=[100] * n, adjusted=[99.0] * n, benchmark={},
    )


def test_session_price_changes_gap_true_range_and_turnover():
    data = bars(2)
    data.update(highs=[102, 130], lows=[99, 110], closes=[100, 114],
                opens=[101, 120], volumes=[400, 300])
    result = market_metrics(**data)
    expected = {
        "S028": -5, "S029": -6, "S030": 20, "S031": 130, "S033": 110, "S036": 120,
        "S038": 114, "S040": 34_200, "S041": 14, "S042": 14, "S045": 100 * 30 / 110,
        "S046": 300, "S047": -25, "S048": -100,
    }
    assert {key: result[key] for key in expected} == pytest.approx(expected)


@pytest.mark.parametrize("n,suffix", [(10, ""), (20, ".20"), (50, ".50"), (90, ".90")])
def test_average_volume_includes_today_relative_volume_uses_prior_sessions(n, suffix):
    data = bars(n + 1)
    data["volumes"][0] = 100 * (n + 1)  # Prior n sessions average exactly 200.
    data["volumes"][-1] = 300
    data["closes"][-1] = 102
    result = market_metrics(**data)
    avg = 100 + 200 / n
    assert result["S026" + suffix] == pytest.approx(avg)
    assert result["S039" + suffix] == pytest.approx(102 * avg)
    assert result["S043" + suffix] == pytest.approx(1.5)
    data["volumes"][0] = None
    partial = market_metrics(**data)
    assert partial["S026" + suffix] == pytest.approx(avg)
    assert partial["S043" + suffix] is None


@pytest.mark.parametrize("prior,delta,pct,relative", [
    (None, None, None, None), (0, 100, None, None), (200, -100, -50, 0.5),
])
def test_missing_and_zero_volume_have_different_deltas(prior, delta, pct, relative):
    data = bars(11)
    data["volumes"] = [prior] * 10 + [100]
    result = market_metrics(**data)
    assert (result["S048"], result["S047"], result["S043"]) == (delta, pct, relative)
    assert result["S040"] == 10_100


def test_zero_volume_is_a_valid_observation():
    data = bars(11)
    data["volumes"][-1] = 0
    result = market_metrics(**data)
    assert result["S040"] == result["S043"] == result["S046"] == 0
    assert result["S026"] == 90
    assert result["S047"] == -100


@pytest.mark.parametrize("n,suffix", [(20, ".20"), (50, ".50"), (252, "")])
def test_breakouts_are_strict_and_require_n_prior_sessions(n, suffix):
    def signals(count, offset):
        data = bars(count)
        data["highs"][0], data["lows"][0] = 110, 90
        data["highs"][-1], data["lows"][-1] = 110 + offset, 90 - offset
        result = market_metrics(**data)
        return result["S034" + suffix], result["S035" + suffix]

    assert signals(n, 1) == (None, None)
    assert signals(n + 1, 0) == (0, 0)
    assert signals(n + 1, 1) == (1, 1)
    assert signals(n + 2, -1) == (1, 1)  # The old extremes have rolled out.


def test_calendar_performance_uses_reference_open_and_rolls_weekends_back():
    data = bars(260)
    data["highs"] = [110] * 260
    data["closes"][-1] = 108
    references = {
        "S037.7": date(2026, 12, 21), "S037": date(2026, 11, 27),  # Saturday Nov 28.
        "S037.90": date(2026, 9, 29), "S037.180": date(2026, 7, 1),
        "S037.365": date(2025, 12, 26), "S037.ytd": date(2026, 1, 2),
    }
    for price, day in enumerate(references.values(), start=101):
        data["opens"][data["dates"].index(day)] = price
    result = market_metrics(**data)
    for price, key in enumerate(references, start=101):
        assert result[key] == pytest.approx(100 * (108 / price - 1))


def test_holiday_reference_and_volatility_use_different_calendar_boundaries():
    data = bars(21, date(2026, 1, 8))
    data["highs"][0] = 150  # Dec 9 is outside the trailing 30 calendar days.
    data["highs"][-6], data["opens"][-6] = 112, 107  # Dec 31 precedes New Year's Day.
    data["highs"][-1], data["lows"][-1] = 216, 200
    data["opens"][-1], data["closes"][-1] = 210, 214
    result = market_metrics(**data)
    assert result["S037.7"] == 100
    assert result["S045.7"] == pytest.approx((4 * 2 + 8) / 5)
    assert result["S045.30"] == pytest.approx((18 * 2 + 12 + 8) / 20)

    week = market_metrics(**bars(5, date(2026, 1, 8)))
    assert week["S045.7"] == 2
    assert week["S037.7"] is week["S045.30"] is None
    short = market_metrics(**bars(4, date(2026, 1, 8)))
    assert short["S045.7"] is short["S037.ytd"] is None


@pytest.mark.parametrize("n,key", [(63, "S027.63"), (126, "S027.126"), (252, "S027")])
def test_beta_uses_n_aligned_adjusted_returns_and_requires_market_variance(n, key):
    data = bars(n + 1)
    asset, market = [80.0], [400.0]
    for i in range(n):
        r = (-0.01, 0.005, 0.012)[i % 3]
        market.append(market[-1] * (1 + r))
        asset.append(asset[-1] * (1 + 0.001 - 1.5 * r))
    data["adjusted"] = asset
    data["benchmark"] = dict(zip(data["dates"][::-1], market[::-1]))
    assert market_metrics(**data)[key] == pytest.approx(-1.5)
    asset[0] = None
    assert market_metrics(**data)[key] is None
    asset[0] = 80
    data["benchmark"] = dict.fromkeys(data["dates"], 400)
    assert market_metrics(**data)[key] is None
