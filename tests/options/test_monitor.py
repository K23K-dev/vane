import os
from concurrent.futures import Future
from datetime import UTC, date, datetime, timedelta
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.options import api as put_api
from backend.options import monitor as put_monitor
from backend.options import opcalc
from backend.options.chain import (
    MAX_ROWS,
    CallRow,
    CallSnapshot,
    PutRow,
    PutSnapshot,
    occ_symbol,
    options_close,
    sorted_strikes,
)
from backend.options.monitor import CallMonitor, PutMonitor


@pytest.fixture(autouse=True)
def isolate_quote_credentials(monkeypatch):
    monkeypatch.setattr(put_monitor, "option_quote_token", lambda: "")
    monkeypatch.setattr(put_monitor, "is_hosted", lambda: False)
    monkeypatch.setattr(put_api, "is_hosted", lambda: False)


def test_occ_strike_must_fit_eight_digits_after_scaling():
    prefix = "QQQ270108P"
    assert occ_symbol(prefix, 0.001) == prefix + "00000001"
    assert occ_symbol(prefix, 99_999.999) == prefix + "99999999"
    assert occ_symbol(prefix, 99_999.99999999999) is None


def _record(strike=95, **changes):
    return {
        "contractSymbol": f"QQQ270108P{strike * 1000:08d}",
        "currency": "USD", "contractSize": "REGULAR", "strike": strike,
        "lastTradeDate": pd.Timestamp("2026-12-09T15:00:13Z"),
        "lastPrice": 2.11, "bid": 2, "ask": 2.2, "impliedVolatility": 0.23,
        "openInterest": 30, "volume": 0, **changes,
    }


def _snapshot(ticker, now):
    symbol = ticker.replace("-", "") + "270108P00095000"
    return PutSnapshot(ticker=ticker, fetched_at=now, expiry=date(2027, 1, 8), puts=[PutRow(symbol=symbol, strike=95)])


def test_preserves_trade_and_suppresses_unquoted_or_crossed_iv():
    records = [
        _record(92, bid=0, ask=0, impliedVolatility=0.062509),
        _record(93, bid=2.5, ask=2, openInterest=15.6), _record(), _record(110),
        _record(94, contractSize="MINI"), _record(96, contractSymbol="QQQ1270108P00096000"),
        _record(94, currency="CAD"), _record(94, contractSize=None),
    ]
    rows = put_monitor._rows(records, 100, date(2027, 1, 8), datetime(2026, 12, 10, tzinfo=UTC))
    assert [r.strike for r in rows] == [92, 93, 95]
    assert rows[0].bid is rows[0].ask is rows[0].iv is None
    assert rows[1].bid is rows[1].ask is None
    assert rows[1].open_interest is None
    assert rows[0].last_price == 2.11
    assert rows[0].last_trade_at == datetime(2026, 12, 9, 15, 0, 13, tzinfo=UTC)
    assert rows[2].iv == 0.23 and rows[2].volume == 0


def test_large_chains_sample_evenly_and_preserve_both_endpoint_strikes():
    rows = [PutRow(symbol=str(i), strike=i) for i in range(2 * MAX_ROWS - 1, 0, -1)]
    assert [row.strike for row in sorted_strikes(rows)] == list(range(1, 2 * MAX_ROWS, 2))


@pytest.mark.parametrize("day,hour", [(10, 21), (24, 18)])
def test_option_close_depends_on_underlying_and_short_sessions(day, hour):
    expiry = date(2026, 12, day)
    assert options_close(expiry) == datetime(2026, 12, day, hour, 15, tzinfo=UTC)
    assert options_close(expiry, "SPY") == options_close(expiry, "QQQ")
    assert options_close(expiry, "AAPL") == datetime(2026, 12, day, hour, tzinfo=UTC)


def test_quoted_yahoo_ivs_skip_trade_history_and_solver(monkeypatch):
    now = datetime(2026, 12, 10, tzinfo=UTC)
    chain = SimpleNamespace(
        puts=pd.DataFrame([_record(), _record(96), _record(97, lastTradeDate=None, impliedVolatility=None)]),
        underlying={"symbol": "QQQ", "currency": "USD", "regularMarketPrice": 100, "regularMarketTime": now.timestamp()},
    )
    instrument = SimpleNamespace(options=["2027-01-08"], option_chain=lambda day: chain, history=Mock())
    ticker = Mock(return_value=instrument)
    solve = Mock()
    monkeypatch.setattr("backend.yahoo_client.Ticker", ticker)
    monkeypatch.setattr(put_monitor, "_implied_vol", solve)
    result = put_monitor.load_yahoo_puts(None, now)
    ticker.assert_called_once_with("QQQ")
    instrument.history.assert_not_called()
    solve.assert_not_called()
    assert [row.iv for row in result.puts] == [.23, .23, None]
    assert result.puts[0].last_price == 2.11
    assert all(row.trade_iv_estimate is None for row in result.puts)


