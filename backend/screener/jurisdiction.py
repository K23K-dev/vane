"""Reviewed starter classes for S004 and the S016 U.S. listing proxy.

No runtime SEC calls. See docs/screener/registration.md for evidence and refresh
steps. Unknown symbols and jurisdictions must stay missing.
"""
from __future__ import annotations

REVIEWED_ON = "2026-12-29"

# Ticker -> (SEC CIK, incorporation code, verified single U.S. listing venue).
# The venue is recorded only when both SEC and Nasdaq Trader agree on a unique
# non-test, non-ETF listing for that exact share class. Otherwise use None.
REVIEWED: dict[str, tuple[str, str, str | None]] = {
    "AAPL": ("0000320193", "CA", "Nasdaq"),
    "ABBV": ("0001551152", "DE", "NYSE"),
    "AMD": ("0000002488", "DE", "Nasdaq"),
    "AMT": ("0001053507", "DE", "NYSE"),
    "AMZN": ("0001018724", "DE", "Nasdaq"),
    "AVGO": ("0001730168", "DE", "Nasdaq"),  # 10-K cover, 2026-12-16
    "BAC": ("0000070858", "DE", "NYSE"),
    "BKNG": ("0001075531", "DE", "Nasdaq"),
    "CAT": ("0000018230", "DE", "NYSE"),
    "COP": ("0001163165", "DE", "NYSE"),
    "COST": ("0000909832", "WA", "Nasdaq"),
    "CRM": ("0001108524", "DE", "NYSE"),
    "CVX": ("0000093410", "DE", "NYSE"),
    "DIS": ("0001744489", "DE", "NYSE"),
    "FCX": ("0000831259", "DE", "NYSE"),
    "GE": ("0000040545", "NY", "NYSE"),
    "GOOGL": ("0001652044", "DE", "Nasdaq"),
    "GS": ("0000886982", "DE", "NYSE"),
    "HD": ("0000354950", "DE", "NYSE"),
    "HON": ("0000773840", "DE", "Nasdaq"),
    "JNJ": ("0000200406", "NJ", "NYSE"),
    "JPM": ("0000019617", "DE", "NYSE"),
    "KO": ("0000021344", "DE", "NYSE"),
    "LIN": ("0001707925", "L2", "Nasdaq"),
    "LLY": ("0000059478", "IN", "NYSE"),
    "MA": ("0001141391", "DE", "NYSE"),
    "MCD": ("0000063908", "DE", "NYSE"),
    "META": ("0001326801", "DE", "Nasdaq"),
    "MRK": ("0000310158", "NJ", "NYSE"),
    "MSFT": ("0000789019", "WA", "Nasdaq"),
    "MU": ("0000723125", "DE", "Nasdaq"),
    "NEE": ("0000753308", "FL", "NYSE"),
    "NFLX": ("0001065280", "DE", "Nasdaq"),
    "NVDA": ("0001045810", "DE", "Nasdaq"),
    "ORCL": ("0001341439", "DE", "NYSE"),  # 10-Q cover, 2026-12-15
    "PG": ("0000080424", "OH", "NYSE"),
    "PLD": ("0001045609", "MD", "NYSE"),
    "RTX": ("0000101829", "DE", "NYSE"),
    "SO": ("0000092122", "DE", "NYSE"),
    "TSLA": ("0001318605", "TX", "Nasdaq"),
    "UNH": ("0000731766", "DE", "NYSE"),
    "V": ("0001403161", "DE", "NYSE"),
    "WMT": ("0000104169", "DE", "Nasdaq"),
    "XOM": ("0002115436", "TX", "NYSE"),
}

_COUNTRY = {
    **dict.fromkeys(("CA", "DE", "FL", "IN", "MD", "NJ", "NY", "OH", "TX", "WA"), "United States"),
    "L2": "Ireland",
}
COUNTRIES: dict[str, str] = {
    symbol: _COUNTRY[code] for symbol, (_, code, _) in REVIEWED.items() if code in _COUNTRY
}
VENUES: dict[str, str] = {
    symbol: venue for symbol, (_, _, venue) in REVIEWED.items() if venue in {"NYSE", "Nasdaq"}
}
SINGLE_VENUE: dict[str, bool] = dict.fromkeys(VENUES, True)
