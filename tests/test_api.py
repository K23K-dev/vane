from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from quantdesk.app import create_app
from quantdesk.errors import SecurityNotFoundError, UpstreamDataError
from quantdesk.models import ChartResponse, DiscoverResponse, SearchResponse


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
            cik="0000000001",
            fetched_at=datetime.now(UTC),
            sources={"prices": "fixture", "insiders": "fixture"},
            warnings=["No data in fixture."],
            prices=[],
            events=[],
        )

    def discover(self, *, side: str, limit: int) -> DiscoverResponse:
        return DiscoverResponse(
            fetched_at=datetime.now(UTC),
            side=side,  # type: ignore[arg-type]
            feed_pages_loaded=1,
            entries_seen=0,
            unique_filings_found=0,
            filings_considered=0,
            filings_loaded=0,
            filings_failed=0,
            scope_complete=True,
            latest_prefix_complete=True,
            stop_reason="feed_exhausted",
            items_truncated=False,
            warnings=[],
            items=[],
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


def test_discover_accepts_latest_side_and_bounded_limit(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    response = client.get(
        "/api/discover",
        params={"side": "sale", "sort": "latest", "limit": 12},
    )

    assert response.status_code == 200
    assert response.json()["side"] == "sale"
    assert response.json()["scope_complete"] is True


def test_discover_rejects_misleading_sort_and_oversized_limit(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    assert client.get("/api/discover", params={"sort": "largest"}).status_code == 422
    assert client.get("/api/discover", params={"limit": 51}).status_code == 422


def test_chart_empty_data_is_explicit_not_an_internal_error(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    response = client.get("/api/chart/EMPTY", params={"range": "5y"})

    assert response.status_code == 200
    assert response.json()["prices"] == []
    assert response.json()["events"] == []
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
        "SEC rejected request with HTTP 403. Check SEC_USER_AGENT."
    )

    response = client.get("/api/chart/AAPL")

    assert response.status_code == 502
    assert "SEC_USER_AGENT" in response.json()["detail"]


def test_invalid_range_returns_validation_error(tmp_path) -> None:
    client, _ = client_and_service(tmp_path)

    response = client.get("/api/chart/AAPL", params={"range": "2y"})

    assert response.status_code == 422
