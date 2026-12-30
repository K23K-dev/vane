from datetime import date, datetime, time
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.market.sessions import EASTERN
from backend.screener import api


def stock_batch(client, **params):
    return client.get("/api/screener", params={"symbols": ",".join(api._STOCK_SECTORS), **params})


def etf_batch(client, **params):
    return client.get("/api/screener", params={"asset": "etf", "symbols": ",".join(api._ETF_CATEGORIES), **params})


def chart(symbol: str) -> dict:
    days = api._sessions(date(2026, 12, 23)) + [date(2026, 12, 24)]
    return {
        "meta": {
            "symbol": symbol, "exchangeName": "NMS", "currency": "USD", "instrumentType": "EQUITY",
            "dataGranularity": "1d", "longName": f"{symbol} Inc.",
        },
        "timestamp": [int(datetime.combine(day, time(9, 30), EASTERN).timestamp()) for day in days],
        "indicators": {
            "quote": [{"close": [100] * 127 + [120]}],
            "adjclose": [{"adjclose": list(range(1, 129))}],
        },
    }


def summary(symbol: str) -> dict:
    return {
        "price": {"symbol": symbol, "currency": "USD", "regularMarketPrice": 120},
        "defaultKeyStatistics": {"trailingEps": 5, "earningsQuarterlyGrowth": 0.09},
        "financialData": {"financialCurrency": "USD", "earningsGrowth": -0.13},
    }


@pytest.fixture
def local(monkeypatch, tmp_path):
    monkeypatch.setenv("VANE_CACHE_DIR", str(tmp_path))
    monkeypatch.delenv("VANE_HOSTED", raising=False)
    monkeypatch.setattr(api, "_STOCK_SECTORS", {"ABC": "Technology"})
    clock = Mock(return_value=datetime(2026, 12, 24, 13, 14, tzinfo=EASTERN))
    monkeypatch.setattr(api, "datetime", Mock(now=clock))
    fetch = Mock(side_effect=lambda path, section, *_args, **_kwargs:
                 (chart if section == "chart" else summary)(path.split("/")[-1]))
    monkeypatch.setattr(api, "_fetch", fetch)
    with TestClient(create_app(web_dist=tmp_path)) as client:
        yield client, fetch, clock


def test_closed_session_cache_rolls_after_early_close_and_accepts_refresh(local):
    client, fetch, clock = local
    data = stock_batch(client).json()
    assert data["as_of"] == data["dates"][-1] == "2026-12-23"
    assert len(data["dates"]) == 127
    assert data["universe_size"] == 1 and not data["stale"]
    assert data["rows"] == [{
        "symbol": "ABC", "name": "ABC Inc.", "sector": "Technology", "price": 100,
        "pe": 20, "eps_growth": -0.13, "history": list(range(1, 128)), "metrics": {},
    }]
    assert stock_batch(client).json() == data
    assert fetch.call_count == 2
    assert stock_batch(client, refresh=True).json() == data
    assert fetch.call_count == 4
    clock.return_value = clock.return_value.replace(minute=15)
    updated = stock_batch(client).json()
    assert updated["as_of"] == "2026-12-24"
    assert updated["rows"][0]["pe"] == 24
    assert updated["rows"][0]["history"] == list(range(2, 129))


def test_skips_missing_and_misaligned_prices_but_keeps_missing_fundamentals(local, monkeypatch):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_STOCK_SECTORS", dict.fromkeys(["ABC", "GAP", "LATE", "WRONG"], "Technology"))

    def incomplete(path, section, *_args, **_kwargs):
        if section == "quoteSummary":
            raise TimeoutError
        symbol = path.split("/")[-1]
        result = chart(symbol)
        if symbol == "GAP":
            result["indicators"]["adjclose"][0]["adjclose"][50] = None
        if symbol == "LATE":
            result["indicators"]["quote"][0]["close"][-2] = None
        if symbol == "WRONG":
            result["meta"]["symbol"] = "OTHER"
        return result

    fetch.side_effect = incomplete
    data = stock_batch(client).json()
    assert data["universe_size"] == 4
    assert [r["symbol"] for r in data["rows"]] == ["ABC", "GAP"]
    # Preserve only the continuous adjusted suffix after the missing session.
    assert data["rows"][1]["history"] == list(range(52, 128))
    assert data["partial"] and data["warnings"]
    assert data["rows"][0]["pe"] is data["rows"][0]["eps_growth"] is None


