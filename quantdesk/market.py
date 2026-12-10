from __future__ import annotations

import csv
import io
import math
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from threading import Lock
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel

from quantdesk.cache import DiskCache

EASTERN = ZoneInfo("America/New_York")
CAPE_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
CBOE_VXN_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VXN_History.csv"
TREASURY_RATES = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
TREASURY_CSV = TREASURY_RATES + "/daily-treasury-rates.csv/all/all"
SECTORS = {
    "XLC": "Communication services",
    "XLY": "Consumer discretionary",
    "XLP": "Consumer staples",
    "XLE": "Energy",
    "XLF": "Financials",
    "XLV": "Health care",
    "XLI": "Industrials",
    "XLB": "Materials",
    "XLRE": "Real estate",
    "XLK": "Technology",
    "XLU": "Utilities",
}
Unit = Literal["usd", "index", "percent", "multiple"]
History = list[tuple[date, float]]


class Observation(BaseModel):
    date: date
    value: float


class MarketIndicator(BaseModel):
    id: str
    label: str
    unit: Unit
    value: float | None
    as_of: date | None
    change: float | None
    change_pct: float | None
    history: list[Observation]
    source: str
    source_url: str
    note: str | None


class SectorReturn(BaseModel):
    ticker: str
    name: str
    as_of: date | None
    day_pct: float | None
    month_pct: float | None
    ytd_pct: float | None
    source_url: str


class MarketSnapshot(BaseModel):
    as_of: datetime
    indicators: list[MarketIndicator]
    sectors: list[SectorReturn]
    warnings: list[str]


@dataclass(frozen=True)
class SeriesInfo:
    id: str
    symbol: str
    label: str
    unit: Unit
    provider: Literal["yahoo", "fred", "shiller", "cboe", "treasury"]
    source: str
    source_url: str
    note: str | None = None


def _equity(symbol: str, name: str) -> SeriesInfo:
    return SeriesInfo(
        symbol.lower(),
        symbol,
        name,
        "usd",
        "yahoo",
        "Yahoo Finance",
        f"https://finance.yahoo.com/quote/{symbol}/history/",
        "ETF closing price in USD. Price returns exclude distributions.",
    )


INDICATORS = (
    _equity("SPY", "S&P 500 · SPY"),
    _equity("QQQ", "Nasdaq-100 · QQQ"),
    SeriesInfo(
        "vxn",
        "VXNCLS",
        "Nasdaq-100 volatility",
        "index",
        "fred",
        "Cboe via FRED",
        "https://fred.stlouisfed.org/series/VXNCLS",
        "30-day Nasdaq-100 index implied volatility.",
    ),
    SeriesInfo(
        "treasury10y",
        "DGS10",
        "10-year Treasury yield",
        "percent",
        "fred",
        "Federal Reserve via FRED",
        "https://fred.stlouisfed.org/series/DGS10",
    ),
    SeriesInfo(
        "yield_curve",
        "T10Y2Y",
        "10Y minus 2Y Treasury spread",
        "percent",
        "fred",
        "Federal Reserve Bank of St. Louis",
        "https://fred.stlouisfed.org/series/T10Y2Y",
        "Difference between yields in percentage points.",
    ),
    SeriesInfo(
        "cape",
        "PE10",
        "Shiller P/E",
        "multiple",
        "shiller",
        "Robert Shiller via DataHub",
        "https://datahub.io/core/s-and-p-500",
        "Monthly observations. The current month's reading is provisional.",
    ),
)


def _read_csv(payload: str, date_field: str, value_field: str, today: date) -> History:
    reader = csv.DictReader(io.StringIO(payload))
    if not {date_field, value_field}.issubset(reader.fieldnames or ()):
        raise ValueError("Missing source columns")
    values = {}
    for row in reader:
        try:
            day = date.fromisoformat(row[date_field])
            value = float(row[value_field])
        except (TypeError, ValueError):
            continue
        if day <= today and math.isfinite(value):
            values[day] = value
    return sorted(values.items())


