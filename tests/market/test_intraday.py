from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import settings
from backend.hosted.api import create_hosted_app
from backend.main import create_app
from backend.market import intraday
from backend.market.api import market_snapshot
from backend.market.indicators import SECTORS, MarketSnapshot

NOW = datetime(2026, 12, 16, 14, 42, tzinfo=UTC)
URL = "/api/market/intraday"
LOCAL = {"base_url": "http://127.0.0.1:8765", "client": ("127.0.0.1", 50000)}


def candle(stamp):
    return {"date": stamp, "open": 100, "low": 99, "high": 103, "close": 101}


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
        assert res.json()["configured"] and res.json()["bars"] == {"spy": [], "qqq": []}
        assert "private-test-key" not in summary.text + res.text + caplog.text
        assert calls and all(req.url.host == "api.tiingo.com" for req in calls)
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
    rows[:] = [candle(final_bar), candle((datetime.fromisoformat(final_bar) + timedelta(minutes=5)).isoformat())]
    feed = intraday.TiingoFeed()
    result = feed.read("private-test-key", now)
    assert result.session.isoformat() == final_bar[:10]
    assert not result.sectors and result.sector_as_of is None and result.warning is None
    assert len(result.bars["spy"]) == 1
    assert feed.read("private-test-key", now + timedelta(minutes=15)) == result
    assert len(calls) == 2


@pytest.fixture
def yahoo(monkeypatch):
    calls = []
    last = int(NOW.timestamp())
    opening = last - 12 * 60
    # Pre-market, two completed bars, the active bar, and a single trade.
    timestamps = [opening - 300, opening, opening + 300, opening + 600, last]
    prices = {"open": [99]*5, "high": [102]*5, "low": [98]*5, "close": [99, 100, 101, 102, 102]}
    charts = {symbol: {
        "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "5m", "regularMarketTime": last},
        "timestamp": timestamps, "indicators": {"quote": [prices.copy()]},
    } for symbol in ("SPY", "QQQ")}
    sectors = [{"symbol": symbol, "response": [{"meta": {
        "symbol": symbol, "currency": "USD", "regularMarketTime": last - 10,
        "regularMarketPrice": 98, "chartPreviousClose": 100,
    }}]} for symbol in SECTORS]

    def handle(req):
        calls.append(req)
        assert "authorization" not in req.headers and req.url.host == "query1.finance.yahoo.com"
        assert req.url.params["interval"] == "5m" and req.url.params["range"] == "1d"
        assert req.url.params["includePrePost"] == "false"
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
    assert first.previous_session.isoformat() == "2026-12-15"
    assert len(first.sectors) == len(SECTORS) and first.sectors["XLK"] == pytest.approx(-2)
    assert first.sector_as_of == NOW - timedelta(seconds=10)
    for bars in first.bars.values():
        assert [bar.value for bar in bars] == [100, 101]
        assert bars[-1].date == NOW.replace(minute=35)
    assert feed.read(NOW.replace(minute=44)) is first and len(calls) == 3

    # After the next boundary the provider's clock must also advance before
    # the active bar counts. An older sector batch cannot be blended in.
    charts["SPY"]["meta"]["regularMarketTime"] = int(NOW.timestamp()) + 300
    sectors[0]["response"][0]["meta"]["regularMarketTime"] -= 600
    second = feed.read(NOW.replace(minute=47))
    assert len(calls) == 6
    assert [bar.value for bar in second.bars["spy"]] == [100, 101, 102]
    assert second.bars["qqq"] == first.bars["qqq"]
    assert second.warning and not second.sectors and second.sector_as_of is None


def test_yahoo_rejects_inconsistent_columns_and_unrelated_or_old_quotes(yahoo):
    calls, charts, sectors = yahoo
    charts["SPY"]["indicators"]["quote"][0]["open"] = [99]
    charts["QQQ"]["meta"]["symbol"] = "SPY"
    sectors.pop()
    feed = intraday.YahooFeed()
    failed = feed.read(NOW)
    assert failed.warning and not failed.sectors and not any(failed.bars.values())
    assert feed.read(NOW) is failed and len(calls) == 3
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
        assert res.json()["bars"]["spy"][-1]["value"] == 101 and len(calls) == 3
        assert res.headers["cache-control"] == "private, no-store"
        assert res.headers["vercel-cdn-cache-control"] == "no-store"
        assert "never-use-on-hosted" not in res.text
        assert visitor.get("/api/market/summary").json() == summary
    with TestClient(hosted, **LOCAL) as other:
        assert other.get(URL).json() == res.json() and len(calls) == 3