@pytest.mark.parametrize("eps", [-1, 0, None, float("nan")])
def test_unusable_earnings_are_missing(local, eps):
    client, fetch, _ = local
    result = summary("ABC")
    result["defaultKeyStatistics"]["trailingEps"] = eps
    result["financialData"]["earningsGrowth"] = float("inf")
    fetch.side_effect = [chart("ABC"), result]
    row = stock_batch(client).json()["rows"][0]
    assert row["pe"] is row["eps_growth"] is None


def test_outage_returns_502_or_explicitly_stale_saved_session(local):
    client, fetch, clock = local
    fetch.side_effect = TimeoutError
    assert stock_batch(client).status_code == 502
    fetch.side_effect = [chart("ABC"), summary("ABC")]
    data = stock_batch(client).json()
    fetch.side_effect = TimeoutError
    assert stock_batch(client, refresh=True).json() == {**data, "stale": True}
    clock.return_value = clock.return_value.replace(minute=15)
    assert stock_batch(client).json() == {**data, "stale": True}


def test_partial_refresh_reuses_only_the_same_session(local, monkeypatch):
    client, fetch, clock = local
    monkeypatch.setattr(api, "_STOCK_SECTORS", {"ABC": "Technology", "DEF": "Utilities"})
    original = stock_batch(client).json()
    assert len(original["rows"]) == 2

    def intermittent(path, section, *_args, **_kwargs):
        if path.endswith("/DEF"):
            raise TimeoutError
        return chart("ABC") if section == "chart" else summary("ABC")

    fetch.side_effect = intermittent
    assert stock_batch(client, refresh=True).json() == original
    clock.return_value = clock.return_value.replace(minute=15)
    later = stock_batch(client).json()
    assert later["as_of"] == "2026-12-24"
    assert [row["symbol"] for row in later["rows"]] == ["ABC"]


@pytest.mark.parametrize(("asset", "symbol"), [("stock", "ABC"), ("etf", "BND")])
def test_scoped_batches_preserve_sub_dollar_precision(local, asset, symbol):
    client, fetch, _ = local
    result = chart(symbol)
    result["meta"]["instrumentType"] = "ETF" if asset == "etf" else "EQUITY"
    result["indicators"]["quote"][0]["close"][-2] = 0.9998999834
    fetch.side_effect = [result, summary(symbol)]
    row = client.get("/api/screener", params={"asset": asset, "symbols": symbol}).json()["rows"][0]
    assert row["price"] == 0.9999


def test_refresh_keeps_same_close_fundamentals_on_provider_failure(local):
    client, fetch, clock = local
    result = chart("ABC")
    result["indicators"]["quote"][0]["close"][-2] = 135.30000305175781
    fetch.side_effect = [result, summary("ABC"), result, TimeoutError, result, TimeoutError]
    original = stock_batch(client).json()
    assert original["rows"][0]["price"] == 135.30
    assert original["rows"][0]["pe"] == 135.30 / 5
    assert stock_batch(client, refresh=True).json() == original
    clock.return_value = clock.return_value.replace(minute=15)
    updated = stock_batch(client).json()["rows"][0]
    assert updated["pe"] is updated["eps_growth"] is None


def test_screener_local_only(monkeypatch, tmp_path):
    monkeypatch.setenv("VANE_HOSTED", "1")
    client = TestClient(create_app(web_dist=tmp_path))
    assert client.get("/api/screener").status_code == 404
    assert client.get("/api/screener?asset=etf").status_code == 404


