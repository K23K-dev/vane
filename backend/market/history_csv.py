"""Shared CSV readers for market histories and backtest rates."""

import csv
import math
from collections.abc import Callable, Iterator
from datetime import date, datetime
from io import StringIO

TREASURY_RATES = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
TREASURY_CSV = TREASURY_RATES + "/daily-treasury-rates.csv/all/all"
TREASURY_PARAMS = {"type": "daily_treasury_yield_curve", "field_tdr_date_value": "all", "_format": "csv"}

Close = tuple[date, float]
History = list[Close]


def parse_reading(raw: str | None) -> float | None:
    """Keep finite numbers, including zero and negative yields."""
    try:
        value = float(raw) if raw is not None else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) else None


def _dated_rows(
    payload: str, date_field: str, columns: set[str], today: date, parse_date: Callable[[str], date],
) -> Iterator[tuple[date, dict]]:
    reader = csv.DictReader(StringIO(payload))
    if not (columns | {date_field}).issubset(reader.fieldnames or ()):
        raise ValueError("Missing source columns")
    for row in reader:
        try:
            day = parse_date(row[date_field])
        except (TypeError, ValueError):
            continue
        if day <= today:
            yield day, row


def official_rows(payload: str, date_field: str, columns: set[str], today: date) -> Iterator[tuple[date, dict]]:
    """Preserve repeated U.S. dates so callers can distinguish rate types or reject duplicates."""
    return _dated_rows(payload, date_field, columns, today, lambda raw: datetime.strptime(raw, "%m/%d/%Y").date())


def read_history_csv(payload: str, date_field: str, value_field: str, today: date) -> History:
    """Use the last valid observation for each ISO date in FRED and Shiller series."""
    values = {}
    for day, row in _dated_rows(payload, date_field, {value_field}, today, date.fromisoformat):
        value = parse_reading(row[value_field])
        if value is not None:
            values[day] = value
    return sorted(values.items())
