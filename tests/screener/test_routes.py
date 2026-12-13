from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantdesk.cache import DiskCache
from quantdesk.screener import api
from quantdesk.screener.scan import SNAPSHOT


def test_refresh_runs_once_and_serves_previous_scan_through_failure(tmp_path, monkeypatch):
    queued = []

    class Worker:
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            queued.append(self.target)

    def failed(root, report):
        report(3, 5)
        assert service.read()["completed"] == 3
        raise OSError("offline")

    monkeypatch.setattr(api, "Thread", Worker)
    monkeypatch.setattr(api, "build_snapshot", failed)
    cache = DiskCache(tmp_path)
    service = api.ScreenService(cache)
    assert service.read()["refreshing"] and service.read()["stocks"] == []
    cache.put_json("screener", SNAPSHOT, {"stocks": [{"options": True}], "total": 1})
    assert service.read(refresh=True)["stocks"] and len(queued) == 1
    queued.pop()()
    response = service.read(refresh=True)
    assert not queued and not response["refreshing"] and response["stocks"]
    assert "failed" in response["warning"].lower()


def test_http_routes_use_saved_results_and_restrict_price_lookups_to_members(monkeypatch, tmp_path):
    valuations = [{"date": "2025-12-31", "value": 20}]
    row = dict(symbol="AAA", as_of="2026-06-30", price=75, options=None, valuations=valuations)
    cache = DiskCache(tmp_path)
    cache.put_json("screener", SNAPSHOT, {"stocks": [row], "total": 1, "as_of": row["as_of"]})
    monkeypatch.setattr(api, "latest_scheduled_run", lambda now: now - timedelta(hours=1))
    monkeypatch.setattr(api, "Thread", lambda **kwargs: pytest.fail("unexpected refresh"))
    calls = []

    def unavailable(symbol, as_of, disk):
        calls.append((symbol, as_of))
        raise OSError("unavailable")

    monkeypatch.setattr(api, "price_history", unavailable)
    app = FastAPI()
    app.include_router(api.screener_router(cache))
    with TestClient(app) as client:
        saved = client.get("/api/screener").json()
        assert saved["stocks"] == [row] and not saved["refreshing"] and "Cboe" in saved["warning"]
        assert client.get("/api/screener/OTHER/history").status_code == 404 and not calls
        assert client.get("/api/screener/AAA/history").json() == {"prices": [], "valuations": valuations}
        assert calls == [("AAA", row["as_of"])]
