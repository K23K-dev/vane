"""Offline ETF context for validated U.S. listings. See docs/screener/etf-directory.md."""
from __future__ import annotations

from datetime import date
from math import isfinite

from .cfi import cfi_values
from .fund_mandates import _FAMILIES, mandate
from .offering import _US_FUNDS, offering_metrics

KEYS = frozenset("""
    E001 E002 E004 E006 E007 E008 E010 E011 E012 E013 E014 E015 E016 E017
    E098 E100 E101 E102 E103 E105 E106
""".split())
_US_VENUES = frozenset({"NASDAQ", "NYSE", "NYSE Arca", "Cboe BZX", "NYSE American", "IEX", "NYSE Texas", "TXSE"})

# The reviewed family cannot be rechecked from a quote alone. Pin these specific
# share classes to venues and fund names checked in Nasdaq Trader on 2026-12-29.
_REVIEWED = {
    "NASDAQ": "BND IEF JEPQ QQQ QYLD SHY SQQQ TLT TQQQ VXUS",
    "NYSE Arca": (
        "AGG DIA EEM EFA GLD HYG IVV IWM JAAA JEPI LQD RSP SCHD SH SLV SOXL SPXU SPY TIP UPRO "
        "VEA VIG VOO VTI VTV VUG VWO XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY"
    ),
    "Cboe BZX": "HEFA USMV",
    "NYSE": "SGOV",
}
_FAMILY = {symbol: family for family, symbols in _FAMILIES.items() for symbol in symbols.split()}
_MANDATES = {
    (symbol, venue): {key: value for key, value in mandate(symbol, _FAMILY[symbol]).items() if value is not None}
    for venue, symbols in _REVIEWED.items() for symbol in symbols.split() if symbol in _FAMILY
}
# Only the reviewed CFI mappings use the provider's venue spelling and Nasdaq tier.
_CFI_VENUE = {"NYSE Arca": "NYSEArca", "NASDAQ": "NasdaqGM"}


def etf_reference(symbol: str, exchange: str, price: float | None, as_of: str | date) -> dict:
    """Return fresh scalar fields without requesting profiles, histories or filings."""
    if not symbol or exchange not in _US_VENUES:
        return {}
    result = {"E007": exchange, "E013": 1}
    # The bulk quote adapter validates USD and venue. A bare exchange listing
    # establishes neither currency nor domicile for an unreviewed security.
    if type(price) in (int, float) and price > 0 and isfinite(price):
        result["E015"] = "USD"
    reviewed = _MANDATES.get((symbol, exchange))
    if not reviewed:
        return result
    result.update(reviewed)
    result["E015"] = "USD"
    if symbol in _US_FUNDS:
        result["E006"] = "United States"
    try:
        stamp = as_of.isoformat() if isinstance(as_of, date) else as_of
        if date.fromisoformat(stamp).isoformat() != stamp:
            return result
    except (ValueError, TypeError):
        return result
    result.update(offering_metrics(symbol, "etf", price, stamp))
    if exchange in _CFI_VENUE:
        basis = {"E007": _CFI_VENUE[exchange], "E015": "USD"}
        result.update(cfi_values("etf", symbol, basis, stamp))
    return result
