from __future__ import annotations

import csv
import io
import math
from collections import deque
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from threading import Lock
from typing import Literal, NamedTuple
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market.finra import margin_debt
from backend.market.fred_daily import daily_history
from backend.settings import is_serverless

EASTERN = ZoneInfo("America/New_York")
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SPX_START = int(datetime(1928, 1, 1, tzinfo=UTC).timestamp())
# XLC, the newest of the eleven funds, has no observations before 2018.
SECTOR_START = int(datetime(2018, 1, 1, tzinfo=UTC).timestamp())
CAPE_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
FORWARD_PE_JSON = "https://historyofmarket.com/api/sp500/forward-pe.json"
FEAR_GREED_CSV = "https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv"
FEAR_GREED_START = date(2021, 2, 1)
RATINGS = ("extreme fear", "fear", "neutral", "greed", "extreme greed")
CBOE_VIX_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
CBOE_VXN_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VXN_History.csv"
CBOE_HISTORIES = {"VIXCLS": CBOE_VIX_CSV, "VXNCLS": CBOE_VXN_CSV}
NYFED_EFFR_CSV = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.csv"
EFFR_NOTICE = (
    "The EFFR is subject to the Terms of Use posted at newyorkfed.org. "
    "The New York Fed is not responsible for Vane’s publication of the EFFR, "
    "does not endorse any republication and accepts no liability for your use."
)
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
Unit = Literal["usd", "index", "percent", "multiple", "count"]
Close = tuple[date, float]
History = list[Close]
RatedHistory = list[tuple[date, float, str]]


class Candle(NamedTuple):
    # Keep the same first two fields as close-only histories and cached rows.
    day: date
    close: float
    open: float
    high: float
    low: float


PriceHistory = list[Close | Candle]
SeriesHistory = History | RatedHistory | PriceHistory


class Observation(BaseModel):
    date: date
    value: float
    rating: str | None = Field(default=None, exclude_if=lambda value: value is None)
    open: float | None = Field(default=None, exclude_if=lambda value: value is None)
    high: float | None = Field(default=None, exclude_if=lambda value: value is None)
    low: float | None = Field(default=None, exclude_if=lambda value: value is None)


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
    attribution: dict[str, str] | None = Field(default=None, exclude_if=lambda value: value is None)
    rating: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("note")
    @classmethod
    def current_attribution(cls, note: str | None, info: ValidationInfo) -> str | None:
        # Hosted snapshots may predate the current publisher name.
        return EFFR_NOTICE if info.data.get("id") == "effr" else note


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
    provider: Literal[
        "yahoo", "fred", "shiller", "historyofmarket", "finra", "cboe", "treasury", "nyfed", "cnn", "derived"
    ]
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


def _volatility(symbol: str, index: str) -> SeriesInfo:
    return SeriesInfo(
        symbol.lower(),
        f"{symbol}CLS",
        f"{index} volatility",
        "index",
        "fred",
        "Cboe via FRED",
        f"https://fred.stlouisfed.org/series/{symbol}CLS",
        f"30-day {index} index implied volatility.",
    )


SECTOR_BREADTH = SeriesInfo(
    "sector_breadth",
    "SECTORS_50D",
    "Sector breadth",
    "count",
    "derived",
    "Sector ETF closes via Yahoo Finance",
    "https://finance.yahoo.com/sectors/",
    "Number of the 11 sector ETFs closing above their own 50-session moving average.",
)

FEAR_GREED = SeriesInfo(
    "fear_greed",
    "FEAR_GREED",
    "CNN Fear & Greed",
    "index",
    "cnn",
    "CNN via whit3rabbit",
    "https://github.com/whit3rabbit/fear-greed-data",
)

SPX = SeriesInfo(
    "spx", "^GSPC", "S&P 500 · SPX", "index", "yahoo", "Yahoo Finance",
    "https://finance.yahoo.com/quote/%5EGSPC/history/",
    "S&P 500 price index. History before March 4, 1957 is reconstructed.",
)
CHART_SYMBOLS = {"SPY", "QQQ", SPX.symbol}

