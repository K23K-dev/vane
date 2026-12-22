"""Daily yield and volatility backups shared by GitHub Actions and Vercel."""

import csv
import io
import logging
import math
import zlib
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple
from zipfile import BadZipFile, ZipFile

import httpx

from backend.cache import atomic_write
from backend.settings import PAGES_URL

DAILY_FILE = "fred-daily.zip"
_MIRROR = f"{PAGES_URL}/{DAILY_FILE}"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
_START = {
    "DGS10": date(1962, 1, 2), "T10Y2Y": date(1976, 6, 1), "EFFR": date(2000, 7, 3),
    "VIXCLS": date(1990, 1, 2), "VXNCLS": date(2001, 2, 2), "DGS3MO": date(1981, 9, 1),
}
_WEEK = timedelta(days=7)
log = logging.getLogger(__name__)


def _histories(raw: bytes, today: date, only: str | None = None) -> dict[str, dict[date, float]]:
    # The two daily frequencies arrive in separate CSVs. Keep FRED's README in the archive.
    result: dict[str, dict[date, float]] = {name: {} for name in ([only] if only else _START)}
    try:
        with ZipFile(io.BytesIO(raw)) as archive:
            if (len(raw) > 1_000_000 or sorted(archive.namelist()) != ["README.txt", "daily,_close.csv", "daily.csv"]
                    or any(item.file_size > 1_000_000 for item in archive.infolist())):
                raise ValueError("Unexpected FRED daily archive")
            for filename in ("daily.csv", "daily,_close.csv"):
                rows = csv.DictReader(io.StringIO(archive.read(filename).decode("utf-8-sig")))
                names = result.keys() & set(rows.fieldnames or ())
                if not names:
                    continue
                for row in rows:
                    day = date.fromisoformat(row["observation_date"])
                    for name in names:
                        if row[name] in ("", "."):
                            continue
                        value = float(row[name])
                        if not math.isfinite(value) or (name.startswith("V") and value <= 0) or day in result[name]:
                            raise ValueError(f"Invalid {name} reading")
                        result[name][day] = value
    except (BadZipFile, zlib.error, csv.Error, EOFError, KeyError, TypeError, OSError, RuntimeError) as exc:
        raise ValueError("Unreadable FRED daily archive") from exc

    for name, points in result.items():
        days = list(points)
        # A seven-day maximum gap admits the September 2001 closure. Require
        # at least 60% calendar-day coverage to reject weekly or sparse histories.
        if (not days or days[0] > _START[name] or not today - _WEEK <= days[-1] <= today
                or len(days) < (days[-1] - days[0]).days * 0.6
                or any(a >= b or b - a > _WEEK for a, b in pairwise(days))):
            raise ValueError(f"Incomplete {name} history")
    return result


def daily_history(client: httpx.Client, symbol: str, today: date) -> list[tuple[date, float]]:
    raw = client.get(_MIRROR, timeout=4).raise_for_status().content
    return list(_histories(raw, today, symbol)[symbol].items())


class DailyPublication(NamedTuple):
    observations: dict[str, date]
    fallback: bool


def build_daily(client: httpx.Client, now: datetime, output: Path) -> DailyPublication | None:
    """Publish all six series together, retaining the last good archive on a partial download."""
    today = now.date()
    previous = {}
    try:
        saved = client.get(_MIRROR, timeout=6).raise_for_status().content
        previous = _histories(saved, today)
    except (httpx.HTTPError, ValueError) as exc:
        log.info("Daily FRED mirror unavailable (%s).", type(exc).__name__)
    fallback = False
    try:
        raw = client.get(FRED_CSV, params={"id": ",".join(_START)}, timeout=30).raise_for_status().content
        if previous and raw == saved:
            current = previous
        else:
            current = _histories(raw, today)
            if any(not points.keys() <= current[name].keys() for name, points in previous.items()):
                raise ValueError("Daily FRED archive lost previous observations")
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Daily FRED backup refresh failed (%s).", type(exc).__name__)
        if not previous:
            return None
        raw, current, fallback = saved, previous, True
    atomic_write(output / DAILY_FILE, raw)
    return DailyPublication({name: next(reversed(points)) for name, points in current.items()}, fallback)
