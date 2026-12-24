"""Public Backtest data. Only the TSP's published fund shares and Treasury yields."""

from __future__ import annotations

import csv
import io
import math
from datetime import date, datetime
from itertools import pairwise
from threading import Lock
from time import monotonic
from typing import NamedTuple

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response

from backend.backtest.api import parse_treasury_csv, treasury_rates
from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.history_csv import TREASURY_CSV, TREASURY_PARAMS, official_rows, parse_reading
from backend.market.sessions import EASTERN, latest_close
from backend.settings import PAGES_URL, PROJECT_ROOT, is_serverless

_SOURCE = "https://www.tsp.gov/data/fund-price-history.csv"
TSP_FILE = "tsp-fund-prices.csv"
YIELD_FILE = "treasury-3mo.csv"
_BUNDLE = PROJECT_ROOT / "data" / TSP_FILE
_RATE_BUNDLE = PROJECT_ROOT / "data" / YIELD_FILE
_FUNDS = {
    **{f"TSP-{letter}": f"{letter} Fund" for letter in "CSIFG"},
    "TSP-LIN": "L Income",
    **{f"TSP{year}": f"L {year}" for year in range(2030, 2076, 5)},
}


def _parse(text: str, today: date) -> dict[str, list[dict]]:
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    fields = rows.fieldnames or []
    if not {"Date", *_FUNDS.values()}.issubset(fields) or len(set(fields)) != len(fields):
        raise ValueError("Unknown TSP share price columns")
    histories: dict[str, list[dict]] = {symbol: [] for symbol in _FUNDS}
    seen = set()
    for row in rows:
        if not any(row.values()):  # The published file has a trailing row of commas.
            continue
        if None in row or None in row.values():
            raise ValueError("Incomplete TSP row")
        day = date.fromisoformat(row["Date"])
        if day > today:
            raise ValueError("Future TSP share price")
        if day.weekday() >= 5:  # The inception row is a Saturday.
            continue
        if day in seen:
            raise ValueError("Duplicate TSP business day")
        seen.add(day)
        stamp = day.isoformat()
        for symbol, column in _FUNDS.items():
            raw = row[column].strip()
            if not raw and column.startswith("L "):  # Lifecycle funds launch on different dates.
                continue
            price = float(raw)
            if not math.isfinite(price) or price <= 0:
                raise ValueError("Invalid TSP share price")
            histories[symbol].append({"date": stamp, "value": price})
    if len(seen) < 2:
        raise ValueError("No usable TSP price history")
    for prices in histories.values():
        prices.sort(key=lambda price: price["date"])
    return histories


def checked_funds(text: str, today: date) -> dict[str, list[dict]]:
    histories = _parse(text, today)
    dates = [row["date"] for row in histories["TSP-C"]]
    if any((b - a).days > 7 for a, b in pairwise(map(date.fromisoformat, dates))):
        raise ValueError("Gap in TSP history")
    # Lifecycle funds start later, but must contain every close since inception.
    if any(len(prices) < 2 or [row["date"] for row in prices] != dates[-len(prices):]
           for prices in histories.values()):
        raise ValueError("Incomplete TSP funds")
    return histories


class FundCoverage(NamedTuple):
    dates: set[str]
    starts: dict[str, str]
    through: str


def check_fund_update(funds: dict[str, list[dict]], previous: FundCoverage | None = None) -> FundCoverage:
    # checked_funds guarantees every history is a suffix of the C Fund calendar.
    # One calendar and the inception dates suffice to check all 16 histories.
    dates = {row["date"] for row in funds["TSP-C"]}
    starts = {symbol: prices[0]["date"] for symbol, prices in funds.items()}
    if previous and (not previous.dates <= dates or any(starts[s] > day for s, day in previous.starts.items())):
        raise ValueError("TSP history lost observations")
    return FundCoverage(dates, starts, funds["TSP-C"][-1]["date"])


