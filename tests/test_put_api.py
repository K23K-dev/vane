import os
import time
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantdesk import option_opcalc, put_api, put_monitor
from quantdesk.option_chain import YAHOO_SOURCE, CallRow, CallSnapshot, PutRow, PutSnapshot


URL = "/api/puts/QQQ"
CALL_URL = "/api/calls/QQQ"
NOW = datetime(2026, 12, 10, 7, tzinfo=UTC)
QUOTE_TIME = datetime(2026, 12, 9, 21, 32, tzinfo=UTC)
JAN_8 = date(2027, 1, 8)
JAN_15 = date(2027, 1, 15)


def snapshot(source, requested, now, *, two_sided, ticker="QQQ"):
    expiry = requested or JAN_8
    quote = PutRow(symbol=f"{ticker.replace('-', '')}{expiry:%y%m%d}P00621000", strike=621, last_price=8,
                   last_trade_at=QUOTE_TIME, bid=7 if two_sided else None,
                   ask=9 if two_sided else None, iv=.24 if two_sided else None)
    return PutSnapshot(ticker=ticker, source=source, fetched_at=now, quote_as_of=QUOTE_TIME if two_sided else None,
                       spot=650, spot_as_of=QUOTE_TIME, expiry=expiry, expirations=[JAN_8, JAN_15],
                       dte=(expiry - now.date()).days, puts=[quote])


def call_snapshot(requested, now, ticker, *, source=YAHOO_SOURCE, two_sided=True):
    expiry = requested or JAN_8
    quote = CallRow(symbol=f"{ticker.replace('-', '')}{expiry:%y%m%d}C00680000", strike=680,
                    last_price=5, last_trade_at=QUOTE_TIME, bid=4 if two_sided else None,
                    ask=6 if two_sided else None, iv=.26 if two_sided else None)
    return CallSnapshot(ticker=ticker, source=source, fetched_at=now, spot=650, spot_as_of=QUOTE_TIME,
                        expiry=expiry, expirations=[JAN_8, JAN_15], dte=(expiry - now.date()).days, calls=[quote])


@pytest.fixture
def api(tmp_path, monkeypatch):
    config = {"token": "", "now": NOW}
    monkeypatch.delenv("QUANTDESK_HOSTED", raising=False)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return config["now"].astimezone(tz)

    settings = SimpleNamespace(cache_dir=tmp_path / "data" / "cache")
    monkeypatch.setattr(put_api.Settings, "from_env", lambda: settings)
    put_api._monitor.cache_clear()
    monitor = put_api._monitor("QQQ")
    yahoo = Mock(side_effect=lambda requested, now, ticker: snapshot(
        YAHOO_SOURCE, requested, now, two_sided=False, ticker=ticker))
    opc = Mock(side_effect=lambda requested, now, token, cache, ticker: snapshot(
        option_opcalc.SOURCE, requested, now, two_sided=True, ticker=ticker))
    yahoo_calls = Mock(side_effect=call_snapshot)
    opc_calls = Mock(side_effect=lambda requested, now, token, cache, ticker: call_snapshot(
        requested, now, ticker, source=option_opcalc.SOURCE))
    monkeypatch.setattr(put_monitor, "datetime", Clock)
    monkeypatch.setattr(put_monitor, "option_quote_token", lambda: config["token"])
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", yahoo)
    monkeypatch.setattr(option_opcalc, "load_opcalc_puts", opc)
    monkeypatch.setattr(put_monitor, "load_yahoo_calls", yahoo_calls)
    monkeypatch.setattr(option_opcalc, "load_opcalc_calls", opc_calls)
    app = FastAPI()
    app.include_router(put_api.router)
    try:
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, monitor=monitor, config=config, yahoo=yahoo, opc=opc,
                                  yahoo_calls=yahoo_calls, opc_calls=opc_calls)
    finally:
        put_api._monitor.cache_clear()


