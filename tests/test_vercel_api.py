from datetime import UTC, datetime
from pathlib import Path
from tempfile import gettempdir

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import settings, vercel_api


@pytest.fixture
def hosted(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "local-cron-test-only")
    inner = FastAPI()

    @inner.get("/api/health")
    def health():
        return {"status": "ok"}

    @inner.post("/api/test-write")
    def test_write():
        return {"status": "ok"}

    app = vercel_api.create_hosted_app(inner)
    with TestClient(app) as client:
        yield client


def test_public_dashboard_returns_uncached_data_and_redirects_old_sign_in(hosted):
    plain = hosted.get("/api/health")
    assert plain.status_code == 200 and plain.json() == {"status": "ok"}
    assert "x-disclosed-login" not in plain.headers
    assert "www-authenticate" not in plain.headers and plain.headers["cache-control"] == "private, no-store"
    assert plain.headers["vercel-cdn-cache-control"] == "no-store"
    signed = hosted.get("/api/sign-in?view=earnings", follow_redirects=False)
    assert signed.status_code == 303 and signed.headers["location"] == "/?view=earnings"
    assert "www-authenticate" not in signed.headers
    crypto = hosted.get("/api/sign-in?view=crypto", follow_redirects=False)
    assert crypto.status_code == 303 and crypto.headers["location"] == "/?view=crypto"
    invalid_view = hosted.get("/api/sign-in?view=https://example.com", follow_redirects=False)
    assert invalid_view.headers["location"] == "/"
    assert hosted.get("/api/sign-in?view=discover", follow_redirects=False).headers["location"] == "/"


def test_hosted_writes_stay_same_origin_and_uncached(hosted):
    response = hosted.post("/api/test-write")
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    assert hosted.post("/api/test-write", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_only_configured_cron_bearer_can_trigger_refresh(hosted, monkeypatch):
    runs = []
    def refresh():
        runs.append(True)
        return {"status": "complete", "sections": {}}
    monkeypatch.setattr(vercel_api.cloud_snapshots, "refresh_snapshots", refresh)
    assert hosted.get("/api/cron/refresh", headers={"Authorization": "Bearer wrong"}).status_code == 401
    denial = hosted.get("/api/cron/refresh")
    assert denial.status_code == 401 and "x-disclosed-login" not in denial.headers
    assert hosted.get("/api/cron/refresh/").status_code in {401, 404}
    mounted = FastAPI()
    mounted.mount("/dashboard", hosted.app)
    with TestClient(mounted) as client:
        assert client.get("/dashboard/api/cron/refresh").status_code == 401
    assert not runs
    secret = {"Authorization": "Bearer local-cron-test-only"}
    assert hosted.get("/api/cron/refresh", headers=secret).status_code == 200 and len(runs) == 1
    monkeypatch.delenv("CRON_SECRET")
    assert hosted.get("/api/cron/refresh", headers=secret).status_code == 503
    assert hosted.get("/api/health").status_code == 200 and len(runs) == 1


def test_public_snapshot_read_and_live_fallback(hosted, monkeypatch):
    stamp = datetime.now(UTC)
    saved = {"events": [], "fetched_at": stamp, "end_date": stamp.date(), "warnings": []}
    reads = []
    def read(section, **kwargs):
        reads.append((section, kwargs))
        return saved if section == "earnings" else None
    monkeypatch.setattr(vercel_api.cloud_snapshots, "read_snapshot", read)
    monkeypatch.setattr(vercel_api, "economic_calendar", lambda: {"events": [], "fetched_at": stamp,
                                                                "warnings": ["test fallback"]})
    earnings = hosted.get("/api/earnings")
    assert earnings.status_code == 200 and earnings.json()["end_date"] == stamp.date().isoformat()
    assert hosted.get("/api/calendar").json()["warnings"] == ["test fallback"]
    assert hosted.get("/api/discover").status_code == 404
    assert reads == [("earnings", {}), ("calendar", {})]


def test_public_calendar_repairs_partial_saved_day_offline(hosted, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return cls(2026, 12, 16, 16, tzinfo=UTC).astimezone(tz)

    stamp = "2026-12-15T23:31:00Z"
    saved = {"events": [], "fetched_at": stamp, "warnings": ["BLS calendar unavailable."],
             "unavailable_sources": ["BLS"],
             "unavailable_releases": ["Consumer Price Index", "Employment Situation"],
             "release_fetched_at": {"Producer Price Index": stamp}}
    monkeypatch.setattr(vercel_api, "datetime", Clock)
    monkeypatch.setattr(vercel_api.cloud_snapshots, "read_snapshot", lambda section: saved)
    monkeypatch.setattr(vercel_api, "economic_calendar", lambda: pytest.fail("network request on saved day"))
    response = hosted.get("/api/calendar")
    assert response.status_code == 200
    result = response.json()
    assert len(result["events"]) == 18
    assert result["events"][0]["date"] == "2027-01-08"
    assert result["unavailable_sources"] == []
    assert not saved["events"]


def test_serverless_defaults_to_temp_and_keeps_hosted_imports_private(monkeypatch):
    monkeypatch.setenv("VANE_SERVERLESS", "1")
    monkeypatch.delenv("VANE_CACHE_DIR", raising=False)
    monkeypatch.delenv("OPC_API_KEY", raising=False)
    assert settings.is_hosted() and settings.Settings.from_env().cache_dir == Path(gettempdir()) / "disclosed" / "cache"
    monkeypatch.setattr(settings, "dotenv_values", lambda *a, **k: pytest.fail("local secrets file read"))
    assert settings.option_quote_token() == ""