def candles(symbol: str, count: int = 300) -> dict:
    data = chart(symbol)
    days = api._sessions(date(2026, 12, 23), count)
    data["meta"]["instrumentType"] = "ETF" if symbol in {"SPY", "BND"} else "EQUITY"
    data["timestamp"] = [int(datetime.combine(d, time(9, 30), EASTERN).timestamp()) for d in days]
    close = [100 + i / 10 + i % 5 for i in range(count)]
    data["indicators"] = {
        "quote": [{
            "open": [c - 0.5 for c in close], "high": [c + 2 for c in close],
            "low": [c - 1 for c in close], "close": close,
            "volume": [1000 + i for i in range(count)],
        }],
        "adjclose": [{"adjclose": [c * 0.75 for c in close]}],
    }
    return data


def test_stock_and_etf_share_daily_metrics_with_separate_caches_and_one_benchmark(local, monkeypatch):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"SPY": "US equity", "BND": "Bonds"})

    def daily(path, section, *_args, **kwargs):
        symbol = path.split("/")[-1]
        if section == "quoteSummary":
            return summary(symbol)
        assert kwargs["interval"] == "1d" and kwargs["range"] == "2y"
        return candles(symbol)

    fetch.side_effect = daily
    stock = stock_batch(client).json()
    assert stock["asset"] == "stock" and not stock["partial"]
    assert fetch.call_count == 3  # ABC, SPY and the stock fundamentals.
    row = stock["rows"][0]
    assert row["metrics"]["S038"] == row["price"] == 133.9
    assert row["history"][-1] == pytest.approx(133.9 * 0.75)
    assert row["metrics"]["S027"] == pytest.approx(1)
    assert row["metrics"]["S046"] == 1299
    assert row["metrics"]["S096"] is not None

    fetch.reset_mock()
    etfs = etf_batch(client).json()
    assert etfs["asset"] == "etf" and not etfs["partial"]
    assert [(r["symbol"], r["sector"]) for r in etfs["rows"]] == [("SPY", "US equity"), ("BND", "Bonds")]
    assert all(r["pe"] is r["eps_growth"] is None for r in etfs["rows"])
    assert etfs["rows"][1]["metrics"] == row["metrics"]
    assert stock_batch(client, asset="stock").json() == stock
    assert etf_batch(client).json() == etfs
    assert client.get("/api/screener?asset=unknown").status_code == 422
    assert fetch.call_count == 2
    assert all(call.args[1] == "chart" for call in fetch.call_args_list)


@pytest.mark.parametrize(("key", "bad"), [
    ("currency", "EUR"), ("instrumentType", "EQUITY"), ("dataGranularity", "1wk"), ("symbol", "OTHER"),
])
def test_rejects_wrong_etf_metadata(local, monkeypatch, key, bad):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"SPY": "US equity"})
    result = candles("SPY")
    result["meta"][key] = bad
    fetch.side_effect = [result]
    assert etf_batch(client).status_code == 502


def test_delayed_trade_does_not_count_as_a_completed_early_close(local):
    client, fetch, clock = local
    clock.return_value = clock.return_value.replace(minute=15)
    result = chart("ABC")
    result["meta"]["regularMarketTime"] = int(clock.return_value.replace(hour=12, minute=59).timestamp())
    fetch.side_effect = [result]
    assert stock_batch(client).status_code == 502


def test_broken_ohlc_window_keeps_shorter_indicators_and_independent_adjusted_returns(local, monkeypatch):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"SPY": "US equity"})
    result = candles("SPY")
    result["indicators"]["quote"][0]["low"][-25] = 1500
    fetch.side_effect = [result]
    data = etf_batch(client).json()
    row = data["rows"][0]
    assert len(row["history"]) == 127
    assert row["metrics"]["S096"] is not None
    assert row["metrics"]["S034.20"] == 1
    assert row["metrics"]["S034.50"] is None
    assert row["metrics"]["S027"] is None and data["partial"]


@pytest.mark.parametrize("volume", [None, -1, float("nan"), True])
def test_invalid_volume_does_not_remove_price_metrics(local, monkeypatch, volume):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"SPY": "US equity"})
    result = candles("SPY")
    result["indicators"]["quote"][0]["volume"][-1] = volume
    fetch.side_effect = [result]
    data = etf_batch(client).json()
    metrics = data["rows"][0]["metrics"]
    assert metrics["S046"] is metrics["S026"] is metrics["S103"] is None
    assert metrics["S096"] is not None and metrics["S027"] == pytest.approx(1)
    assert data["partial"]


