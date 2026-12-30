"""The browser needs no credentials. Only the restricted Neon reader can supply data."""
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from backend.hosted.api import create_hosted_app
from backend.main import create_app
from backend.screener import hosted_store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("VANE_SERVERLESS", "1")
    monkeypatch.delenv("VANE_SCREENER_READONLY_URL", raising=False)
    app = create_hosted_app(create_app(web_dist=tmp_path))
    return TestClient(app, base_url="https://vane.test")


@pytest.mark.parametrize("asset", ["stock", "etf"])
def test_public_directories_and_indicator_pages(client, monkeypatch, asset):
    monkeypatch.setattr(hosted_store, "directory", lambda selected: {"asset": selected})
    read = Mock(return_value={"items": {}})
    monkeypatch.setattr(hosted_store, "market_cache", read)
    directory = client.get("/api/screener", params={"asset": asset})
    assert directory.status_code == 200
    assert directory.json() == {"asset": asset}
    params = dict(asset=asset, as_of="2026-12-29", kind="history", version="v1",
                  fields="S027", after="AAA", series=True)
    response = client.get("/api/screener/market-cache", params=params)
    assert response.status_code == 200 and response.json() == {"items": {}}
    assert read.call_args.args[0] == asset
    assert read.call_args.args[3].fields == ("S027",)
    assert read.call_args.kwargs == {"after": "AAA", "series": True, "version": "v1"}
    assert not client.cookies
    for result in (directory, response):
        assert "set-cookie" not in result.headers
        assert "no-store" in result.headers["cache-control"]


def test_no_session_or_local_provider_access(client):
    for route in ("session", "market-page", "details", "universe"):
        assert client.get("/api/screener/" + route).status_code == 404
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for suffix in ("", "/market-cache", "/session"):
            assert client.request(method, "/api/screener" + suffix).status_code in (404, 405)
    for query in ("refresh=1", "symbols=AAPL", "asset=bond&refresh=true", "asset=bond&fund=other",
                  "asset=bond&symbols=ABC", "asset=etf&fund=HYG"):
        assert client.get("/api/screener?" + query).status_code == 422


def test_missing_reader_never_uses_publisher_or_live_feeds(client, monkeypatch):
    monkeypatch.setenv("VANE_SCREENER_DATABASE_URL", "publisher-only")
    connect = Mock(side_effect=AssertionError("Unexpected database call"))
    monkeypatch.setattr(hosted_store.psycopg, "connect", connect)
    for suffix in ("", "/market-cache?asset=stock&as_of=2026-12-29&kind=details&version=v1"):
        response = client.get("/api/screener" + suffix)
        assert response.status_code == 503
        assert "publisher-only" not in response.text
    connect.assert_not_called()
