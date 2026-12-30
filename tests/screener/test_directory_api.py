"""Exercise the full-directory routes through FastAPI with local providers only."""
import os
import sqlite3
import time as clock
from contextlib import closing
from datetime import date, datetime, time
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import api, details, listings, market, market_cache, market_quotes
from backend.screener.history_projection import DAILY_FIELDS, MAX_FIELDS


DAY = "2026-12-28"
NOW = datetime(2026, 12, 29, 7, tzinfo=EASTERN)
PAGE = "/api/screener/market-page"
CACHED = "/api/screener/market-cache"
STOCKS = [("ABC", "NASDAQ"), ("MISS", "NYSE"), ("CLASH", "NYSE")]
FUNDS = [("FND", "Cboe BZX"), ("EMPTY", "NASDAQ"), ("SWAP", "NYSE Arca")]


def directory(entries):
    rows = [{"symbol": symbol, "listed_symbol": symbol, "name": f"{symbol} name", "exchange": venue}
            for symbol, venue in entries]
    return {"as_of": "2026-12-29", "rows": rows, "warnings": [], "stale": False}


def quotes(cache, now, refresh, *, symbols, asset):
    equity = asset == "stock"
    (symbol, venue), _, (conflict, _) = STOCKS if equity else FUNDS
    matched = {"price": 150, "exchange": venue, "metrics": {"S038": 150, "S046": 5000},
               "previous": {"S038": 149}}
    if equity:
        matched.update(sector="Technology", pe=25)
    else:
        matched["metrics"]["E107"] = 1000000
    return {"as_of": DAY, "retrieved": NOW.isoformat(), "stale": False, "warnings": [],
            "quotes": {symbol: matched, conflict: {"exchange": "NASDAQ", "price": 999, "metrics": {"S038": 999}},
                       "EXTRA": {"price": 101, "exchange": venue}}}


def chart(path, section, deadline, **params):
    assert section == "chart" and params["interval"] == "1d"
    symbol = path.rsplit("/", 1)[-1]
    venue = {"ABC": "NMS", "FND": "BTS", "SPY": "PCX"}[symbol]
    days = api._sessions(date.fromisoformat(DAY), 130)
    closes = list(range(21, 151))
    return {
        "meta": {"symbol": symbol, "exchangeName": venue, "currency": "USD", "dataGranularity": "1d",
                 "instrumentType": "EQUITY" if symbol == "ABC" else "ETF"},
        "timestamp": [int(datetime.combine(d, time(9, 30), EASTERN).timestamp()) for d in days],
        "indicators": {
            "quote": [{"open": [v - 1 for v in closes], "close": closes, "high": [v + 1 for v in closes],
                       "low": [v - 2 for v in closes], "volume": [2000] * len(days)}],
            "adjclose": [{"adjclose": [v / 2 for v in closes]}],
        },
    }


@pytest.fixture
def local(tmp_path, monkeypatch):
    providers = {"stock": Mock(return_value=directory(STOCKS)), "etf": Mock(return_value=directory(FUNDS))}
    batch, history = Mock(side_effect=quotes), Mock(side_effect=chart)
    monkeypatch.setattr(listings, "get_listings", providers["stock"])
    monkeypatch.setattr(listings, "get_etf_listings", providers["etf"])
    monkeypatch.setattr(market_quotes, "get_quotes", batch)
    monkeypatch.setattr(market, "members", lambda *_: ["ABC"])
    monkeypatch.setattr(market, "supplement_metrics", lambda *_: {})
    monkeypatch.setattr(market, "offering_metrics", lambda *_: {})
    monkeypatch.setattr(api, "_fetch", history)
    monkeypatch.setattr(api, "datetime", Mock(now=Mock(return_value=NOW)))
    monkeypatch.setattr(details, "details_page", Mock(side_effect=AssertionError("Unexpected profile fetch")))
    app = FastAPI()
    app.include_router(api.screener_router(DiskCache(tmp_path)))
    with TestClient(app) as client:
        yield client, providers, batch, history


