from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.hosted import snapshots as cloud_snapshots
from backend.hosted.api import create_hosted_app
from backend.market import api as market_api
from backend.market.indicators import Candle, FEAR_GREED, INDICATORS, MARGIN_DEBT, SPX, MarketSnapshot, _equity, _indicator


@pytest.fixture(params=["local", "hosted"])
def dashboard(request, monkeypatch):
    first = date(2025, 1, 1)
    prices = [Candle(first + timedelta(days=i), 104, 103, 105, 101) for i in range(500)]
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
            _indicator(SPX, [(p.day, 10 * p.close) for p in prices]),
        ],
    )
    app = FastAPI()
    if request.param == "local":
        app.include_router(market_api.router)
        app.dependency_overrides[market_api.market_snapshot] = lambda: snapshot
    else:
        saved = snapshot.model_dump(mode="json")
        monkeypatch.setattr(cloud_snapshots, "read_snapshot", lambda name: saved if name == "market" else None)
        app = create_hosted_app(app)
    with TestClient(app) as client:
        yield client


def test_summary_is_compact_and_does_not_truncate_the_underlying_snapshot(dashboard):
    brief = dashboard.get("/api/market/summary").json()
    spy, qqq, sentiment, debt, spx = brief["indicators"]
    assert brief["partial_history"] == ["spy", "fear_greed", "margin_debt", "spx"]
    assert brief["warnings"] == ["example"]
    assert [len(item["history"]) for item in brief["indicators"]] == [340, 10, 28, 28, 340]
    full_spx = dashboard.get("/api/market/history/spx").json()
    assert full_spx["unit"] == "index" and full_spx["value"] == 1040
    assert len(full_spx["history"]) == 500 and full_spx["history"][-340:] == spx["history"]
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
    assert dashboard.get("/api/market/history/unknown").status_code == 404


def test_vxo_archive_loads_independently_of_current_indicators(dashboard, monkeypatch):
    dashboard.app.dependency_overrides[market_api.market_snapshot] = lambda: pytest.fail("equity snapshot read")
    monkeypatch.setattr(market_api, "vxo_history", lambda cache: [(date(1987, 10, 19), 150.19)])
    series = dashboard.get("/api/market/history/vxo").json()
    assert series["id"] == "vxo" and series["source"] == "Cboe via FRED"
    assert series["history"] == [{"date": "1987-10-19", "value": 150.19}]
    monkeypatch.setattr(market_api, "vxo_history", lambda cache: [])
    assert dashboard.get("/api/market/history/vxo").status_code == 503


def test_hosted_effr_uses_current_attribution_for_saved_market_data(monkeypatch):
    info = next(item for item in INDICATORS if item.id == "effr")
    series = _indicator(info, [(date(2026, 6, 1), 4.14)])
    assert "Vane’s publication" in series.note
    saved = MarketSnapshot(
        as_of=datetime(2026, 6, 1, tzinfo=UTC), indicators=[series], sectors=[], warnings=[],
    ).model_dump(mode="json")
    saved["indicators"][0]["note"] = "Previous publisher notice"
    monkeypatch.setattr(cloud_snapshots, "read_snapshot", lambda name: saved)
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
    assert preview["high_52w"] == 100
    assert preview["high_all"] == 120
    assert len(preview["series"]["history"]) == 28
    assert dashboard.get("/api/crypto/btc/history").json() == btc.model_dump(mode="json")
    score = dashboard.get("/api/crypto/crypto_fear_greed").json()
    assert score["series"]["rating"] == "fear"
    assert score["high_all"] is None
    assert dashboard.get("/api/crypto/crypto_fear_greed/history").json() == sentiment.model_dump(mode="json")
    assert dashboard.get("/api/crypto/unknown").status_code == 404

    del btc.history[0]
    assert dashboard.get("/api/crypto/btc").json()["high_all"] is None
    btc.history[-2].high = None
    assert dashboard.get("/api/crypto/btc").json()["high_52w"] is None
