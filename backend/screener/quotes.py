"""Index constituents and regular-session quotes for the local stock screener."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from pathlib import Path

import httpx
from bs4 import BeautifulSoup, SoupStrainer

from backend import USER_AGENT
from backend.cache import DiskCache
from backend.calendars.earnings import NASDAQ100, SP500, _eastern_stamp, _fetch_quotes, _number, listing_exchange
from backend.calendars.economic import EASTERN
from backend.feed_http import market_client

CBOE_DIRECTORY = "https://www.cboe.com/us/options/symboldir/equity_index_options/?download=csv"


def _members(html: bytes, index: str) -> dict[str, dict]:
    table = BeautifulSoup(html, "html.parser", parse_only=SoupStrainer("table", id="constituents"))
    header = table.find("tr")
    if not header:
        raise ValueError("Missing index table")
    columns = [cell.get_text(" ", strip=True) for cell in header.find_all("th")]
    sp = index == "sp500"
    ticker, name, sector, industry = (("Symbol", "Security", "GICS Sector", "GICS Sub-Industry") if sp
                                      else ("Ticker", "Company", "ICB Industry", "ICB Subsector"))
    members = {}
    for tr in table.find_all("tr")[1:]:
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td")]
        # Strip the footnotes appended to the industry headings on the Nasdaq table.
        row = {key.partition("[")[0].strip(): value for key, value in zip(columns, cells)}
        symbol = row.get(ticker, "").replace(".", "-")
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,15}", symbol) or not all(row.get(k) for k in (name, sector, industry)):
            raise ValueError("Invalid index constituent")
        # Use GICS headings for overlapping names, and group equivalent ICB headings.
        group = {"Technology": "Information Technology", "Telecommunications": "Communication Services",
                 "Basic Materials": "Materials"}.get(row[sector], row[sector])
        cik = row.get("CIK", "")
        members[symbol] = {
            "symbol": symbol, "name": row[name], "sector": group, "industry": row[industry],
            "cik": int(cik) if cik.isdigit() else None, "sp500": sp, "nasdaq100": not sp,
        }
    return members


def _index(cache: DiskCache, index: str, url: str, size: int) -> dict[str, dict]:
    key = index + "-members-v1"
    saved = cache.get_json("screener", key, max_age_seconds=24 * 3600)
    if saved:
        return saved
    try:
        response = market_client.get().get(url, headers={"User-Agent": f"{USER_AGENT} (https://github.com/K23K-dev/vane)"})
        response.raise_for_status()
        members = _members(response.content, index)
        if not size <= len(members) <= size + 10:
            raise ValueError(f"Incomplete {index} membership")
    except (ValueError, httpx.HTTPError):
        saved = cache.get_json("screener", key, max_age_seconds=7 * 24 * 3600)
        if saved:
            return saved
        raise
    cache.put_json("screener", key, members)
    return members


def constituents(cache_dir: Path) -> list[dict]:
    """Return one record per ticker, preserving share classes and both index flags."""
    cache = DiskCache(cache_dir)
    members = _index(cache, "sp500", SP500, 500)
    nasdaq = _index(cache, "nasdaq100", NASDAQ100, 100)
    for symbol, row in nasdaq.items():
        members.setdefault(symbol, row)["nasdaq100"] = True
    return list(members.values())


def _option_symbols() -> set[str]:
    # Prior business day's Cboe listings. Absence doesn't rule out other venues.
    try:
        response = market_client.get().get(CBOE_DIRECTORY)
        response.raise_for_status()
        rows = csv.DictReader(io.StringIO(response.text), skipinitialspace=True)
        return {row["Stock Symbol"].strip().replace(".", "-") for row in rows if row.get("Stock Symbol")}
    except (httpx.HTTPError, csv.Error):
        return set()


def _positive(value: object) -> float | None:
    number = _number(value)
    return number if number is not None and number > 0 else None


def quotes(symbols: list[str]) -> dict[str, dict]:
    """Batch US quotes with regular-session prices and unambiguous upcoming report dates."""
    if not symbols:
        return {}
    raw, _ = _fetch_quotes(symbols)
    listed = _option_symbols() if raw else set()
    today = datetime.now(EASTERN).date()
    result = {}
    for symbol, row in raw.items():
        if row.get("quoteType") != "EQUITY" or row.get("market") != "us_market" or row.get("currency") != "USD":
            continue
        stamp = _eastern_stamp(row.get("regularMarketTime"))
        price = _positive(row.get("regularMarketPrice"))
        if not stamp or stamp.date() > today or price is None:
            continue
        high = _positive(row.get("fiftyTwoWeekHigh"))
        first = _eastern_stamp(row.get("earningsTimestampStart"))
        last = _eastern_stamp(row.get("earningsTimestampEnd"))
        earnings = None
        if first and last and today <= first.date() == last.date():
            earnings = first.date().isoformat()
        result[symbol] = {
            "price": price, "as_of": stamp.date().isoformat(), "exchange": listing_exchange(row),
            "market_cap": _positive(row.get("marketCap")),
            "pe": _positive(row.get("trailingPE")), "eps": _number(row.get("epsTrailingTwelveMonths")),
            "high_52w": high if high is not None and high >= price else None,
            "avg_200d": _positive(row.get("twoHundredDayAverage")), "earnings": earnings,
            "options": True if symbol in listed else None,
        }
    return result
