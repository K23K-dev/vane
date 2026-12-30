"""Keep the shared daily calculations in sync with both audited menus."""

import csv
import math
from collections import Counter
from datetime import date
from pathlib import Path

import pytest

from backend.market.sessions import previous_trading_day
from backend.screener.history_projection import DAILY_FIELDS
from backend.screener.metrics import calculate_metrics


@pytest.fixture
def bars():
    dates = [date(2026, 12, 28)]
    for _ in range(499):
        dates.append(previous_trading_day(dates[-1]))
    dates.reverse()
    # Oscillation gives the rolling high, low, gain and loss windows distinct inputs.
    closes = [100 + i / 20 + 4 * math.sin(i / 4) + math.cos(i) for i in range(len(dates))]
    opens = [c + 0.4 * math.sin(i) for i, c in enumerate(closes)]
    highs = [max(o, c) + 1 for o, c in zip(opens, closes)]
    lows = [min(o, c) - 1 for o, c in zip(opens, closes)]
    volumes = [300_000 + i % 11 * 5_000 for i in range(len(dates))]
    benchmark = {d: 400 + i / 10 + 6 * math.sin(i / 5) for i, d in enumerate(dates)}
    return dates, highs, lows, closes, opens, volumes, closes.copy(), benchmark


def test_every_audited_daily_filter_has_a_value_for_both_menus(bars):
    catalog = Path(__file__).resolve().parents[2] / "docs/screener/filters.csv"
    with catalog.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f)
                if r["status"] == "Ready" and r["category"] in {"Market data", "Technicals"}]
    stock = {(r["category"], r["name"]): r["id"] for r in rows if r["asset"] == "Stock"}
    etf = {(r["category"], r["name"]): r["id"] for r in rows if r["asset"] == "ETF"}
    assert stock.keys() == etf.keys()
    assert Counter(category for category, _ in stock) == {"Market data": 21, "Technicals": 37}
    guide = catalog.with_name("phase-1.md").read_text(encoding="utf-8")
    for pair, key in stock.items():
        assert guide.count(f"| `{key}` | {etf[pair]} | {pair[1]} |") == 1

    values = calculate_metrics(*bars)
    assert DAILY_FIELDS == set(values) | {"S075"}
    primary = {key for key in values if "." not in key}
    assert len(primary) == 58
    assert primary == set(stock.values())
    assert {key.partition(".")[0] for key in values} == primary
    assert {name for name, key in stock.items() if values[key] is None} == set()
    assert all(v is None or math.isfinite(v) for v in values.values())


def test_missing_benchmark_bar_only_invalidates_beta(bars):
    full = calculate_metrics(*bars)
    dates, *_, benchmark = bars
    del benchmark[dates[-5]]
    partial = calculate_metrics(*bars)
    assert partial["S027"] is None
    assert all(partial[key] == value for key, value in full.items() if key.partition(".")[0] != "S027")


def test_missing_volume_preserves_price_metrics(bars):
    full = calculate_metrics(*bars)
    volumes = bars[5]
    volumes[-1] = None
    partial = calculate_metrics(*bars)
    for key in ("S026", "S040", "S043", "S046", "S076", "S085", "S103"):
        assert partial[key] is None, key
    for key in ("S027", "S038", "S070", "S080", "S096"):
        assert partial[key] == full[key], key