def test_only_online_chains_are_available(api):
    assert api.client.post(URL + "/import").status_code == 404
    chain = api.client.get(URL, params={"source": "csv"}).json()
    assert chain["source"] == YAHOO_SOURCE and "import_scope" not in chain
    params = api.client.app.openapi()["paths"]["/api/puts/{ticker}"]["get"]["parameters"]
    assert {p["name"] for p in params} == {"ticker", "expiry", "refresh"}


def test_setup_prompt_only_appears_on_desktop(api, monkeypatch):
    assert api.client.get(URL).json()["quote_setup_required"]
    monkeypatch.setenv("QUANTDESK_HOSTED", "true")
    put_api._monitor.cache_clear()
    assert not api.client.get(URL).json()["quote_setup_required"]
    assert put_api.get_puts("QQQ").quote_setup_required


def test_symbol_routes_normalize_before_caching_and_validate_before_fetch(api):
    stock = api.client.get("/api/puts/aapl").json()
    assert stock["ticker"] == "AAPL" and stock["puts"][0]["symbol"].startswith("AAPL")
    assert api.client.get("/api/puts/AAPL").json() == stock
    assert api.yahoo.call_count == 1
    assert api.client.get("/api/puts/brk.b").json()["ticker"] == "BRK-B"
    assert api.client.get("/api/puts/BRK-B").json()["puts"][0]["symbol"].startswith("BRKB")
    assert api.yahoo.call_count == 2
    for bad in ("QQQ1", "A..B", "AA%5CBB", "AAPL%20SPY", "TOOLONG", "^VIX"):
        assert api.client.get(f"/api/puts/{bad}").status_code == 422
    assert api.yahoo.call_count == 2


def test_falls_back_to_yahoo_when_configured_feed_fails(api):
    api.config["token"] = "test-token"
    api.opc.side_effect = option_opcalc.OpCalcError("The configured feed is unavailable.")
    chain = api.client.get(URL).json()
    assert chain["source"] == YAHOO_SOURCE and chain["quote_fallback"]
    assert chain["quote_issue"] and chain["puts"][0]["last_price"] == 8
    api.yahoo.assert_called_once()


def test_call_route_normalizes_symbols_and_validates_expirations_before_fetch(api):
    for url in ("/api/calls/AAPL%20SPY", "/api/calls/TOOLONG", CALL_URL + "?expiry=invalid"):
        assert api.client.get(url).status_code == 422
    api.yahoo_calls.assert_not_called()
    params = {"expiry": "2027-01-15"}
    chain = api.client.get("/api/calls/brk.b", params=params).json()
    assert chain["ticker"] == "BRK-B" and chain["expiry"] == "2027-01-15"
    assert "puts" not in chain and "rows" not in chain
    call, = chain["calls"]
    assert call["symbol"] == "BRKB270115C00680000" and call["iv"] == .26
    assert "trade_iv_estimate" not in call
    assert api.client.get("/api/calls/BRK-B", params=params).json() == chain
    api.yahoo_calls.assert_called_once_with(JAN_15, NOW, "BRK-B")
    api.yahoo.assert_not_called()
    api.opc_calls.assert_not_called()


def test_switching_sides_cannot_reuse_the_other_quote_or_fallback(api):
    api.config["token"] = "test-token"
    puts = api.client.get(URL).json()
    calls = api.client.get(CALL_URL).json()
    assert "calls" not in puts and puts["puts"][0]["bid"] == 7
    assert "puts" not in calls and calls["calls"][0]["bid"] == 4
    assert puts["source"] == calls["source"] == option_opcalc.SOURCE
    assert api.client.get(URL).json() == puts
    assert api.client.get(CALL_URL).json() == calls
    api.opc.assert_called_once()
    api.opc_calls.assert_called_once()
    api.yahoo_calls.assert_not_called()
    api.opc_calls.side_effect = option_opcalc.OpCalcError("The configured feed is unavailable.")
    api.yahoo_calls.side_effect = RuntimeError("Provider unavailable")
    saved = api.client.get(CALL_URL, params={"expiry": "2027-01-08"}).json()
    assert saved["quote_cached"] and saved["calls"] == calls["calls"]
    other = api.client.get(CALL_URL, params={"expiry": "2027-01-15"}).json()
    assert not other["calls"] and not other["quote_cached"]
    api.yahoo.assert_not_called()


