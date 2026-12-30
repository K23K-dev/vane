"""Daily, session-aligned US stock and ETF snapshots for the local screener."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime
from threading import Lock
from time import monotonic
from typing import Literal, TypeVar

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from backend.cache import DiskCache
from backend.market.indicators import SECTORS, valid_price
from backend.market.sessions import EASTERN, latest_close_check, previous_trading_day
from backend.market.venues import US_EXCHANGES
from .listings import common_stock_metrics
from backend.screener.feeds import DailyPrices, parse_chart
from backend.screener.metrics import calculate_metrics
from .details import TICKER, details_page, members, profile
from .sessions import candle

Asset = Literal["stock", "etf"]
T = TypeVar("T")
log = logging.getLogger(__name__)
_NAMESPACE = "screener-v4"  # Previous index batches rounded sub-dollar closes to cents.
_BARS = 512  # Two years of daily bars for rolling windows and EMA warmup.
_HISTORY = 127  # 126 daily returns, including a starting close.

# Sector fallbacks for reviewed companies. Exchange membership comes from the listing files.
_GROUPS = {
    "XLC": ("GOOGL", "META", "NFLX", "DIS"),
    "XLY": ("AMZN", "TSLA", "HD", "MCD", "BKNG"),
    "XLP": ("WMT", "COST", "PG", "KO"),
    "XLE": ("XOM", "CVX", "COP"),
    "XLF": ("JPM", "V", "MA", "BAC", "GS"),
    "XLV": ("LLY", "JNJ", "ABBV", "MRK", "UNH"),
    "XLI": ("CAT", "GE", "RTX", "HON"),
    "XLB": ("LIN", "FCX"),
    "XLRE": ("PLD", "AMT"),
    "XLK": ("AAPL", "MSFT", "NVDA", "AVGO", "AMD", "MU", "ORCL", "CRM"),
    "XLU": ("NEE", "SO"),
}
_STOCK_SECTORS = {symbol: SECTORS[group] for group, names in _GROUPS.items() for symbol in names}
_ETF_GROUPS = {
    "US equity": ("SPY", "VOO", "IVV", "VTI", "QQQ", "DIA", "IWM", "RSP"),
    "International": ("VXUS", "VEA", "VWO", "EFA", "EEM"),
    "Sector": tuple(SECTORS),
    "Style": ("SCHD", "VIG", "VUG", "VTV", "USMV"),
    "Covered call": ("JEPI", "JEPQ", "QYLD"),
    "Treasury": ("SGOV", "SHY", "IEF", "TLT", "TIP"),
    "Credit and aggregate": ("BND", "AGG", "LQD", "HYG", "JAAA"),
    "Commodities": ("GLD", "SLV"),
}
_ETF_CATEGORIES = {symbol: group for group, names in _ETF_GROUPS.items() for symbol in names}


def _sessions(last: date, count: int = _HISTORY) -> list[date]:
    days = [last]
    while len(days) < count:
        days.append(previous_trading_day(days[-1]))
    return days[::-1]


def _fetch(path: str, section: str, deadline: float, **params: str) -> dict:
    from backend.yahoo_client import YfData

    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    data = YfData().get_raw_json(
        f"https://query2.finance.yahoo.com/{path}", params=params, timeout=min(4, remaining),
    )
    return data[section]["result"][0]


def _fundamentals(summary: dict, symbol: str, price: float) -> tuple[float | None, float | None]:
    if not common_stock_metrics(symbol):
        return None, None
    quote = summary["price"]
    financials = summary.get("financialData", {})
    if quote["symbol"] != symbol or quote["currency"] != "USD" or financials.get("financialCurrency") != "USD":
        raise ValueError("Mismatched fundamentals")
    # Keep P/E tied to the displayed close even when the live quote is intraday.
    eps = summary.get("defaultKeyStatistics", {}).get("trailingEps")
    pe = price / eps if valid_price(eps) else None
    # YoY quarterly EPS change, distinct from earningsQuarterlyGrowth (net income).
    growth = financials.get("earningsGrowth")
    if type(growth) not in (int, float) or not math.isfinite(growth):
        growth = None
    return pe if valid_price(pe) else None, growth


def _batch(symbols: list[str], load: Callable[[str], T], deadline: float) -> dict[str, T]:
    """Return completed work within the tab's request budget, even if a provider retries."""
    if not symbols or monotonic() >= deadline:
        return {}
    pool = ThreadPoolExecutor(max_workers=5)
    try:
        tasks = {pool.submit(load, symbol): symbol for symbol in symbols}
        done, _ = wait(tasks, timeout=max(0, deadline - monotonic()))
        results = {}
        for task in done:
            symbol = tasks[task]
            try:
                results[symbol] = task.result()
            except Exception as exc:
                log.debug("Screener feed unavailable for %s (%s)", symbol, type(exc).__name__)
        return results
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _row(
    symbol: str, sector: str, prices: DailyPrices, days: list[date], benchmark: dict[date, float],
    previous: dict | None,
) -> dict:
    metrics = calculate_metrics(
        prices.dates, prices.highs, prices.lows, prices.closes, prices.opens, prices.volumes,
        [prices.adjusted.get(d) for d in prices.dates], benchmark,
    )
    row = {
        "symbol": symbol, "name": prices.name, "sector": sector, "price": prices.price,
        "history": prices.history(days), "pe": None, "eps_growth": None, "metrics": metrics,
    }
    if prices.dates:
        row["pattern"] = candle(prices.opens, prices.highs, prices.lows, prices.closes)
    if len(prices.dates) >= 2:
        row["previous"] = calculate_metrics(
            prices.dates[:-1], prices.highs[:-1], prices.lows[:-1], prices.closes[:-1], prices.opens[:-1],
            prices.volumes[:-1], [prices.adjusted.get(d) for d in prices.dates[:-1]], benchmark,
        )
    # Reuse fundamentals only if they were calculated against this same session and close.
    if previous and previous["price"] == prices.price:
        row.update(pe=previous["pe"], eps_growth=previous["eps_growth"])
    return row


