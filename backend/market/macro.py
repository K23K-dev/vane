"""U.S. macroeconomic histories from one FRED download, independent of equity prices."""

import csv
import io
import math
import zlib
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from threading import Lock
from zipfile import BadZipFile, ZipFile

import httpx
from pydantic import AwareDatetime, BaseModel, FiniteFloat, model_validator

from backend.cache import DiskCache
from backend.feed_http import market_client

_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
_COLUMNS = {
    "CPIAUCNS": "cpi", "CPILFENS": "core", "UNRATE": "unemployment", "PAYEMS": "payrolls",
    "FEDFUNDS": "fedfunds", "GS10": "treasury10y", "GS2": "treasury2y", "M2SL": "m2",
    "GDPC1": "gdp", "INDPRO": "production", "SAHMCURRENT": "sahm", "USREC": "recession",
}
_CACHE_KEY = "macro:fred:v1"
_FRESH = timedelta(hours=6)
_MAX_AGE = timedelta(days=7)
_lock = Lock()


class MacroSnapshot(BaseModel):
    as_of: AwareDatetime
    stale: bool = False
    series: dict[str, list[tuple[date, FiniteFloat]]]

    @model_validator(mode="after")
    def validate_histories(self):
        if self.series.keys() != set(_COLUMNS.values()) | {"spread", "m2_growth"}:
            raise ValueError("Missing macro series")
        today = self.as_of.date()
        for name, points in self.series.items():
            # FRED dates quarters at their start, and publication follows the quarter end.
            quarterly = name == "gdp"
            if len(points) < (40 if quarterly else 120) or (today - points[-1][0]).days > (225 if quarterly else 120):
                raise ValueError(f"Incomplete {name} history")
            previous = date.min
            for day, value in points:
                if not previous < day <= today or day.day != 1 or (quarterly and day.month % 3 != 1):
                    raise ValueError(f"Invalid {name} period")
                if name == "recession" and value not in (0, 1):
                    raise ValueError("Invalid recession flag")
                previous = day
        return self


def _parse_archive(payload: bytes, today: date) -> dict[str, list[tuple[date, float]]]:
    # Mixed frequencies arrive as separate CSVs in a ZIP. Read only the two expected members.
    data: dict[str, dict[date, float]] = {name: {} for name in _COLUMNS.values()}
    with ZipFile(io.BytesIO(payload)) as archive:
        for file in ("monthly.csv", "quarterly.csv"):
            if archive.getinfo(file).file_size > 1_000_000:
                raise ValueError("Unexpected FRED file size")
            columns = {key: name for key, name in _COLUMNS.items() if (key == "GDPC1") == (file == "quarterly.csv")}
            rows = csv.DictReader(io.StringIO(archive.read(file).decode("utf-8-sig")))
            for row in rows:
                day = date.fromisoformat(row["observation_date"])
                if day > today:
                    continue
                for code, name in columns.items():
                    if row[code] in ("", "."):
                        continue
                    value = float(row[code])
                    if not math.isfinite(value) or (name in {"cpi", "core", "m2", "payrolls", "gdp", "production"} and value <= 0):
                        raise ValueError(f"Invalid {code} level")
                    data[name][day] = value

    # Use calendar keys, never offsets into a compressed series with missing months.
    data["m2_growth"] = data["m2"]
    for name in ("cpi", "core", "m2_growth", "gdp", "production"):
        levels = data[name]
        data[name] = {
            day: round(100 * (value / prior - 1), 6) for day, value in levels.items()
            if (prior := levels.get(day.replace(year=day.year - 1))) is not None
        }
    jobs = data["payrolls"]
    data["payrolls"] = {
        day: value - prior for day, value in jobs.items()
        if (prior := jobs.get((day - timedelta(days=1)).replace(day=1))) is not None
    }
    data["spread"] = {
        day: round(rate - data["treasury2y"][day], 6)
        for day, rate in data["treasury10y"].items() if day in data["treasury2y"]
    }
    return {name: list(points.items()) for name, points in data.items()}


def macro_snapshot(cache: DiskCache, *, now: datetime | None = None) -> MacroSnapshot | None:
    with _lock:
        now = now or datetime.now(UTC)
        saved = None
        with suppress(OSError, ValueError):
            raw = cache.get_bytes("market", _CACHE_KEY, max_age_seconds=_MAX_AGE.total_seconds())
            if raw:
                candidate = MacroSnapshot.model_validate_json(raw)
                age = now - candidate.as_of
                if timedelta(0) <= age < _MAX_AGE:
                    if age < _FRESH:
                        return candidate
                    saved = candidate
        try:
            response = market_client.get().get(_URL, params={"id": ",".join(_COLUMNS)}, timeout=12)
            response.raise_for_status()
            current = MacroSnapshot(as_of=now, series=_parse_archive(response.content, now.date()))
            if saved:
                for name, points in current.series.items():
                    if not dict(saved.series[name]).keys() <= dict(points).keys():
                        raise ValueError("Truncated macro history")
        except (httpx.HTTPError, BadZipFile, zlib.error, csv.Error, KeyError, ValueError, TypeError, OSError, EOFError, RuntimeError):
            return saved.model_copy(update={"stale": True}) if saved else None
        with suppress(OSError):
            cache.put_bytes("market", _CACHE_KEY, current.model_dump_json().encode())
        return current
