import gzip
import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.hosted import api as hosted_api
from backend.hosted import snapshots as cloud_snapshots
from backend.hosted.api import create_hosted_app
from backend.market import api as market_api
from backend.market.indicators import (
    FEAR_GREED,
    INDICATORS,
    MARGIN_DEBT,
    PUT_CALL,
    SPX,
    Candle,
    MarketSnapshot,
    _equity,
    _indicator,
)


@pytest.fixture
def spx_service(monkeypatch, tmp_path):
    service = market_api.MarketService(DiskCache(tmp_path))
    monkeypatch.setattr(hosted_api, "market_service", lambda: service)
    monkeypatch.setattr(service, "_download", lambda *_: [])
    return service


@pytest.fixture(params=["local", "hosted"])
def dashboard(request, monkeypatch, spx_service):
    first = date(2025, 1, 1)
    prices = [Candle(first + timedelta(days=i), 104, 103, 105, 101) for i in range(500)]
    # The older record is outside both previews, with a tie and a later new record.
    for i, close in ((0, 125), (5, 125), (480, 130)):
        prices[i] = Candle(prices[i].day, close, 103, close + 1, 101)
    spx = [(p.day, 10 * p.close) for p in prices[:-1]]
    spx.append(Candle(prices[-1].day, 1040, 1030, 1050, 1010))
    sentiment = [(row.day, 60, "greed") for row in prices]
    debt = [(date(year, month, 1) - timedelta(days=1), month * 1_000_000)
            for year in range(2023, 2026) for month in range(1, 13)]
    snapshot = MarketSnapshot(
        as_of=datetime(2026, 6, 1, tzinfo=UTC), sectors=[], warnings=["example"],
        indicators=[
            _indicator(_equity("SPY", "SPY"), prices),
            _indicator(_equity("QQQ", "QQQ"), prices[-10:]),
            _indicator(FEAR_GREED, sentiment),
            _indicator(MARGIN_DEBT, debt),
            _indicator(SPX, spx),
        ],
    )
    app = FastAPI()
    if request.param == "local":
        app.include_router(market_api.router)
        app.dependency_overrides[market_api.market_snapshot] = lambda: snapshot
    else:
        monkeypatch.setattr(cloud_snapshots, "read_snapshot", lambda section: snapshot)
        app = create_hosted_app(app)
    with TestClient(app) as client:
        yield client


def test_history_window_uses_the_last_close_and_preserves_the_full_snapshot(dashboard):
    days = [date(1994, 2, 25), date(1994, 2, 28), date(2024, 2, 29)]
    series = _indicator(SPX, [Candle(day, 104, 103, 105, 101) for day in days])
    snapshot = MarketSnapshot(
        as_of=datetime(2024, 3, 1, tzinfo=UTC), indicators=[series], sectors=[], warnings=[],
    )
    dashboard.app.dependency_overrides[market_api.market_snapshot] = lambda: snapshot
    path = "/api/market/history/spx"
    limited = dashboard.get(path + "?years=30")
    full = dashboard.get(path)
    assert limited.headers["X-Market-Snapshot"] == full.headers["X-Market-Snapshot"] == "2024-03-01T00:00:00Z"
    assert full.json() == series.model_dump(mode="json") and len(full.json()["history"]) == 3
    assert limited.json() == {**full.json(), "history": full.json()["history"][1:]}
    assert dashboard.get(path + "?years=0").status_code == 422


def test_summary_is_compact_and_does_not_truncate_the_underlying_snapshot(dashboard):
    brief = dashboard.get("/api/market/summary").json()
    spy, qqq, sentiment, debt, spx = brief["indicators"]
    assert brief["partial_history"] == ["spy", "fear_greed", "margin_debt", "spx"]
    assert brief["history_start"] == {"spy": "2025-01-01"}
    assert brief["warnings"] == ["example"]
    assert [len(item["history"]) for item in brief["indicators"]] == [63, 10, 28, 28, 280]
    assert brief["prior_highs"] == {
        "spy": {"date": "2025-01-06", "value": 125},
        "spx": {"date": "2025-01-06", "value": 1250},
    }
    response = dashboard.get("/api/market/history/spx")
    assert response.headers["X-Market-Snapshot"] == brief["as_of"]
    full_spx = response.json()
    assert full_spx["unit"] == "index" and full_spx["value"] == 1040
    assert len(full_spx["history"]) == 500 and full_spx["history"][-280:-1] == spx["history"][:-1]
    assert full_spx["history"][-1] == {**spx["history"][-1], "open": 1030, "high": 1050, "low": 1010}
    assert "open" not in spx["history"][-1]
    full_debt = dashboard.get("/api/market/history/margin_debt").json()
    assert len(full_debt["history"]) == 36 and debt["history"] == full_debt["history"][-28:]
    assert debt["value"] == 12_000_000 and debt["as_of"] == "2025-11-30"
    assert "open" not in spy["history"][-1]
    assert sentiment["history"][-1]["rating"] == "greed"
    assert qqq["history"][-1]["open"] == 103
    full_spy = dashboard.get("/api/market/history/spy").json()
    assert len(full_spy["history"]) == 500
    assert full_spy["history"][0]["open"] == 103
    assert full_spy["as_of"] == spy["as_of"]
    assert dashboard.get("/api/market").json()["indicators"][0] == full_spy
    missing = dashboard.get("/api/market/history/unknown")
    assert missing.status_code == 404 and "X-Market-Snapshot" not in missing.headers