def test_history_failure_keeps_quotes_and_trades_separate(monkeypatch):
    now = datetime(2026, 12, 10, tzinfo=UTC)
    chain = SimpleNamespace(
        puts=pd.DataFrame([_record(), _record(96, bid=0, ask=0)]),
        underlying={"symbol": "QQQ", "currency": "USD", "regularMarketPrice": 100, "regularMarketTime": now.timestamp()},
    )
    instrument = SimpleNamespace(options=["2027-01-08"], option_chain=lambda day: chain,
                                 history=Mock(side_effect=TimeoutError))
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda ticker: instrument)
    snapshot = put_monitor.load_yahoo_puts(None, now)
    instrument.history.assert_called_once()
    quoted, historical = snapshot.puts
    assert quoted.bid == 2 and quoted.iv == .23 and quoted.trade_iv_estimate is None
    assert historical.last_price == 2.11 and historical.bid is historical.iv is historical.trade_iv_estimate is None
    assert any("historical IV estimates" in warning for warning in snapshot.warnings)


def test_trade_iv_only_fills_missing_ivs_using_exact_minute_and_pretrade_bill_rate(monkeypatch):
    expiry = date(2027, 1, 8)
    trade = datetime(2026, 12, 9, 15, 0, 13, tzinfo=UTC)
    now = datetime(2026, 12, 10, tzinfo=UTC)
    days = (datetime(2027, 1, 8, 21, tzinfo=UTC) - trade).total_seconds() / 86400
    premium = put_monitor._american_put(100, 95, days / 365, 0.27, 0.04, 0.006)
    rows = put_monitor._rows([
        _record(95, bid=0, ask=0, lastPrice=premium),
        _record(96, lastTradeDate=trade.replace(minute=2), impliedVolatility=None),
        _record(97, impliedVolatility=0.00001),
        _record(98),
    ], 100, expiry, now)
    snapshot = PutSnapshot(fetched_at=now, expiry=expiry, dte=29, puts=rows)
    first, unmatched, missing_iv, quoted = snapshot.puts
    minutes = pd.DataFrame({"Close": [100.0, 110.0]}, index=pd.to_datetime([
        "2026-12-09T14:59:00Z", "2026-12-09T15:00:00Z",
    ]))
    bills = pd.DataFrame({"Close": [4.0, 8.0]}, index=pd.to_datetime(["2026-12-08", "2026-12-09"]))
    distributions = pd.DataFrame({"Dividends": [8.0, 0.6, 4.0]},
                                 index=pd.to_datetime(["2024-12-01", "2026-09-01", "2026-12-10"]))
    instrument = SimpleNamespace(history=lambda **kwargs: minutes if kwargs["interval"] == "1m" else distributions)
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda symbol: SimpleNamespace(history=lambda **kwargs: bills))
    solve = Mock(wraps=put_monitor._implied_vol)
    monkeypatch.setattr(put_monitor, "_implied_vol", solve)
    put_monitor._estimate_trade_ivs(snapshot, instrument)
    assert [call.args[1] for call in solve.call_args_list] == [95, 97]
    assert quoted.iv == .23 and quoted.trade_iv_estimate is None
    assert missing_iv.bid == 2 and missing_iv.iv is None and missing_iv.trade_iv_estimate is not None
    assert first.bid is None and first.iv is None
    assert first.trade_iv_estimate == pytest.approx(0.27, abs=0.0001)
    assert first.trade_spot == 100 and first.trade_dte == pytest.approx(days)
    assert first.trade_rate == 0.04 and first.trade_dividend == 0.006
    assert unmatched.trade_iv_estimate is None and unmatched.trade_spot is None
    assert put_monitor._implied_vol(100, 110, 10, 3, 0.04, 0.006) is None


