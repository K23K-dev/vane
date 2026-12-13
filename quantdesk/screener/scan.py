"""Assemble the local screener once per session. Filtering never calls the providers."""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from statistics import median
from typing import Callable

from quantdesk.cache import DiskCache
from quantdesk.screener.archive import filings_for_screen
from quantdesk.screener.durability import durability
from quantdesk.screener.fundamentals import fundamentals
from quantdesk.screener.quotes import constituents, quotes
from quantdesk.screener.scores import add_valuation, measures, operating_company
from quantdesk.screener.valuation_prices import valuation_prices

SNAPSHOT = "us-screen-v3"
log = logging.getLogger(__name__)


def _change(value: float | None, base: float | None) -> float | None:
    if value is None or not base or base < 0:
        return None
    return (value / base - 1) * 100


def _consecutive(rows: list[dict], n: int) -> bool:
    days = [date.fromisoformat(row["end"]) for row in rows[-n:]]
    return len(days) == n and all(330 <= (b - a).days <= 400 for a, b in zip(days, days[1:]))


def metrics(quote: dict, financials: dict) -> dict:
    as_of = quote["as_of"]
    years = [y for y in financials.get("annual", []) if y["end"] <= as_of][-4:]
    latest = years[-1] if years else {}
    # Keep annual data distinct from TTM valuation. Reject stale reporting periods.
    if years and (date.fromisoformat(as_of) - date.fromisoformat(latest["end"])).days > 550:
        latest, years = {}, []
    revenue, equity = latest.get("revenue"), latest.get("equity")
    income, debt, fcf = latest.get("net_income"), latest.get("debt"), latest.get("fcf")
    cap, pe = quote["market_cap"], quote["pe"]
    margin = income / revenue * 100 if income is not None and revenue and revenue > 0 else None
    leverage = debt / equity if debt is not None and debt >= 0 and equity and equity > 0 else None
    roe = growth = profitable = None
    if _consecutive(years, 2) and income is not None:
        previous = years[-2]["equity"]
        if previous and previous > 0 and equity and equity > 0:
            roe = income / ((equity + previous) / 2) * 100
    if _consecutive(years, 4):
        first = years[0]["revenue"]
        if first and first > 0 and revenue and revenue > 0:
            growth = ((revenue / first) ** (1 / 3) - 1) * 100
        if all(y["net_income"] is not None for y in years):
            profitable = sum(y["net_income"] > 0 for y in years)

    readings = [{"date": p["end"], "value": p["pe"]} for p in financials.get("pe_history", [])
                if p["end"] < as_of and p["pe"] > 0][-4:]
    rank = None
    if pe and len(readings) >= 3:
        rank = 100 * sum(p["value"] < pe for p in readings) / len(readings)
    window = years
    while window and not _consecutive(window, len(window)):
        window = window[1:]
    return {
        **measures(quote, window),
        "vs_200d": _change(quote["price"], quote.get("avg_200d")),
        "annual": [{k: y[k] for k in ("year", "end", "revenue", "net_income", "fcf")} for y in years],
        "roe": roe, "growth": growth, "margin": margin, "debt_equity": leverage,
        "profitable_years": profitable,
        "fcf_yield": fcf / cap * 100 if fcf is not None and cap and cap > 0 else None,
        "drawdown": _change(quote["price"], quote["high_52w"]),
        "valuations": readings, "pe_count": len(readings), "pe_rank": rank,
    }


def add_peers(stocks: list[dict]) -> None:
    # Multiple share classes of a company should not vote twice in the median.
    for key, peer_key, group_key in (("pe", "peer_pe", "peer_group"), ("ev_ebitda", "peer_ev_ebitda", "ev_group")):
        groups = defaultdict(dict)
        for s in stocks:
            if s.get(key) and (key == "pe" or operating_company(s)):
                for field in ("industry", "sector"):
                    groups[field, s[field]].setdefault(s["cik"] or s["symbol"], s[key])
        for s in stocks:
            s[peer_key] = s[group_key] = None
            issuer = s["cik"] or s["symbol"]
            fields = ("industry",) if s["sector"] == "Financials" and operating_company(s) else ("industry", "sector")
            for field in fields:
                peers = [v for other, v in groups[field, s[field]].items() if other != issuer]
                if len(peers) >= 4:
                    s[peer_key], s[group_key] = median(peers), s[field]
                    break
    for s in stocks:
        s.pop("cik")
        add_valuation(s)


def build_snapshot(root: Path, progress: Callable[[int, int], None] | None = None) -> dict:
    members = constituents(root)
    total = len(members)
    if progress:
        progress(0, total)
    data = quotes([m["symbol"] for m in members])
    dates = Counter(q["as_of"] for q in data.values())
    if not dates or dates.most_common(1)[0][1] < total * 0.90:
        raise ValueError("Incomplete stock quotes")
    as_of = dates.most_common(1)[0][0]
    filings = filings_for_screen(root, {m["cik"] for m in members if m.get("cik") and operating_company(m)}, as_of)
    stocks = []
    for i, member in enumerate(members):
        symbol = member["symbol"]
        quote = data.get(symbol)
        if quote and quote["as_of"] == as_of:
            try:
                financials = fundamentals(symbol, root)
            except Exception as error:
                log.debug("No financials for %s (%s)", symbol, type(error).__name__)
                financials = {}
            stock = {**member, **quote, **metrics(quote, financials)}
            if operating_company(stock):
                reports = filings.get(member["cik"], {})
                prices = valuation_prices(symbol, root) if reports.get("annual") else {}
                stock["durability"] = durability(stock, reports, financials, prices)
            stocks.append(stock)
        if progress:
            progress(i + 1, total)
    if sum(bool(s["annual"]) for s in stocks) < total * 0.8:
        raise ValueError("Incomplete annual statements")
    add_peers(stocks)
    result = {"stocks": stocks, "as_of": as_of, "total": total}
    if not filings:
        result["coverage_warning"] = "Long-term statements unavailable. Deep Value, Custom and Watchlist are still available."
    DiskCache(root).put_json("screener", SNAPSHOT, result)
    return result
