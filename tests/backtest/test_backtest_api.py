import os
import time
from datetime import datetime
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.backtest import api as feed
from backend.cache import DiskCache


def moment(stamp):
    return datetime.fromisoformat(stamp).replace(tzinfo=feed.EASTERN)


def chart(symbol="BRK-B", **meta):
    return {"result": [{
        "meta": {
            "symbol": symbol, "currency": "USD", "instrumentType": "EQUITY",
            "exchangeName": "NYQ", "dataGranularity": "1d", **meta,
        },
        "timestamp": [int(moment(f"2024-07-{day:02d}T09:30").timestamp()) for day in (1, 2, 3, 5, 6, 8)],
        "indicators": {"quote": [{"close": [100] * 6}], "adjclose": [{"adjclose": [10, 11, 12, 13, 14, 15]}]},
    }]}


def test_http_normalizes_class_shares_and_uses_only_session_adjusted_prices(monkeypatch, tmp_path):
    calls = []
    # The cache only accepts a post-close series ending on the current trading day.
    monkeypatch.setattr(feed, "datetime", Mock(now=Mock(return_value=moment("2024-07-08T17:00"))))
    monkeypatch.setattr(feed, "_download", lambda symbol, now: calls.append(symbol) or chart(symbol))
    app = FastAPI()
    app.include_router(feed.backtest_router(DiskCache(tmp_path)))
    with TestClient(app) as client:
        response = client.get("/api/backtest/brk.b")
        assert response.status_code == 200
        assert response.json() == {"symbol": "BRK-B", "prices": [
            {"date": f"2024-07-{day:02d}", "value": value} for day, value in ((1, 10), (2, 11), (3, 12), (5, 13), (8, 15))
        ]}
        assert client.get("/api/backtest/BRK-B").json() == response.json()
        assert client.get("/api/backtest/BRK..B").status_code == 400
        assert calls == ["BRK-B"]


@pytest.mark.parametrize("code", ["CXI", "TXS", "TEX", "CBOE", "BATS", "IEX"])
def test_supported_us_etf_venues(code):
    data = chart("FND", instrumentType="ETF", exchangeName=code)
    assert feed._prices("FND", data, moment("2024-07-08T17:00"))[-1]["value"] == 15


def test_cache_expires_after_early_close_and_ignores_weekend_or_future_bars(monkeypatch, tmp_path):
    closing = int(moment("2024-07-03T13:00").timestamp())
    sample = chart("VOO", instrumentType="ETF", exchangeName="PCX",
                   currentTradingPeriod={"regular": {"end": closing}})
    monkeypatch.setattr(feed, "_download", lambda symbol, now: sample)
    cache = DiskCache(tmp_path)

    def last(stamp):
        return feed.backtest_history("VOO", cache, moment(stamp))["prices"][-1]["date"]

    assert last("2024-07-03T13:14") == "2024-07-02"
    assert last("2024-07-03T13:15") == "2024-07-03"
    assert last("2024-07-05T15:59") == "2024-07-03"
    assert last("2024-07-06T18:00") == "2024-07-05"


def test_delayed_early_close_is_retried_until_the_final_bar_arrives(monkeypatch, tmp_path):
    delayed = chart(regularMarketTime=int(moment("2024-07-03T12:59").timestamp()))
    final = chart(regularMarketTime=int(moment("2024-07-03T13:00").timestamp()))
    download = Mock(side_effect=[delayed, final])
    monkeypatch.setattr(feed, "_download", download)
    cache = DiskCache(tmp_path)

    def last(stamp):
        return feed.backtest_history("BRK-B", cache, moment(stamp))["prices"][-1]["date"]

    assert last("2024-07-03T13:15") == "2024-07-02"
    assert last("2024-07-03T14:30") == "2024-07-03"
    assert last("2024-07-03T17:30") == "2024-07-03"
    assert download.call_count == 2


