"""Adjusted closes and three-month Treasury yields for the local portfolio backtester."""

from __future__ import annotations

import csv
import re
from datetime import date, datetime

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.fred_daily import FRED_CSV, daily_history
from backend.market.indicators import (
    History,
    PriceHistory,
    read_history_csv,
    yahoo_closes,
)
from backend.market.sessions import EASTERN, latest_close_check
from backend.settings import is_serverless

_SYMBOL = re.compile(r"[A-Z][A-Z0-9]{0,9}(?:-[A-Z0-9]{1,3})?")
_US_EXCHANGES = {"NYQ", "ASE", "PCX", "NMS", "NGM", "NCM", "BTS", "BATS"}
_NAMESPACE = "backtest-adjusted-v1"
_RATES = "backtest-rates-v1"
_YIELD_SERIES = "DGS3MO"


def _weekday_values(rows: History | PriceHistory) -> list[dict]:
    return [{"date": row[0].isoformat(), "value": row[1]} for row in rows if row[0].weekday() < 5]


def _download(symbol: str, now: datetime) -> dict:
    from backend.yahoo_client import YfData

    # Explicit bounds keep the interval daily. Yahoo can silently resample range=max.
    response = YfData().get(
        f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}",
        params={"period1": -1325376000, "period2": int(now.timestamp()),
                "interval": "1d", "includeAdjustedClose": "true"},
        timeout=12,
    )
    if response.status_code == 404:
        raise HTTPException(404, f"Ticker {symbol} was not found. Check the symbol.")
    response.raise_for_status()
    return response.json()["chart"]


def _prices(symbol: str, chart: dict, now: datetime) -> list[dict]:
    if not chart["result"]:
        raise HTTPException(404, f"No price history available for {symbol}.")
    result = chart["result"][0]
    meta = result["meta"]
    if meta["symbol"] != symbol or meta["dataGranularity"] != "1d":
        raise ValueError("Mismatched history")
    if (meta["currency"] != "USD" or meta["instrumentType"] not in {"EQUITY", "ETF"}
            or meta["exchangeName"] not in _US_EXCHANGES):
        raise HTTPException(422, f"{symbol} is unsupported. Use a US-listed stock or ETF priced in USD.")

    # Ticker.history can substitute raw closes when the adjustment stream is absent.
    prices = _weekday_values(yahoo_closes(result, now, adjusted=True))
    if len(prices) < 2:
        raise HTTPException(404, f"{symbol} needs at least two completed trading days of adjusted prices.")
    return prices


def backtest_history(ticker: str, cache: DiskCache, now: datetime) -> dict:
    symbol = ticker.strip().upper().replace(".", "-")
    if not _SYMBOL.fullmatch(symbol):
        raise HTTPException(400, "Enter a valid stock or ETF ticker, such as BRK.B or VOO.")
    window = latest_close_check(now).isoformat()
    saved = cache.get_json(_NAMESPACE, symbol, max_age_seconds=86400)
    if isinstance(saved, dict) and saved.get("window") == window and isinstance(saved.get("prices"), list):
        return {"symbol": symbol, "prices": saved["prices"]}
    try:
        prices = _prices(symbol, _download(symbol, now), now)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Could not load adjusted prices for {symbol} from Yahoo Finance. Try again.") from exc

    # Do not lock in an old series if Yahoo is still catching up after the bell.
    if now.weekday() >= 5 or now.hour < 16 or prices[-1]["date"] == now.date().isoformat():
        cache.put_json(_NAMESPACE, symbol, {"window": window, "prices": prices})
    return {"symbol": symbol, "prices": prices}


def parse_treasury_csv(text: str, today: date) -> list[dict]:
    return _weekday_values(read_history_csv(text, "observation_date", _YIELD_SERIES, today))


def treasury_rates(cache: DiskCache, now: datetime) -> list[dict]:
    """Return the observed annual yields in percent. The simulation aligns them to its own dates."""
    saved = cache.get_json(_RATES, _YIELD_SERIES, max_age_seconds=6 * 3600)
    if saved:
        return saved
    try:
        client = market_client.get()
        if is_serverless():
            rates = _weekday_values(daily_history(client, _YIELD_SERIES, now.date()))
        else:
            response = client.get(FRED_CSV, params={"id": _YIELD_SERIES}, timeout=5)
            rates = parse_treasury_csv(response.raise_for_status().text, now.date())
        if not rates:
            raise ValueError("Empty yield history")
    except (httpx.HTTPError, csv.Error, ValueError) as exc:
        saved = cache.get_json(_RATES, _YIELD_SERIES, max_age_seconds=7 * 86400)
        if saved:
            return saved
        raise HTTPException(502, "Three-month Treasury yields are unavailable.") from exc
    cache.put_json(_RATES, _YIELD_SERIES, rates)
    return rates


def backtest_router(cache: DiskCache) -> APIRouter:
    router = APIRouter()

    @router.get("/api/backtest/rates/treasury")
    def rates():
        return JSONResponse({"rates": treasury_rates(cache, datetime.now(EASTERN))})

    @router.get("/api/backtest/{ticker}")
    def history(ticker: str):
        return backtest_history(ticker, cache, datetime.now(EASTERN))

    return router
