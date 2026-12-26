"""Monthly effective federal funds rates for the Cycles pattern search."""

import csv
from contextlib import suppress
from datetime import date
from itertools import pairwise

import httpx
from dateutil.relativedelta import relativedelta

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.fred_daily import FRED_CSV
from backend.market.history_csv import History, read_history_csv
from backend.market.sessions import DAY
from backend.settings import PAGES_URL, is_serverless

FILE = "fed-funds.csv"
_KEY = "v1:fred:FEDFUNDS"


def _rates(raw: bytes, today: date) -> History:
    # FRED dates each monthly average on the first. Exclude the month in progress.
    start = today.replace(day=1)
    rows = read_history_csv(raw.decode("utf-8-sig"), "observation_date", "FEDFUNDS", start - DAY)
    if (not rows or rows[0][0] != date(1954, 7, 1) or rows[-1][0] < start - relativedelta(months=2)
            or any(b.day != 1 or (b - DAY).replace(day=1) != a for (a, _), (b, _) in pairwise(rows))):
        raise ValueError("Incomplete monthly Fed funds history")
    return rows


def download(client: httpx.Client, today: date, *, published: bool) -> History:
    if published:
        response = client.get(f"{PAGES_URL}/{FILE}", timeout=5)
    else:
        response = client.get(FRED_CSV, params={"id": "FEDFUNDS"}, timeout=12)
    return _rates(response.raise_for_status().content, today)


def as_csv(rows: History) -> bytes:
    return ("observation_date,FEDFUNDS\n" + "".join(f"{day},{rate}\n" for day, rate in rows)).encode()


def fed_funds_history(cache: DiskCache, today: date) -> History:
    hosted = is_serverless()
    saved = []
    fresh = cache.get_bytes("market", _KEY, max_age_seconds=900 if hosted else 6 * 3600)
    with suppress(ValueError, csv.Error):
        raw = fresh or cache.get_bytes("market", _KEY, max_age_seconds=7 * 86400)
        if raw:
            saved = _rates(raw, today)
            if fresh:
                return saved
    try:
        rows = download(market_client.get(), today, published=hosted)
    except (httpx.HTTPError, ValueError, csv.Error):
        return saved
    if saved and rows[-1][0] < saved[-1][0]:
        return saved
    with suppress(OSError):
        cache.put_bytes("market", _KEY, as_csv(rows))
    return rows
