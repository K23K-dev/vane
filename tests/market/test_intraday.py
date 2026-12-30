import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from threading import Event
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import settings
from backend.hosted.api import create_hosted_app
from backend.hosted.quotes import QuoteCache
from backend.main import create_app
from backend.market import intraday
from backend.market.api import _quote_events, _summary_refresh, market_snapshot, market_summary
from backend.market.indicators import SECTORS, SPX, MarketSnapshot, _indicator
from backend.market.sessions import EASTERN, next_open

NOW = datetime(2026, 12, 16, 14, 42, tzinfo=UTC)
URL = "/api/market/intraday"
LOCAL = {"base_url": "http://127.0.0.1:8765", "client": ("127.0.0.1", 50000)}


def candle(stamp):
    return {"date": stamp, "open": 100, "low": 99, "high": 103, "close": 101}


def session_prices(chart, last, *, include_previous=False):
    # Supply every completed interval, plus the final quote and optionally
    # an observation outside this session for a wider provider response.
    opening, _ = intraday.session(datetime.fromtimestamp(last, UTC))
    stamps = list(range(int(opening.timestamp()), last + 1, 300))
    if include_previous:
        stamps.insert(0, stamps[0] - 86400)
    chart["timestamp"] = stamps
    chart["indicators"]["quote"][0] = {
        "open": [99] * len(stamps), "high": [102] * len(stamps),
        "low": [98] * len(stamps), "close": [101] * len(stamps),
    }


