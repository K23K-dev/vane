"""Rebuild Vane's public, static backtest histories from the original Kaggle ZIP.

    python -m scripts.build_price_archive path/to/archive.zip

Boris Marjanovic, Huge Stock Market Dataset, version 3 (CC0).
https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs
https://creativecommons.org/publicdomain/zero/1.0/

The publisher describes the Close column as adjusted for splits and dividends.
Keep the published values without further adjustment, interpolation or extrapolation.
This is a handpicked historical sample, not historical index membership.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
from datetime import date
from pathlib import Path
from zipfile import ZipFile

WEB = Path(__file__).resolve().parents[1] / "web"
START, END = date(1990, 1, 1), date(2017, 11, 10)
STOCKS = (
    "AAPL", "AMD", "AMZN", "BRK-B", "COST", "GOOGL", "INTC", "JNJ", "JPM", "KO",
    "MCD", "MSFT", "NFLX", "NVDA", "PG", "TSLA", "WMT", "XOM",
)
ETFS = (
    "AGG", "BND", "DIA", "GLD", "IEF", "IWM", "QQQ", "SCHD", "SHY", "SPY",
    "TIP", "TLT", "VNQ", "VOO", "VT", "VTI", "VUG", "VXUS", "XLB", "XLE",
    "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY",
)
# Hash the selected source CSVs in symbol order, independent of ZIP metadata.
SOURCE_SHA256 = "5d1aa07890fecdf71647647e990107ba4f32a34c2a62b58506bcb1a8adb836de"


def history(symbol: str, raw: bytes) -> bytes:
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if rows.fieldnames != ["Date", "Open", "High", "Low", "Close", "Volume", "OpenInt"]:
        raise ValueError(f"Unexpected header for {symbol}")
    prices = []
    counts: dict[int, int] = {}
    last = None
    for row in rows:
        day = date.fromisoformat(row["Date"])
        if day < START:
            continue
        value = float(row["Close"])
        if not math.isfinite(value) or value <= 0 or day.weekday() > 4:
            raise ValueError(f"Invalid {symbol} session on {day}")
        if last and not 1 <= (day - last).days <= 7:
            raise ValueError(f"Invalid {symbol} order or missing sessions near {day}")
        counts[day.year] = counts.get(day.year, 0) + 1
        prices.append({"date": day.isoformat(), "value": value})
        last = day
    if last != END or len(prices) < 750:
        raise ValueError(f"Insufficient history for {symbol}")
    if any(counts.get(year, 0) < 245 for year in range(min(counts) + 1, END.year)):
        raise ValueError(f"Sparse annual history for {symbol}")
    return (json.dumps({"symbol": symbol, "prices": prices}, separators=(",", ":")) + "\n").encode()


def build(archive: Path) -> None:
    histories = {}
    digest = hashlib.sha256()
    symbols = sorted(STOCKS + ETFS)
    # Use only the top-level members. The ZIP also includes duplicate files under Data/.
    with ZipFile(archive) as source:
        for symbol in symbols:
            directory = "Stocks" if symbol in STOCKS else "ETFs"
            name = symbol.lower()
            raw = source.read(f"{directory}/{name}.us.txt")
            digest.update(raw)
            histories[symbol] = history(symbol, raw)
    if digest.hexdigest() != SOURCE_SHA256:
        raise ValueError("Source files differ from the reviewed CC0 archive")
    manifest = (json.dumps(symbols) + "\n").encode()
    size = len(manifest) + sum(map(len, histories.values()))
    if size > 12_000_000:
        raise ValueError("Price files exceed the 12 MB budget")
    folder = WEB / "public/data/history"
    folder.mkdir(parents=True, exist_ok=True)
    for symbol, content in histories.items():
        (folder / f"{symbol}.json").write_bytes(content)
    (WEB / "src/features/backtest/archive.json").write_bytes(manifest)
    print(f"Wrote {len(histories)} histories through {END} ({size:,} bytes)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    build(parser.parse_args().archive)
