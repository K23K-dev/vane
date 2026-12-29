from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi.testclient import TestClient

from backend import health
from backend.main import create_app
from backend.options import api as options
from backend.options.chain import PutSnapshot


def test_health_is_local_and_reports_version(tmp_path) -> None:
    client = TestClient(create_app(web_dist=tmp_path / "missing"))

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"]
    assert response.json()["service"] == "vane-api"
    assert client.get("/").json()["service"] == "Vane API"
    assert client.get("/openapi.json").json()["info"]["title"] == "Vane API"


def test_frontend_revalidates_entry_and_caches_versioned_assets(tmp_path):
    (tmp_path / "index.html").write_text("Dashboard")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abcd1234.js").write_text("export {}")
    client = TestClient(create_app(web_dist=tmp_path))
    entry = client.get("/?view=earnings")
    assert entry.text == "Dashboard" and entry.headers["cache-control"] == "no-cache"
    assert "immutable" in client.get("/assets/index-abcd1234.js").headers["cache-control"]
    assert client.get("/", headers={"If-None-Match": entry.headers["etag"]}).headers["cache-control"] == "no-cache"


def test_data_health_tracks_observations_separately_from_liveness(tmp_path, monkeypatch):
    client = TestClient(create_app(web_dist=tmp_path / "missing"))
    monkeypatch.setattr(health, "_local_market", {})
    monkeypatch.setattr(health, "_observed", {})
    assert client.get("/api/health/data").json()["status"] == "idle"
    quote = PutSnapshot(ticker="ABC", fetched_at=datetime.now(UTC))
    monkeypatch.setattr(options, "get_puts", lambda *args: quote)
    assert client.get("/api/puts/ABC").status_code == 200
    dates = {s.id: date(2026, 11, 11) for s in health.INDICATORS}
    dates.update(dict.fromkeys(health.SECTORS, date(2026, 11, 11)))
    dates["effr"] = dates["treasury10y"] = dates["yield_curve"] = date(2026, 11, 10)
    monkeypatch.setattr(health, "_local_market", dates)
    report = health.report(datetime(2026, 11, 11, 23, tzinfo=UTC))
    assert report["status"] == "ok"  # Veterans Day is a federal holiday but equities traded.
    assert report["observed"]["options.put"]["status"] == "missing"
    dates["spy"] = date(2000, 1, 1)
    result = client.get("/api/health/data")
    assert result.json()["status"] == "degraded"
    assert result.json()["feeds"]["spy"]["status"] == "stale"
    assert "ABC" not in result.text
    assert client.get("/api/health").json()["status"] == "ok"
