"""Split-adjusted daily closes and corresponding corporate actions for valuation history."""

from __future__ import annotations

import logging
import math
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

from yfinance.exceptions import YFRateLimitError

from backend.cache import DiskCache
from backend.market.indicators import EASTERN, _yahoo_closes
from backend.screener import yahoo

log = logging.getLogger(__name__)
_NAMESPACE = "screener-valuation-prices-v1"
_ENDPOINT = "https://query2.finance.yahoo.com/v8/finance/chart/"
_gate = Lock()
_outage_until = 0.0
_failures = 0


def _download(symbol: str, now: datetime) -> dict:
    global _outage_until, _failures
    with _gate:
        if time.monotonic() < _outage_until:
            raise RuntimeError("Valuation feed is cooling down")
    try:
        payload = yahoo.get_json(_ENDPOINT + symbol, params={
            "period1": int((now - timedelta(days=13 * 366)).timestamp()),
            "period2": int(now.timestamp()), "interval": "1d", "events": "splits",
            "includeAdjustedClose": "false",
        }, timeout=10)
    except YFRateLimitError:
        raise
    except Exception:
        # Only the chart endpoint pauses after repeated download failures.
        with _gate:
            _failures += 1
            if _failures >= 3:
                _outage_until = time.monotonic() + 60
        raise
    with _gate:
        _failures = 0
    return payload


def _parse(symbol: str, payload: dict, now: datetime) -> dict:
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    if (meta["symbol"] != symbol or meta["dataGranularity"] != "1d"
            or meta["currency"] != "USD" or meta["instrumentType"] != "EQUITY"):
        raise ValueError("Wrong valuation series")
    # Quote close already reflects splits. Adjclose would also reinvest dividends.
    closes = {day.isoformat(): price for day, price in _yahoo_closes(payload, now)
              if day.weekday() < 5}
    if len(closes) < 2:
        raise ValueError("Insufficient valuation history")

    splits = {}
    for event in result.get("events", {}).get("splits", {}).values():
        day = datetime.fromtimestamp(event["date"], EASTERN).date()
        if day > now.astimezone(EASTERN).date():
            continue
        a, b = event["numerator"], event["denominator"]
        if not all(type(x) in (int, float) and math.isfinite(x) and x > 0 for x in (a, b)):
            raise ValueError("Invalid split ratio")
        key = day.isoformat()
        ratio = a / b
        if not math.isfinite(ratio) or ratio <= 0 or (key in splits and splits[key] != ratio):
            raise ValueError("Ambiguous split ratio")
        splits[key] = ratio
    return {"closes": closes, "splits": splits}


def valuation_prices(symbol: str, root: Path) -> dict:
    """One request per ticker per week. Missing split history must not imply no splits."""
    symbol = symbol.strip().upper().replace(".", "-")
    if not re.fullmatch(r"[A-Z0-9]{1,10}(?:-[A-Z0-9]{1,4})?", symbol):
        return {}
    cache = DiskCache(root)
    saved = cache.get_json(_NAMESPACE, symbol, max_age_seconds=7 * 86400)
    if (isinstance(saved, dict) and isinstance(saved.get("closes"), dict) and len(saved["closes"]) >= 2
            and isinstance(saved.get("splits"), dict)):
        return saved
    try:
        now = datetime.now(EASTERN)
        data = _parse(symbol, _download(symbol, now), now)
    except Exception:
        log.debug("Valuation prices unavailable for %s", symbol, exc_info=True)
        return {}
    cache.put_json(_NAMESPACE, symbol, data)
    return data
