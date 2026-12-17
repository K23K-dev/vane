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


def test_hosted_remote_and_rebound_hosts_never_get_a_feed(api, monkeypatch, upstream):
    app, config = api
    config["TIINGO_API_KEY"] = "private-test-key"
    monkeypatch.setenv("TIINGO_API_KEY", "private-test-key")
    for target, params in [
        (create_hosted_app(app), LOCAL),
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
