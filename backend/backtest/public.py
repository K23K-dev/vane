"""Public Backtest data. Only the TSP's published fund shares and Treasury yields."""

from __future__ import annotations

import csv
import io
import math
from datetime import date, datetime
from threading import Lock
from time import monotonic

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response

from backend.backtest.api import treasury_rates
from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.indicators import EASTERN, TREASURY_CSV, _official_rows, _read_csv, _reading
from backend.settings import PROJECT_ROOT

_SOURCE = "https://www.tsp.gov/data/fund-price-history.csv"
_BUNDLE = PROJECT_ROOT / "data" / "tsp-fund-prices.csv"
_RATE_BUNDLE = _BUNDLE.with_name("treasury-3mo.csv")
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
        if day > today or day.weekday() >= 5:  # The inception row is a Saturday.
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


class _FundPrices:
    """Share one download across all funds and retain the newest complete history for each."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._saved: dict[str, tuple[str, str, bytes]] = {}
        self._refresh_at = 0.0

    def _update(self, text: str, today: date) -> None:
        for symbol, prices in _parse(text, today).items():
            if len(prices) < 2:
                continue
            first, last = prices[0]["date"], prices[-1]["date"]
            previous = self._saved.get(symbol)
            if previous and (first > previous[0] or last < previous[1]):
                continue
            body = JSONResponse({"symbol": symbol, "prices": prices}).body
            self._saved[symbol] = (first, last, body)

    def read(self, symbol: str) -> bytes:
        with self._lock:
            if monotonic() >= self._refresh_at:
                today = datetime.now(EASTERN).date()
                if not self._saved:
                    try:
                        self._update(_BUNDLE.read_text(encoding="utf-8"), today)
                    except (OSError, csv.Error, ValueError):
                        pass  # Optional when running directly from a Python package.
                try:
                    response = market_client.get().get(_SOURCE, timeout=6)
                    response.raise_for_status()
                    self._update(response.text, today)
                    self._refresh_at = monotonic() + 3600
                except (httpx.HTTPError, csv.Error, ValueError):
                    self._refresh_at = monotonic() + (900 if self._saved else 60)
            if not self._saved:
                raise HTTPException(502, "TSP share price history is unavailable. Please try again later.")
            if symbol not in self._saved:
                raise HTTPException(404, f"{symbol} needs at least two published share prices.")
            return self._saved[symbol][2]


def _rates(cache: DiskCache, now: datetime) -> list[dict]:
    # Some cloud regions cannot reach FRED. Keep the long public-domain series
    # and extend it with the Treasury's own daily three-month par yields.
    fallback = cache.get_json("public-backtest", "treasury-3mo", max_age_seconds=3600)
    if fallback:
        return fallback
    try:
        return treasury_rates(cache, now)
    except HTTPException as exc:
        if exc.status_code != 502 or not _RATE_BUNDLE.is_file():
            raise
    rows = dict(_read_csv(_RATE_BUNDLE.read_text(encoding="utf-8"), "observation_date", "DGS3MO", now.date()))
    if not rows:
        raise HTTPException(502, "No Treasury rate history available.")
    last = max(rows)
    if (now.date() - last).days > 2:
        try:
            response = market_client.get().get(TREASURY_CSV, params={
                "type": "daily_treasury_yield_curve", "field_tdr_date_value": "all", "_format": "csv",
            }, timeout=6)
            response.raise_for_status()
            for day, entry in _official_rows(response.text, "Date", {"3 Mo"}, now.date()):
                rate = _reading(entry["3 Mo"])
                if day > last and rate is not None:
                    rows[day] = rate
        except (httpx.HTTPError, ValueError, csv.Error):
            pass  # The browser flags any cash intervals with inadequate coverage.
    rates = [{"date": day.isoformat(), "value": rows[day]} for day in sorted(rows) if day.weekday() < 5]
    cache.put_json("public-backtest", "treasury-3mo", rates)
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
            raise HTTPException(422, "Choose a supported TSP fund or import your own price history.")
        return Response(funds.read(symbol), media_type="application/json")

    return router