@pytest.mark.parametrize(("asset", "path", "entries"), [
    ("stock", "/api/screener", STOCKS), ("etf", "/api/screener?asset=etf", FUNDS),
])
def test_full_directory_keeps_unpriced_listings_and_discards_conflicting_quotes(local, asset, path, entries):
    client, providers, batch, history = local
    response = client.get(path)
    assert response.status_code == 200
    data = response.json()
    assert data["asset"] == asset and data["as_of"] == data["dates"][-1] == DAY
    assert data["universe_size"] == len(entries) and data["partial"] and not data["stale"]
    assert data["directory"]["priced"] == 1 and data["omitted"] == []
    assert data["directory"]["indexed"] is True
    assert [(r["symbol"], r["exchange"]) for r in data["rows"]] == entries
    assert batch.call_args.kwargs == {"symbols": [s for s, _ in entries], "asset": asset}
    assert providers[asset].call_count == 1 and history.call_count == 0
    priced, *missing = data["rows"]
    assert priced["price"] == 150 and priced["previous"] == {"S038": 149}
    assert all(r["price"] is None and "S038" not in r["metrics"] for r in missing)
    if asset == "stock":
        assert priced["sector"] == "Technology" and priced["pe"] == 25
        assert missing[-1]["metrics"]["S005"] == "NYSE"
        assert "S162" in data["directory"]["bulk"]
    else:
        assert priced["metrics"]["E107"] == 1000000 and "S005" not in priced["metrics"]
        assert missing[-1]["metrics"]["E007"] == "NYSE Arca"
        assert "E107" in data["directory"]["bulk"] and "S162" not in data["directory"]["bulk"]


@pytest.mark.parametrize("asset", ["stock", "etf"])
def test_duplicate_directory_symbols_rejected_before_quotes(local, asset):
    client, providers, batch, _ = local
    rows = providers[asset].return_value["rows"]
    rows[-1]["symbol"] = rows[0]["symbol"]
    assert client.get("/api/screener", params={"asset": asset}).status_code == 502
    batch.assert_not_called()


def test_quote_outage_still_serves_the_directory_and_never_calls_individual_charts(local):
    client, _, batch, history = local
    batch.side_effect = TimeoutError
    data = client.get("/api/screener?refresh=true").json()
    assert data["warnings"] and data["directory"]["priced"] == 0 and len(data["rows"]) == len(STOCKS)
    assert all(row["price"] is None for row in data["rows"])
    history.assert_not_called()


def test_pages_require_current_snapshot_asset_and_distinct_known_symbols(local):
    client, _, _, history = local
    query = {"kind": "history", "as_of": DAY, "symbols": "ABC"}
    assert client.get(PAGE, params=query).status_code == 409
    assert client.get("/api/screener").status_code == 200
    for patch in ({"symbols": ""}, {"symbols": "ABC,"}, {"symbols": "ABC,ABC"}, {"symbols": "UNKNOWN"},
                  {"kind": "other"}, {"asset": "bond"}, {"as_of": "invalid"}):
        assert client.get(PAGE, params={**query, **patch}).status_code == 422
    for patch in ({"asset": "etf"}, {"as_of": "2026-12-24"}):
        assert client.get(PAGE, params={**query, **patch}).status_code == 409
    history.assert_not_called()


def test_page_limit_applies_even_when_every_symbol_is_listed(local):
    client, providers, _, history = local
    names = ["T" + chr(ord("A") + i) for i in range(details.PAGE + 1)]
    providers["stock"].return_value = directory(STOCKS + [(s, "NYSE") for s in names])
    assert client.get("/api/screener").status_code == 200
    response = client.get(PAGE, params={"kind": "history", "as_of": DAY, "symbols": ",".join(names)})
    assert response.status_code == 422
    history.assert_not_called()


def test_stale_snapshot_keeps_its_date_and_cannot_seed_fresh_history(local):
    client, _, batch, history = local
    batch.side_effect = None
    batch.return_value = {**quotes(None, NOW, False, symbols=[], asset="stock"),
                          "as_of": "2026-12-24", "stale": True, "warnings": ["Cached batch"]}
    data = client.get("/api/screener").json()
    assert data["stale"] and data["as_of"] == data["dates"][-1] == "2026-12-24"
    for stamp in ("2026-12-24", DAY):
        response = client.get(PAGE, params={"kind": "history", "symbols": "ABC", "as_of": stamp})
        assert response.status_code == 409
    history.assert_not_called()