def test_vxo_archive_loads_independently_of_current_indicators(dashboard, monkeypatch):
    dashboard.app.dependency_overrides[market_api.market_snapshot] = lambda: pytest.fail("equity snapshot read")
    monkeypatch.setattr(market_api, "vxo_history", lambda cache: [(date(1987, 10, 19), 150.19)])
    response = dashboard.get("/api/market/history/vxo")
    assert "X-Market-Snapshot" not in response.headers
    series = response.json()
    assert series["id"] == "vxo" and series["source"] == "Cboe via FRED"
    assert series["history"] == [{"date": "1987-10-19", "value": 150.19}]
    monkeypatch.setattr(market_api, "vxo_history", lambda cache: [])
    assert dashboard.get("/api/market/history/vxo").status_code == 503


@pytest.mark.parametrize("offline", [False, True])
def test_hosted_spx_recovers_candles_from_a_close_only_blob_on_demand(monkeypatch, spx_service, offline):
    dates = [date(2025, 1, 1) + timedelta(days=i) for i in range(420)]
    dates = [day for day in dates if day.weekday() < 5]
    closes = [(day, 100 + i) for i, day in enumerate(dates)]
    saved = MarketSnapshot(
        as_of=datetime(2026, 3, 1, tzinfo=UTC), sectors=[], warnings=[],
        indicators=[_indicator(SPX, closes), _indicator(_equity("SPY", "SPY"), closes),
                    _indicator(PUT_CALL, [(dates[-1], .82)])],
    )
    raw = gzip.compress(saved.model_dump_json().encode())
    monkeypatch.setattr(cloud_snapshots, "_configured", lambda: True)
    # This fixture already has the latest close. Only historical OHLC is missing.
    monkeypatch.setattr(cloud_snapshots, "latest_close_check",
                        lambda _: datetime.combine(dates[-1], datetime.min.time(), UTC))
    monkeypatch.setattr(cloud_snapshots, "_memory", {})
    monkeypatch.setattr(cloud_snapshots._blobs, "get", lambda path: raw)
    requested = []

    def fetch(info, *_):
        requested.append(info)
        if offline:
            raise httpx.ConnectError("unavailable")
        # A missing session, a revised close and a later session must not alter the snapshot.
        return [
            Candle(dates[1], 102, 101, 104, 100),
            *[Candle(day, close, close - 1, close + 1, close - 2) for day, close in closes[2:]],
            Candle(dates[-1] + timedelta(days=1), 500, 499, 501, 498),
        ]

    monkeypatch.setattr(spx_service, "_download", fetch)
    with TestClient(create_hosted_app(FastAPI())) as client:
        brief = client.get("/api/market/summary").json()
        assert client.get("/api/market/history/spy").status_code == 200 and requested == []
        response = client.get("/api/market/history/spx")
        assert response.headers["X-Market-Snapshot"] == brief["as_of"]
        series = response.json()
        assert series["history"][:2] == saved.indicators[0].model_dump(mode="json")["history"][:2]
        assert [(p["date"], p["value"]) for p in series["history"]] == [(day.isoformat(), c) for day, c in closes]
        if offline:
            assert series == saved.indicators[0].model_dump(mode="json")
        else:
            assert all((p["open"], p["high"], p["low"]) == (p["value"] - 1, p["value"] + 1, p["value"] - 2)
                       for p in series["history"][-252:])
            complete = market_api.MarketIndicator.model_validate(series)
            assert spx_service.restore_spx(complete) is complete
        assert client.get("/api/market").json()["indicators"][0] == series
        assert client.get("/api/market/history/spx").json() == series and requested == [SPX]
        assert cloud_snapshots.read_snapshot("market").indicators[0].history[-1].open is None