@pytest.fixture
def api(monkeypatch):
    for name in ("VANE_HOSTED", "VERCEL", "VANE_SERVERLESS", "TIINGO_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    config = {}
    monkeypatch.setattr(settings, "dotenv_values", lambda path, interpolate: config)
    snapshot = MarketSnapshot(as_of=NOW, indicators=[], sectors=[], warnings=[])
    app = create_app()
    app.dependency_overrides[market_snapshot] = lambda: snapshot
    return app, config


@pytest.fixture
def upstream(monkeypatch):
    calls = []
    rows = [
        candle("2026-12-16T14:35:00Z"), candle("2026-12-16T09:30:00-05:00"),
        candle("2026-12-16T14:40:00Z"), candle("2026-12-16T14:25:00Z"),
        candle("2026-12-16T14:32:00Z"), candle("2026-12-16T14:30:00"),
        candle("2026-12-15T14:35:00Z"), candle("invalid"), {},
    ]
    quotes = [{"ticker": symbol, "tngoLast": 101, "prevClose": 100, "timestamp": NOW.isoformat()}
              for symbol in SECTORS]

    def handle(req):
        if req.url.host == "query1.finance.yahoo.com":
            assert "authorization" not in req.headers
            return httpx.Response(503)
        calls.append(req)
        assert req.headers["authorization"] == "Token private-test-key"
        assert req.url.host == "api.tiingo.com" and "private-test-key" not in str(req.url)
        if req.url.path.startswith("/iex/"):
            assert set(req.url.path.split("/")[-1].split(",")) == SECTORS.keys()
            return httpx.Response(200, json=quotes)
        assert req.url.path in {f"/tiingo/equity/intraday/{s}/prices" for s in ("spy", "qqq")}
        assert req.url.params["startDate"] == req.url.params["endDate"]
        assert req.url.params["forceFill"] == "false"
        assert req.url.params["resampleFreq"] == "5min"
        return httpx.Response(200, json=rows)

    with httpx.Client(transport=httpx.MockTransport(handle)) as mock:
        monkeypatch.setattr(intraday.market_client, "get", lambda: mock)
        yield calls, rows, quotes


def test_credentials_load_on_demand_never_send_to_browser_or_follow_redirects(api, monkeypatch, caplog):
    app, config = api
    calls = []

    def redirect(req):
        calls.append(req)
        if req.url.host == "query1.finance.yahoo.com":
            assert "authorization" not in req.headers
            return httpx.Response(302, headers={"Location": "https://example.org/"})
        assert req.headers["authorization"] == "Token private-test-key"
        if req.url.path.startswith("/iex/"):
            return httpx.Response(401, text="private-test-key")
        return httpx.Response(302, headers={"Location": "https://example.org/"})

    with httpx.Client(transport=httpx.MockTransport(redirect), follow_redirects=True) as mock, TestClient(app, **LOCAL) as client:
        monkeypatch.setattr(intraday.market_client, "get", lambda: mock)
        assert not client.get("/api/market/summary").json().get("intraday_enabled")
        assert not client.get(URL).json()["configured"] and not calls
        config["TIINGO_API_KEY"] = "private-test-key"
        summary = client.get("/api/market/summary")
        assert summary.json()["intraday_enabled"]
        res = client.get(URL)
        assert res.headers["cache-control"] == "private, no-store"
        assert res.json()["configured"] and not any(res.json()["bars"].values())
        assert "private-test-key" not in summary.text + res.text + caplog.text
        assert {req.url.host for req in calls} == {"api.tiingo.com", "query1.finance.yahoo.com"}
        config.clear()
        assert not client.get(URL).json()["configured"]


def test_remote_and_rebound_hosts_never_get_tiingo(api, monkeypatch, upstream):
    app, config = api
    config["TIINGO_API_KEY"] = "private-test-key"
    monkeypatch.setenv("TIINGO_API_KEY", "private-test-key")
    for target, params in [
        (app, {**LOCAL, "client": ("192.0.2.4", 12345)}),
        (app, {**LOCAL, "base_url": "http://example.org"}),
        (app, {**LOCAL, "headers": {"sec-fetch-site": "cross-site"}}),
    ]:
        with TestClient(target, **params) as client:
            assert client.get(URL).status_code == 404
    monkeypatch.setenv("VANE_HOSTED", "1")
    assert not settings.tiingo_token()
    # Don't enter the hosted background refresh lifespan.
    assert TestClient(create_app(), **LOCAL).get(URL).status_code == 404
    assert not upstream[0]


def test_one_shared_batch_of_complete_bars_and_fresh_sector_moves(upstream):
    calls, _, quotes = upstream
    feed = intraday.TiingoFeed()
    with ThreadPoolExecutor(max_workers=6) as pool:
        batches = list(pool.map(lambda _: feed.read("private-test-key", NOW), range(6)))
    assert len(calls) == 3 and all(row is batches[0] for row in batches)
    result = batches[0].model_dump(mode="json")
    assert result["warning"] is None and result["sector_as_of"] == "2026-12-16T14:42:00Z"
    assert result["session"] == "2026-12-16"
    assert result["refresh_at"] == "2026-12-16T14:45:00Z"
    assert len(result["sectors"]) == 11 and result["sectors"]["XLK"] == pytest.approx(1)
    for ticker in ("spy", "qqq"):
        assert [row["date"] for row in result["bars"][ticker]] == [
            "2026-12-16T14:30:00Z", "2026-12-16T14:35:00Z",
        ]
        assert result["bars"][ticker][-1]["value"] == 101
    quotes[0]["timestamp"] = (NOW - timedelta(minutes=20)).isoformat()
    again = feed.read("private-test-key", NOW + timedelta(minutes=5))
    assert len(calls) == 6 and not again.sectors and again.sector_as_of is None
    assert again.warning


def test_failures_keep_only_valid_same_session_bars_and_throttle_retries(upstream):
    calls, rows, quotes = upstream
    feed = intraday.TiingoFeed()
    previous = feed.read("private-test-key", NOW)
    rows[:] = [dict(candle("2026-12-16T14:30:00Z"), high=99), {}, dict(candle("2026-12-16T14:35:00Z"), close=True)]
    quotes.clear()
    later = NOW + timedelta(minutes=10)
    failed = feed.read("private-test-key", later)
    assert failed.warning and failed.bars == previous.bars and not failed.sectors
    assert feed.read("private-test-key", later + timedelta(minutes=2, seconds=59)) is failed
    assert len(calls) == 6
    tomorrow = feed.read("private-test-key", later + timedelta(days=1))
    assert not tomorrow.bars["spy"] and tomorrow.warning


def test_polls_follow_market_clock_boundaries_and_a_rotated_key_never_inherits_data(upstream, monkeypatch):
    calls, _, _ = upstream
    feed = intraday.TiingoFeed()
    first = feed.read("private-test-key", NOW)
    assert first.bars["spy"]
    slot = NOW + timedelta(seconds=299.99)
    feed.read("private-test-key", slot)
    assert len(calls) == 6
    monkeypatch.setattr(intraday, "_get", lambda *_args, **_kwargs: [])
    assert not feed.read("rotated-key", slot).bars["spy"]
    assert not feed.read("", slot).configured


@pytest.mark.parametrize("code, message", [(401, "API key"), (403, "permissions"), (429, "limit")])
def test_shows_safe_setup_errors_instead_of_provider_bodies_or_outdated_candles(code, message, upstream, monkeypatch):
    feed = intraday.TiingoFeed()
    assert feed.read("private-test-key", NOW).bars["spy"]
    problem = httpx.MockTransport(lambda req: httpx.Response(code, text="private-test-key"))
    with httpx.Client(transport=problem) as mock:
        monkeypatch.setattr(intraday.market_client, "get", lambda: mock)
        blocked = feed.read("private-test-key", NOW + timedelta(minutes=5))
        assert message in blocked.warning and "private-test-key" not in blocked.model_dump_json()
        assert not blocked.bars["spy"] and not blocked.sectors


@pytest.mark.parametrize("now, final_bar", [
    ("2026-07-03T15:00:00Z", "2026-07-02T19:55:00Z"),  # Friday holiday, summer time
    ("2026-11-27T18:15:00Z", "2026-11-27T17:55:00Z"),  # Early close
    ("2026-12-19T20:00:00Z", "2026-12-18T20:55:00Z"),  # Saturday
    ("2026-12-28T14:00:00Z", "2026-12-24T17:55:00Z"),  # Monday premarket after Christmas
])
def test_after_hours_fetches_last_session_once_without_live_sectors(now, final_bar, upstream):
    calls, rows, _ = upstream
    now = datetime.fromisoformat(now)
    opening, closing = intraday.session(now)
    count = (closing - opening) // intraday.INTERVAL
    rows[:] = [candle((opening + i * intraday.INTERVAL).isoformat()) for i in range(count + 1)]
    feed = intraday.TiingoFeed()
    result = feed.read("private-test-key", now)
    assert result.session.isoformat() == final_bar[:10]
    assert not result.sectors and result.sector_as_of is None and result.warning is None
    assert len(result.bars["spy"]) == count and result.bars["spy"][-1].date == datetime.fromisoformat(final_bar)
    # Yahoo is unavailable in this fixture. Retry the missing indices only.
    again = feed.read("private-test-key", now + timedelta(minutes=15))
    assert again.bars == result.bars and again.refresh_at > now + timedelta(minutes=15)
    assert len(calls) == 2


@pytest.mark.parametrize("now, following", [
    ("2026-03-06T21:15Z", "2026-03-09T13:30Z"),  # DST
    ("2026-07-02T20:15Z", "2026-07-06T13:30Z"),  # Friday holiday
    ("2026-12-28T14:29Z", "2026-12-28T14:30Z"),
    ("2026-12-28T14:30Z", "2026-12-29T14:30Z"),
])
def test_next_open(now, following):
    assert next_open(datetime.fromisoformat(now)) == datetime.fromisoformat(following)


@pytest.mark.parametrize("now, last_close, following", [
    ("2026-11-27T17:58Z", "2026-11-25", "2026-11-27T18:00Z"),  # Early close
    ("2026-11-27T18:03Z", "2026-11-27", "2026-11-27T18:05Z"),  # Cboe still open
    ("2026-11-27T18:21Z", "2026-11-25", "2026-11-27T18:25Z"),  # Catch up
    ("2026-11-27T20:21Z", "2026-11-25", "2026-11-27T21:00Z"),  # Back off
    ("2026-11-27T20:21Z", "2026-11-27", "2026-11-27T23:05Z"),  # Evening publication
    ("2026-11-28T01:00Z", "2026-11-27", "2026-11-28T04:05Z"),  # Overnight retry
    ("2026-11-28T04:45Z", "2026-11-27", "2026-11-28T05:00Z"),  # Eastern midnight
    ("2026-11-28T05:01Z", "2026-11-27", "2026-11-28T05:05Z"),  # End of retry window
    ("2026-11-28T17:00Z", "2026-11-27", "2026-11-29T05:00Z"),  # Saturday
    ("2026-11-30T14:22Z", "2026-11-27", "2026-11-30T14:30Z"),  # Premarket
])
def test_summary_schedule(now, last_close, following):
    clock = datetime.fromisoformat(now).astimezone(EASTERN)
    series = _indicator(SPX, [(datetime.fromisoformat(last_close).date(), 100)])
    brief = market_summary(MarketSnapshot(as_of=clock, indicators=[series], sectors=[], warnings=[]))
    assert _summary_refresh(brief, clock, hosted=True) == datetime.fromisoformat(following)


@pytest.fixture
def yahoo(monkeypatch):
    calls = []
    last = int(NOW.timestamp())
    opening = last - 12 * 60
    # Pre-market, two completed bars, the active bar, and a single trade.
    timestamps = [opening - 300, opening, opening + 300, opening + 600, last]
    prices = {"open": [99]*5, "high": [102]*5, "low": [98]*5, "close": [99, 100, 101, 102, 102]}
    charts = {symbol: {
        "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "5m",
                 "regularMarketTime": last, "chartPreviousClose": 98.75},
        "timestamp": timestamps, "indicators": {"quote": [prices.copy()]},
    } for symbol in ("SPY", "QQQ", "^VIX", "^VXN")}
    sectors = [{"symbol": symbol, "response": [{"meta": {
        "symbol": symbol, "currency": "USD", "regularMarketTime": last - 10,
        "regularMarketPrice": 98, "chartPreviousClose": 100,
    }}]} for symbol in SECTORS]

    def handle(req):
        calls.append(req)
        assert "authorization" not in req.headers and req.url.host == "query1.finance.yahoo.com"
        assert req.url.params["interval"] == "5m"
        assert req.url.params["includePrePost"] == "false"
        if req.url.params["range"] == "5d":
            assert req.url.path == "/v8/finance/chart/^VIX"
            return httpx.Response(200, json={"chart": {"result": [charts["^VIX-5d"]]}})
        assert req.url.params["range"] == "1d"
        if req.url.path == "/v7/finance/spark":
            assert set(req.url.params["symbols"].split(",")) == SECTORS.keys()
            return httpx.Response(200, json={"spark": {"result": sectors}})
        chart = charts[req.url.path.split("/")[-1]]
        return httpx.Response(200, json={"chart": {"result": [chart]}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as mock:
        monkeypatch.setattr(intraday.market_client, "get", lambda: mock)
        yield calls, charts, sectors


def test_yahoo_batches_regular_session_only_and_expires_current_interval(yahoo):
    calls, charts, sectors = yahoo
    feed = intraday.YahooFeed()
    first = feed.read(NOW)
    assert first.source == "Yahoo Finance" and first.warning is None
    assert first.previous_closes == {"spy": 98.75, "qqq": 98.75, "vix": 98.75, "vxn": 98.75}
    assert set(first.bars) == {"spy", "qqq", "vix", "vxn"}
    assert first.previous_session.isoformat() == "2026-12-15"
    assert len(first.sectors) == len(SECTORS) and first.sectors["XLK"] == pytest.approx(-2)
    assert first.sector_as_of == NOW - timedelta(seconds=10)
    for bars in first.bars.values():
        assert [bar.value for bar in bars] == [100, 101]
        assert bars[-1].date == NOW.replace(minute=35)
    assert feed.read(NOW.replace(minute=44)) is first and len(calls) == 5

    # After the next boundary the provider's clock must also advance before
    # the active bar counts. An older sector batch cannot be blended in.
    charts["SPY"]["meta"]["regularMarketTime"] = int(NOW.timestamp()) + 300
    sectors[0]["response"][0]["meta"]["regularMarketTime"] -= 600
    second = feed.read(NOW.replace(minute=47))
    assert len(calls) == 10
    assert [bar.value for bar in second.bars["spy"]] == [100, 101, 102]
    assert second.bars["qqq"] == first.bars["qqq"]
    assert second.warning and not second.sectors and second.sector_as_of is None


def test_yahoo_rejects_inconsistent_columns_and_unrelated_or_old_quotes(yahoo):
    calls, charts, sectors = yahoo
    charts["SPY"]["indicators"]["quote"][0]["open"] = [99]
    charts["QQQ"]["meta"]["symbol"] = "SPY"
    charts["^VIX"]["meta"]["regularMarketTime"] -= 86400
    charts["^VXN"]["meta"]["symbol"] = "^VIX"
    sectors.pop()
    feed = intraday.YahooFeed()
    failed = feed.read(NOW)
    assert failed.warning and not failed.sectors and not any(failed.bars.values())
    assert not failed.previous_closes
    assert feed.read(NOW) is failed and len(calls) == 5
    charts["QQQ"]["meta"]["symbol"] = "QQQ"
    assert not feed.read(NOW + timedelta(days=1)).bars["qqq"]


def test_yahoo_never_replaces_newer_bars_with_an_older_batch(yahoo):
    _, charts, _ = yahoo
    feed = intraday.YahooFeed()
    first = feed.read(NOW)
    charts["QQQ"]["meta"]["regularMarketTime"] -= 300
    second = feed.read(NOW + timedelta(minutes=5))
    assert second.warning and second.bars["qqq"] == first.bars["qqq"]
    assert not feed.read(NOW + timedelta(days=1)).bars["qqq"]


def test_empty_index_fallback_never_imports_stale_bars_or_a_different_symbol(yahoo):
    _, charts, _ = yahoo
    wider = charts["^VIX-5d"] = charts["^VIX"]
    charts["^VIX"] = {"meta": wider["meta"].copy(), "timestamp": []}
    wider["meta"]["symbol"] = "^VXN"
    assert not intraday.YahooFeed().read(NOW).bars["vix"]
    wider["meta"]["symbol"] = "^VIX"
    wider["timestamp"] = [stamp - 86400 for stamp in wider["timestamp"]]
    stale = intraday.YahooFeed().read(NOW)
    assert not stale.bars["vix"] and "vix" not in stale.previous_closes
    assert stale.bars["vxn"] and not stale.warning


def test_volatility_uses_each_index_clock_and_never_invalidates_etfs(yahoo):
    _, charts, _ = yahoo
    # The partially formed 09:35 bar is still in the delayed response.
    charts["^VIX"]["meta"]["regularMarketTime"] -= 240
    charts["^VXN"]["meta"]["chartPreviousClose"] = -1
    del charts["SPY"]["meta"]["chartPreviousClose"]
    charts["QQQ"]["meta"]["chartPreviousClose"] = 0
    feed = intraday.YahooFeed()
    data = feed.read(NOW)
    assert [bar.value for bar in data.bars["vix"]] == [100]
    assert [bar.value for bar in data.bars["vxn"]] == [100, 101]
    assert data.previous_closes == {"vix": 98.75}
    assert data.warning is None and len(data.sectors) == 11
    charts["^VIX"].clear()
    later = feed.read(NOW + timedelta(minutes=5))
    assert later.bars["vix"] == data.bars["vix"] and later.previous_closes == data.previous_closes
    tomorrow = feed.read(NOW + timedelta(days=1))
    assert not tomorrow.bars["vix"] and not tomorrow.previous_closes


def test_sector_close_marker_uses_the_exchange_calendar():
    early = datetime(2026, 11, 27, 18, tzinfo=UTC)
    batch = intraday.Intraday(session=early.date(), sector_as_of=early)
    assert batch.model_dump()["sector_at_close"] is True
    batch.sector_as_of = early - timedelta(minutes=1)
    assert not batch.sector_at_close
    batch.session = NOW.date()
    batch.sector_as_of = NOW.replace(hour=18, minute=0)
    assert not batch.sector_at_close


def test_after_close_only_delayed_indices_retry_until_their_final_bar(yahoo):
    calls, charts, sectors = yahoo
    close = NOW.replace(hour=21, minute=0)
    final = int(close.timestamp())
    for row in sectors:
        row["response"][0]["meta"]["regularMarketTime"] = final
    for symbol, chart in charts.items():
        last = final - 900 if symbol.startswith("^") else final
        chart["meta"]["regularMarketTime"] = last
        session_prices(chart, last)
    feed = intraday.YahooFeed()
    first = feed.read(close)
    assert first.refresh_at == close + timedelta(minutes=5)
    assert first.bars["spy"][-1].date == close - intraday.INTERVAL
    assert first.bars["vix"][-1].date == close - timedelta(minutes=20)
    assert len(calls) == 5 and not first.warning
    assert first.sector_as_of == close and len(first.sectors) == 11
    assert first.sector_at_close
    for symbol in ("^VIX", "^VXN"):
        charts[symbol]["meta"]["regularMarketTime"] = final + 900
        session_prices(charts[symbol], final + 900)
    second = feed.read(close + timedelta(minutes=15))
    assert second.refresh_at == datetime(2026, 12, 17, 14, 30, tzinfo=UTC)
    assert second.sectors == first.sectors
    assert second.bars["spy"][-1].date == close - intraday.INTERVAL
    assert second.bars["vix"][-1].date == close + timedelta(minutes=10)
    assert feed.read(close + timedelta(hours=1)) == second
    assert len(calls) == 7


def test_close_waits_for_a_complete_auction_without_extending_live_quote_lifetime(yahoo, shared):
    _, _, sectors = yahoo
    close = NOW.replace(hour=21, minute=0)
    stamp = close - timedelta(minutes=3)
    for row in sectors:
        row["response"][0]["meta"]["regularMarketTime"] = int(stamp.timestamp())
    feed = intraday.YahooFeed(QuoteCache())
    live = feed.read(stamp)
    assert live.sector_as_of == stamp and len(live.sectors) == 11
    assert not live.sector_at_close
    sectors.pop()
    assert feed.read(close).sector_as_of == stamp
    assert feed.read(close + timedelta(minutes=5)).sectors == live.sectors
    late = feed.read(close + timedelta(minutes=10))
    assert not late.sectors and late.sector_as_of is None and not shared.set.called


def test_tiingo_still_uses_keyless_yahoo_for_volatility(yahoo, monkeypatch):
    calls, _, _ = yahoo
    monkeypatch.setattr(intraday, "_get", lambda *_args, **_kwargs: [])
    data = intraday.TiingoFeed().read("private-test-key", NOW)
    assert data.source == "Tiingo" and not data.bars["spy"]
    assert len(calls) == 2 and all(data.bars[t] for t in ("vix", "vxn"))
    assert all("private-test-key" not in str(req.url) for req in calls)


def test_hosted_dashboard_shares_keyless_feed_without_touching_daily_snapshot(api, monkeypatch, yahoo):
    app, _ = api
    calls, _, _ = yahoo
    hosted = create_hosted_app(app)
    hosted.dependency_overrides[market_snapshot] = app.dependency_overrides[market_snapshot]

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return NOW.astimezone(tz)

    monkeypatch.setattr(intraday, "datetime", Clock)
    monkeypatch.setenv("TIINGO_API_KEY", "never-use-on-hosted")
    monkeypatch.setattr("backend.market.api.tiingo_token", lambda: pytest.fail("hosted read of local key"))
    with TestClient(hosted, base_url="https://vane.test") as visitor:
        summary = visitor.get("/api/market/summary").json()
        assert summary["intraday_enabled"] and not calls
        res = visitor.get(URL)
        assert res.status_code == 200 and res.json()["source"] == "Yahoo Finance"
        assert all(res.json()["bars"][ticker][-1]["value"] == 101 for ticker in ("spy", "qqq", "vix", "vxn"))
        assert len(calls) == 5
        assert res.headers["cache-control"] == "private, no-store"
        assert res.headers["vercel-cdn-cache-control"] == "no-store"
        assert "never-use-on-hosted" not in res.text
        assert visitor.get("/api/market/summary").json() == summary
    with TestClient(hosted, **LOCAL) as other:
        assert other.get(URL).json() == res.json() and len(calls) == 5


def test_stream_delivers_each_chart_without_waiting_for_slow_siblings(monkeypatch, yahoo):
    calls, _, _ = yahoo
    slow = Event()
    original = intraday._yahoo_bars

    def blocked(ticker, *args):
        if ticker != "spy":
            assert slow.wait(4)
        return original(ticker, *args)

    def sectors(*_):
        assert slow.wait(4)
        return {}, None

    monkeypatch.setattr(intraday, "_yahoo_bars", blocked)
    monkeypatch.setattr(intraday, "_yahoo_sectors", sectors)
    feed = intraday.YahooFeed()

    async def visit():
        read = partial(feed.read, now=NOW)
        stream = _quote_events(read)
        visitor = _quote_events(read)
        try:
            first = json.loads((await asyncio.wait_for(anext(stream), 2)).removeprefix("data: "))
            assert list(first["bars"]) == ["spy"] and not first.get("done")
            assert first["previous_closes"] == {"spy": 98.75}
            # The second visitor arrives while all other symbols are still pending.
            joined = await asyncio.wait_for(anext(visitor), 2)
            assert json.loads(joined.removeprefix("data: ")) == first
            assert len(calls) == 1
        finally:
            slow.set()
        rest = [json.loads(frame.removeprefix("data: ")) async for frame in stream]
        assert [json.loads(frame.removeprefix("data: ")) async for frame in visitor] == rest
        assert {key for frame in rest[:-1] for key in frame["bars"]} == {"vix", "vxn", "qqq"}
        assert rest[-1]["done"] and "sector" in rest[-1]["warning"].lower() and "bars" not in rest[-1]
        cached = [json.loads(frame.removeprefix("data: ")) async for frame in _quote_events(read)]
        assert cached == [{**feed.read(NOW).model_dump(mode="json"), "done": True}]
        assert len(calls) == 4

    asyncio.run(visit())


def test_stream_keeps_local_key_private_and_does_not_buffer_with_gzip(api, upstream, monkeypatch):
    app, config = api
    config["TIINGO_API_KEY"] = "private-test-key"
    reader = app.state.intraday.read
    monkeypatch.setattr(app.state.intraday, "read", partial(reader, now=NOW))
    with TestClient(app, **LOCAL) as client:
        reply = client.get(URL + "?stream=1", headers={"accept-encoding": "gzip"})
        assert reply.headers["content-type"].startswith("text/event-stream")
        assert reply.headers["cache-control"] == "private, no-store"
        assert "content-encoding" not in reply.headers and "private-test-key" not in reply.text
        frames = [json.loads(line.removeprefix("data: ")) for line in reply.text.splitlines() if line]
        assert len(frames) == 4 and frames[-1]["done"] and frames[-1]["warning"] is None
        assert frames[-1]["refresh_at"] == "2026-12-16T14:45:00Z"
        assert all("refresh_at" not in frame for frame in frames[:-1])
        assert all(f["source"] == "Tiingo" and f["session"] == "2026-12-16" for f in frames)
        assert all(f["equity_close"] == "2026-12-16T21:00:00Z" for f in frames)
        assert len(next(f["sectors"] for f in frames if "sectors" in f)) == 11
        assert client.get(URL + "?stream=1", headers={"sec-fetch-site": "cross-site"}).status_code == 404
        assert len(upstream[0]) == 3


@pytest.fixture
def shared(monkeypatch):
    runtime = Mock()
    runtime.get.return_value = None
    monkeypatch.setattr("backend.hosted.quotes._runtime", lambda *_: runtime)
    return runtime


def test_runtime_cache_shared_between_workers_only_for_a_single_interval(api, yahoo, shared, monkeypatch):
    calls, _, _ = yahoo
    monkeypatch.setenv("VERCEL", "1")
    first = create_hosted_app(api[0]).state.intraday
    data = first.read(NOW)
    assert len(calls) == 5
    key, body, options = shared.set.call_args.args
    assert options["ttl"] == 300 and json.loads(body) == data.model_dump(mode="json")
    # A borrowed quote batch cannot defer this worker's next update.
    shared.get.return_value = json.dumps({**json.loads(body), "refresh_at": "2100-01-01T00:00:00Z"})
    assert first.read(NOW) is data and shared.get.call_count == 1
    other = create_hosted_app(api[0]).state.intraday
    assert other.read(NOW + timedelta(seconds=45)) == data
    assert shared.get.call_count == 2 and shared.get.call_args.args == (key,)
    assert shared.set.call_count == 1 and len(calls) == 5
    # Even a cache incorrectly returning the previous slot must not freeze prices.
    assert other.read(NOW + intraday.INTERVAL).warning
    assert shared.get.call_args.args != (key,) and len(calls) == 10
    assert shared.set.call_count == 1


@pytest.mark.parametrize("gap", ["opening", "middle"])
def test_incomplete_session_retries_only_the_missing_chart_and_keeps_verified_intervals(yahoo, shared, gap):
    calls, charts, sectors = yahoo
    close = NOW.replace(hour=21, minute=0)
    bell = int(close.timestamp())
    for row in sectors:
        row["response"][0]["meta"]["regularMarketTime"] = bell
    for symbol, chart in charts.items():
        end = bell + 900 if symbol.startswith("^") else bell
        chart["meta"]["regularMarketTime"] = end
        session_prices(chart, end)
    prices = charts["SPY"]["indicators"]["quote"][0]["close"]
    if gap == "opening":
        prices[:-2] = [None] * (len(prices) - 2)
    else:
        prices[1] = None
    feed = intraday.YahooFeed(QuoteCache())
    now = close + timedelta(minutes=30)
    first = feed.read(now)
    assert first.warning and not shared.set.called
    assert first.refresh_at == now + intraday.INTERVAL
    assert not intraday._finished(first, close)
    assert len(first.bars["spy"]) == (1 if gap == "opening" else 77)
    # The retry recovers the missing prices, but no longer reports the
    # last interval. Both responses belong to this same trading session.
    prices[:] = [101] * len(prices)
    prices[-2] = None
    recovered = feed.read(first.refresh_at)
    assert len(calls) == 6 and shared.set.call_count == 1
    assert len(recovered.bars["spy"]) == 78 and not recovered.warning
    assert intraday._finished(recovered, close)


def test_complete_close_is_reused_overnight_but_not_across_sessions(yahoo, shared):
    calls, charts, sectors = yahoo
    close = NOW.replace(hour=21, minute=0)
    bell = int(close.timestamp())
    for row in sectors:
        row["response"][0]["meta"]["regularMarketTime"] = bell
    for symbol, chart in charts.items():
        end = bell + 900 if symbol.startswith("^") else bell
        chart["meta"].update(regularMarketTime=end + 1, regularMarketPrice=104)
        session_prices(chart, end)
    # Yahoo sometimes supplies a VXN close without the last 15 minutes of bars.
    charts["^VXN"]["meta"]["currentTradingPeriod"] = {"regular": {"end": bell}}
    session_prices(charts["^VXN"], bell)
    first = intraday.YahooFeed(QuoteCache()).read(close + timedelta(minutes=30))
    assert all(bars[-1].value == bars[-1].high == 104 for bars in first.bars.values())
    assert first.bars["spy"][-1].date == close - intraday.INTERVAL
    assert first.bars["vix"][-1].date == close + timedelta(minutes=10)
    assert first.bars["vxn"][-2].date == close - intraday.INTERVAL
    assert first.bars["vxn"][-1].date == close + timedelta(minutes=15)
    assert first.bars["vxn"][-1].closing_print
    assert first.sector_as_of == close and len(first.sectors) == 11
    key, body, options = shared.set.call_args.args
    assert options["ttl"] >= 86400
    shared.get.return_value = body
    other = intraday.YahooFeed(QuoteCache())
    assert other.read(close + timedelta(hours=14)) == first and len(calls) == 5
    assert shared.get.call_args.args == (key,)
    assert other.read(close + timedelta(hours=15)) == first and shared.get.call_count == 2
    tomorrow = other.read(NOW + timedelta(days=1))
    assert tomorrow.session > first.session and not tomorrow.bars["spy"] and len(calls) == 10
    assert not tomorrow.sectors


def test_holiday_chart_recovers_missing_index_and_retries_gaps_before_sharing(yahoo, shared):
    calls, charts, sectors = yahoo
    close = datetime(2026, 12, 24, 18, tzinfo=UTC)
    bell = int(close.timestamp())
    for row in sectors:
        row["response"][0]["meta"]["regularMarketTime"] = bell
    for symbol, chart in charts.items():
        end = bell + 900 if symbol.startswith("^") else bell
        chart["meta"].update(regularMarketTime=end, regularMarketPrice=104)
        session_prices(chart, end, include_previous=symbol == "^VIX")
    # The SPY feed has two empty intervals and an unrelated trade at the bell.
    spy_prices = charts["SPY"]["indicators"]["quote"][0]["close"]
    spy_prices[-5:] = [99, 100, None, None, 101]
    # Neither the metadata-only 1D response nor the start of the 5D chart
    # supplies a usable previous-session close.
    wider = charts["^VIX-5d"] = charts["^VIX"]
    charts["^VIX"] = {"meta": {**wider["meta"], "chartPreviousClose": 104}}
    now = close + timedelta(days=1)
    feed = intraday.YahooFeed(QuoteCache())
    first = feed.read(now)
    assert first.warning and first.refresh_at == now + timedelta(hours=1) and not shared.set.called
    assert [(b.date, b.value, b.closing_print) for b in first.bars["spy"][-3:]] == [
        (close - timedelta(minutes=20), 99, False),
        (close - timedelta(minutes=15), 100, False),
        (close, 104, True),
    ]
    assert len(first.bars["vix"]) == 45 and first.bars["vix"][-1].value == 104
    assert first.bars["vix"][-1].date == close + timedelta(minutes=10)
    assert first.previous_session.isoformat() == "2026-12-23"
    assert first.equity_close == close
    assert "vix" not in first.previous_closes
    spy_prices[-3:-1] = [101, 102]
    recovered = feed.read(first.refresh_at)
    assert not recovered.warning and recovered.refresh_at == datetime(2026, 12, 28, 14, 30, tzinfo=UTC)
    assert len(recovered.bars["spy"]) == 42 and recovered.bars["spy"][-1].value == 104
    shared.get.return_value = shared.set.call_args.args[1]
    assert intraday.YahooFeed(QuoteCache()).read(first.refresh_at) == recovered and len(calls) == 7


@pytest.mark.parametrize("offset", [-86400, -300, 300])
def test_early_close_retries_only_missing_sector_quotes_then_reuses_them_all_weekend(yahoo, shared, offset):
    calls, charts, sectors = yahoo
    close = datetime.fromisoformat("2026-11-27T18:00:00Z")
    bell = int(close.timestamp())
    for symbol, chart in charts.items():
        end = bell + 900 if symbol.startswith("^") else bell
        chart["meta"].update(regularMarketTime=end + 300, regularMarketPrice=999)
        session_prices(chart, end + 300)
    for row in sectors:
        row["response"][0]["meta"]["regularMarketTime"] = bell
    bad = sectors[0]["response"][0]["meta"]
    bad["regularMarketTime"] += offset
    feed = intraday.YahooFeed(QuoteCache())
    first = feed.read(close + timedelta(hours=2))
    assert first.refresh_at == close + timedelta(hours=3)
    assert not first.sectors and first.warning and not shared.set.called
    assert all(bars[-1].value != 999 for bars in first.bars.values())
    assert first.bars["spy"][-1].date == close - intraday.INTERVAL
    assert feed.read(close + timedelta(hours=2, minutes=30)) is first and len(calls) == 5
    bad["regularMarketTime"] = bell
    final = feed.read(close + timedelta(hours=3))
    assert final.refresh_at == datetime(2026, 11, 30, 14, 30, tzinfo=UTC)
    assert len(calls) == 6 and len(final.sectors) == 11 and not final.warning
    assert final.sector_as_of == close and shared.set.call_count == 1
    assert feed.read(close + timedelta(days=2)) is final and len(calls) == 6


def test_invalid_or_unavailable_runtime_cache_falls_back_to_quotes(yahoo, shared):
    calls, _, _ = yahoo
    data = intraday.YahooFeed().read(NOW)
    bad = data.model_dump(mode="json")
    bad["bars"]["spy"][0]["low"] = 999
    shared.get.side_effect = [ConnectionError(), "truncated", json.dumps(bad)]
    shared.set.side_effect = ConnectionError()
    for _ in range(3):
        assert intraday.YahooFeed(QuoteCache()).read(NOW) == data
    assert len(calls) == 20 and shared.set.call_count == 3


def test_pending_cache_lookup_cannot_hold_up_the_feed(yahoo, shared):
    release = Event()
    shared.get.side_effect = lambda _: release.wait(4)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            assert pool.submit(intraday.YahooFeed(QuoteCache()).read, NOW).result(timeout=2).bars["spy"]
        finally:
            release.set()