VXO = SeriesInfo(
    "vxo", "VXOCLS", "S&P 100 volatility", "index", "fred", "Cboe via FRED",
    "https://fred.stlouisfed.org/series/VXOCLS",
    "Signals uses VXO as a volatility proxy for 1986–1989.",
)

FORWARD_PE = SeriesInfo(
    "forward_pe",
    "forwardOwn",
    "Forward P/E",
    "multiple",
    "historyofmarket",
    "History of Market (historyofmarket.com)",
    "https://historyofmarket.com/sp500/forward-pe/",
    "S&P 500 estimate blending analyst forecasts for the next two fiscal years, weighted by ETF holdings.",
)

MARGIN_DEBT = SeriesInfo(
    "margin_debt",
    "MARGIN_DEBT",
    "Margin debt",
    "usd",
    "finra",
    "FINRA",
    "https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics",
)

# Delayed or missing supplemental feeds should not freeze a day's equity data.
OPTIONAL_INDICATORS = {info.id: info for info in (FEAR_GREED, FORWARD_PE, MARGIN_DEBT, SPX)}
OPTIONAL_WARNINGS = tuple(info.label + ": " for info in OPTIONAL_INDICATORS.values())
MONTHLY_MAX_AGE = timedelta(days=70)

INDICATORS = (
    _equity("SPY", "S&P 500 · SPY"),
    _equity("QQQ", "Nasdaq-100 · QQQ"),
    SPX,
    _volatility("VIX", "S&P 500"),
    _volatility("VXN", "Nasdaq-100"),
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
        "effr",
        "EFFR",
        "Effective federal funds rate",
        "percent",
        "fred",
        "Federal Reserve Bank of New York via FRED",
        "https://fred.stlouisfed.org/series/EFFR",
        EFFR_NOTICE,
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
    FORWARD_PE,
    MARGIN_DEBT,
    SECTOR_BREADTH,
    FEAR_GREED,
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


class _ForwardPEHistory(list[Close]):
    """Keep the publisher's credit attached through cache hits and partial refreshes."""

    def __init__(self, rows: Iterable, metadata: dict, today: date):
        fields = ("_license", "_attribution", "_canonical", "_terms")
        if (not isinstance(metadata, dict) or not all(isinstance(metadata.get(k), str) for k in fields)
                or "CC BY 4.0" not in metadata["_license"] or metadata["_canonical"] != FORWARD_PE_JSON
                or metadata["_attribution"] != FORWARD_PE.source):
            raise ValueError("Unrecognized forward P/E data terms")
        self.attribution = {k: metadata[k] for k in fields}
        values = {}
        for row in rows:
            try:
                raw_day, value = row
                day = date.fromisoformat(raw_day)
            except (TypeError, ValueError):
                continue
            if (day.isoformat() == raw_day and day <= today and day.weekday() < 5
                    and type(value) in (float, int) and value > 0 and math.isfinite(value)):
                values[day] = value
        super().__init__(sorted(values.items()))
        if self and today - self[-1][0] > timedelta(days=7):
            raise ValueError("Outdated forward P/E feed")


def _forward_pe(payload: dict, today: date) -> History:
    # Never use the licensed terminal series ("forward"), even to fill a gap.
    exceptions = payload["_license_exceptions"]
    if not isinstance(exceptions, dict) or FORWARD_PE.symbol in exceptions:
        raise ValueError("Restricted forward P/E data")
    rows = ((r.get("date"), r.get("value")) for r in payload[FORWARD_PE.symbol]
            if isinstance(r, dict) and r.get("basis") == "dl-blended-fy1fy2")
    return _ForwardPEHistory(rows, payload, today)


def _official_rows(payload: str, date_field: str, columns: set[str], today: date):
    reader = csv.DictReader(io.StringIO(payload))
    if not (columns | {date_field}).issubset(reader.fieldnames or ()):
        raise ValueError("Missing daily history columns")
    for row in reader:
        try:
            day = datetime.strptime(row[date_field], "%m/%d/%Y").date()
        except (TypeError, ValueError):
            continue
        if day <= today:
            yield day, row


def _reading(raw: str | None) -> float | None:
    try:
        value = float(raw) if raw is not None else None
    except ValueError:
        return None
    return value if value is not None and math.isfinite(value) else None


def is_current_sentiment(day: date | None, today: date) -> bool:
    return day is not None and today - timedelta(days=7) <= day <= today


def _sentiment_rows(rows: Iterable, today: date) -> RatedHistory:
    # The mirror also contains an older reconstructed series. Only retain the
    # CNN era, including the published rating instead of inferring it from a rounded score.
    readings = {}
    for row in rows:
        try:
            raw_date, raw_score, raw_rating = row
            day = date.fromisoformat(raw_date)
            score = float(raw_score)
        except (TypeError, ValueError, OverflowError):
            continue
        if (day.isoformat() != raw_date or not FEAR_GREED_START <= day <= today
                or day.weekday() >= 5 or not 0 <= score <= 100 or not isinstance(raw_rating, str)):
            continue
        rating = raw_rating.strip().lower()
        if rating in RATINGS:
            readings[day] = (day, score, rating)
    return sorted(readings.values())


def _fear_greed(payload: str, today: date) -> RatedHistory:
    reader = csv.DictReader(io.StringIO(payload.lstrip("\ufeff")))
    if not {"Date", "Fear Greed", "Rating"}.issubset(reader.fieldnames or ()):
        raise ValueError("Missing sentiment columns")
    return _sentiment_rows(((row["Date"], row["Fear Greed"], row["Rating"]) for row in reader), today)


def _price_row(day: date, close: float, opening, high, low) -> Close | Candle:
    # Older SPX and volatility histories can repeat the close in all four columns.
    # Keep the close even when there's no usable intraday range.
    if (all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in (opening, high, low))
            and low < high and low <= min(opening, close) and high >= max(opening, close)):
        return Candle(day, close, opening, high, low)
    return day, close