def _official_rows(payload: str, date_field: str, columns: set[str], today: date):
    reader = csv.DictReader(io.StringIO(payload))
    if not (columns | {date_field}).issubset(reader.fieldnames or ()):
        raise ValueError("Missing daily history columns")
    start = today - timedelta(days=730)
    for row in reader:
        try:
            day = datetime.strptime(row[date_field], "%m/%d/%Y").date()
        except (TypeError, ValueError):
            continue
        if start <= day <= today:
            yield day, row


def _reading(raw: str | None) -> float | None:
    try:
        value = float(raw) if raw is not None else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) else None


def _vxn_closes(payload: str, today: date) -> History:
    closes = {}
    for day, row in _official_rows(payload, "DATE", {"CLOSE"}, today):
        close = _reading(row["CLOSE"])
        if close is not None and close > 0:
            closes[day] = close
    return sorted(closes.items())


def _treasury_curves(payload: str, today: date) -> dict[str, History]:
    yields, spreads = {}, {}
    for day, row in _official_rows(payload, "Date", {"2 Yr", "10 Yr"}, today):
        ten, two = _reading(row["10 Yr"]), _reading(row["2 Yr"])
        if ten is not None:
            yields[day] = ten
            if two is not None:
                spreads[day] = round(ten - two, 6)
    return {"DGS10": sorted(yields.items()), "T10Y2Y": sorted(spreads.items())}


def _latest_close_check(now: datetime) -> datetime:
    """Expire pre-close caches when US regular or early closing bars may be available."""
    local = now.astimezone(EASTERN)
    day = local.date()
    if day.weekday() < 5:
        for clock in (time(16, 15), time(13, 15)):
            boundary = datetime.combine(day, clock, tzinfo=EASTERN)
            if local >= boundary:
                return boundary
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return datetime.combine(day, time(16, 15), tzinfo=EASTERN)


def _yahoo_closes(payload: dict, now: datetime) -> History:
    result = payload["chart"]["result"][0]
    regular_end = (
        result["meta"].get("currentTradingPeriod", {}).get("regular", {}).get("end")
    )
    today = now.astimezone(EASTERN).date()
    close_time = datetime.combine(today, time(16), tzinfo=EASTERN)
    if regular_end:
        exchange_close = datetime.fromtimestamp(regular_end, EASTERN)
        if exchange_close.date() == today:
            close_time = exchange_close
    # Daily endpoints can return today's in-progress candle while the market is open.
    last_day = (
        today
        if now >= close_time + timedelta(minutes=15)
        else today - timedelta(days=1)
    )
    last_trade = result["meta"].get("regularMarketTime")
    # A delayed quote can still carry today's partial daily bar after the closing bell.
    if last_trade and datetime.fromtimestamp(
        last_trade, EASTERN
    ) < close_time - timedelta(seconds=1):
        last_day = min(last_day, today - timedelta(days=1))
    prices = result["indicators"]["quote"][0]["close"]
    values = {}
    for timestamp, price in zip(result["timestamp"], prices, strict=True):
        day = datetime.fromtimestamp(timestamp, EASTERN).date()
        if (
            day <= last_day
            and isinstance(price, (int, float))
            and math.isfinite(price)
            and price > 0
        ):
            values[day] = float(price)
    return sorted(values.items())


def _pct(latest: float, baseline: float | None) -> float | None:
    if baseline is None or baseline == 0:
        return None
    return round((latest / baseline - 1) * 100, 5)


def _day_pct(history: History) -> float | None:
    if len(history) < 2 or history[-1][0] - history[-2][0] > timedelta(days=7):
        return None
    return _pct(history[-1][1], history[-2][1])