def _incomplete_prices(row: dict) -> bool:
    # The longest beta and volume windows need 253 closes and 91 volumes.
    return len(row["history"]) < _HISTORY or any(
        row["metrics"].get(key) is None for key in ("S027", "S026.90", "S043.90")
    )


def _universe(asset: Asset, symbols: str | None) -> dict[str, str]:
    standard = _ETF_CATEGORIES if asset == "etf" else _STOCK_SECTORS
    if symbols is None:
        raise HTTPException(422, "Supply the tickers for this detail batch.")
    names = list(dict.fromkeys(t.strip().upper().replace(".", "-") for t in symbols.split(",")))
    if len(names) > 50 or not all(TICKER.fullmatch(s) for s in names):
        raise HTTPException(422, "Choose up to 50 U.S. tickers per batch.")
    return {s: standard.get(s, "Other") for s in names}


def snapshot(cache: DiskCache, now: datetime, refresh: bool, asset: Asset = "stock",
             symbols: str | None = None) -> dict:
    if symbols is None:
        from .neon_store import directory_snapshot
        return directory_snapshot(cache, now, refresh, asset)
    last = latest_close_check(now).date()
    universe = _universe(asset, symbols)
    key = asset + ":" + ",".join(universe)
    saved = cache.get_json(_NAMESPACE, key, max_age_seconds=7 * 86400)
    if not isinstance(saved, dict) or not isinstance(saved.get("rows"), list):
        saved = {}
    current = saved.get("as_of") == last.isoformat()
    rows = {row["symbol"]: row for row in saved["rows"]} if current else {}

    # Retry incomplete observations after five minutes, without requesting an entire
    # universe when only the stock fundamentals failed. A manual refresh retries all.
    retry = current and not refresh
    if retry and (not saved["partial"] or cache.get_json(_NAMESPACE, key, max_age_seconds=300)):
        return saved
    pending = [s for s in universe if not retry or s not in rows or _incomplete_prices(rows[s])]
    days = _sessions(last, _BARS)
    history_days = days[-_HISTORY:]
    deadline = monotonic() + 15

    def load(symbol: str) -> DailyPrices:
        result = _fetch(
            f"v8/finance/chart/{symbol}", "chart", deadline,
            range="2y", interval="1d", includeAdjustedClose="true",
        )
        instrument = "ETF" if asset == "etf" or symbol == "SPY" else "EQUITY"
        if symbols and result["meta"].get("exchangeName") not in US_EXCHANGES:
            raise ValueError("Unconfirmed listing venue")
        return parse_chart(result, symbol, instrument, days, now)

    # Price data has priority over optional stock fundamentals. A single SPY series
    # serves every beta window. For the ETF tab it doubles as a regular result row.
    charts = _batch(pending, load, deadline)
    if not charts and saved.get("rows") and (refresh or not current):
        return {**saved, "stale": True}
    if "SPY" not in pending and any(len(c.dates) >= 64 for c in charts.values()):
        charts.update(_batch(["SPY"], load, deadline))
    benchmark = charts["SPY"].adjusted if "SPY" in charts else {}
    for symbol in pending:
        if symbol in charts and not (symbol == "SPY" and asset == "stock"):
            rows[symbol] = _row(
                symbol, universe[symbol], charts[symbol], history_days, benchmark, rows.get(symbol),
            )
    if not rows:
        if symbols:
            raise HTTPException(502, "No confirmed closes. Check the ticker list and selected asset type.")
        raise HTTPException(502, "Could not load daily prices from Yahoo Finance. Try again.")

    if asset == "stock":
        symbols = [
            s for s, row in rows.items() if s in charts or (row["pe"] is None and row["eps_growth"] is None)
        ]

        def fundamentals(symbol: str) -> tuple[float | None, float | None]:
            data = profile(cache, symbol, asset, last.isoformat(), deadline, refresh)
            return _fundamentals(data, symbol, rows[symbol]["price"])

        for symbol, (pe, growth) in _batch(symbols, fundamentals, deadline).items():
            rows[symbol].update(pe=pe, eps_growth=growth)

    warnings = []
    if len(rows) != len(universe):
        warnings.append(f"No confirmed close for {len(universe) - len(rows)} of {len(universe)} symbols on {last}.")
    incomplete = sum(_incomplete_prices(row) for row in rows.values())
    if incomplete:
        warnings.append(f"Incomplete price, volume or benchmark data affects {incomplete} of {len(rows)} rows.")
    if asset == "stock" and any(r["pe"] is None and r["eps_growth"] is None for r in rows.values()):
        warnings.append("Some stocks have no earnings data.")
    payload = {
        "asset": asset, "as_of": last.isoformat(), "dates": [day.isoformat() for day in history_days],
        "universe_size": len(universe), "stale": False, "partial": bool(warnings), "warnings": warnings,
        "rows": [rows[s] for s in universe if s in rows], "details": True,
        "omitted": [s for s in universe if s not in rows],
    }
    cache.put_json(_NAMESPACE, key, payload)
    return payload