def test_wrong_side_from_configured_provider_falls_back_to_yahoo_calls(api):
    api.config["token"] = "test-token"
    api.opc_calls.side_effect = lambda *args: snapshot(option_opcalc.SOURCE, JAN_8, NOW, two_sided=True)
    chain = api.client.get(CALL_URL).json()
    assert chain["source"] == YAHOO_SOURCE and chain["quote_fallback"]
    assert chain["calls"][0]["bid"] == 4
    api.yahoo_calls.assert_called_once()
    api.yahoo.assert_not_called()


def test_hosted_call_chain_keeps_last_trade_without_desktop_key_prompt(api, monkeypatch):
    api.yahoo_calls.side_effect = lambda *args: call_snapshot(*args, two_sided=False)
    assert api.client.get(CALL_URL).json()["quote_setup_required"]
    monkeypatch.setenv("QUANTDESK_HOSTED", "true")
    put_api._monitor.cache_clear()
    chain = api.client.get(CALL_URL).json()
    assert not chain["quote_setup_required"]
    assert chain["calls"][0]["last_price"] == 5 and chain["calls"][0]["bid"] is None
    assert api.yahoo_calls.call_count == 2


def test_saved_default_two_sided_quote_survives_empty_feeds_for_same_expiry_only(api):
    api.config["token"] = "first-test-token"
    initial = api.client.get(URL).json()
    assert initial["source"] == option_opcalc.SOURCE
    api.opc.side_effect = lambda requested, now, token, cache, ticker: snapshot(option_opcalc.SOURCE, requested, now, two_sided=False)
    for path in api.monitor.cache.root.rglob("*.cache"):
        previous = time.time() - 240
        os.utime(path, (previous, previous))
    saved = api.client.get(URL, params={"expiry": initial["expiry"]}).json()
    assert saved["puts"][0]["bid"] == 7 and saved["quote_fallback"]
    assert saved["quote_as_of"] == initial["quote_as_of"]
    other = api.client.get(URL, params={"expiry": "2027-01-15"}).json()
    assert other["puts"][0]["bid"] is None
    api.config["token"] = "second-test-token"
    isolated = api.client.get(URL, params={"expiry": initial["expiry"]}).json()
    assert isolated["puts"][0]["bid"] is None


@pytest.mark.parametrize("timestamped", [True, False])
def test_keeps_latest_online_quote_when_provider_later_empties(api, timestamped):
    api.config["now"] = datetime(2026, 12, 10, 15, tzinfo=UTC)

    def newer(requested, now, ticker):
        result = snapshot(YAHOO_SOURCE, requested, now, two_sided=True)
        result.spot_as_of = datetime(2026, 12, 10, 15, tzinfo=UTC)
        result.quote_as_of = now if timestamped else None
        result.puts[0].bid = 8 if now.hour == 16 else 7
        return result

    api.yahoo.side_effect = newer
    fresh = api.client.get(URL).json()
    assert fresh["source"] == YAHOO_SOURCE and fresh["puts"][0]["bid"] == 7
    assert not fresh["quote_fallback"]
    if not timestamped:
        assert fresh["quote_as_of"] is None
    api.config["now"] = datetime(2026, 12, 10, 16, tzinfo=UTC)
    later = api.client.get(URL, params={"expiry": "2027-01-08"}).json()
    assert later["puts"][0]["bid"] == 8 and not later["quote_fallback"]
    assert api.yahoo.call_args.args[0] == JAN_8
    api.config["now"] = datetime(2026, 12, 11, 16, tzinfo=UTC)
    api.yahoo.side_effect = lambda expiry, now, ticker: snapshot(YAHOO_SOURCE, expiry, now, two_sided=False)
    saved = api.client.get(URL, params={"expiry": "2027-01-08"}).json()
    assert saved["source"] == YAHOO_SOURCE and saved["puts"][0]["bid"] == 8
    assert saved["quote_fallback"] and saved["quote_cached"] and saved["quote_issue"]
