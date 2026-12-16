"""Cboe's original S&P 100 volatility index, used only before VIX coverage."""

import csv
from contextlib import suppress
from datetime import date

import httpx

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.indicators import History, _read_csv

_KEY = "v1:fred:VXOCLS:1986-1989"
_END = date(1989, 12, 31)


def _closes(payload: bytes) -> History:
    try:
        rows = _read_csv(payload.decode("utf-8-sig"), "observation_date", "VXOCLS", _END)
    except (ValueError, csv.Error):
        return []
    return [(day, value) for day, value in rows if day.year >= 1986 and day.weekday() < 5 and value > 0]


def _complete(rows: History) -> bool:
    # Cboe published 1,010 daily closes for this fixed four-year window.
    return len(rows) >= 1010 and rows[0][0] == date(1986, 1, 2) and rows[-1][0] == date(1989, 12, 29)


def vxo_history(cache: DiskCache) -> History:
    # The archive is closed. Reuse it indefinitely, but never pin a truncated response.
    saved = cache.get_bytes("market", _KEY, max_age_seconds=None)
    if saved and _complete(rows := _closes(saved)):
        return rows
    try:
        response = market_client.get().get(
            "https://fred.stlouisfed.org/graph/fredgraph.csv",
            params={"id": "VXOCLS", "coed": _END.isoformat()},
        )
        response.raise_for_status()
    except httpx.HTTPError:
        return []
    rows = _closes(response.content)
    if not _complete(rows):
        return []
    with suppress(OSError):
        cache.put_bytes("market", _KEY, response.content)
    return rows