def _sector(info: SeriesInfo, history: History) -> SectorReturn:
    result = SectorReturn(
        ticker=info.symbol,
        name=info.label,
        source_url=info.source_url,
        as_of=None,
        day_pct=None,
        month_pct=None,
        ytd_pct=None,
    )
    if not history:
        return result
    latest_date, close = history[-1]
    last_month = latest_date.replace(day=1) - timedelta(days=1)
    last_day_of_month = monthrange(last_month.year, last_month.month)[1]
    month_base = last_month.replace(day=min(latest_date.day, last_day_of_month))
    year_base = latest_date.replace(month=1, day=1) - timedelta(days=1)

    def period_return(start: date) -> float | None:
        # Reject an old baseline when the series has a large gap.
        oldest = start - timedelta(days=7)
        baseline = next(
            (v for day, v in reversed(history) if oldest <= day <= start), None
        )
        return _pct(close, baseline)

    result.as_of = latest_date
    result.day_pct = _day_pct(history)
    result.month_pct = period_return(month_base)
    result.ytd_pct = period_return(year_base)
    return result


def _indicator(info: SeriesInfo, history: History) -> MarketIndicator:
    day, value = history[-1] if history else (None, None)
    previous = history[-2][1] if len(history) > 1 else None
    return MarketIndicator(
        id=info.id,
        label=info.label,
        unit=info.unit,
        value=value,
        as_of=day,
        change=round(value - previous, 6)
        if value is not None and previous is not None
        else None,
        change_pct=_day_pct(history)
        if info.provider == "yahoo"
        else (_pct(value, previous) if value is not None else None),
        history=[Observation(date=d, value=v) for d, v in history],
        source=info.source,
        source_url=info.source_url,
        note=info.note,
    )


