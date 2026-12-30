"""Exercise rolling daily bars through both screener assets, without network access."""
import sqlite3
from contextlib import closing
from datetime import date, datetime, time
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import api, market, market_cache, rolling

DAYS = api._sessions(date(2026, 12, 29), 320)
DAY = DAYS[-1]
PRIOR = DAYS[-2]


def stamp(day):
    return int(datetime.combine(day, time(9, 30), EASTERN).timestamp())


def prices(symbol, day, window):
    end = DAYS.index(day) + 1
    start = max(0, end - 21) if window == "1mo" else 0
    close = [100 + i / 10 + i % (7 if symbol == "SPY" else 9) for i in range(start, end)]
    return {
        "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "1d",
                 "exchangeName": "PCX" if symbol == "SPY" else "NMS",
                 "instrumentType": "EQUITY" if symbol == "ABC" else "ETF"},
        "timestamp": [stamp(d) for d in DAYS[start:end]],
        "indicators": {
            "quote": [{"open": [c - 1 for c in close], "high": [c + 1 for c in close],
                       "low": [c - 2 for c in close], "close": close, "volume": list(range(100 + start, 100 + end))}],
            "adjclose": [{"adjclose": [c * 0.9 for c in close]}],
        },
    }


def page(cache, fetch, day=DAY, symbol="ABC", *, edit=None, price=None, venue="NASDAQ"):
    def respond(path, section, deadline, **params):
        ticker = path.split("/")[-1]
        result = prices(ticker, day, params["range"])
        if edit:
            edit(ticker, params["range"], result)
        return result

    fetch.reset_mock()
    fetch.side_effect = respond
    asset = "stock" if symbol == "ABC" else "etf"
    if price is None:
        price = prices(symbol, day, "1mo")["indicators"]["quote"][0]["close"][-1]
    return market.market_page(cache, datetime.combine(day, time(18), EASTERN), day, symbol, "history", asset,
                              directory={symbol: [venue, price, "Other", None]})


def calls(fetch, symbol):
    return [call.kwargs["range"] for call in fetch.call_args_list if call.args[0].endswith("/" + symbol)]


@pytest.fixture
def feed(monkeypatch):
    fetch = Mock()
    monkeypatch.setattr(api, "_fetch", fetch)
    return fetch


@pytest.mark.parametrize("symbol", ["ABC", "FND"])
def test_incremental_update_matches_full_current_and_previous_metrics_after_restart(tmp_path, feed, symbol):
    page(DiskCache(tmp_path), feed, DAYS[-5], symbol)
    assert calls(feed, symbol) == calls(feed, "SPY") == ["2y"]
    # A fresh Actions runner restores only this file.
    restored = tmp_path / "restored"
    restored.mkdir()
    (restored / rolling.DATABASE).write_bytes((tmp_path / rolling.DATABASE).read_bytes())
    update = page(DiskCache(restored), feed, DAY, symbol)
    assert calls(feed, symbol) == calls(feed, "SPY") == ["1mo"]
    row = update["items"][symbol]
    assert row["metrics"]["S027"] and row["previous"]["S027"]
    assert row["history"][-1] == row["metrics"]["S038"] * 0.9
    assert update == page(DiskCache(tmp_path / "full"), feed, DAY, symbol)


@pytest.mark.parametrize("change", ["dividends", "splits", "capitalGains", "adjustment", "close", "gap", "short"])
def test_action_revision_or_gap_reloads_the_full_chart(tmp_path, feed, change):
    cache = DiskCache(tmp_path)
    page(cache, feed, PRIOR)

    def edit(symbol, window, result):
        if symbol != "ABC" or window != "1mo":
            return
        if change in ("dividends", "splits", "capitalGains"):
            result["events"] = {change: {"1": {"date": stamp(DAY)}}}
        elif change == "adjustment":
            result["indicators"]["adjclose"][0]["adjclose"][-3] *= 0.98
        elif change == "close":
            result["indicators"]["quote"][0]["close"][-3] -= 0.05
        elif change == "gap":
            result["indicators"]["quote"][0]["close"][-2] = None
        else:
            result["indicators"]["adjclose"][0]["adjclose"].pop()

    update = page(cache, feed, edit=edit)
    assert calls(feed, "ABC") == ["1mo", "2y"]
    assert calls(feed, "SPY") == ["1mo"]
    assert update == page(DiskCache(tmp_path / "full"), feed)


@pytest.mark.parametrize("case", ["old", "venue", "corrupt"])
def test_incompatible_cache_starts_fresh(tmp_path, feed, case):
    cache = DiskCache(tmp_path)
    page(cache, feed, DAYS[-22] if case == "old" else PRIOR)
    if case == "corrupt":
        with closing(sqlite3.connect(tmp_path / rolling.DATABASE)) as db, db:
            db.execute("UPDATE prices SET bars=? WHERE symbol='ABC'", (b"invalid",))

    def edit(ticker, window, result):
        if ticker == "ABC" and case == "venue":
            result["meta"]["exchangeName"] = "NYQ"

    assert "ABC" in page(cache, feed, edit=edit, venue="NYSE" if case == "venue" else "NASDAQ")["items"]
    assert calls(feed, "ABC") == ["2y"]


@pytest.mark.parametrize("target", ["SPY", "ABC"])
def test_rate_limit_retains_previous_bars_and_allows_retry(tmp_path, feed, target):
    cache = DiskCache(tmp_path)
    page(cache, feed, PRIOR)

    def fail(ticker, window, result):
        if ticker == target:
            raise HTTPException(429)

    blocked = page(cache, feed, edit=fail)
    assert blocked["throttled"] and not blocked["items"]
    assert calls(feed, target) == ["1mo"]
    assert page(cache, feed)["items"]["ABC"]["metrics"]["S027"]
    assert calls(feed, target) == ["1mo"]