def test_new_listing_and_absent_adjustments_preserve_price_data(local, monkeypatch):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"BND": "Bonds"})
    result = candles("BND", 8)
    del result["indicators"]["adjclose"]
    fetch.side_effect = [result]
    row = etf_batch(client).json()["rows"][0]
    assert row["history"] == []
    assert row["metrics"]["S046"] == 1007
    assert row["metrics"]["S096"] is None


def test_missing_spy_can_only_disable_beta(local):
    client, fetch, _ = local
    fetch.side_effect = [candles("ABC"), TimeoutError, summary("ABC")]
    data = stock_batch(client).json()
    row = data["rows"][0]
    assert data["partial"] and row["metrics"]["S027.63"] is None
    assert row["metrics"]["S096"] is not None
    assert row["pe"] == pytest.approx(133.9 / 5)


def test_zero_volume_is_valid_but_missing_past_volume_disables_only_affected_windows(local, monkeypatch):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"SPY": "US equity"})
    result = candles("SPY")
    volume = result["indicators"]["quote"][0]["volume"]
    volume[-1] = 0
    fetch.side_effect = [result, result]
    data = etf_batch(client).json()
    metrics = data["rows"][0]["metrics"]
    assert not data["partial"]
    assert metrics["S046"] == metrics["S043.90"] == 0
    volume[-30] = None
    updated = etf_batch(client, refresh=True).json()
    metrics = updated["rows"][0]["metrics"]
    assert updated["partial"]
    assert metrics["S043.90"] is metrics["S026.90"] is None
    assert metrics["S043.20"] == 0


def test_retry_incomplete_stock_fundamentals_does_not_refetch_candles(local, monkeypatch):
    client, fetch, _ = local
    fetch.side_effect = [candles("ABC"), candles("SPY"), TimeoutError]
    data = stock_batch(client).json()
    assert data["partial"] and data["rows"][0]["pe"] is None
    assert stock_batch(client).json() == data
    assert fetch.call_count == 3

    read = api.DiskCache.get_json

    def after_retry_interval(self, namespace, key, *, max_age_seconds):
        if max_age_seconds == 300:
            return None
        return read(self, namespace, key, max_age_seconds=max_age_seconds)

    monkeypatch.setattr(api.DiskCache, "get_json", after_retry_interval)
    fetch.reset_mock()
    fetch.side_effect = [summary("ABC")]
    updated = stock_batch(client).json()
    assert not updated["partial"] and updated["rows"][0]["pe"] == pytest.approx(133.9 / 5)
    assert updated["rows"][0]["metrics"] == data["rows"][0]["metrics"]
    assert fetch.call_count == 1 and fetch.call_args.args[1] == "quoteSummary"


def test_misaligned_columns_do_not_shift_prices_or_volumes(local, monkeypatch):
    client, fetch, _ = local
    monkeypatch.setattr(api, "_ETF_CATEGORIES", {"SPY": "US equity"})
    result = candles("SPY")
    result["indicators"]["quote"][0]["volume"].pop(0)
    result["indicators"]["adjclose"][0]["adjclose"].pop(0)
    fetch.side_effect = [result]
    data = etf_batch(client).json()
    row = data["rows"][0]
    assert data["partial"] and row["history"] == []
    assert row["metrics"]["S046"] is row["metrics"]["S027"] is None
    assert row["metrics"]["S038"] == 133.9


def test_universe_includes_sector_and_bond_funds():
    assert len(api._ETF_CATEGORIES) == 44
    assert set(api.SECTORS).issubset(api._ETF_CATEGORIES)
    assert {"SPY", "BND", "TLT", "JAAA", "JEPI", "GLD"}.issubset(api._ETF_CATEGORIES)
    assert not set(api._STOCK_SECTORS).intersection(api._ETF_CATEGORIES)