def test_missing_pretrade_minute_skips_dividend_and_bill_requests(monkeypatch):
    now = datetime(2026, 12, 10, tzinfo=UTC)
    expiry = date(2027, 1, 8)
    rows = put_monitor._rows([_record(bid=0, ask=0)], 100, expiry, now)
    snapshot = PutSnapshot(fetched_at=now, expiry=expiry, dte=29, puts=rows)
    minutes = pd.DataFrame({"Close": [110.0]}, index=pd.to_datetime(["2026-12-09T15:00:00Z"]))
    instrument = SimpleNamespace(history=Mock(return_value=minutes))
    ticker = Mock()
    monkeypatch.setattr("backend.yahoo_client.Ticker", ticker)
    put_monitor._estimate_trade_ivs(snapshot, instrument)
    instrument.history.assert_called_once()
    assert instrument.history.call_args.kwargs["interval"] == "1m"
    ticker.assert_not_called()
    assert snapshot.puts[0].trade_iv_estimate is None and snapshot.puts[0].last_price == 2.11


def test_expiry_selection_and_distinct_timestamps(monkeypatch):
    dates = ["2026-12-09", "2026-12-10", "2027-01-08", "2027-01-15"]
    chain = SimpleNamespace(puts=pd.DataFrame([_record()]),
                            underlying={"regularMarketPrice": 100, "regularMarketTime": 1796850001,
                                        "symbol": "QQQ", "currency": "USD"})
    instrument = SimpleNamespace(options=dates, option_chain=lambda day: chain)
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda ticker: instrument)
    now = datetime(2026, 12, 10, 22, tzinfo=UTC)
    snapshot = put_monitor.load_yahoo_puts(None, now)
    assert snapshot.expiry == date(2027, 1, 8) and snapshot.dte == 29
    assert snapshot.expirations == [date(2027, 1, 8), date(2027, 1, 15)]
    assert snapshot.quote_as_of is None and snapshot.spot_as_of != snapshot.fetched_at
    invalid = put_monitor.load_yahoo_puts(date(2027, 1, 9), now)
    assert not invalid.puts and invalid.expirations == snapshot.expirations
    instrument.option_chain = lambda day: SimpleNamespace(puts=None)
    empty = put_monitor.load_yahoo_puts(date(2027, 1, 8), now)
    assert empty.expirations == snapshot.expirations and not empty.puts and empty.dte == 29


@pytest.mark.parametrize("ticker,root,asset_type", [
    ("AAPL", "AAPL", "EQUITY"), ("BRK-B", "BRKB", "EQUITY"), ("SPY", "SPY", "ETF"),
])
def test_yahoo_checks_underlying_and_standard_put_symbols(monkeypatch, ticker, root, asset_type):
    now = datetime(2026, 12, 10, 21, 5, tzinfo=UTC)
    symbol = f"{root}270108P00095000"
    chain = SimpleNamespace(
        underlying={"symbol": ticker, "quoteType": asset_type, "currency": "USD",
                    "regularMarketPrice": 100, "regularMarketTime": now.timestamp()},
        puts=pd.DataFrame([
            _record(contractSymbol=symbol, lastTradeDate=None),
            _record(94, contractSymbol=f"{root}1270108P00094000"),
            _record(96, contractSymbol=f"{root}270108C00096000"),
            _record(97, contractSymbol=f"{root}270108P00097000", currency="CAD"),
            _record(98, contractSymbol=f"{root}270108P00098000", contractSize="MINI"),
            _record(99),
        ]),
    )
    def instrument(requested):
        assert requested == ticker
        return SimpleNamespace(options=["2026-12-10", "2027-01-08"], option_chain=lambda day: chain)
    monkeypatch.setattr("backend.yahoo_client.Ticker", instrument)
    result = put_monitor.load_yahoo_puts(None, now, ticker)
    assert result.ticker == ticker and result.asset_type == asset_type and result.spot == 100
    assert [row.symbol for row in result.puts] == [symbol]
    # At 4:05 p.m. ET these stock options have closed but SPY still trades.
    assert (date(2026, 12, 10) in result.expirations) == (ticker == "SPY")


