"""Cboe publishes one total put/call volume ratio per completed trading session."""

import csv
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache

import httpx

from backend.market.history_csv import History, read_history_csv
from backend.market.sessions import previous_trading_day
from backend.settings import PROJECT_ROOT

DAILY_OPTIONS = "https://cdn.cboe.com/data/us/options/market_statistics/daily"
ARCHIVE = PROJECT_ROOT / "data" / "cboe-put-call.csv"


@lru_cache(maxsize=1)
def archived_ratios() -> History:
    """The fixed Cboe history ships with the app, including on a cold worker."""
    try:
        return read_history_csv(ARCHIVE.read_text(encoding="ascii"), "date", "ratio", date.max)
    except (OSError, ValueError, csv.Error):
        # A missing bundle must not disable fresh daily reports.
        return []


def archive_end() -> date:
    archive = archived_ratios()
    return archive[-1][0] if archive else date.min


def with_archive(latest: date, readings: dict[date, float]) -> History:
    """Keep verified published values on overlap and respect the requested close."""
    values = {day: value for day, value in archived_ratios() if day <= latest}
    values.update((day, value) for day, value in readings.items() if day <= latest)
    return sorted(values.items())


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
    # Only sessions after the archive require individual HTTP requests. Bound
    # retries for gaps in the live feed without limiting the displayed history.
    through = archive_end()
    values = dict(saved)
    missing = []
    day = latest
    while day > through and len(missing) < 4:
        if day not in values:
            missing.append(day)
        day = previous_trading_day(day)
    if missing:
        with ThreadPoolExecutor(max_workers=len(missing)) as workers:
            readings = workers.map(lambda day: _total_ratio(client, day), missing)
            values.update((day, value) for day, value in zip(missing, readings, strict=True) if value is not None)
    return with_archive(latest, values)
