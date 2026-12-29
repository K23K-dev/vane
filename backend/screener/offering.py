"""Reviewed offerings and issuer disclosures. See docs/screener/offerings.md."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

FIELDS = {
    "S011": ("usd", "Gross USD value of the base IPO, including secondary sales. Excludes any overallotment."),
    "S012": ("date", "Final prospectus date or issuer-reported IPO date. These can differ from the first trade.", "IPO date (prospectus or issuer)"),
    "S013": ("price", "Original USD offer price per share from a final prospectus or issuer disclosure."),
    "S014": ("number", "Registered holders from a reviewed annual report. May be approximate. Nominees can represent many owners.", "Holders of record"),
    "S015": ("percent", "Price return from the original IPO price, adjusted for splits. Excludes dividends."),
    "S920": ("date", "Measurement date for the reviewed count of holders of record.", "Holder count date"),
    "E016": ("text", "Form named in the fund sponsor’s U.S. distribution materials for tax year 2025. Individual reporting varies.", "2025 distribution tax form"),
    "E017": ("flag", "No for reviewed U.S.-established funds outside UCITS home-state scope. Does not verify authorisation.", "UCITS home-state test (proxy)"),
}

# Ticker -> (observation date, filing date, record holders).
_HOLDERS = {
    "AAPL": ("2026-10-23", "2026-11-03", 21458),
    "ABBV": ("2026-02-10", "2026-02-20", 58040),
    "AMD": ("2026-01-30", "2026-02-04", 5094),
    "AMT": ("2026-02-17", "2026-02-24", 121),
    "AMZN": ("2026-01-28", "2026-02-06", 12165),
    "AVGO": ("2026-11-27", "2026-12-16", 2323),
    "BAC": ("2026-02-24", "2026-02-25", 122167),
    "BKNG": ("2026-02-10", "2026-02-18", 99),  # Approximate
    "CAT": ("2025-12-31", "2026-02-13", 19227),
    "COP": ("2026-01-31", "2026-02-17", 46054),
    "COST": ("2026-09-29", "2026-10-07", 10703),
    "CRM": ("2026-01-31", "2026-03-02", 366),
    "CVX": ("2026-02-06", "2026-02-24", 91000),  # Approximate
    "DIS": ("2026-10-03", "2026-11-17", 674000),  # Approximate
    "FCX": ("2026-01-31", "2026-02-13", 8601),
    "GE": ("2026-01-15", "2026-01-29", 215000),  # Approximate
    "GOOGL": ("2025-12-31", "2026-02-05", 5861),  # Approximate
    "GS": ("2026-02-06", "2026-02-25", 5524),
    "HD": ("2026-03-04", "2026-03-18", 97000),  # Approximate
    "HON": ("2025-12-31", "2026-02-17", 30150),
    "JNJ": ("2026-02-04", "2026-02-11", 108358),
    "JPM": ("2026-01-31", "2026-02-13", 202288),
    "KO": ("2026-02-18", "2026-02-20", 168055),
    "LIN": ("2025-12-31", "2026-02-25", 5729),
    "LLY": ("2026-02-09", "2026-02-12", 16886),  # Approximate
    "MA": ("2026-02-06", "2026-02-11", 71),
    "META": ("2025-12-31", "2026-01-29", 2533),
    "MRK": ("2026-01-31", "2026-02-24", 80500),  # Approximate
    "MSFT": ("2026-07-23", "2026-07-29", 74199),
    "MU": ("2026-10-02", "2026-10-09", 1260),  # Approximate
    "NEE": ("2026-01-31", "2026-02-13", 12314),
    "NFLX": ("2025-12-31", "2026-01-23", 3103),  # Approximate
    "NVDA": ("2026-02-20", "2026-02-25", 1226),  # Approximate
    "ORCL": ("2026-05-31", "2026-06-22", 6219),
    "RTX": ("2025-12-31", "2026-02-06", 35327),
    "SO": ("2026-01-31", "2026-02-19", 87056),
    "TSLA": ("2026-01-23", "2026-01-29", 9797),
    "UNH": ("2026-02-20", "2026-03-02", 8734),
    "V": ("2026-10-29", "2026-11-05", 314),
    "WMT": ("2026-03-11", "2026-03-13", 185190),
}

# Original terms, without any split adjustment. None means unverified base size.
_OFFERS = {
    "AAPL": ("1980-12-12", 22, None),
    "AMZN": ("1997-05-15", 18, 3_000_000),
    "BKNG": ("1999-03-29", 16, 10_000_000),
    "COST": ("1985-12-05", 10, None),
    "CRM": ("2004-06-22", 11, 10_000_000),
    "GOOGL": ("2004-08-18", 85, 19_605_052),
    "GS": ("1999-05-03", 53, 69_000_000),
    "HD": ("1981-09-22", 12, None),
    "MA": ("2006-05-24", 39, 61_520_912),
    "META": ("2012-05-17", 38, 421_233_615),
    "MSFT": ("1986-03-13", 21, None),
    "NFLX": ("2002-05-22", 15, 5_500_000),
    "NVDA": ("1999-01-21", 12, 3_500_000),
    "ORCL": ("1986-03-12", 15, 2_100_000),
    "TSLA": ("2010-06-28", 17, 13_300_000),
    "V": ("2008-03-18", 44, 406_000_000),
    "WMT": ("1970-10-01", 16.50, 300_000),
}

# Effective from the last verified split (or first trade for unsplit shares).
_THROUGH = date(2026, 12, 28)
_SPLIT_BASIS = {
    "AAPL": ("2020-08-31", 224),
    "AMZN": ("2022-06-06", 240),
    "BKNG": ("2026-04-06", 25 / 6),
    "CRM": ("2013-04-18", 4),
    "GS": ("1999-05-04", 1),
    "HD": ("1999-12-31", 227.8125),
    "MA": ("2014-01-22", 10),
    "META": ("2012-05-18", 1),
    "MSFT": ("2003-02-18", 288),
    "NFLX": ("2025-11-17", 140),
    "NVDA": ("2024-06-10", 480),
    "ORCL": ("2000-10-13", 324),
    "TSLA": ("2022-08-25", 15),
    "V": ("2015-03-19", 4),
    "WMT": ("2024-02-26", 6144),
}

_DIV_2025 = frozenset("IVV IWM EFA EEM USMV SGOV SHY IEF TLT TIP AGG LQD HYG HEFA QYLD".split())
_US_FUNDS = frozenset((
    "AGG BND DIA EEM EFA GLD HEFA HYG IEF IVV IWM JAAA JEPI JEPQ LQD QQQ "
    "QYLD RSP SCHD SGOV SH SHY SLV SOXL SPXU SPY SQQQ TIP TLT TQQQ UPRO USMV "
    "VEA VIG VOO VTI VTV VUG VWO VXUS XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY"
).split())


def _day(timestamp: int) -> date:
    return datetime.fromtimestamp(timestamp, timezone.utc).date()


@lru_cache(maxsize=128)
def _extra_splits(symbol: str, day: date) -> float:
    """Refresh the reviewed split basis through this quote. Only cache successful checks."""
    from backend.yahoo_client import YfData

    start = datetime.combine(_THROUGH, datetime.min.time(), timezone.utc)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), timezone.utc)
    chart = YfData().get_raw_json(
        f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}",
        params={"period1": int(start.timestamp()), "period2": int(end.timestamp()),
                "interval": "1d", "events": "splits"}, timeout=2,
    )["chart"]["result"][0]
    meta = chart["meta"]
    stamps = chart["timestamp"]
    if (meta["symbol"] != symbol or meta["currency"] != "USD" or meta["instrumentType"] != "EQUITY"
            or meta["dataGranularity"] != "1d" or _day(stamps[0]) > _THROUGH or _day(stamps[-1]) < day):
        raise ValueError("Incomplete split coverage")
    factor = 1.0
    seen = set()
    for event in chart.get("events", {}).get("splits", {}).values():
        ex = _day(event["date"])
        if _THROUGH < ex <= day:
            n, d = event["numerator"], event["denominator"]
            if not (n > 0 and d > 0 and math.isfinite(n / d)) or ex in seen:
                raise ValueError("Unclear split event")
            seen.add(ex)
            factor *= n / d
    return factor


def offering_metrics(symbol: str, asset: str, price: float, as_of: str) -> dict:
    """Use the supplied USD close and session date. Leave unresolved fields absent."""
    day = date.fromisoformat(as_of)
    result = {}
    if asset == "etf":
        if symbol in _DIV_2025 and day >= date(2026, 3, 1):
            result["E016"] = "1099-DIV"
        if symbol in _US_FUNDS:
            result["E017"] = 0
        return result
    if asset != "stock":
        return result

    if symbol in _HOLDERS:
        measured, filed, count = _HOLDERS[symbol]
        if filed <= as_of:
            result.update(S014=count, S920=measured)
    if symbol not in _OFFERS:
        return result
    offered, original, shares = _OFFERS[symbol]
    if offered > as_of:
        return result
    result.update(S012=offered, S013=original)
    if shares is not None:
        result["S011"] = shares * original
    if symbol in _SPLIT_BASIS and price and price > 0 and math.isfinite(price):
        effective, factor = _SPLIT_BASIS[symbol]
        if effective <= as_of:
            if day > _THROUGH:
                try:
                    factor *= _extra_splits(symbol, day)
                except Exception:
                    return result
            change = (price * factor / original - 1) * 100
            if math.isfinite(change):
                result["S015"] = change
    return result
