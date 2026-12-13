from datetime import datetime

import yfinance

from quantdesk.cache import DiskCache
from quantdesk.screener.api import ScreenService
from quantdesk.screener.history import price_history
from quantdesk.screener.scan import SNAPSHOT


def provider(monkeypatch, closes):
    calls = []

    class Provider:
        def history(self, **kwargs):
            calls.append(kwargs)
            return {"Close": {datetime.fromisoformat(d): v for d, v in closes.items()},
                    "Adj Close": {datetime(2010, 1, 4): 999}}

    monkeypatch.setattr(yfinance, "Ticker", lambda symbol: Provider())
    return calls


def test_price_history_filters_prices_and_caches_by_quote_date(monkeypatch, tmp_path):
    calls = provider(monkeypatch, {
        "2026-06-01": 0, "2026-06-02": float("nan"), "2026-06-03": 10, "2026-06-04": 20, "2026-06-05": 30,
    })
    cache = DiskCache(tmp_path)
    prices = price_history("AAA", "2026-06-04", cache)["prices"]
    assert prices == [{"date": "2026-06-03", "value": 10}, {"date": "2026-06-04", "value": 20}]
    assert price_history("AAA", "2026-06-04", cache)["prices"] == prices
    assert price_history("AAA", "2026-06-05", cache)["prices"][-1]["value"] == 30
    assert [call["auto_adjust"] for call in calls] == [False, False]


def test_high_close_uses_full_history_even_when_chart_only_shows_five_years(monkeypatch, tmp_path):
    calls = provider(monkeypatch, {
        "2010-01-04": 165, "2019-02-27": 120, "2019-02-28": 125,
        "2022-01-03": None, "2022-01-04": float("inf"), "2022-01-05": -1, "2022-01-06": True,
        "2024-02-29": 115, "2024-03-01": 900,
    })
    cache = DiskCache(tmp_path)
    # A legacy five-year history cannot tell us the high over all available closes.
    cache.put_json("screener-prices", "AAA:2024-02-29", [{"date": "2024-02-29", "value": 115}])
    result = price_history("AAA", "2024-02-29", cache)
    assert result["high_close"] == {"date": "2010-01-04", "value": 165}
    assert result["prices"] == [{"date": "2019-02-28", "value": 125}, {"date": "2024-02-29", "value": 115}]
    assert price_history("AAA", "2024-02-29", cache) == result
    assert len(calls) == 1 and calls[0]["period"] == "max"
    assert calls[0]["interval"] == "1d" and calls[0]["auto_adjust"] is False


def test_stale_series_has_no_high_and_can_recover(monkeypatch, tmp_path):
    closes = {"2026-01-05": 120, "2026-01-06": 90}
    calls = provider(monkeypatch, closes)
    cache = DiskCache(tmp_path)
    assert price_history("AAA", "2026-01-07", cache)["high_close"] is None
    closes["2026-01-07"] = 130
    assert price_history("AAA", "2026-01-07", cache)["high_close"] == {"date": "2026-01-07", "value": 130}
    assert len(calls) == 2


def test_detail_rejects_high_after_split_on_different_quote_basis(monkeypatch, tmp_path):
    calls = provider(monkeypatch, {"2026-01-06": 100, "2026-01-07": 90})
    cache = DiskCache(tmp_path)
    service = ScreenService(cache)
    row = {"symbol": "AAA", "as_of": "2026-01-07", "price": 180, "valuations": []}
    cache.put_json("screener", SNAPSHOT, {"stocks": [row]})
    assert service.history("AAA")["high_close"] is None
    cache.put_json("screener", SNAPSHOT, {"stocks": [dict(row, price=90.0001)]})
    history = service.history("AAA")
    assert history["high_close"] == {"date": "2026-01-06", "value": 100}
    assert history["valuations"] == [] and len(calls) == 1
