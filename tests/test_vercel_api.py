from datetime import UTC, datetime
from pathlib import Path
from tempfile import gettempdir

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quantdesk import settings, vercel_api


@pytest.fixture
def hosted(monkeypatch):
    monkeypatch.setenv("DISCLOSED_USERNAME", "reader")
    monkeypatch.setenv("DISCLOSED_PASSWORD", "test-only")
    monkeypatch.setenv("CRON_SECRET", "local-cron-test-only")
    inner = FastAPI()
    inner.state.service = object()

    @inner.get("/api/health")
    def health():
        return {"status": "ok"}

    @inner.post("/api/puts/QQQ/import")
    def import_csv():
        return {"status": "ok"}

    app = vercel_api.create_hosted_app(inner)
    with TestClient(app) as client:
        yield client


def test_authentication_challenge_redirect_and_private_cache(hosted):
    plain = hosted.get("/api/health")
    assert plain.status_code == 401 and plain.headers["x-disclosed-login"] == "required"
    assert "www-authenticate" not in plain.headers and plain.headers["cache-control"] == "private, no-store"
    form = hosted.get("/api/sign-in?view=earnings")
    assert form.status_code == 401 and form.headers["www-authenticate"].startswith('Basic realm="Disclosed"')
    user = ("reader", "test-only")
    signed = hosted.get("/api/sign-in?view=earnings", auth=user, follow_redirects=False)
    assert signed.status_code == 303 and signed.headers["location"] == "/?view=earnings"
    invalid_view = hosted.get("/api/sign-in?view=https://example.com", auth=user, follow_redirects=False)
    assert invalid_view.headers["location"] == "/"
    live = hosted.get("/api/health", auth=user)
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    assert live.headers["vercel-cdn-cache-control"] == "no-store"
    assert hosted.get("/api/health", auth=("reader", "wrong")).status_code == 401
    assert hosted.get("/api/health", headers={"Authorization": "Basic !!!"}).status_code == 401


def test_missing_credentials_fail_closed_and_browser_writes_stay_same_origin(hosted, monkeypatch):
    user = ("reader", "test-only")
    assert hosted.post("/api/puts/QQQ/import", auth=user).status_code == 200
    assert hosted.post("/api/puts/QQQ/import", auth=user, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    monkeypatch.delenv("DISCLOSED_PASSWORD")
    response = hosted.get("/api/health", auth=user)
    assert response.status_code == 503 and "x-disclosed-login" not in response.headers


def test_cron_and_personal_credentials_are_independent(hosted, monkeypatch):
    runs = []
    def refresh(service):
        runs.append(service)
        return {"status": "complete", "sections": {}}
    monkeypatch.setattr(vercel_api.cloud_snapshots, "refresh_snapshots", refresh)
    assert hosted.get("/api/cron/refresh", auth=("reader", "test-only")).status_code == 401
    denial = hosted.get("/api/cron/refresh")
    assert denial.status_code == 401 and "x-disclosed-login" not in denial.headers
    assert not runs
    secret = {"Authorization": "Bearer local-cron-test-only"}
    assert hosted.get("/api/health", headers=secret).status_code == 401
    assert hosted.get("/api/cron/refresh", headers=secret).status_code == 200 and len(runs) == 1
    monkeypatch.delenv("CRON_SECRET")
    assert hosted.get("/api/cron/refresh", headers=secret).status_code == 503


def test_protected_snapshot_read_and_live_fallback(hosted, monkeypatch):
    stamp = datetime.now(UTC)
    saved = {"events": [], "fetched_at": stamp, "end_date": stamp.date(), "warnings": []}
    reads = []
    def read(section, **kwargs):
        reads.append((section, kwargs))
        return saved if section == "earnings" else None
    monkeypatch.setattr(vercel_api.cloud_snapshots, "read_snapshot", read)
    monkeypatch.setattr(vercel_api, "economic_calendar", lambda: {"events": [], "fetched_at": stamp,
                                                                "warnings": ["test fallback"]})
    assert hosted.get("/api/earnings").status_code == 401 and not reads
    user = ("reader", "test-only")
    earnings = hosted.get("/api/earnings", auth=user)
    assert earnings.status_code == 200 and earnings.json()["end_date"] == stamp.date().isoformat()
    assert hosted.get("/api/calendar", auth=user).json()["warnings"] == ["test fallback"]
    assert hosted.get("/api/discover?side=other", auth=user).status_code == 422
    assert hosted.get("/api/discover?limit=99", auth=user).status_code == 422
    assert reads == [("earnings", {}), ("calendar", {})]


def test_serverless_defaults_to_temp_and_keeps_hosted_imports_private(monkeypatch):
    monkeypatch.setenv("QUANTDESK_SERVERLESS", "1")
    monkeypatch.delenv("QUANTDESK_CACHE_DIR", raising=False)
    monkeypatch.delenv("OPC_API_KEY", raising=False)
    assert settings.is_hosted() and settings.Settings.from_env().cache_dir == Path(gettempdir()) / "disclosed" / "cache"
    monkeypatch.setattr(settings, "dotenv_values", lambda *a, **k: pytest.fail("local secrets file read"))
    assert settings.option_quote_token() == ""