def _volatility_closes(payload: str, today: date) -> PriceHistory:
    closes = {}
    for day, row in _official_rows(payload, "DATE", {"CLOSE"}, today):
        close = _reading(row["CLOSE"])
        if close is not None and close > 0:
            closes[day] = _price_row(
                day, close, _reading(row.get("OPEN")), _reading(row.get("HIGH")), _reading(row.get("LOW"))
            )
    return sorted(closes.values())


def _effr_rates(payload: str, today: date) -> History:
    rates = {}
    for day, row in _official_rows(payload, "Effective Date", {"Rate Type", "Rate (%)"}, today):
        rate = _reading(row["Rate (%)"])
        if row["Rate Type"] == "EFFR" and rate is not None:
            rates[day] = rate
    return sorted(rates.items())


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


def _yahoo_closes(payload: dict, now: datetime) -> PriceHistory:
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
    quote = result["indicators"]["quote"][0]
    prices = quote["close"]
    ohl = [quote.get(name) for name in ("open", "high", "low")]
    # A shifted column would attach prices to the wrong dates. Sector breadth
    # only needs the original close arrays.
    candles = result["meta"].get("symbol", "").upper() in CHART_SYMBOLS and all(
        isinstance(column, list) and len(column) == len(prices) for column in ohl
    )
    values = {}
    for i, (timestamp, price) in enumerate(zip(result["timestamp"], prices, strict=True)):
        # Windows rejects negative Unix timestamps in datetime.fromtimestamp.
        day = (UNIX_EPOCH + timedelta(seconds=timestamp)).astimezone(EASTERN).date()
        if (
            day <= last_day
            and type(price) in (int, float)
            and math.isfinite(price)
            and price > 0
        ):
            values[day] = _price_row(day, price, *(column[i] for column in ohl)) if candles else (day, float(price))
    return sorted(values.values())


def _pct(latest: float, baseline: float | None) -> float | None:
    if baseline is None or baseline == 0:
        return None
    return round((latest / baseline - 1) * 100, 5)


def _day_pct(history: History | PriceHistory) -> float | None:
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
    month_base = last_month.replace(day=min(latest_date.day, last_month.day))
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