def test_hosted_market_caches_only_the_fixed_successful_vxo_archive(monkeypatch, spx_service):
    saved = MarketSnapshot(as_of=datetime.now(UTC), sectors=[], warnings=[],
                           indicators=[_indicator(SPX, [(date(2026, 1, 2), 100)])])
    monkeypatch.setattr(cloud_snapshots, "read_snapshot", lambda section: saved)
    monkeypatch.setattr(market_api, "vxo_history", lambda cache: [(date(1987, 10, 19), 150.19)])
    with TestClient(create_hosted_app(FastAPI())) as client:
        archive = client.get("/api/market/history/vxo")
        assert archive.headers["Cache-Control"] == "public, max-age=86400"
        assert archive.headers["Vercel-CDN-Cache-Control"] == "public, s-maxage=604800"
        for path in ("summary", "history/spx", "history/unknown", "history/vxo?refresh=1"):
            response = client.get("/api/market/" + path)
            assert response.headers["Cache-Control"] == "private, no-store"
            assert response.headers["Vercel-CDN-Cache-Control"] == "no-store"
        monkeypatch.setattr(market_api, "vxo_history", lambda cache: [])
        failed = client.get("/api/market/history/vxo")
        assert failed.status_code == 503
        assert failed.headers["Cache-Control"] == "private, no-store"
        assert failed.headers["Vercel-CDN-Cache-Control"] == "no-store"


def test_hosted_effr_uses_current_attribution_for_saved_market_data(monkeypatch, spx_service):
    info = next(item for item in INDICATORS if item.id == "effr")
    series = _indicator(info, [(date(2026, 6, 1), 4.14)])
    assert "Vane’s publication" in series.note
    saved = MarketSnapshot(
        as_of=datetime(2026, 6, 1, tzinfo=UTC), indicators=[series], sectors=[], warnings=[],
    ).model_dump(mode="json")
    saved["indicators"][0]["note"] = "Previous publisher notice"
    # On June 2, June 1 is the latest published EFFR. Never fetch a live rate here.
    monkeypatch.setattr(cloud_snapshots, "latest_close_check", lambda _: datetime(2026, 6, 2, 21, tzinfo=UTC))
    raw = gzip.compress(json.dumps(saved).encode())
    monkeypatch.setattr(cloud_snapshots, "_configured", lambda: True)
    monkeypatch.setattr(cloud_snapshots, "_memory", {})
    monkeypatch.setattr(cloud_snapshots._blobs, "get", lambda path: raw)
    with TestClient(create_hosted_app(FastAPI())) as client:
        assert client.get("/api/market/history/effr").json() == series.model_dump(mode="json")
        assert client.get("/api/market/summary").json()["indicators"][0]["note"] == series.note


def test_crypto_is_independent_of_weekday_snapshots_and_charts_are_lazy(dashboard, monkeypatch):
    first = date(2014, 9, 17)
    prices = [Candle(first + timedelta(days=i), 90, 80, 120 if i == 0 else 100, 75) for i in range(368)]
    btc = _indicator(_equity("BTC", "Bitcoin"), prices)
    sentiment = _indicator(FEAR_GREED, [(row.day, 40, "fear") for row in prices])
    sentiment.id = "crypto_fear_greed"
    monkeypatch.setattr(market_api, "bitcoin", lambda cache: btc)
    monkeypatch.setattr(market_api, "crypto_sentiment", lambda cache: sentiment)
    dashboard.app.dependency_overrides[market_api.market_snapshot] = lambda: pytest.fail("equity snapshot read")

    preview = dashboard.get("/api/crypto/btc").json()
    assert preview.keys() == {"series", "high_all", "high_date", "drawdowns"}
    assert preview["high_all"] == 120
    assert preview["high_date"] == first.isoformat()
    assert preview["drawdowns"] == [-25.0] * 91
    assert len(preview["series"]["history"]) == 28
    assert dashboard.get("/api/crypto/btc/history").json() == btc.model_dump(mode="json")
    score = dashboard.get("/api/crypto/crypto_fear_greed").json()
    assert score["series"]["rating"] == "fear"
    assert score["high_all"] is score["high_date"] is score["drawdowns"] is None
    assert dashboard.get("/api/crypto/crypto_fear_greed/history").json() == sentiment.model_dump(mode="json")
    assert dashboard.get("/api/crypto/unknown").status_code == 404

    btc.history[20].high = 120
    tied = dashboard.get("/api/crypto/btc").json()
    assert tied["high_all"] == 120
    assert tied["high_date"] == btc.history[20].date.isoformat()

    btc.history[-3].high = 150
    record = dashboard.get("/api/crypto/btc").json()
    assert record["drawdowns"] == [-25.0] * 88 + [-40.0] * 3
    assert record["high_date"] == btc.history[-3].date.isoformat()

    first_candle = btc.history.pop(0)
    incomplete = dashboard.get("/api/crypto/btc").json()
    assert incomplete["high_all"] is incomplete["high_date"] is incomplete["drawdowns"] is None
    btc.history.insert(0, first_candle)
    btc.history[-2].high = None
    missing_high = dashboard.get("/api/crypto/btc").json()
    assert missing_high["high_all"] is missing_high["high_date"] is missing_high["drawdowns"] is None