@pytest.mark.parametrize("change", [
    {"instrumentType": "CRYPTOCURRENCY"}, {"currency": "EUR"}, {"exchangeName": "LSE"},
])
def test_requires_us_listed_equity_or_etf_in_usd(change):
    with pytest.raises(HTTPException, match="US-listed"):
        feed._prices("BRK-B", chart(**change), moment("2024-07-09"))


def test_discards_invalid_bars_and_late_partial_close():
    sample = chart(regularMarketTime=int(moment("2024-07-08T15:59").timestamp()))
    sample["result"][0]["indicators"]["adjclose"][0]["adjclose"] = [2, None, -5, 3, float("inf"), 6]
    assert feed._prices("BRK-B", sample, moment("2024-07-08T16:21")) == [
        {"date": "2024-07-01", "value": 2}, {"date": "2024-07-05", "value": 3},
    ]


def test_no_raw_price_fallback_on_missing_adjustments_or_failed_feed(monkeypatch, tmp_path):
    sample = chart()
    cache = DiskCache(tmp_path)
    monkeypatch.setattr(feed, "_download", lambda symbol, now: sample)
    del sample["result"][0]["indicators"]["adjclose"]
    with pytest.raises(HTTPException, match="adjusted prices") as error:
        feed.backtest_history("BRK-B", cache, moment("2024-07-09"))
    assert error.value.status_code == 502
    sample["result"] = []
    with pytest.raises(HTTPException, match="No price history"):
        feed.backtest_history("BRK-B", cache, moment("2024-07-09"))
    sample.update(chart())
    assert len(feed.backtest_history("BRK-B", cache, moment("2024-07-09"))["prices"]) == 5


def test_treasury_route_returns_only_observed_three_month_percent_yields(monkeypatch, tmp_path):
    calls = []

    def download(request):
        calls.append(str(request.url))
        return httpx.Response(200, text=(
            "observation_date,DGS3MO,DGS10\n"
            "2024-07-05,-0.01,4\n2024-07-04,,4\n2024-07-03,0,4\n2024-07-02,NaN,4\n"
            "2024-07-01,4.29,4\n2024-07-06,8,4\n2999-01-01,8,4\n"
        ))

    app = FastAPI()
    app.include_router(feed.backtest_router(DiskCache(tmp_path)))
    with httpx.Client(transport=httpx.MockTransport(download)) as http, TestClient(app) as client:
        monkeypatch.setattr(feed.market_client, "get", lambda: http)
        response = client.get("/api/backtest/rates/treasury")
        assert response.status_code == 200
        assert response.json() == {"rates": [
            {"date": "2024-07-01", "value": 4.29},
            {"date": "2024-07-03", "value": 0.0},
            {"date": "2024-07-05", "value": -0.01},
        ]}
        assert client.get("/api/backtest/rates/treasury").json() == response.json()
        assert calls == ["https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO"]


@pytest.mark.parametrize("status, payload", [
    (503, "retry later"), (200, "observation_date,DGS10\n2024-07-03,4.25"),
    (200, "observation_date,DGS3MO\n2024-07-03,"),
])
def test_treasury_outage_uses_only_recent_cached_observations(monkeypatch, tmp_path, status, payload):
    cache = DiskCache(tmp_path)
    rates = [{"date": "2024-07-02", "value": 4.3}]
    cache.put_json(feed._RATES, feed._YIELD_SERIES, rates)
    entry = next(tmp_path.rglob("*.cache"))
    now = moment("2024-07-08T16:00")
    transport = httpx.MockTransport(lambda _: httpx.Response(status, text=payload))
    with httpx.Client(transport=transport) as http:
        monkeypatch.setattr(feed.market_client, "get", lambda: http)
        os.utime(entry, (time.time(), time.time() - 86400))
        assert feed.treasury_rates(cache, now) == rates
        os.utime(entry, (time.time(), time.time() - 8 * 86400))
        with pytest.raises(HTTPException) as error:
            feed.treasury_rates(cache, now)
        assert error.value.status_code == 502