def _sector_breadth(histories: list[History]) -> History:
    """Count sectors only when all eleven have the same 50 completed sessions."""
    by_day: dict[date, list[float]] = {}
    for history in histories:
        for day, close in history:
            by_day.setdefault(day, []).append(close)

    breadth: History = []
    window: deque[list[float]] = deque(maxlen=50)
    previous = None
    for day, closes in sorted(by_day.items()):
        if previous and day - previous > timedelta(days=7):
            window.clear()
        previous = day
        if len(closes) != len(SECTORS):
            # Don't replace a missing close with a different session or a zero.
            window.clear()
            continue
        window.append(closes)
        if len(window) == window.maxlen:
            count = sum(
                prices[-1] > math.fsum(prices) / len(prices)
                for prices in zip(*window, strict=True)
            )
            breadth.append((day, count))
    return breadth


def _indicator(info: SeriesInfo, history: SeriesHistory) -> MarketIndicator:
    day, value = history[-1][:2] if history else (None, None)
    previous = history[-2][1] if len(history) > 1 else None
    if info == MARGIN_DEBT and previous is not None and history[-2][0] != day.replace(day=1) - timedelta(days=1):
        previous = None
    points_only = info.unit == "count" or info.provider == "cnn"
    if (points_only or info == FORWARD_PE) and previous is not None and day - history[-2][0] > timedelta(days=7):
        previous = None
    change_pct = None
    if not points_only and value is not None:
        change_pct = _day_pct(history) if info.provider == "yahoo" else _pct(value, previous)
    points = [
        Observation(date=row.day, value=row.close, open=row.open, high=row.high, low=row.low)
        if isinstance(row, Candle) else
        Observation(date=row[0], value=row[1], rating=row[2] if len(row) == 3 else None)
        for row in history
    ]
    return MarketIndicator(
        id=info.id,
        label=info.label,
        unit=info.unit,
        value=value,
        as_of=day,
        change=round(value - previous, 6)
        if value is not None and previous is not None
        else None,
        change_pct=change_pct,
        history=points,
        rating=points[-1].rating if points else None,
        source=info.source,
        source_url=info.source_url,
        note=info.note,
        attribution=history.attribution if isinstance(history, _ForwardPEHistory) else None,
    )


def _has_candle(point: Observation) -> bool:
    return isinstance(_price_row(point.date, point.value, point.open, point.high, point.low), Candle)


def supplement_spx(series: MarketIndicator, other: MarketIndicator) -> MarketIndicator:
    """Fill missing ranges without changing the snapshot's dates, closes or price scale."""
    bars = {(p.date, p.value): p for p in other.history if _has_candle(p)}
    if not bars:
        return series
    history = [p if _has_candle(p) else bars.get((p.date, p.value), p) for p in series.history]
    return series.model_copy(update={"history": history})


