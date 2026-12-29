"""Verify real local directory responses without persisting securities or price data."""
import csv
from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app


def measure(asset, snapshot):
    directory = snapshot["directory"]
    rows = snapshot["rows"]
    assert snapshot["asset"] == asset and not snapshot["stale"]
    assert len(rows) == snapshot["universe_size"] == len({r["symbol"] for r in rows})
    assert directory["exchanges"] == Counter(r["exchange"] for r in rows)
    assert sum(r["price"] is not None for r in rows) == directory["priced"]
    assert all(r["metrics"]["S005" if asset == "stock" else "E007"] == r["exchange"] for r in rows)
    assert all(r["price"] is None or r["price"] > 0 for r in rows)
    if asset == "stock":
        assert set(directory["exchanges"]) == {"NYSE", "NASDAQ"}
    else:
        assert {"NYSE Arca", "NASDAQ", "Cboe BZX"}.issubset(directory["exchanges"])
    for exchange in ["All", *sorted(directory["exchanges"])]:
        group = [r for r in rows if exchange == "All" or r["exchange"] == exchange]
        count = len(group)
        prices = sum(r["price"] is not None for r in group)
        obs = Counter(k for r in group for k,v in r["metrics"].items() if v is not None)
        yield {"asset":asset, "exchange":exchange, "directory_date":directory["as_of"],
               "session":snapshot["as_of"], "listed":count, "priced":prices, "missing_price":count-prices,
               "volume":obs["S046"], "market_cap":obs["S162"] if asset=="stock" else "",
               "assets":obs["E107"] if asset=="etf" else "", "expense_ratio":obs["E109"] if asset=="etf" else ""}


if __name__ == "__main__":
    report = []
    with TestClient(app) as client:
        for asset in ("stock","etf"):
            snapshot = client.get("/api/screener",params={"asset":asset}).raise_for_status().json()
            report.extend(measure(asset,snapshot))
    target = Path(__file__).resolve().parents[1] / "docs/screener/directory-coverage.csv"
    with target.open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, list(report[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(report)
    print(target.read_text(encoding="utf-8"))