def screener_router(cache: DiskCache) -> APIRouter:
    router = APIRouter()
    locks = {"stock": Lock(), "etf": Lock(), "bond": Lock()}
    details_lock = Lock()

    @router.get("/api/screener")
    def screen(refresh: bool = False, asset: Literal["stock", "etf", "bond"] = "stock",
               symbols: str | None = Query(None, max_length=500), fund: Literal["LQD", "HYG"] | None = None):
        if fund and asset != "bond":
            raise HTTPException(422, "Choose Bonds for a corporate holdings list.")
        with locks[asset]:
            if asset == "bond":
                from .bonds import bond_snapshot
                if symbols is not None:
                    raise HTTPException(422, "Use the bond screen search.")
                if fund:
                    from .corporates import corporate_snapshot
                    from .indentures import add_terms
                    return add_terms(corporate_snapshot(cache, datetime.now(EASTERN), refresh, fund))
                from .cfi import cfi_values
                report = bond_snapshot(cache, datetime.now(EASTERN), refresh)
                rows = []
                for row in report["rows"]:
                    metrics = row["metrics"]
                    extra = cfi_values("bond", row["symbol"], metrics, report["as_of"])
                    rows.append({**row, "metrics": {**metrics, **extra}} if extra else row)
                return {**report, "rows": rows}
            return snapshot(cache, datetime.now(EASTERN), refresh, asset, symbols)

    @router.get("/api/screener/details")
    def details(as_of: date, asset: Asset = "stock", offset: int = Query(0, ge=0, le=50),
                symbols: str | None = Query(None, max_length=500), refresh: bool = False):
        key = asset + ":" + ",".join(_universe(asset, symbols))
        with details_lock:
            source = cache.get_json(_NAMESPACE, key, max_age_seconds=7 * 86400)
            if not source or source["as_of"] != as_of.isoformat():
                raise HTTPException(409, "Daily snapshot changed. Refresh the screener.")
            return details_page(cache, source, offset, refresh, datetime.now(EASTERN))

    @router.get("/api/screener/market-page")
    def market_page(background: BackgroundTasks, as_of: date, kind: Literal["history", "details"],
                    symbols: str = Query(min_length=1, max_length=200),
                    asset: Asset = "stock"):
        from .market import market_page as fetch_page
        from .market_cache import current_directory
        from .neon_store import configured, publish_page
        with details_lock:
            now = datetime.now(EASTERN)
            directory = current_directory(cache, now, as_of, asset)
            page = fetch_page(cache, now, as_of, symbols, kind, asset, directory=directory)
            if page["items"] and configured(cache):
                basis = {s: directory[s] for s in page["items"]}
                background.add_task(publish_page, cache, as_of, asset, kind, page["items"], basis)
            return page

    @router.get("/api/screener/market-cache")
    def market_cache(as_of: date, kind: Literal["history", "details"], asset: Asset = "stock",
                     fields: str | None = Query(None, min_length=1, max_length=1024), previous: bool = False):
        from .history_projection import HistoryProjection
        from .market_cache import cached_market
        projection = HistoryProjection.parse(kind, fields, previous)
        return cached_market(cache, datetime.now(EASTERN), as_of, kind, asset, projection)

    @router.get("/api/screener/universe")
    def universe(index: Literal["sp500", "nasdaq100"]):
        tickers = members(cache, index)
        if not tickers:
            raise HTTPException(502, "Index membership unavailable. Choose US stocks or enter tickers.")
        return {"symbols": tickers}

    return router