class _FundPrices:
    """Share one download across all funds and retain the newest complete batch."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._saved: dict[str, bytes] = {}
        self._coverage: FundCoverage | None = None
        self._refresh_at = 0.0
        self._checked_for: str | None = None

    def _update(self, text: str, today: date) -> None:
        funds = checked_funds(text, today)
        coverage = check_fund_update(funds, self._coverage)
        self._saved = {
            symbol: JSONResponse({"symbol": symbol, "prices": prices}).body
            for symbol, prices in funds.items()
        }
        self._coverage = coverage

    def read(self, symbol: str) -> bytes:
        with self._lock:
            now = datetime.now(EASTERN)
            expected = latest_close(now).date().isoformat()
            if expected != self._checked_for or monotonic() >= self._refresh_at:
                today = now.date()
                if not self._saved:
                    try:
                        self._update(_BUNDLE.read_text(encoding="utf-8"), today)
                    except (OSError, csv.Error, ValueError):
                        pass  # Optional when running directly from a Python package.
                sources = (f"{PAGES_URL}/{TSP_FILE}", _SOURCE) if is_serverless() else (_SOURCE,)
                for source in sources:
                    try:
                        response = market_client.get().get(source, timeout=6)
                        response.raise_for_status()
                        self._update(response.text, today)
                        if self._coverage and self._coverage.through >= expected:
                            break
                    except (httpx.HTTPError, csv.Error, ValueError):
                        continue
                ready = self._coverage and self._coverage.through >= expected
                self._refresh_at = monotonic() + (3600 if ready else 900 if self._saved else 60)
                self._checked_for = expected
            if not self._saved:
                raise HTTPException(502, "TSP share price history is unavailable. Please try again later.")
            if symbol not in self._saved:
                raise HTTPException(404, f"{symbol} needs at least two published share prices.")
            return self._saved[symbol]


def treasury_updates(client: httpx.Client, today: date, *, published: bool) -> dict[date, float]:
    if published:
        response = client.get(f"{PAGES_URL}/{YIELD_FILE}", timeout=4)
    else:
        response = client.get(TREASURY_CSV, params=TREASURY_PARAMS, timeout=6)
    response.raise_for_status()
    updates = {}
    for day, entry in official_rows(response.text, "Date", {"3 Mo"}, today):
        rate = parse_reading(entry["3 Mo"])
        if day in updates:
            raise ValueError("Duplicate Treasury observation")
        if rate is not None and day.weekday() < 5:
            updates[day] = rate
    if not updates:
        raise ValueError("No Treasury updates")
    return updates


def _rates(cache: DiskCache, now: datetime) -> list[dict]:
    # A valid FRED archive can still be one release behind Treasury.
    expected = latest_close(now).date().isoformat()
    saved = cache.get_json("public-backtest", "treasury-3mo", max_age_seconds=7 * 86400)
    if isinstance(saved, dict) and saved["expected"] == expected and now.timestamp() < saved["retry"]:
        return saved["rates"]
    try:
        rates = treasury_rates(cache, now)
    except HTTPException as exc:
        if exc.status_code != 502 or not _RATE_BUNDLE.is_file():
            raise
        rates = parse_treasury_csv(_RATE_BUNDLE.read_text(encoding="utf-8"), now.date())
        if not rates:
            raise HTTPException(502, "No Treasury rate history available.")
    if isinstance(saved, dict) and saved["rates"][-1]["date"] > rates[-1]["date"]:
        rates = saved["rates"]
    for published in ((True, False) if is_serverless() else (False,)):
        if rates[-1]["date"] >= expected:
            break
        try:
            updates = treasury_updates(market_client.get(), now.date(), published=published)
            last = date.fromisoformat(rates[-1]["date"])
            rates.extend({"date": day.isoformat(), "value": updates[day]} for day in sorted(updates) if day > last)
        except (httpx.HTTPError, ValueError, csv.Error):
            continue  # The browser flags any cash intervals with inadequate coverage.
    ttl = 3600 if rates[-1]["date"] >= expected else 900
    cache.put_json("public-backtest", "treasury-3mo", {
        "expected": expected, "retry": now.timestamp() + ttl, "rates": rates,
    })
    return rates


def public_backtest_router(cache: DiskCache) -> APIRouter:
    router = APIRouter()
    funds = _FundPrices()
    rates_lock = Lock()

    @router.get("/api/backtest/rates/treasury")
    def rates():
        with rates_lock:
            return JSONResponse({"rates": _rates(cache, datetime.now(EASTERN))})

    @router.get("/api/backtest/{ticker}")
    def history(ticker: str):
        symbol = ticker.strip().upper()
        if symbol not in _FUNDS:
            raise HTTPException(422, "Choose a supported TSP fund.")
        return Response(funds.read(symbol), media_type="application/json")

    return router
