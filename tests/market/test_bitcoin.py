from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.bitcoin import DAY, STEP, bitcoin

SATURDAY = datetime(2026, 12, 12, tzinfo=UTC)
START = int(SATURDAY.timestamp())


def archive():
    return {"chart": {"result": [{
        "meta": {"symbol": "BTC-USD", "currency": "USD", "dataGranularity": "1d"},
        "timestamp": [START - 2 * DAY, START - DAY, START],
        "indicators": {"quote": [{
            "open": [45, 90, 500], "high": [55, 99, 501],
            "low": [40, 87, 499], "close": [50, 91, 500],
        }]},
    }]}}


@pytest.fixture
def feeds(monkeypatch):
    responses = {
        "archive": archive(),
        "1440": {"error": [], "result": {"XXBTZUSD": [
            [START - DAY, "95", "123", "90", "102"],
            [START, "102", "999", "101", "999"],  # uncommitted day
        ]}},
        "5": {"error": [], "result": {"XXBTZUSD": [
            [START - DAY + STEP, "100", "110", "98", "108"],
            [START, "102", "130", "97", "104"],
            [START + STEP, "104", "123", "100", "120"],
            [START + 2 * STEP, "120", "999", "120", "999"],  # future
        ]}},
    }
    calls = Counter()

    def respond(request):
        feed = request.url.params.get("interval")
        if feed == "1d":
            feed = "archive"
            assert request.url.path.endswith("/BTC-USD")
            assert request.url.params["period1"] == "0"
        else:
            assert request.url.params["pair"] == "XBTUSD"
        calls[feed] += 1
        if feed not in responses:
            raise httpx.ReadTimeout("offline")
        return httpx.Response(200, json=responses[feed])

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(market_client, "get", lambda: client)
        yield responses, calls


def test_bitcoin_utc_weekend_candles_and_rolling_change(tmp_path, feeds):
    responses, calls = feeds
    cache = DiskCache(tmp_path)
    now = SATURDAY + timedelta(minutes=6)
    result = bitcoin(cache, now=now)
    assert result.as_of == SATURDAY.date()
    assert result.value == result.history[-1].value == 120
    assert result.change == result.change_pct == 20
    assert [point.value for point in result.history] == [50, 102, 120]
    assert (result.history[-1].open, result.history[-1].high, result.history[-1].low) == (102, 130, 97)
    assert bitcoin(cache, now=now + timedelta(seconds=30)) == result
    assert calls == {"archive": 1, "1440": 1, "5": 1}

    # Near the end of a bucket, use its close for the 24h comparison.
    changed = bitcoin(cache, now=now + timedelta(minutes=3))
    assert changed.change == 12 and changed.change_pct == pytest.approx(11.11111)
    assert calls == {"archive": 1, "1440": 1, "5": 2}

    # On failure, retain completed prices but never present the old quote as live.
    responses.clear()
    offline = bitcoin(cache, now=now + timedelta(minutes=5))
    assert offline.value is offline.change is offline.change_pct is None
    assert [p.value for p in offline.history] == [50, 102]
    assert offline.as_of == (SATURDAY - timedelta(days=1)).date()


def test_bitcoin_missing_history_and_invalid_intraday_data(tmp_path, feeds):
    responses, _ = feeds
    responses["archive"]["chart"]["result"][0]["meta"]["currency"] = "EUR"
    responses["5"]["result"]["XXBTZUSD"][0][1] = "nan"
    responses["5"]["result"]["XXBTZUSD"][1][2] = "100"  # high below open
    result = bitcoin(DiskCache(tmp_path), now=SATURDAY + timedelta(minutes=6))
    assert result.source == "Kraken"
    assert [p.value for p in result.history] == [102, 120]
    assert result.change is result.change_pct is None
    assert result.history[-1].high is None  # do not invent a range from a partial day


def test_bitcoin_rollover_refreshes_even_when_cache_is_young(tmp_path, feeds):
    responses, calls = feeds
    cache = DiskCache(tmp_path)
    now = SATURDAY + timedelta(days=1)
    responses["5"]["result"]["XXBTZUSD"] = [
        [START + i * STEP, "100", "120", "90", "112"] for i in range(DAY // STEP)
    ]
    assert bitcoin(cache, now=now - timedelta(seconds=10)).value == 112
    responses["1440"]["result"]["XXBTZUSD"][-1] = [START, "100", "120", "90", "112"]
    responses["5"]["result"]["XXBTZUSD"].append([START + DAY, "112", "113", "111", "113"])
    result = bitcoin(cache, now=now)
    assert calls == {"archive": 2, "1440": 2, "5": 2}
    assert result.as_of == now.date() and result.value == 113
    assert result.history[-1].open == 112 and result.history[-1].high == 113
    assert result.history[-2].value == 112  # yesterday's provisional quote was not cached


def test_bitcoin_uses_complete_intraday_bars_when_daily_feed_lags(tmp_path, feeds):
    responses, _ = feeds
    del responses["1440"]
    responses["5"]["result"]["XXBTZUSD"] = [
        [i, "102", "111", "90", "105"] for i in range(START - DAY, START, STEP)
    ] + [[START, "105", "106", "104", "106"]]
    result = bitcoin(DiskCache(tmp_path), now=SATURDAY)
    assert [p.value for p in result.history] == [50, 105, 106]
    assert result.history[-2].high == 111


def test_bitcoin_outage_is_isolated(tmp_path, feeds):
    responses, _ = feeds
    responses.clear()
    responses["5"] = {"error": ["EGeneral:Unavailable"]}
    result = bitcoin(DiskCache(tmp_path), now=SATURDAY)
    assert not result.history
    assert result.value is result.change is result.change_pct is result.as_of is None
