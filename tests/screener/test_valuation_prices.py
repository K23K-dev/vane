import os
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from quantdesk.screener import fundamentals, valuation_prices as feed, yahoo


def _moment(day, hour=9):
    return datetime(2024, 7, day, hour, 30, tzinfo=feed.EASTERN)


def _split(day, a, b):
    return {"date": int(_moment(day).timestamp()), "numerator": a, "denominator": b}


def _sample(**metadata):
    return {"chart": {"result": [{
        "meta": dict(symbol="BRK-B", currency="USD", dataGranularity="1d", instrumentType="EQUITY") | metadata,
        "timestamp": [int(_moment(day).timestamp()) for day in (1, 2, 3, 5, 6, 8, 9)],
        "indicators": {"quote": [{"close": [21, 22, 23, 24, 25, 26, 27]}],
                       "adjclose": [{"adjclose": [1, 2, 3, 4, 5, 6, 7]}]},
        "events": {"splits": {"first": _split(2, 4, 1), "reverse": _split(5, 1, 5), "next": _split(9, 2, 1)}},
    }]}}


def test_prices_keep_split_basis_without_dividends_and_skip_partial_close_and_weekend():
    data = feed._parse("BRK-B", _sample(), _moment(8, 15))
    assert data["closes"] == {"2024-07-01": 21, "2024-07-02": 22, "2024-07-03": 23, "2024-07-05": 24}
    assert data["splits"] == {"2024-07-02": 4, "2024-07-05": .2}


def test_bad_prices_and_no_actions():
    payload = _sample()
    series = payload["chart"]["result"][0]
    del series["events"]
    series["indicators"]["quote"][0]["close"] = [11, False, float("nan"), 0, 1, 15, None]
    assert feed._parse("BRK-B", payload, _moment(10)) == {
        "closes": {"2024-07-01": 11, "2024-07-08": 15}, "splits": {},
    }


@pytest.mark.parametrize("change", [
    {"symbol": "MA"}, {"currency": "EUR"}, {"dataGranularity": "1wk"}, {"instrumentType": "INDEX"},
])
def test_wrong_series_rejected(change):
    with pytest.raises(ValueError):
        feed._parse("BRK-B", _sample(**change), _moment(10))


@pytest.mark.parametrize("ratio", [(2, 0), (-1, 4), (True, 1), (1, float("inf")), (4, 3)])
def test_invalid_or_conflicting_split_is_not_silently_dropped(ratio):
    payload = _sample()
    payload["chart"]["result"][0]["events"]["splits"]["other"] = _split(2, *ratio)
    with pytest.raises(ValueError):
        feed._parse("BRK-B", payload, _moment(8))


def test_cache_reused_for_week_and_expired_failures_retried(monkeypatch, tmp_path):
    calls = []
    answers = iter([_sample(), {}, _sample()])
    monkeypatch.setattr(feed, "_download", lambda symbol, now: calls.append(symbol) or next(answers))
    assert feed.valuation_prices("../bad", tmp_path) == {}
    assert feed.valuation_prices("BRK..B", tmp_path) == {}
    first = feed.valuation_prices("brk.b", tmp_path)
    assert first["splits"]["2024-07-02"] == 4
    entry = next(tmp_path.rglob("*.cache"))
    os.utime(entry, (time.time(), time.time() - 6 * 86400))
    assert feed.valuation_prices("BRK-B", tmp_path) == first
    assert calls == ["BRK-B"]
    os.utime(entry, (time.time(), time.time() - 8 * 86400))
    assert feed.valuation_prices("BRK-B", tmp_path) == {}
    assert feed.valuation_prices("BRK-B", tmp_path) == first
    assert calls == ["BRK-B"] * 3


@pytest.mark.parametrize(("error", "limit", "pause"), [(feed.YFRateLimitError(), 1, 300), (TimeoutError(), 3, 60)])
def test_rate_limits_and_repeated_failures_pause_requests(monkeypatch, tmp_path, error, limit, pause):
    calls = []
    tick = 100

    def request(url, params, timeout):
        calls.append((url, params))
        if len(calls) <= limit:
            raise error
        if "timeseries" in url:
            return {"timeseries": {"result": [{"meta": {"symbol": ["MA"], "type": ["annualNetIncome"]}}]}}
        return _sample()

    clock = SimpleNamespace(monotonic=lambda: tick, sleep=lambda _: None)
    monkeypatch.setattr(feed, "_failures", 0)
    monkeypatch.setattr(feed, "_outage_until", 0)
    monkeypatch.setattr(feed, "time", clock)
    monkeypatch.setattr(yahoo, "_retry_after", 0)
    monkeypatch.setattr(yahoo, "_next_request", 0)
    monkeypatch.setattr(yahoo, "time", clock)
    monkeypatch.setattr(yahoo, "YfData", lambda: SimpleNamespace(get_raw_json=request))
    for _ in range(limit + 1):
        assert feed.valuation_prices("MA", tmp_path) == {}
    assert len(calls) == limit
    tick += pause - 1
    if isinstance(error, feed.YFRateLimitError):
        with pytest.raises(feed.YFRateLimitError):
            fundamentals._download("MA")
    else:
        assert fundamentals.fundamentals("MA", tmp_path)["annual"] == []
        assert len(calls) == limit + 1
    before = len(calls)
    assert feed.valuation_prices("MA", tmp_path) == {}
    assert len(calls) == before
    tick += 2
    assert feed.valuation_prices("BRK.B", tmp_path)["closes"]
    url, params = calls[-1]
    assert url.endswith("/BRK-B")
    assert params["events"] == "splits" and params["interval"] == "1d"
    assert params["period2"] - params["period1"] >= 13 * 365 * 86400


def test_same_request_budget_across_feeds_and_missing_data_is_isolated(monkeypatch, tmp_path):
    times = []
    tick = 100.0

    def sleep(seconds):
        nonlocal tick
        tick += seconds

    def request(url, **kwargs):
        times.append(tick)
        return {} if "timeseries" in url else _sample()

    monkeypatch.setattr(yahoo, "_retry_after", 0)
    monkeypatch.setattr(yahoo, "_next_request", 0)
    monkeypatch.setattr(yahoo, "time", SimpleNamespace(monotonic=lambda: tick, sleep=sleep))
    monkeypatch.setattr(yahoo, "YfData", lambda: SimpleNamespace(get_raw_json=request))
    with pytest.raises(ValueError):
        fundamentals.fundamentals("BRK-B", tmp_path)
    assert feed.valuation_prices("BRK-B", tmp_path)["closes"]
    with pytest.raises(ValueError):
        fundamentals.fundamentals("V", tmp_path)
    assert times == pytest.approx([100, 100.4, 100.8])