def test_yahoo_calls_filter_contracts_and_preserve_only_provider_iv(monkeypatch):
    now = datetime(2026, 12, 10, 22, tzinfo=UTC)
    chain = SimpleNamespace(
        underlying={"symbol": "BRK-B", "currency": "USD", "quoteType": "EQUITY",
                    "regularMarketPrice": 100, "regularMarketTime": now.timestamp()},
        calls=pd.DataFrame([
            _record(94, contractSymbol="BRKB270108C00094000"),
            _record(95, contractSymbol="BRKB270108C00095000"),
            _record(97, contractSymbol="BRKB270108P00097000"),
            _record(98, contractSymbol="BRKB270115C00098000"),
            _record(99, contractSymbol="BRKB1270108C00099000"),
            _record(100, contractSymbol="BRKB270108C00100000", currency="CAD"),
            _record(101, contractSymbol="BRKB270108C00101000", contractSize="MINI"),
            _record(102, contractSymbol="BRKB270108C00103000"),
            _record(103, contractSymbol="AAPL270108C00103000"),
            _record(105, contractSymbol="BRKB270108C00105000", bid=0, ask=0),
            _record(120, contractSymbol="BRKB270108C00120000", bid=2.5, ask=2),
            _record(121, contractSymbol="BRKB270108C00121000"),
        ]),
    )
    def instrument(ticker):
        assert ticker == "BRK-B"
        return SimpleNamespace(options=["2027-01-08"], option_chain=lambda day: chain)
    monkeypatch.setattr("backend.yahoo_client.Ticker", instrument)
    monkeypatch.setattr(put_monitor, "_estimate_trade_ivs", lambda *args: pytest.fail("Put model used for calls"))
    result = put_monitor.load_yahoo_calls(None, now, "BRK-B")
    assert result.spot == 100 and result.spot_as_of == now and result.dte == 29
    assert [row.strike for row in result.calls] == [95, 105, 120]
    assert result.calls[0].iv == .23 and result.has_quotes()
    for row in result.calls[1:]:
        assert row.iv is row.bid is row.ask is None
        assert row.last_price == 2.11 and row.last_trade_at is not None
    chain.underlying["symbol"] = "SPY"
    assert not put_monitor.load_yahoo_calls(None, now, "BRK-B").calls
    chain.calls = None
    empty = put_monitor.load_yahoo_calls(None, now, "BRK-B")
    assert not empty.calls and "no BRK-B calls" in empty.warnings[0]


def test_call_cache_rejects_wrong_side_bad_contracts_and_legacy_quotes(tmp_path):
    monitor = CallMonitor(DiskCache(tmp_path))
    assert monitor.quote_namespace == "qqq-calls"
    now = datetime.now(UTC)
    expiry = date(2027, 1, 8)
    valid = CallSnapshot(fetched_at=now, expiry=expiry,
                         calls=[CallRow(symbol="QQQ270108C00105000", strike=105, bid=2, ask=2.2)])
    key = "quoted:yahoo:default"
    for invalid in (
        _snapshot("QQQ", now),
        valid.model_copy(update={"source": "Cboe CSV"}),
        valid.model_copy(update={"expiry": date(2027, 1, 15)}),
        valid.model_copy(update={"calls": [CallRow(symbol="QQQ270108P00105000", strike=105)]}),
    ):
        monitor.cache.put_json(monitor.quote_namespace, key, invalid.model_dump(mode="json"))
        assert monitor._cached(key, 60) is None
    for missing in ("source", "calls"):
        monitor.cache.put_json(monitor.quote_namespace, key, valid.model_dump(mode="json", exclude={missing}))
        assert monitor._cached(key, 60) is None
    monitor.cache.put_json(monitor.quote_namespace, key, valid.model_dump(mode="json"))
    assert monitor._cached(key, 60, expiry) == valid
    assert monitor._cached(key, 60, date(2027, 1, 15)) is None


@pytest.mark.parametrize("changes", [
    {"symbol": "QQQ"}, {"currency": "CAD"}, {"quoteType": "INDEX"}, {"quoteType": "FUTURE"},
])
def test_yahoo_rejects_mismatched_or_unsupported_underlying(monkeypatch, changes):
    chain = SimpleNamespace(
        underlying={"symbol": "AAPL", "currency": "USD", "regularMarketPrice": 100, **changes},
        puts=pd.DataFrame([_record(contractSymbol="AAPL270108P00095000")]),
    )
    instrument = SimpleNamespace(options=["2027-01-08"], option_chain=lambda day: chain)
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda ticker: instrument)
    result = put_monitor.load_yahoo_puts(None, datetime(2026, 12, 10, tzinfo=UTC), "AAPL")
    assert not result.puts and result.spot is None and result.asset_type is None
    assert result.ticker == "AAPL" and "AAPL" in result.warnings[0]


