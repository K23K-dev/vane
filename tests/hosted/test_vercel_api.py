from datetime import UTC, datetime
from pathlib import Path
from tempfile import gettempdir

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import settings
from backend.calendars.earnings import EarningsCalendar
from backend.calendars.economic import EconomicCalendar
from backend.hosted import api as vercel_api
from backend.hosted import snapshots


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
    assert "www-authenticate" not in plain.headers and plain.headers["cache-control"] == "private, no-store"
    assert plain.headers["vercel-cdn-cache-control"] == "no-store"
    signed = hosted.get("/api/sign-in?view=earnings", follow_redirects=False)
    assert signed.status_code == 303 and signed.headers["location"] == "/?view=calendar"
    assert "www-authenticate" not in signed.headers
    crypto = hosted.get("/api/sign-in?view=crypto", follow_redirects=False)
    assert crypto.status_code == 303 and crypto.headers["location"] == "/?asset=btc"
    invalid_view = hosted.get("/api/sign-in?view=https://example.com", follow_redirects=False)
    assert invalid_view.headers["location"] == "/"


def test_hosted_writes_stay_same_origin_and_uncached(hosted):
    response = hosted.post("/api/test-write")
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    assert hosted.post("/api/test-write", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_only_configured_cron_bearer_can_trigger_refresh(hosted, monkeypatch):
    runs = []
    def refresh():
        runs.append(True)
        return {"status": "complete", "sections": {}}
    monkeypatch.setattr(snapshots, "refresh_snapshots", refresh)
    assert hosted.get("/api/cron/refresh", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert hosted.get("/api/cron/refresh").status_code == 401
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


def test_health_reader_cannot_run_either_cron(hosted, monkeypatch):
    from backend.hosted import health

    monkeypatch.setenv("VANE_HEALTH_TOKEN", "read-only")
    monkeypatch.setattr(health, "data_health", lambda: {"status": "ok"})
    monkeypatch.setattr(snapshots, "refresh_snapshots", lambda **_: pytest.fail("Cron ran"))
    reader = {"Authorization": "Bearer read-only"}
    assert hosted.get("/api/health/data", headers=reader).json() == {"status": "ok"}
    assert hosted.get("/api/health/data").status_code == 401
    for job in ("refresh", "settle", "bonds"):
        assert hosted.get("/api/cron/" + job, headers=reader).status_code == 401
    monkeypatch.delenv("CRON_SECRET")
    assert hosted.get("/api/health/data", headers=reader).status_code == 200
    assert hosted.get("/api/cron/refresh", headers=reader).status_code == 503


def test_overnight_job_uses_same_cron_secret(hosted, monkeypatch):
    calls = []
    def refresh(*, settle):
        calls.append(settle)
        return {"status": "complete", "sections": {}}
    monkeypatch.setattr(snapshots, "refresh_snapshots", refresh)
    assert hosted.get("/api/cron/settle").status_code == 401
    assert hosted.get("/api/cron/settle", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert not calls
    assert hosted.get("/api/cron/settle", headers={"Authorization": "Bearer local-cron-test-only"}).status_code == 200
    assert calls == [True]


def test_public_snapshot_read_and_live_fallback(hosted, monkeypatch):
    stamp = datetime.now(UTC)
    saved = EarningsCalendar(events=[], fetched_at=stamp, end_date=stamp.date(), warnings=[])
    reads = []
    def read(section, **kwargs):
        reads.append((section, kwargs))
        return saved if section == "earnings" else None
    monkeypatch.setattr(snapshots, "read_snapshot", read)
    fallback = EconomicCalendar(events=[], fetched_at=stamp, warnings=["test fallback"])
    monkeypatch.setattr(vercel_api, "economic_calendar", lambda: fallback)
    earnings = hosted.get("/api/earnings")
    assert earnings.status_code == 200 and earnings.json()["end_date"] == stamp.date().isoformat()
    assert hosted.get("/api/calendar").json()["warnings"] == ["test fallback"]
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
    monkeypatch.setattr(snapshots, "read_snapshot", lambda section: EconomicCalendar.model_validate(saved))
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