@pytest.mark.parametrize(("asset", "symbol"), [("stock", "ABC"), ("etf", "FND")])
def test_history_page_calculates_and_caches_aligned_daily_values(local, asset, symbol):
    client, _, _, history = local
    assert client.get("/api/screener", params={"asset": asset}).status_code == 200
    query = {"kind": "history", "as_of": DAY, "symbols": symbol, "asset": asset}
    page = client.get(PAGE, params=query).json()
    assert page["asset"] == asset and page["as_of"] == DAY
    item = page["items"][symbol]
    assert len(item["history"]) == api._HISTORY and item["history"][-1] == 75
    assert item["metrics"]["S038"] == 150 and item["previous"]["S038"] == 149
    assert item["metrics"]["S097.50"] == pytest.approx(125.5)
    assert client.get(PAGE, params=query).json() == page
    assert [c.args[0].rsplit("/", 1)[-1] for c in history.call_args_list] == ["SPY", symbol]


@pytest.mark.parametrize("wrong_venue", [False, True])
def test_mismatched_history_cannot_replace_directory_values(local, wrong_venue):
    client, _, _, history = local
    client.get("/api/screener")

    def mismatch(*args, **kwargs):
        result = chart(*args, **kwargs)
        if result["meta"]["symbol"] == "ABC":
            if wrong_venue:
                result["meta"]["exchangeName"] = "NYQ"
            else:
                result["indicators"]["quote"][0]["close"][-1] = 149
        return result

    history.side_effect = mismatch
    response = client.get(PAGE, params={"kind": "history", "symbols": "ABC", "as_of": DAY})
    assert response.status_code == 200 and not response.json()["items"]


def test_details_passes_only_priced_rows_with_cached_basis(local, monkeypatch):
    client, _, _, _ = local
    client.get("/api/screener")
    result = {"asset": "stock", "as_of": DAY, "items": {"ABC": {"metrics": {"S168": 25}}}, "next": None}
    fetch = Mock(return_value=result)
    monkeypatch.setattr(details, "details_page", fetch)
    response = client.get(PAGE, params={"kind": "details", "symbols": "ABC,MISS,CLASH", "as_of": DAY})
    assert response.json() == result
    assert fetch.call_args.args[1]["rows"] == [{"symbol": "ABC", "price": 150, "sector": "Technology", "exchange": "NASDAQ",
                                                "metrics": {"S038": 150}, "previous": {"S038": 149}}]


@pytest.mark.parametrize(("asset", "symbol"), [("stock", "ABC"), ("etf", "FND")])
def test_market_cache_reads_all_patches_after_restart_without_providers(local, tmp_path, asset, symbol):
    client, providers, batch, history = local
    params = {"as_of": DAY, "kind": "history", "asset": asset}
    assert client.get(CACHED, params=params).status_code == 409
    client.get("/api/screener", params={"asset": asset})
    assert client.get(CACHED, params=params).json() == {"asset": asset, "as_of": DAY, "items": {}}
    assert not (tmp_path / market_cache.DATABASE).exists()
    page = client.get(PAGE, params={**params, "symbols": symbol}).json()
    assert symbol in page["items"]
    for provider in [*providers.values(), batch, history]:
        provider.reset_mock()
    app = FastAPI()
    app.include_router(api.screener_router(DiskCache(tmp_path)))
    with TestClient(app) as restarted:
        assert restarted.get(CACHED, params=params).json() == page
        assert restarted.get(CACHED, params={**params, "kind": "details"}).json()["items"] == {}
        assert restarted.get(CACHED, params={**params, "as_of": "2026-12-24"}).status_code == 409
        for patch in ({"asset": "bond"}, {"kind": "other"}, {"as_of": "invalid"}):
            assert restarted.get(CACHED, params={**params, **patch}).status_code == 422
    for provider in [*providers.values(), batch, history]:
        provider.assert_not_called()