def test_no_listed_options_explains_unsupported_symbol(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda ticker: SimpleNamespace(options=[]))
    result = PutMonitor(DiskCache(tmp_path), "zzzzz").snapshot()
    assert result.ticker == "ZZZZZ" and not result.puts and not result.quote_setup_required
    assert "no upcoming options for ZZZZZ" in result.quote_issue


def test_symbol_specific_cache_paths(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path / "cache")
    calls = []
    def load(expiry, now, ticker):
        calls.append(ticker)
        return _snapshot(ticker, now)
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", load)
    for value, normalized in [("QQQ", "QQQ"), ("brk.b", "BRK-B"), ("BRK-B", "BRK-B"), ("qqq", "QQQ")]:
        monitor = PutMonitor(cache, value)
        assert monitor.quote_namespace == f"{normalized.lower()}-puts"
        assert monitor.snapshot().ticker == normalized
    assert calls == ["QQQ", "BRK-B"]
    with pytest.raises(ValueError):
        PutMonitor(cache, "../QQQ")


@pytest.mark.parametrize("ticker", ["QQQ", "AAPL"])
def test_ignores_mismatched_ticker_or_contract_in_provider_and_cache(tmp_path, monkeypatch, ticker):
    monitor = PutMonitor(DiskCache(tmp_path), "AAPL")
    foreign = _snapshot("QQQ", datetime.now(UTC))
    foreign.ticker = ticker
    foreign.puts[0].bid, foreign.puts[0].ask = 1, 2
    monitor.cache.put_json(monitor.quote_namespace, "quoted:yahoo:default", foreign.model_dump(mode="json"))
    assert monitor._cached("quoted:yahoo:default", 60) is None
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", lambda expiry, now, ticker: foreign)
    result = monitor.snapshot()
    assert result.ticker == "AAPL" and not result.puts and "AAPL" in result.quote_issue
    assert not result.quote_cached


def test_foreign_configured_quotes_fall_back_to_requested_stock(tmp_path, monkeypatch):
    monitor = PutMonitor(DiskCache(tmp_path / "cache"), "AAPL")
    foreign = _snapshot("QQQ", datetime.now(UTC))
    foreign.puts[0].bid, foreign.puts[0].ask = 1, 2
    requested = []
    def wrong_chain(*args):
        requested.append(args[-1])
        return foreign
    monkeypatch.setattr(put_monitor, "option_quote_token", lambda: "fake")
    monkeypatch.setattr(opcalc, "load_opcalc_puts", wrong_chain)
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", lambda expiry, now, ticker: _snapshot(ticker, now))
    result = monitor.snapshot()
    assert requested == ["AAPL"]
    assert result.ticker == "AAPL" and result.puts[0].symbol.startswith("AAPL")
    assert result.quote_fallback and not result.has_quotes()


def test_outage_cannot_restore_legacy_local_quotes(tmp_path, monkeypatch):
    monitor = PutMonitor(DiskCache(tmp_path))
    now = datetime.now(UTC)
    expiry = now.date() + timedelta(days=30)
    legacy = PutSnapshot(source="Cboe CSV", fetched_at=now, expiry=expiry, expirations=[expiry],
                         puts=[PutRow(symbol=f"QQQ{expiry:%y%m%d}P00095000", strike=95, bid=1, ask=2)])
    for key in ("quoted:yahoo:default", f"quoted:yahoo:{expiry}"):
        monitor.cache.put_json(monitor.quote_namespace, key, legacy.model_dump(mode="json"))
        assert monitor._cached(key, 60) is None
    monkeypatch.setattr("backend.yahoo_client.Ticker", lambda ticker: SimpleNamespace(options=[]))
    for requested in (None, expiry):
        result = monitor.snapshot(requested)
        assert not result.puts and not result.quote_cached


