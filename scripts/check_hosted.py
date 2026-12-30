"""Exercise the built dashboard and its public data offline, after the hosted Vite build."""

import os
import re
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient


def check_dashboard(client: TestClient) -> None:
    from bs4 import BeautifulSoup

    def get(path: str) -> httpx.Response:
        response = client.get(path)
        assert response.status_code == 200 and response.content, f"{path}: HTTP {response.status_code}"
        return response

    assert get("/api/health").json()["status"] == "ok"
    with patch("backend.screener.hosted_store.directory", side_effect=lambda asset: {"asset": asset}):
        for asset in ("stock", "etf"):
            assert get("/api/screener?asset=" + asset).json()["asset"] == asset
    assert client.get("/api/screener/session").status_code == 404
    with patch("backend.hosted.bonds.read_bonds", side_effect=lambda fund: {"scope": fund}):
        assert get("/api/screener?asset=bond").json()["scope"] is None
        for fund in ("LQD", "HYG"):
            assert get("/api/screener?asset=bond&fund=" + fund).json()["scope"] == fund
    assert client.get("/api/cron/bonds").status_code in {401, 503}
    assert client.get("/api/screener/market-page").status_code == 404
    page = BeautifulSoup(get("/?view=backtest").content, "html.parser")
    assert page.select_one("#root"), "Missing React root. Build web/dist first."
    entry = get(page.select_one('script[type="module"][src]')["src"])
    get(page.select_one('link[rel="stylesheet"]')["href"])
    for view in ("MarketSignals", "Screener", "Backtest", "Projection", "OptionsMonitor", "Calendar"):
        chunk = re.search(rf"{view}-[\w-]+\.js", entry.text)
        assert chunk, f"Missing {view} in the Vite build"
        module = get("/assets/" + chunk.group())
        if view == "Backtest":
            # Only the hosted backtester loads the bundled price archive.
            assert "/data/history/" in module.text, "Build with VITE_HOSTED_RESEARCH=1"

    for symbol in ("SPY", "QQQ", "TSP-C", "TSP-F"):
        path = f"/api/backtest/{symbol}" if symbol.startswith("TSP-") else f"/data/history/{symbol}.json"
        data = get(path).json()
        assert data["symbol"] == symbol and len(data["prices"]) > 1, path
    assert len(get("/api/backtest/rates/treasury").json()["rates"]) > 1

    assert client.get("/api/backtest/MSFT").status_code == 422


def main() -> None:
    # Set the environment before importing the actual production entry point.
    with TemporaryDirectory() as cache, patch.dict(os.environ, VANE_SERVERLESS="1", VANE_CACHE_DIR=cache):
        from backend.main import app

        assert "bs4" not in sys.modules, "Dashboard imported the calendar parser at startup"
        # TestClient uses its own in-process transport. Force upstream HTTP to fail
        # so the fund and Treasury endpoints must serve their bundled files.
        with (
            patch.object(httpx.HTTPTransport, "handle_request", side_effect=httpx.ConnectError("offline")),
            patch("backend.backtest.api._download") as yahoo,
            TestClient(app, follow_redirects=False) as client,
        ):
            check_dashboard(client)
            yahoo.assert_not_called()
            assert not {"yfinance", "pandas"}.intersection(sys.modules), "Dashboard imported the ticker client at startup"
    print("Hosted dashboard and offline data checks passed.")


if __name__ == "__main__":
    main()
