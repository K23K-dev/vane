"""On-demand split-adjusted stock closes for the screener detail panel."""

from __future__ import annotations

import math
from datetime import date

from quantdesk.cache import DiskCache

_NAMESPACE = "screener-max-closes-v1"


def price_history(symbol: str, as_of: str, cache: DiskCache) -> dict:
    from yfinance import Ticker

    key = symbol + ":" + as_of
    saved = cache.get_json(_NAMESPACE, key, max_age_seconds=6 * 3600)
    if isinstance(saved, dict) and isinstance(saved.get("prices"), list) and "high_close" in saved:
        return saved

    end = date.fromisoformat(as_of)
    try:
        start = end.replace(year=end.year - 5)
    except ValueError:  # Feb 29
        start = end.replace(year=end.year - 5, day=28)

    # Yahoo's Close reflects splits. Adjusted Close also reinvests distributions.
    frame = Ticker(symbol).history(period="max", interval="1d", auto_adjust=False,
                                   actions=False, raise_errors=True, timeout=10)
    closes = {}
    for stamp, value in frame["Close"].items():
        day = stamp.date()
        if day <= end and type(value) in (int, float) and math.isfinite(value) and value > 0:
            closes[day] = float(value)

    # Keep the chart payload small without truncating the high-water mark.
    prices = [{"date": day.isoformat(), "value": round(closes[day], 4)}
              for day in sorted(closes) if day >= start]
    result = {"prices": prices, "high_close": None}
    if end in closes and len(prices) >= 2:
        peak = max(closes, key=closes.get)
        result["high_close"] = {"date": peak.isoformat(), "value": round(closes[peak], 4)}
        cache.put_json(_NAMESPACE, key, result)
    return result