def test_hosted_and_desktop_cache_namespaces_are_independent(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    calls = []

    def load(expiry, now, ticker):
        calls.append(ticker)
        return _snapshot(ticker, now)

    monkeypatch.setattr(put_monitor, "load_yahoo_puts", load)
    desktop = PutMonitor(cache)
    desktop.snapshot()
    monkeypatch.setattr(put_monitor, "is_hosted", lambda: True)
    hosted = PutMonitor(cache)
    assert hosted.quote_namespace != desktop.quote_namespace
    hosted.snapshot()
    hosted.snapshot()
    assert calls == ["QQQ", "QQQ"]


def test_short_cache_resets_at_open_and_option_close(tmp_path, monkeypatch):
    monitor = PutMonitor(DiskCache(tmp_path))
    now = datetime(2026, 12, 10, 14, 29, tzinfo=UTC)
    monkeypatch.setattr(put_monitor, "datetime", SimpleNamespace(now=lambda tz: now.astimezone(tz)))
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", lambda expiry, now, ticker: _snapshot(ticker, now))
    assert monitor.snapshot().fetched_at == now
    now += timedelta(minutes=1)
    assert monitor.snapshot().fetched_at == now
    now = now.replace(hour=21, minute=15)
    assert monitor.snapshot().fetched_at == now


def test_route_serves_cached_snapshot_across_instances_and_handles_outage(tmp_path, monkeypatch):
    calls = []
    def fake_load(expiry, now, ticker):
        calls.append(expiry)
        if expiry is not None:
            raise RuntimeError("provider down")
        return _snapshot(ticker, now)
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", fake_load)
    cache = DiskCache(tmp_path)
    first = PutMonitor(cache).snapshot()
    app = FastAPI()
    app.include_router(put_api.router)
    monkeypatch.setattr(put_api, "_monitor", lambda ticker: PutMonitor(cache, ticker))
    with TestClient(app) as client:
        assert client.get("/api/puts/QQQ").json() == first.model_dump(mode="json")
        assert client.get("/api/puts/QQQ?expiry=bad").status_code == 422
        failed = client.get("/api/puts/QQQ?expiry=2027-01-08").json()
        assert failed["puts"] == [] and "unavailable" in failed["warnings"][0]
    assert calls == [None, date(2027, 1, 8)]


def test_explicit_refresh_coalesces_and_keeps_dated_cache_on_provider_failure(tmp_path, monkeypatch):
    requests = []
    monitor = PutMonitor(DiskCache(tmp_path))
    def load(expiry, now, ticker):
        requests.append(now)
        if len(requests) == 2:
            raise RuntimeError("timeout")
        return _snapshot(ticker, now)
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", load)
    first = monitor.snapshot()
    assert monitor.snapshot(refresh=True) == first
    cache_file = next((tmp_path / "qqq-puts").glob("*.cache"))
    aged = first.fetched_at.timestamp() - 30
    os.utime(cache_file, (aged, aged))
    assert monitor.snapshot() == first
    stale = monitor.snapshot(refresh=True)
    assert stale.fetched_at == first.fetched_at and "cached snapshot" in stale.warnings[0]
    assert len(requests) == 2


def test_slow_provider_is_bounded_and_same_expiry_reuses_fetch(tmp_path, monkeypatch):
    finish = Event()
    requests = []
    def load(expiry, now, ticker):
        requests.append(expiry)
        finish.wait(timeout=1)
        return _snapshot(ticker, now)
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", load)
    monkeypatch.setattr(put_monitor, "RESPONSE_TIMEOUT", 0.02)
    monitor = PutMonitor(DiskCache(tmp_path))
    try:
        assert "longer than usual" in monitor.snapshot().warnings[0]
        assert "longer than usual" in monitor.snapshot().warnings[0]
        assert requests == [None]
    finally:
        finish.set()
        for pending in monitor._pending.values():
            pending.result(timeout=2)
    assert len(monitor.snapshot().puts) == 1


def test_timed_out_requests_across_symbols_do_not_build_an_unbounded_queue(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    pending = []
    def submit(*args):
        pending.append(Future())
        return pending[-1]
    monkeypatch.setattr(put_monitor._pool, "submit", submit)
    monkeypatch.setattr(put_monitor, "RESPONSE_TIMEOUT", 0)
    try:
        for index in range(put_monitor._MAX_FETCHES):
            result = PutMonitor(cache, chr(ord("A") + index)).snapshot()
            assert "longer than usual" in result.quote_issue
        busy = PutMonitor(cache, "MSFT").snapshot()
        assert busy.ticker == "MSFT" and "refreshing" in busy.quote_issue
        assert len(pending) == put_monitor._MAX_FETCHES
        pending[0].cancel()
        assert "longer than usual" in PutMonitor(cache, "MSFT").snapshot().quote_issue
    finally:
        for future in pending:
            future.cancel()
