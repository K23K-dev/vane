"""Positive SPUS portfolio observations and reviewed FY guidance. See supplement.md."""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime
from functools import lru_cache
from threading import Lock
from time import monotonic

FIELDS = {
    "S019": ("flag", "Positive holdings only in the sponsor's dated SPUS portfolio. No certification. Absence is unknown.", "Held by SPUS (proxy)"),
    "S170": ("ratio", "USD close divided by the issuer's adjusted EPS guidance midpoint for the indicated fiscal year. Definitions vary across issuers.", "P/E at issuer FY adjusted guidance (proxy)"),
    "S921": ("date", "Date of the sponsor's SPUS holdings file.", "SPUS holdings date"),
    "S922": ("price", "Arithmetic midpoint of an issuer's full-year non-GAAP EPS range, in USD.", "Issuer adjusted EPS midpoint"),
    "S923": ("date", "End of the full year covered by issuer EPS guidance.", "Guidance FY end"),
    "S924": ("date", "SEC filing date of the reviewed earnings release. Later guidance may supersede this range.", "Guidance filed"),
}

# SEC 8-K filing, FY end, low and high in USD per share.
_GUIDANCE = {
    "ABBV": ("2026-10-30", "2026-12-31", 13.95, 13.99),
    "CRM": ("2026-12-02", "2027-01-31", 17.31, 17.33),
    "GE": ("2026-10-20", "2026-12-31", 8.00, 8.10),
    "HON": ("2026-10-22", "2026-12-31", 8.40, 8.45),
    "JNJ": ("2026-10-13", "2026-12-31", 11.05, 11.15),
    "LIN": ("2026-10-29", "2026-12-31", 17.82, 17.92),
    "LLY": ("2026-10-29", "2026-12-31", 35.00, 36.00),
    "MRK": ("2026-10-29", "2026-12-31", 2.77, 2.82),
    "NEE": ("2026-10-21", "2026-12-31", 3.92, 4.02),
    "PG": ("2026-10-22", "2027-06-30", 6.89, 7.11),
    "RTX": ("2026-10-20", "2026-12-31", 7.65, 7.75),
    "WMT": ("2026-11-19", "2027-01-31", 2.84, 2.89),
}

_URL = "https://www.sp-funds.com/wp-content/uploads/data/TidalFG_Holdings_SPUS.csv"
_REVIEWED = "2026-12-28"
_REVIEWED_NAMES = frozenset(
    "AAPL ABBV AMD AVGO BKNG COP CRM FCX GOOGL HD JNJ LIN LLY MRK MSFT MU NVDA ORCL PG TSLA XOM".split()
)
_LOCK = Lock()


def _positive_holdings(raw: bytes, as_of: str) -> frozenset[str]:
    expected = date.fromisoformat(as_of).strftime("%m/%d/%Y")
    names = set()
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        if row["Account"] != "SPUS" or row["Date"] != expected:
            return frozenset()
        ticker = row["StockTicker"].strip()
        if not re.fullmatch(r"[A-Z]{1,5}", ticker):
            continue
        amounts = (float(row["Shares"]), float(row["MarketValue"]))
        if all(math.isfinite(v) and v > 0 for v in amounts):
            names.add(ticker)
    return frozenset(names)


@lru_cache(maxsize=3)
def _portfolio(as_of: str, cache_window: int) -> frozenset[str]:
    from backend.feed_http import market_client

    try:
        with market_client.get().stream("GET", _URL, timeout=2) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_bytes(chunk_size=32768):
                data.extend(block)
                if len(data) > 512_000:
                    return frozenset()
        return _positive_holdings(bytes(data), as_of)
    except Exception:
        return frozenset()


def supplement_metrics(symbol: str, price: float, as_of: str) -> dict:
    values = {}
    if as_of >= _REVIEWED:
        # Serialize the first fetch to avoid a request per worker on a cold cache.
        with _LOCK:
            positions = _portfolio(as_of, int(monotonic() // 3600))
        if not positions and as_of == _REVIEWED:
            positions = _REVIEWED_NAMES
        if symbol in positions:
            values.update(S019=1, S921=as_of)
    if symbol in _GUIDANCE:
        filed, end, low, high = _GUIDANCE[symbol]
        if filed <= as_of <= end:
            midpoint = round((low + high) / 2, 3)
            values.update(S922=midpoint, S923=end, S924=filed)
            if price and price > 0 and math.isfinite(price):
                values["S170"] = price / midpoint
    return values
