import os
from datetime import UTC, date, datetime
from threading import Event
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantdesk import put_api, put_monitor
from quantdesk.cache import DiskCache
from quantdesk.put_monitor import PutMonitor, PutRow, PutSnapshot


@pytest.fixture(autouse=True)
def isolate_quote_credentials(monkeypatch):
    monkeypatch.setattr(put_monitor, "option_quote_token", lambda: "")


def _record(strike=95, **changes):
    return {
        "contractSymbol": f"QQQ270108P{strike * 1000:08d}",
        "currency": "USD", "contractSize": "REGULAR", "strike": strike,
        "lastTradeDate": pd.Timestamp("2026-12-09T15:00:13Z"),
        "lastPrice": 2.11, "bid": 2, "ask": 2.2, "impliedVolatility": 0.23,
        "openInterest": 30, "volume": 0, **changes,
    }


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


def test_trade_iv_uses_exact_minute_and_pretrade_bill_rate(monkeypatch):
    expiry = date(2027, 1, 8)
    trade = datetime(2026, 12, 9, 15, 0, 13, tzinfo=UTC)
    now = datetime(2026, 12, 10, tzinfo=UTC)
    days = (datetime(2027, 1, 8, 21, tzinfo=UTC) - trade).total_seconds() / 86400
    premium = put_monitor._american_put(100, 95, days / 365, 0.27, 0.04, 0.006)
    first = PutRow(symbol="A", strike=95, last_trade_at=trade, last_price=premium)
    unmatched = first.model_copy(update={"symbol": "B", "last_trade_at": trade.replace(minute=2)})
    snapshot = PutSnapshot(fetched_at=now, expiry=expiry, dte=29, puts=[first, unmatched])
    minutes = pd.DataFrame({"Close": [100.0, 110.0]}, index=pd.to_datetime([
        "2026-12-09T14:59:00Z", "2026-12-09T15:00:00Z",
    ]))
    bills = pd.DataFrame({"Close": [4.0, 8.0]}, index=pd.to_datetime(["2026-12-08", "2026-12-09"]))
    distributions = pd.DataFrame({"Dividends": [8.0, 0.6, 4.0]},
                                 index=pd.to_datetime(["2024-12-01", "2026-09-01", "2026-12-10"]))
    instrument = SimpleNamespace(history=lambda **kwargs: minutes if kwargs["interval"] == "1m" else distributions)
    monkeypatch.setattr(put_monitor.yf, "Ticker", lambda symbol: SimpleNamespace(history=lambda **kwargs: bills))
    put_monitor._estimate_trade_ivs(snapshot, instrument)
    assert first.trade_iv_estimate == pytest.approx(0.27, abs=0.0001)
    assert first.trade_spot == 100 and first.trade_dte == pytest.approx(days)
    assert first.trade_rate == 0.04 and first.trade_dividend == 0.006
    assert unmatched.trade_iv_estimate is None and unmatched.trade_spot is None
    assert put_monitor._implied_vol(100, 110, 10, 3, 0.04, 0.006) is None


def test_expiry_selection_and_distinct_timestamps(monkeypatch):
    dates = ["2026-12-09", "2026-12-10", "2027-01-08", "2027-01-15"]
    chain = SimpleNamespace(puts=pd.DataFrame([_record()]),
                            underlying={"regularMarketPrice": 100, "regularMarketTime": 1796850001,
                                        "symbol": "QQQ", "currency": "USD"})
    instrument = SimpleNamespace(options=dates, option_chain=lambda day: chain)
    monkeypatch.setattr(put_monitor.yf, "Ticker", lambda ticker: instrument)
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


def test_route_serves_cached_snapshot_across_instances_and_handles_outage(tmp_path, monkeypatch):
    calls = []
    def fake_load(expiry, now):
        calls.append(expiry)
        if expiry is not None:
            raise RuntimeError("provider down")
        return PutSnapshot(fetched_at=now, puts=[PutRow(symbol="A", strike=95)])
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", fake_load)
    cache = DiskCache(tmp_path)
    first = PutMonitor(cache).snapshot()
    app = FastAPI()
    app.include_router(put_api.router)
    monkeypatch.setattr(put_api, "_monitor", lambda: PutMonitor(cache))
    with TestClient(app) as client:
        assert client.get("/api/puts/QQQ").json() == first.model_dump(mode="json")
        assert client.get("/api/puts/QQQ?expiry=bad").status_code == 422
        failed = client.get("/api/puts/QQQ?expiry=2027-01-08").json()
        assert failed["puts"] == [] and "unavailable" in failed["warnings"][0]
    assert calls == [None, date(2027, 1, 8)]


def test_explicit_refresh_coalesces_and_keeps_dated_cache_on_provider_failure(tmp_path, monkeypatch):
    requests = []
    monitor = PutMonitor(DiskCache(tmp_path))
    def load(expiry, now):
        requests.append(now)
        if len(requests) == 2:
            raise RuntimeError("timeout")
        return PutSnapshot(fetched_at=now, puts=[PutRow(symbol="A", strike=95)])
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
    def load(expiry, now):
        requests.append(expiry)
        finish.wait(timeout=1)
        return PutSnapshot(fetched_at=now, puts=[PutRow(symbol="A", strike=95)])
    monkeypatch.setattr(put_monitor, "load_yahoo_puts", load)
    monkeypatch.setattr(put_monitor, "RESPONSE_TIMEOUT", 0.02)
    monitor = PutMonitor(DiskCache(tmp_path))
    try:
        assert "longer than usual" in monitor.snapshot().warnings[0]
        assert "longer than usual" in monitor.snapshot().warnings[0]
        assert requests == [None]
    finally:
        finish.set()
        monitor._pool.shutdown(wait=True)
    assert len(monitor.snapshot().puts) == 1