def test_missing_spy_price_does_not_cache_a_permanently_missing_beta(tmp_path, feed):
    def edit(ticker, window, result):
        if ticker == "SPY":
            result["indicators"]["adjclose"][0]["adjclose"][-240] = None

    cache = DiskCache(tmp_path)
    partial = page(cache, feed, edit=edit)["items"]["ABC"]
    assert partial["missing"] == ["S027", "S027:prior"]
    assert partial["metrics"]["S027"] is None and partial["metrics"]["S027.126"] is not None
    assert partial["metrics"]["S097.200"] and partial["history"]
    assert page(cache, feed)["items"]["ABC"]["metrics"]["S027"]
    assert calls(feed, "SPY") == ["2y"]


def test_spy_is_both_benchmark_and_etf_from_one_request(tmp_path, feed):
    cache = DiskCache(tmp_path)
    for day, window in [(PRIOR, "2y"), (DAY, "1mo")]:
        result = page(cache, feed, day, "SPY", venue="NYSE Arca")
        assert calls(feed, "SPY") == [window]
        assert result["items"]["SPY"]["metrics"]["S027"] == pytest.approx(1)


def test_bad_directory_price_never_advances_the_rolling_window(tmp_path, feed):
    cache = DiskCache(tmp_path)
    page(cache, feed, PRIOR)
    assert not page(cache, feed, price=555)["items"]
    assert page(cache, feed)["items"]["ABC"]["metrics"]["S027"]
    assert calls(feed, "ABC") == ["1mo"]


@pytest.mark.parametrize("symbol", ["ABC", "FND"])
def test_short_seed_does_not_suppress_a_recovered_history(tmp_path, feed, symbol):
    def truncate(ticker, window, result):
        if ticker != symbol:
            return
        result["timestamp"] = result["timestamp"][-25:]
        for columns in result["indicators"].values():
            for key, data in columns[0].items():
                columns[0][key] = data[-25:]

    cache = DiskCache(tmp_path)
    short = page(cache, feed, PRIOR, symbol, edit=truncate)["items"][symbol]
    assert len(short["history"]) == 25 and short["metrics"]["S027"] is None
    assert short["metrics"]["S097.10"] and not short.get("missing")
    recovered = page(cache, feed, DAY, symbol)
    assert calls(feed, symbol) == ["2y"]
    assert recovered["items"][symbol]["metrics"]["S027"] is not None
    assert recovered == page(DiskCache(tmp_path / "fresh"), feed, DAY, symbol)


@pytest.mark.parametrize("symbol", ["ABC", "FND"])
@pytest.mark.parametrize("gap", ["benchmark", "adjusted", "offline"])
def test_retryable_gaps_keep_independent_fields_and_never_seed_the_index(tmp_path, feed, symbol, gap):
    def interrupt(ticker, window, result):
        if ticker == "SPY" and gap == "offline":
            raise TimeoutError
        if ticker == "SPY" and gap == "benchmark":
            result["indicators"]["adjclose"][0]["adjclose"][-254] = None
        if ticker == symbol and gap == "adjusted":
            result["indicators"]["adjclose"][0]["adjclose"].pop()

    cache = DiskCache(tmp_path)
    partial = page(cache, feed, DAY, symbol, edit=interrupt)["items"][symbol]
    assert partial["metrics"]["S097.200"] is not None
    if gap == "benchmark":
        assert partial["metrics"]["S027"] is not None
        assert partial["missing"] == ["S027:prior"]
    else:
        assert partial["metrics"]["S027"] is None
        assert "S027" in partial["missing"] and "S027.63:prior" in partial["missing"]
    assert ("history" in partial["missing"]) == (gap == "adjusted")
    assert len(partial["history"]) == (0 if gap == "adjusted" else api._HISTORY)
    assert not (tmp_path / market_cache.DATABASE).exists()
    recovered = page(cache, feed, DAY, symbol)["items"][symbol]
    assert calls(feed, symbol) == ["2y"]
    assert not recovered.get("missing") and recovered["previous"]["S027"] is not None
    assert len(recovered["history"]) == api._HISTORY


def test_revised_spy_close_invalidates_stock_and_etf_history_for_the_same_session(tmp_path, feed):
    def revise(ticker, window, result):
        if ticker == "SPY":
            for field in ("open", "high", "low", "close"):
                result["indicators"]["quote"][0][field][-1] *= 1.15
            result["indicators"]["adjclose"][0]["adjclose"][-1] *= 1.15

    cache = DiskCache(tmp_path)
    old = page(cache, feed)["items"]["ABC"]
    directory = {"ABC": ["NASDAQ", old["metrics"]["S038"], "Other", None]}
    now = datetime.combine(DAY, time(18), EASTERN)
    assert "ABC" in market_cache._read(cache, now, DAY, "history", "stock", directory)
    close = prices("SPY", DAY, "1mo")["indicators"]["quote"][0]["close"][-1] * 1.15
    updated = page(cache, feed, DAY, "SPY", venue="NYSE Arca", price=close, edit=revise)["items"]["SPY"]
    assert calls(feed, "SPY") == ["2y"]
    for key in ("S027", "S027.63", "S027.126"):
        assert updated["metrics"][key] == pytest.approx(1)
    assert market_cache._read(cache, now, DAY, "history", "stock", directory) == {}
    new = page(cache, feed, edit=revise)["items"]["ABC"]
    assert calls(feed, "ABC") == ["2y"] and not calls(feed, "SPY")
    assert new["metrics"]["S027"] != old["metrics"]["S027"]
    assert page(DiskCache(tmp_path / "fresh"), feed, edit=revise)["items"]["ABC"] == new