class MarketService:
    def __init__(self, cache: DiskCache) -> None:
        self.cache = cache
        self._lock = Lock()
        self._snapshot: MarketSnapshot | None = None
        self._spx_repair: tuple[MarketIndicator, MarketIndicator, datetime] | None = None
        self._valid_until: datetime | None = None
        self._treasury_lock = Lock()
        self._curves: dict[str, History] | None = None

    def restore_spx(self, series: MarketIndicator) -> MarketIndicator:
        # The longest Cycles window needs a full year of real bars. Legacy
        # immutable blobs can be close-only even after the parser is upgraded.
        if all(_has_candle(p) for p in series.history[-252:]):
            return series
        with self._lock:
            now = datetime.now(UTC)
            cached = self._spx_repair
            if cached and cached[0] is series and now < cached[2]:
                return cached[1]
            try:
                rows, _ = self._series(SPX, None, now)
                repaired = supplement_spx(series, _indicator(SPX, rows))
            except OSError:
                repaired = series
            # Cache even a failed repair so a provider outage cannot turn
            # every request into another century-long history download.
            ttl = timedelta(hours=6) if all(_has_candle(p) for p in repaired.history[-252:]) else timedelta(minutes=5)
            self._spx_repair = series, repaired, now + ttl
            return repaired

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
            sources = [info for info in INDICATORS if info.provider != "derived"] + sectors
            self._curves = None
            with ThreadPoolExecutor(max_workers=6) as workers:
                results = list(
                    workers.map(lambda info: self._published_series(info, None, now), sources)
                )
            histories = {info.id: (info, history) for info, history, _ in results}
            warnings = [warning for _, _, warning in results if warning]
            sentiment = histories[FEAR_GREED.id][1]
            if sentiment:
                latest = sentiment[-1][0]
                today = now.astimezone(EASTERN).date()
                if today - latest > timedelta(days=4) or any(
                    histories[s][1] and histories[s][1][-1][0] > latest for s in ("spy", "qqq")
                ):
                    warnings.append(f"{FEAR_GREED.label}: latest source observation is dated {latest}.")
            closes = [histories[info.id][1] for info in sectors]
            breadth = _sector_breadth(closes)
            histories[SECTOR_BREADTH.id] = (SECTOR_BREADTH, breadth)
            if not breadth:
                warnings.append("Sector breadth unavailable. All 11 ETFs need 50 matching sessions.")
            elif any(rows and rows[-1][0] > breadth[-1][0] for rows in closes):
                warnings.append(f"Sector breadth uses the latest complete 50-session window ending {breadth[-1][0]}.")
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

    def _published_series(self, info: SeriesInfo, client: httpx.Client | None, now: datetime):
        if info.provider != "fred":
            return info, *self._series(info, client, now)
        if info.symbol in CBOE_HISTORIES:
            publisher = replace(info, provider="cboe", source="Cboe",
                                source_url=f"https://www.cboe.com/us/indices/dashboard/{info.id.upper()}/")
        elif info.symbol == "EFFR":
            publisher = replace(info, provider="nyfed", source="Federal Reserve Bank of New York",
                                source_url="https://www.newyorkfed.org/markets/reference-rates/effr")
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
        self, info: SeriesInfo, client: httpx.Client | None, now: datetime
    ) -> tuple[SeriesHistory, str | None]:
        series_key = f"{info.provider}:{info.symbol}"
        equity = info.provider == "yahoo"
        monthly = info.provider in {"shiller", "finra"}
        candles = info.provider == "cboe" or (equity and info.symbol in CHART_SYMBOLS)
        # A warm close-only cache should not delay fetching the first OHLC series.
        # Keep its closes available if the source is offline during the upgrade.
        version = 3 if candles else 1 if monthly else 2
        keys = [f"v{v}:{series_key}" for v in range(version, 0, -1)]
        today = now.astimezone(EASTERN).date()
        fresh_seconds = 6 * 3600 if monthly else 900
        fallback_seconds = (45 if monthly else 7) * 86400
        close_check = _latest_close_check(now)
        session_bound = equity or info.provider == "cboe"

        def cached(max_age: float, *, current_window: bool = False, allow_legacy: bool = False) -> SeriesHistory:
            for key in keys if allow_legacy else keys[:1]:
                entry = self.cache.get_json("market", key, max_age_seconds=max_age)
                if entry is not None:
                    break
            # A request may start before the cutoff and finish writing after it.
            if current_window and (
                not isinstance(entry, dict)
                or entry.get("close_check") != close_check.isoformat()
            ):
                return []
            rows = entry.get("rows") if isinstance(entry, dict) else entry
            if not isinstance(rows, list):
                return []
            if info.provider == "cnn":
                saved = _sentiment_rows(rows, today)
                return saved if saved and is_current_sentiment(saved[-1][0], today) else []
            try:
                if info == FORWARD_PE:
                    if not isinstance(entry, dict):
                        return []
                    return _ForwardPEHistory(rows, entry.get("attribution"), today)
                if candles:
                    restored = []
                    for raw_day, value, *ohl in rows:
                        day, close = date.fromisoformat(raw_day), float(value)
                        if day <= today and math.isfinite(close) and close > 0:
                            restored.append(_price_row(day, close, *ohl) if len(ohl) == 3 else (day, close))
                    return restored
                return [(date.fromisoformat(day), float(value)) for day, value in rows]
            except (ValueError, TypeError, OverflowError):
                return []

        close_age = (now - close_check).total_seconds()
        if equity and today.weekday() >= 5:
            fresh_seconds = 3600
        history = cached(fresh_seconds, current_window=session_bound)
        if not history and info == MARGIN_DEBT:
            # Once the latest completed month has arrived, no newer month is possible yet.
            saved = cached(fallback_seconds)
            if saved and saved[-1][0] == today.replace(day=1) - timedelta(days=1):
                return saved, None
        if equity and history and history[-1][0] < today and 300 < close_age <= 7200:
            # Check a lagging daily feed every five minutes around closing time.
            history = cached(300, current_window=True)
        if not history:
            try:
                history = self._download(info, client, now)
                if not history:
                    raise ValueError("No valid observations")
                if info.provider == "cnn" and not is_current_sentiment(history[-1][0], today):
                    raise ValueError("Outdated sentiment feed")
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, OverflowError, csv.Error):
                saved = cached(fallback_seconds, allow_legacy=True)
                if saved:
                    return saved, f"{info.label}: source unavailable; showing saved observations."
                return [], f"{info.label}: data unavailable from {info.source}."

            saved = cached(fallback_seconds, allow_legacy=True)
            if saved and saved[-1][0] > history[-1][0]:
                # A longer response can still be missing the latest close. Only join
                # at an identical observation so a split cannot splice two price scales.
                if history[0][0] < saved[0][0]:
                    overlap = next((i for i, row in enumerate(history) if row[:2] == saved[0][:2]), None)
                    if overlap is not None:
                        saved[:0] = history[:overlap]
                return saved, (
                    f"{info.label}: source returned an older session. "
                    f"Showing the saved close for {saved[-1][0]}."
                )
            if info.id in OPTIONAL_INDICATORS and saved:
                # A partial file with a current last row must not truncate prior history.
                by_date = {row[0]: row for row in saved}
                for row in history:
                    prior = by_date.get(row[0])
                    if info == SPX and isinstance(prior, Candle) and prior[:2] == row:
                        continue  # A close-only refresh must not erase a matching candle.
                    by_date[row[0]] = row
                history[:] = sorted(by_date.values())
            rows = [(row[0].isoformat(), *row[1:]) for row in history]
            data = {"close_check": close_check.isoformat(), "rows": rows} if session_bound else rows
            if isinstance(history, _ForwardPEHistory):
                data = {"attribution": history.attribution, "rows": rows}
            self.cache.put_json("market", keys[0], data)

        tolerance = MONTHLY_MAX_AGE if monthly else timedelta(days=7)
        if today - history[-1][0] > tolerance:
            return history, f"{info.label}: latest source observation is dated {history[-1][0]}."
        return history, None

    def _download(self, info: SeriesInfo, client: httpx.Client | None, now: datetime) -> SeriesHistory:
        if client is None:
            client = market_client.get()
        today = now.astimezone(EASTERN).date()
        if info == FORWARD_PE:
            response = client.get(FORWARD_PE_JSON)
            response.raise_for_status()
            return _forward_pe(response.json(), today)
        if info == MARGIN_DEBT:
            return margin_debt(client, today)
        if info.provider == "cnn":
            response = client.get(FEAR_GREED_CSV)
            response.raise_for_status()
            return _fear_greed(response.text, today)
        if info.provider == "cboe":
            response = client.get(CBOE_HISTORIES[info.symbol])
            response.raise_for_status()
            last_day = today if now.astimezone(EASTERN).time() >= time(16, 15) else today - timedelta(days=1)
            return _volatility_closes(response.text, last_day)
        if info.provider == "nyfed":
            response = client.get(NYFED_EFFR_CSV, params={
                "startDate": "2000-01-01",
                "endDate": today.isoformat(),
            })
            response.raise_for_status()
            return _effr_rates(response.text, today)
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
            if is_serverless():
                return daily_history(client, info.symbol, today)
            response = client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": info.symbol},
            )
            response.raise_for_status()
            return _read_csv(response.text, "observation_date", info.symbol, today)
        # Yahoo's range=max can silently change the interval to monthly.
        start = SPX_START if info == SPX else SECTOR_START if info.symbol in SECTORS else 0
        response = client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{info.symbol}",
            params={
                "period1": start,
                "period2": int(now.timestamp()),
                "interval": "1d",
            },
        )
        response.raise_for_status()
        payload = response.json()
        meta = payload["chart"]["result"][0]["meta"]
        if (
            meta.get("currency") != "USD"
            or meta.get("symbol", "").upper() != info.symbol
            or meta.get("dataGranularity", "1d") != "1d"
        ):
            raise ValueError("Unexpected instrument, currency or interval for a daily U.S. equity quote")
        return _yahoo_closes(payload, now)
