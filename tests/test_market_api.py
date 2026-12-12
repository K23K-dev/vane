from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantdesk import cloud_snapshots, market_api
from quantdesk.market import Candle, FEAR_GREED, INDICATORS, MarketSnapshot, _equity, _indicator
from quantdesk.vercel_api import create_hosted_app


@pytest.fixture(params=["local", "hosted"])
def dashboard(request, monkeypatch):
    first = date(2025, 1, 1)
    prices = [Candle(first + timedelta(days=i), 104, 103, 105, 101) for i in range(500)]
    sentiment = [(row.day, 60, "greed") for row in prices]
    snapshot = MarketSnapshot(
        as_of=datetime(2026, 6, 1, tzinfo=UTC), sectors=[], warnings=["example"],
        indicators=[
            _indicator(_equity("SPY", "SPY"), prices),
            _indicator(_equity("QQQ", "QQQ"), prices[-10:]),
            _indicator(FEAR_GREED, sentiment),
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
    spy, qqq, sentiment = brief["indicators"]
    assert brief["partial_history"] == ["spy", "fear_greed"]
    assert brief["warnings"] == ["example"]
    assert [len(item["history"]) for item in brief["indicators"]] == [340, 10, 28]
    assert "open" not in spy["history"][-1]
    assert sentiment["history"][-1]["rating"] == "greed"
    assert qqq["history"][-1]["open"] == 103
    full_spy = dashboard.get("/api/market/history/spy").json()
    assert len(full_spy["history"]) == 500
    assert full_spy["history"][0]["open"] == 103
    assert full_spy["as_of"] == spy["as_of"]
    assert dashboard.get("/api/market").json()["indicators"][0] == full_spy
    assert dashboard.get("/api/market/history/unknown").status_code == 404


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