def test_market_cache_returns_partial_details_and_accepts_retries(local, monkeypatch, tmp_path):
    client, *_ = local
    client.get("/api/screener")
    cache = DiskCache(tmp_path)
    params = {"kind": "details", "as_of": DAY}
    partial = {"metrics": {"S102": 151.75}, "missing": ["profile"], "retrieved": NOW.isoformat()}
    full = {**partial, "metrics": {**partial["metrics"], "S168": 25}, "missing": []}
    fetch = Mock(side_effect=[{"items": {"ABC": item}} for item in (partial, full)])
    monkeypatch.setattr(details, "details_page", fetch)
    for item in (partial, full):
        response = client.get(PAGE, params={**params, "symbols": "ABC"})
        assert response.json()["items"]["ABC"] == item
        assert client.get(CACHED, params=params).json()["items"] == {"ABC": item}
    assert client.get(PAGE, params={**params, "symbols": "ABC"}).json()["items"] == {"ABC": full}
    assert fetch.call_count == 2
    for field, new_value in enumerate(["NYSE", 155, "Energy", 148]):
        row = ["NASDAQ", 150, "Technology", 149]
        row[field] = new_value
        cache.put_json("screener-directory-v1", "stock:" + DAY, {"ABC": row})
        assert client.get(CACHED, params=params).json()["items"] == {}
    cache.put_json("screener-directory-v1", "stock:" + DAY, {"OTHER": row})
    assert client.get(CACHED, params=params).json()["items"] == {}


def test_market_cache_offline_seed_checks_venue_strips_extended_hours_and_keeps_file_age(local, tmp_path):
    client, _, _, history = local
    client.get("/api/screener")
    cache = DiskCache(tmp_path)
    key = f"stock:{DAY}:ABC:150:Technology"
    params = {"kind": "details", "as_of": DAY}
    metrics = {"S005": "NYSE", "S057": 5, "S063": 148, "S064": 151, "S054": 152.1, "S102": 150}
    cache.put_json(details.DETAILS, key, {"metrics": metrics, "missing": []})
    market_cache.seed(cache, NOW, "stock", "details")
    assert client.get(CACHED, params=params).json()["items"] == {}
    metrics["S005"] = "NASDAQ"
    cache.put_json(details.DETAILS, key, {"metrics": metrics, "missing": ["statements"]})
    expired_today = clock.time() - 1000
    os.utime(cache._path(details.DETAILS, key), (expired_today, expired_today))
    market_cache.seed(cache, NOW, "stock", "details")
    item = client.get(CACHED, params=params).json()["items"]["ABC"]
    assert item["missing"] == ["statements"] and item["metrics"]["S102"] == 150
    assert not {f"S{i:03}" for i in range(49, 66)}.intersection(item["metrics"])
    api.datetime.now.return_value = datetime(2026, 12, 28, 19, tzinfo=EASTERN)
    assert client.get(CACHED, params=params).json()["items"] == {}
    history.assert_not_called()


def test_old_sqlite_entries_return_only_regular_session_metrics(local, tmp_path):
    client, *_ = local
    client.get("/api/screener")
    cache = DiskCache(tmp_path)
    directory = market_cache.current_directory(cache, NOW, date.fromisoformat(DAY), "stock")
    metrics = {**{f"S{i:03}": 1 for i in range(49, 66)}, "S102": 150}
    market_cache.save_patches(cache, "stock", DAY, "details", directory,
                              {"ABC": {"metrics": metrics, "missing": []}})
    for route, extra in [(CACHED, {}), (PAGE, {"symbols": "ABC"})]:
        data = client.get(route, params={"kind": "details", "as_of": DAY, **extra}).json()
        assert data["items"]["ABC"]["metrics"] == {"S102": 150}


