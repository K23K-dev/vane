from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from backend.errors import SecurityNotFoundError, UpstreamDataError
from backend.main import create_app
from backend.prices.models import ChartResponse, SearchResponse


class StubService:
    def __init__(self) -> None:
        self.chart_error: Exception | None = None

    def search(self, query: str) -> SearchResponse:
        return SearchResponse(
            query=query,
            results=[],
            fetched_at=datetime.now(UTC),
        )

    def chart(self, ticker: str, chart_range: str) -> ChartResponse:
        if self.chart_error:
            raise self.chart_error
        return ChartResponse(
            ticker=ticker.upper(),
            company_name="Empty Example",
            fetched_at=datetime.now(UTC),
            sources={"prices": "fixture"},
            warnings=["No data in fixture."],
            prices=[],
        )


def client_and_service(tmp_path):
    service = StubService()
    client = TestClient(create_app(service=service, web_dist=tmp_path / "missing"))
    return client, service


def test_health_is_local_and_reports_version(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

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
    client = TestClient(create_app(service=StubService(), web_dist=tmp_path))
    entry = client.get("/?view=earnings")
    assert entry.text == "Dashboard" and entry.headers["cache-control"] == "no-cache"
    assert "immutable" in client.get("/assets/index-abcd1234.js").headers["cache-control"]
    assert client.get("/", headers={"If-None-Match": entry.headers["etag"]}).headers["cache-control"] == "no-cache"


def test_search_empty_results_are_a_successful_state(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    response = client.get("/api/search", params={"q": "nothing"})

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_chart_empty_data_is_explicit_not_an_internal_error(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    response = client.get("/api/chart/EMPTY", params={"range": "5y"})

    assert response.status_code == 200
    assert response.json()["prices"] == []
    assert response.json()["warnings"]


def test_unknown_ticker_returns_404(tmp_path) -> None:
    client, service = client_and_service(tmp_path)
    service.chart_error = SecurityNotFoundError("Ticker NOPE was not found")

    response = client.get("/api/chart/NOPE")

    assert response.status_code == 404
    assert "NOPE" in response.json()["detail"]


def test_upstream_rejection_returns_actionable_502(tmp_path) -> None:
    client, service = client_and_service(tmp_path)
    service.chart_error = UpstreamDataError(
        "Yahoo Finance temporarily unavailable."
    )

    response = client.get("/api/chart/AAPL")

    assert response.status_code == 502
    assert "Yahoo Finance" in response.json()["detail"]


def test_invalid_range_returns_validation_error(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    response = client.get("/api/chart/AAPL", params={"range": "2y"})

    assert response.status_code == 422
