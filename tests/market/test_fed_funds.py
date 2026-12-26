from datetime import UTC, date, datetime

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.cache import DiskCache
from backend.hosted.api import create_hosted_app
from backend.market import api, fed_funds
from backend.settings import PAGES_URL
from scripts.build_pages import build_fed_funds

NOW = datetime(2026, 12, 16, tzinfo=UTC)
RATES = [(date(1954 + i // 12, i % 12 + 1, 1), 3.75) for i in range(6, 73 * 12)]
MIRROR = f"{PAGES_URL}/{fed_funds.FILE}"


@pytest.mark.parametrize("hosted", [False, True])
def test_cycles_reads_only_completed_fed_funds_months_and_reuses_cache(tmp_path, monkeypatch, hosted):
    calls = []

    def serve(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=fed_funds.as_csv(RATES))

    monkeypatch.setattr(fed_funds, "is_serverless", lambda: hosted)
    cache = DiskCache(tmp_path)
    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        monkeypatch.setattr(fed_funds.market_client, "get", lambda: client)
        for _ in range(2):
            assert fed_funds.fed_funds_history(cache, NOW.date()) == RATES[:-1]
    assert calls == [MIRROR if hosted else f"{fed_funds.FRED_CSV}?id=FEDFUNDS"]


@pytest.mark.parametrize("broken", [RATES[1:], RATES[:120] + RATES[121:], RATES[:-2]])
def test_pages_keeps_complete_rates_when_a_download_loses_a_month(tmp_path, broken):
    def serve(request):
        rows = RATES if str(request.url) == MIRROR else broken
        return httpx.Response(200, content=fed_funds.as_csv(rows))

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        assert build_fed_funds(client, NOW, tmp_path) == {"status": "fallback", "as_of": date(2026, 11, 1)}
    assert (tmp_path / fed_funds.FILE).read_bytes() == fed_funds.as_csv(RATES[:-1])


def test_pages_rejects_expired_rates_on_outage(tmp_path):
    def serve(request):
        if str(request.url) == MIRROR:
            return httpx.Response(200, content=fed_funds.as_csv(RATES[:-3]))
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(serve)) as client, pytest.raises(RuntimeError, match="Fed funds"):
        build_fed_funds(client, NOW, tmp_path)


def test_hosted_cycles_rates_are_independent_of_the_equity_snapshot(monkeypatch):
    app = create_hosted_app(FastAPI())
    app.dependency_overrides[api.market_snapshot] = lambda: pytest.fail("equity snapshot read")
    monkeypatch.setattr(api, "fed_funds_history", lambda *_: RATES[-3:-1])
    with TestClient(app) as client:
        response = client.get("/api/market/history/fedfunds")
        assert response.status_code == 200
        assert response.json()["id"] == "fedfunds"
        assert response.json()["history"][-1] == {"date": "2026-11-01", "value": 3.75}
        assert "s-maxage=900" in response.headers["Vercel-CDN-Cache-Control"]
        monkeypatch.setattr(api, "fed_funds_history", lambda *_: [])
        offline = client.get("/api/market/history/fedfunds")
        assert offline.status_code == 503 and offline.headers["Cache-Control"] == "private, no-store"
        assert client.get("/api/macro").status_code == 404
