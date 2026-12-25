"""Cboe publishes one total put/call volume ratio per completed trading session."""

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx

from backend.market.history_csv import History
from backend.market.sessions import previous_trading_day

DAILY_OPTIONS = "https://cdn.cboe.com/data/us/options/market_statistics/daily"


def _total_ratio(client: httpx.Client, day: date) -> float | None:
    try:
        response = client.get(f"{DAILY_OPTIONS}/{day}_daily_options", timeout=4)
        rows = response.raise_for_status().json()["ratios"]
        # Equity, index and individual product ratios share the same table.
        raw, = (row["value"] for row in rows if row["name"] == "TOTAL PUT/CALL RATIO")
        value = float(raw)
        if not isinstance(raw, bool) and math.isfinite(value) and value > 0:
            return value
    except (httpx.HTTPError, KeyError, ValueError, TypeError, OverflowError):
        # A report can still be unpublished when the underlying stocks have closed.
        pass
    return None


def put_call_history(client: httpx.Client, latest: date, saved: dict[date, float]) -> History:
    # Limit cold starts to one small parallel batch. Backfill roughly three months
    # over successive refreshes, always prioritizing the latest missing sessions.
    values = dict(saved)
    missing = []
    day = latest
    for _ in range(70):
        if day not in values:
            missing.append(day)
            if len(missing) == 4:
                break
        day = previous_trading_day(day)
    if missing:
        with ThreadPoolExecutor(max_workers=len(missing)) as workers:
            readings = workers.map(lambda day: _total_ratio(client, day), missing)
            values.update((day, value) for day, value in zip(missing, readings, strict=True) if value is not None)
    return sorted(values.items())