class MarketService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self._lock = Lock()
        self._snapshot: MarketSnapshot | None = None
        self._valid_until: datetime | None = None
        self._treasury_lock = Lock()
        self._curves: dict[str, History] | None = None

    def snapshot(self, *, now: datetime | None = None) -> MarketSnapshot:
        with self._lock:
            now = now or datetime.now(UTC)
            if (
                self._snapshot is not None
                and self._valid_until is not None
                and self._snapshot.as_of >= _latest_close_check(now)
                and self._snapshot.as_of <= now < self._valid_until
            ):
                return self._snapshot
            sectors = [_equity(ticker, name) for ticker, name in SECTORS.items()]
            sources = [*INDICATORS, *sectors]
            self._curves = None
            with (
                httpx.Client(
                    timeout=6,
                    follow_redirects=True,
                    headers={"User-Agent": "Disclosed/0.1 market overview"},
                ) as client,
                ThreadPoolExecutor(max_workers=6) as workers,
            ):
                results = list(
                    workers.map(lambda info: self._published_series(info, client, now), sources)
                )
            histories = {info.id: (info, history) for info, history, _ in results}
            warnings = [warning for _, _, warning in results if warning]
            self._snapshot = MarketSnapshot(
                as_of=now,
                indicators=[
                    _indicator(*histories[info.id]) for info in INDICATORS
                ],
                sectors=[_sector(*histories[info.id]) for info in sectors],
                warnings=warnings,
            )
            self._valid_until = now + timedelta(seconds=60 if warnings else 300)
            return self._snapshot

    def _published_series(self, info: SeriesInfo, client: httpx.Client, now: datetime):
        if info.provider != "fred":
            return info, *self._series(info, client, now)
        if info.symbol == "VXNCLS":
            publisher = replace(info, provider="cboe", source="Cboe",
                                source_url="https://www.cboe.com/us/indices/dashboard/VXN/")
        else:
            publisher = replace(info, provider="treasury", source="U.S. Treasury",
                                source_url=TREASURY_RATES + "/TextView?type=daily_treasury_yield_curve")
        history, warning = self._series(publisher, client, now)
        if not warning:
            return publisher, history, None
        backup, backup_warning = self._series(info, client, now)
        if backup and (not history or backup[-1][0] > history[-1][0]
                       or (backup[-1][0] == history[-1][0] and not backup_warning)):
            return info, backup, backup_warning
        if not history:
            warning = f"{info.label}: data unavailable from {publisher.source} and FRED."
        return publisher, history, warning

    def _series(
        self, info: SeriesInfo, client: httpx.Client, now: datetime
    ) -> tuple[History, str | None]:
        key = f"v1:{info.provider}:{info.symbol}"
        today = now.astimezone(EASTERN).date()
        fresh_seconds = 6 * 3600 if info.provider == "shiller" else 900
        close_check = _latest_close_check(now)
        equity = info.provider == "yahoo"

        def cached(max_age: float, *, current_window: bool = False) -> History:
            entry = self.cache.get_json("market", key, max_age_seconds=max_age)
            # A request may start before the cutoff and finish writing after it.
            if current_window and (
                not isinstance(entry, dict)
                or entry.get("close_check") != close_check.isoformat()
            ):
                return []
            rows = entry.get("rows") if isinstance(entry, dict) else entry
            if not isinstance(rows, list):
                return []
            try:
                return [(date.fromisoformat(day), float(value)) for day, value in rows]
            except (ValueError, TypeError):
                return []

        close_age = (now - close_check).total_seconds()
        if equity and today.weekday() >= 5:
            fresh_seconds = 3600
        history = cached(fresh_seconds, current_window=equity)
        if equity and history and history[-1][0] < today and 300 < close_age <= 7200:
            # Check a lagging daily feed every five minutes around closing time.
            history = cached(300, current_window=True)
        warning = None
        if not history:
            try:
                history = self._download(info, client, now)
                if not history:
                    raise ValueError("No valid observations")
            except (
                httpx.HTTPError,
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                OverflowError,
            ):
                history = cached(
                    45 * 86400 if info.provider == "shiller" else 7 * 86400
                )
                if history:
                    warning = (
                        f"{info.label}: source unavailable; showing saved observations."
                    )
                else:
                    warning = f"{info.label}: data unavailable from {info.source}."
            else:
                saved = cached(7 * 86400)
                if saved and saved[-1][0] > history[-1][0]:
                    history = saved
                    warning = f"{info.label}: source returned an older session. Showing the saved close for {saved[-1][0]}."
                else:
                    rows = [(d.isoformat(), v) for d, v in history]
                    data = (
                        {"close_check": close_check.isoformat(), "rows": rows}
                        if equity
                        else rows
                    )
                    self.cache.put_json("market", key, data)
        if history and not warning:
            tolerance = 70 if info.provider == "shiller" else 7
            if today - history[-1][0] > timedelta(days=tolerance):
                warning = f"{info.label}: latest source observation is dated {history[-1][0]}."
        return history, warning

    def _download(self, info: SeriesInfo, client: httpx.Client, now: datetime) -> History:
        today = now.astimezone(EASTERN).date()
        if info.provider == "cboe":
            response = client.get(CBOE_VXN_CSV)
            response.raise_for_status()
            return _vxn_closes(response.text, today)
        if info.provider == "treasury":
            # Both Treasury indicators come from the same published curve for each day.
            with self._treasury_lock:
                if self._curves is None:
                    response = client.get(TREASURY_CSV, params={"type": "daily_treasury_yield_curve",
                                          "field_tdr_date_value": "all", "_format": "csv"})
                    response.raise_for_status()
                    self._curves = _treasury_curves(response.text, today)
                return self._curves[info.symbol]
        if info.provider == "shiller":
            response = client.get(CAPE_CSV)
            response.raise_for_status()
            return _read_csv(response.text, "Date", "PE10", today)
        if info.provider == "fred":
            start = today - timedelta(days=730)
            response = client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": info.symbol, "cosd": start.isoformat()},
            )
            response.raise_for_status()
            return _read_csv(response.text, "observation_date", info.symbol, today)
        response = client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{info.symbol}",
            params={"range": "2y", "interval": "1d"},
        )
        response.raise_for_status()
        payload = response.json()
        meta = payload["chart"]["result"][0]["meta"]
        if (
            meta.get("currency") != "USD"
            or meta.get("symbol", "").upper() != info.symbol
        ):
            raise ValueError(
                "Unexpected instrument or currency for a U.S. equity quote"
            )
        return _yahoo_closes(payload, now)
