"""Exercise the built dashboard and its public data offline, after the hosted Vite build."""

import os
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient


def check_dashboard(client: TestClient) -> None:
    def get(path: str) -> httpx.Response:
        response = client.get(path)
        assert response.status_code == 200 and response.content, f"{path}: HTTP {response.status_code}"
        return response

    assert get("/api/health").json()["status"] == "ok"
    page = BeautifulSoup(get("/?view=screener").content, "html.parser")
    assert page.select_one("#root"), "Missing React root. Build web/dist first."
    entry = get(page.select_one('script[type="module"][src]')["src"])
    get(page.select_one('link[rel="stylesheet"]')["href"])
    for component in ("PublicScreener", "Backtest"):
        chunk = re.search(rf"{component}-[\w-]+\.js", entry.text)
        assert chunk, f"Missing {component} in the Vite build"
        module = get("/assets/" + chunk.group())
        if component == "Backtest":
            assert "vane.backtest.public." in module.text, "Build with VITE_HOSTED_RESEARCH=1"

    snapshot = get("/data/sec-fundamentals.json").json()
    assert snapshot["as_of"] and any(row["symbol"] == "AAPL" for row in snapshot["stocks"])
    for symbol in ("SPY", "QQQ", "TSP-C", "TSP-F"):
        path = f"/api/backtest/{symbol}" if symbol.startswith("TSP-") else f"/data/history/{symbol}.json"
        data = get(path).json()
        assert data["symbol"] == symbol and len(data["prices"]) > 1, path
    assert len(get("/api/backtest/rates/treasury").json()["rates"]) > 1

    # HEAD also detects an accidentally mounted GET route without starting a local scan.
    assert client.head("/api/screener").status_code == 404
    assert client.get("/api/backtest/MSFT").status_code == 422


def main() -> None:
    # Set the environment before importing the actual production entry point.
    with TemporaryDirectory() as cache, patch.dict(os.environ, VANE_SERVERLESS="1", VANE_CACHE_DIR=cache):
        from backend.main import app

        # TestClient uses its own in-process transport. Force upstream HTTP to fail
        # so the fund and Treasury endpoints must serve their bundled files.
        with (
            patch.object(httpx.HTTPTransport, "handle_request", side_effect=httpx.ConnectError("offline")),
            patch("backend.backtest_api._download") as yahoo,
            TestClient(app, follow_redirects=False) as client,
        ):
            check_dashboard(client)
            yahoo.assert_not_called()
    print("Hosted dashboard and offline data checks passed.")


if __name__ == "__main__":
    main()
