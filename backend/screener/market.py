"""The exchange directory determines membership. Missing quotes never remove a listing."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from threading import Event
from time import monotonic

from fastapi import HTTPException

from backend.cache import DiskCache
from backend.market.sessions import latest_close_check
from .cfi import cfi_values
from .details import members
from .jurisdiction import COUNTRIES, SINGLE_VENUE, VENUES
from .market_cache import (HISTORY, benchmark_close, bind_benchmark, complete_details,
                           current_directory, history_key, save_patches)
from .offering import offering_metrics
from .supplement import supplement_metrics

REFERENCE_KEYS = {"S002", "S004", "S005", "S009", "S011", "S012", "S013", "S014", "S015", "S016",
                  "S019", "S170", "S920", "S921", "S922", "S923", "S924"}


def _constituents(cache, key):
    try:
        return set(members(cache, key))
    except Exception:
        return set()


def bind_directory(cache, asset, as_of, rows):
    directory = {
        r["symbol"]: [r["exchange"], r["price"], r["sector"], r["previous"].get("S038")]
        for r in rows
    }
    cache.put_json("screener-directory-v1", f"{asset}:{as_of}", directory)
    if asset == "etf" and "SPY" in directory:
        bind_benchmark(cache, as_of, directory["SPY"][1])
    return directory


def market_snapshot(cache: DiskCache, now: datetime, refresh: bool, asset: str) -> dict:
    from .api import _sessions, _STOCK_SECTORS, _ETF_CATEGORIES
    from .listings import get_listings
    from .market_quotes import BULK_KEYS, get_quotes

    etf = asset == "etf"
    bulk = REFERENCE_KEYS | set(BULK_KEYS)
    loader = get_listings
    if etf:
        from .listings import get_etf_listings
        from .market_quotes import ETF_BULK_KEYS
        from .etf_directory import KEYS, etf_reference
        bulk = set(ETF_BULK_KEYS) | KEYS
        loader = get_etf_listings
    try:
        directory = loader(cache, now, refresh)
    except Exception as exc:
        raise HTTPException(502, "Exchange listings unavailable. Refresh to retry.") from exc
    listings = directory["rows"]
    names = [item["symbol"] for item in listings]
    venues = {item["exchange"] for item in listings}
    if len(names) != len(set(names)) or not names or (not etf and venues != {"NYSE", "NASDAQ"}):
        raise HTTPException(502, "The exchange directory is incomplete. Refresh to retry.")

    warnings = list(directory["warnings"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        sp = None if etf else pool.submit(_constituents, cache, "sp500")
        ndx = None if etf else pool.submit(_constituents, cache, "nasdaq100")
        try:
            batch = get_quotes(cache, now, refresh, symbols=names, asset=asset)
        except Exception:
            batch = {"quotes": {}, "warnings": ["Market prices unavailable. Refresh to retry."]}
        indexes = {"S&P 500": sp.result(), "Nasdaq-100": ndx.result()} if sp and ndx else {}
    warnings.extend(batch.get("warnings", []))
    last = latest_close_check(now).date()
    as_of = batch.get("as_of") or last.isoformat()
    days = _sessions(date.fromisoformat(as_of))
    quotes = batch["quotes"]
    rows = []
    priced = 0
    for item in listings:
        symbol, venue = item["symbol"], item["exchange"]
        quote = quotes.get(symbol) or {}
        if quote.get("exchange", venue) != venue:
            quote = {}
        price = quote.get("price")
        priced += price is not None
        if etf:
            metrics = {**quote.get("metrics", {}), **etf_reference(symbol, venue, price, as_of)}
            sector = metrics.get("E003") or _ETF_CATEGORIES.get(symbol) or metrics.get("E001")
        else:
            metrics = {**quote.get("metrics", {}), "S005": venue}
            sector = quote.get("sector") or metrics.get("S018") or _STOCK_SECTORS.get(symbol)
            if sector:
                metrics["S018"] = sector
            if VENUES.get(symbol, "").upper() == venue:
                metrics.update(S004=COUNTRIES[symbol], S016=int(SINGLE_VENUE[symbol]))
            if all(indexes.values()):
                metrics["S009"] = " / ".join(k for k, symbols in indexes.items() if symbol in symbols) or "Neither"
            metrics.update(cfi_values("stock", symbol, metrics, as_of))
            metrics.update(supplement_metrics(symbol, price, as_of))
            metrics.update(offering_metrics(symbol, "stock", price, as_of))
        rows.append({**item, "logo": quote.get("logo"), "price": price, "pe": quote.get("pe"), "eps_growth": quote.get("eps_growth"),
                     "history": [], "metrics": metrics, "previous": quote.get("previous", {}),
                     "sector": sector or "Other"})
    # Bind subsequent chart/detail batches to the original listing, sector and session.
    if as_of == last.isoformat():
        bind_directory(cache, asset, as_of, rows)
    return {
        "asset": asset, "as_of": as_of, "dates": [d.isoformat() for d in days],
        "universe_size": len(rows), "rows": rows, "warnings": warnings, "omitted": [],
        "partial": bool(warnings) or priced < len(rows), "details": False,
        "stale": bool(directory["stale"] or batch.get("stale") or as_of != last.isoformat()),
        "directory": {"as_of": directory["as_of"], "exchanges": dict(Counter(r["exchange"] for r in rows)),
                      "priced": priced, "retrieved": batch.get("retrieved"),
                      "intraday": False, "indexed": True, "bulk": sorted(bulk)},
    }


def add_growth(cache, stamp, directory, items):
    from .api import _fundamentals
    from .details import SUMMARY

    for symbol, item in items.items():
        profile = cache.get_json(SUMMARY, f"stock:{stamp}:{symbol}", max_age_seconds=86400)
        if profile:
            try:
                _, item["eps_growth"] = _fundamentals(profile, symbol, directory[symbol][1])
            except (KeyError, ValueError, TypeError):
                continue


def _missing_history(chart, benchmark, history_days):
    """Only flag missing inputs for windows the listing itself can cover."""
    missing = []
    if history_days[-1] not in chart.adjusted or any(
        day not in chart.adjusted for day in chart.dates[-len(history_days):]
    ):
        missing.append("history")
    for dates, suffix in ((chart.dates, ""), (chart.dates[:-1], ":prior")):
        for n, key in ((252, "S027"), (126, "S027.126"), (63, "S027.63")):
            if len(dates) > n and any(d not in benchmark or d not in chart.adjusted for d in dates[-n-1:]):
                missing.append(key + suffix)
    return missing


def market_page(cache: DiskCache, now: datetime, as_of: date, symbols: str, kind: str, asset: str,
                *, directory=None) -> dict:
    """Calculate a bounded set of advanced fields for previously listed securities."""
    from .api import _BARS, _HISTORY, _batch, _row, _sessions
    from .details import PAGE, details_page
    from .rolling import daily_chart, throttled

    tickers = symbols.split(",")
    if len(set(tickers)) != len(tickers) or len(tickers) > PAGE or not all(tickers):
        raise HTTPException(422, f"Choose 1 to {PAGE} different listings.")
    stamp = as_of.isoformat()
    if directory is None:
        directory = current_directory(cache, now, as_of, asset)
    if any(t not in directory for t in tickers):
        raise HTTPException(422, "Unknown exchange listing.")
    if kind == "details":
        cached = complete_details(cache, now, as_of, asset, directory, tickers)
        rows = []
        for symbol in tickers:
            venue, price, sector, prior = directory[symbol]
            if price is not None and symbol not in cached:
                rows.append({"symbol": symbol, "price": price, "sector": sector, "exchange": venue,
                             "previous": {"S038": prior}, "metrics": {"S038": price}})
        if not rows:
            return {"asset": asset, "as_of": stamp, "items": cached, "next": None}
        source = {"asset": asset, "as_of": stamp, "rows": rows}
        result = details_page(cache, source, 0, False, now)
        if asset == "stock":
            add_growth(cache, stamp, directory, result["items"])
        save_patches(cache, asset, stamp, kind, directory, result["items"])
        result["items"].update(cached)
        return result

    listing = directory.get("SPY") if asset == "etf" else None
    if listing:
        bind_benchmark(cache, stamp, listing[1])
    spy_close = benchmark_close(cache, stamp)

    def key(symbol):
        return history_key(asset, stamp, symbol, directory[symbol], spy_close)

    items = {s: cache.get_json(HISTORY, key(s), max_age_seconds=86400) for s in tickers}
    pending = [s for s in tickers if not items[s]]
    limited = Event()
    if pending:
        days = _sessions(as_of, _BARS)
        deadline = monotonic() + 16

        # Both the current and previous 252-session betas need aligned SPY
        # prices. A short or gappy benchmark should be retried on the next page.
        required = [day.isoformat() for day in days[-254:]]
        spy = None
        raw = cache.get_json(HISTORY, f"{stamp}:SPY:{spy_close}", max_age_seconds=86400)
        if not raw or not all(day in raw for day in required):
            try:
                venue = listing[0] if listing else "NYSE Arca"
                spy = daily_chart(cache, "etf", "SPY", venue, spy_close, days, now, deadline)
                if spy_close is None:
                    spy_close = float(spy.closes[-1] if spy.closes else spy.price)
                    bind_benchmark(cache, stamp, spy_close)
                raw = {d.isoformat(): p for d, p in spy.adjusted.items()}
            except Exception as exc:
                if throttled(exc):
                    limited.set()
                raw = {}
            if all(day in raw for day in required):
                cache.put_json(HISTORY, f"{stamp}:SPY:{spy_close}", raw)
        benchmark = {date.fromisoformat(k): v for k, v in raw.items()}

        def load(symbol: str) -> dict:
            if limited.is_set():
                raise RuntimeError("Daily history rate limit")
            venue, price, sector, _ = directory[symbol]
            try:
                chart = spy if symbol == "SPY" and asset == "etf" else None
                if chart is None:
                    chart = daily_chart(cache, asset, symbol, venue, price, days, now, deadline)
            except Exception as exc:
                if throttled(exc):
                    limited.set()
                raise
            history_days = days[-_HISTORY:]
            row = _row(symbol, sector, chart, history_days, benchmark, None)
            metrics = row["metrics"]
            if row.get("pattern"):
                metrics["S075"] = row["pattern"]
            entry = {"history": row["history"], "metrics": metrics, "previous": row.get("previous", {}),
                     "benchmark": spy_close}
            missing = _missing_history(chart, benchmark, history_days)
            if missing:
                entry["missing"] = missing
            elif spy_close is not None:
                cache.put_json(HISTORY, key(symbol), entry)
            return entry

        # A benchmark gap does not invalidate moving averages or returns.
        if not limited.is_set():
            items.update(_batch(pending, load, deadline))
    items = {s: v for s, v in items.items() if v}
    save_patches(cache, asset, stamp, kind, directory, items)
    page = {"asset": asset, "as_of": stamp, "items": items}
    if limited.is_set():
        page["throttled"] = True
    return page