def test_market_cache_expires_history_and_cleans_up_prior_sessions(local, tmp_path):
    client, *_ = local
    client.get("/api/screener")
    params = {"kind": "history", "as_of": DAY}
    query = {**params, "symbols": "ABC"}
    first = client.get(PAGE, params=query).json()
    assert client.get(CACHED, params=params).json() == first
    with closing(sqlite3.connect(tmp_path / market_cache.DATABASE)) as db:
        with db:
            db.execute("UPDATE patches SET saved = saved - 86401")
        assert client.get(CACHED, params=params).json()["items"] == {}
        with db:
            db.execute("UPDATE patches SET session='2026-12-24'")
        assert client.get(PAGE, params=query).json() == first
        assert db.execute("SELECT session FROM patches").fetchall() == [(DAY,)]


def test_damaged_optional_index_keeps_market_pages_available(local, tmp_path):
    client, *_ = local
    client.get("/api/screener")
    (tmp_path / market_cache.DATABASE).write_bytes(b"damaged")
    params = {"kind": "history", "as_of": DAY}
    assert "ABC" in client.get(PAGE, params={**params, "symbols": "ABC"}).json()["items"]
    assert client.get(CACHED, params=params).json() == {"asset": "stock", "as_of": DAY, "items": {}}


@pytest.mark.parametrize(("asset", "symbol"), [("stock", "ABC"), ("etf", "FND")])
def test_history_projection_matches_full_values_without_fetching_history(local, tmp_path, asset, symbol):
    client, _, _, history = local
    client.get("/api/screener", params={"asset": asset})
    params = {"kind": "history", "as_of": DAY, "asset": asset}
    cache = DiskCache(tmp_path)
    directory = market_cache.current_directory(cache, NOW, date.fromisoformat(DAY), asset)
    fields = ["S027", "S027.63", "S075", "S082.leadingA", "S097.200"]
    values = [None, 1.2345678901234567, 'Pattern "A"', 140, None]
    row = {"history": [100, 120, 150], "metrics": {"S027": None, "S027.63": values[1],
           "S075": values[2], "S082.leadingA": 140, "S096": 63}, "previous": {"S082.leadingA": 139, "S096": 50}}
    market_cache.save_patches(cache, asset, DAY, "history", directory, {symbol: row})
    query = {**params, "fields": ",".join([*fields, fields[0]])}
    expected = {"asset": asset, "as_of": DAY, "fields": fields, "previous": False,
                "items": {symbol: {"metrics": dict(zip(fields, values))}}}
    assert client.get(CACHED, params=query).json() == expected
    expected["previous"] = True
    expected["items"][symbol]["previous"] = {key: row["previous"].get(key) for key in fields}
    assert client.get(CACHED, params={**query, "previous": True}).json() == expected
    # An all-null result is checked. The other directory entries remain unchecked.
    assert client.get(CACHED, params={**params, "fields": "S027"}).json()["items"] == {
        symbol: {"metrics": {"S027": None}}}
    assert client.get(CACHED, params=params).json()["items"] == {symbol: row}
    assert client.get(CACHED, params={**query, "as_of": "2026-12-24"}).status_code == 409
    directory[symbol][1] += 1
    cache.put_json("screener-directory-v1", f"{asset}:{DAY}", directory)
    assert client.get(CACHED, params=query).json()["items"] == {}
    history.assert_not_called()


def test_only_daily_fields_can_be_projected(local):
    client, *_ = local
    client.get("/api/screener")
    params = {"kind": "history", "as_of": DAY}
    many = sorted(DAILY_FIELDS)[:MAX_FIELDS + 1]
    for extra in ({"fields": ""}, {"fields": "S027,S027.42"}, {"fields": "S038,"}, {"fields": "S162"},
                  {"fields": "S027')"}, {"fields": "S027", "kind": "details"}, {"previous": True},
                  {"fields": ",".join(many)}):
        assert client.get(CACHED, params={**params, **extra}).status_code == 422
    page = client.get(PAGE, params={**params, "symbols": "ABC"}).json()["items"]["ABC"]
    for i in range(0, len(DAILY_FIELDS), MAX_FIELDS):
        fields = sorted(DAILY_FIELDS)[i:i + MAX_FIELDS]
        query = {**params, "fields": ",".join(fields), "previous": True}
        result = client.get(CACHED, params=query).json()["items"]["ABC"]
        assert result == {section: {key: page[section].get(key) for key in fields}
                          for section in ("metrics", "previous")}
