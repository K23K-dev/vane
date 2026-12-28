from __future__ import annotations

import csv
import io
import math
from collections import deque
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from threading import Lock
from typing import Literal, NamedTuple, TypeGuard, TypeVar

import httpx
from dateutil.relativedelta import relativedelta
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from backend.cache import DiskCache
from backend.feed_http import market_client
from backend.market import put_call
from backend.market.finra import margin_debt
from backend.market.fred_daily import FRED_CSV, daily_history
from backend.market.history_csv import (
    TREASURY_CSV,
    TREASURY_PARAMS,
    TREASURY_RATES,
    Close,
    History,
    official_rows,
    parse_reading,
    read_history_csv,
)
from backend.market.sessions import (
    CLOSE_GRACE,
    DAY,
    EASTERN,
    OPEN,
    latest_close_check,
    previous_trading_day,
    regular_close,
    trading_day,
)
from backend.settings import is_serverless

UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SPX_START = int(datetime(1928, 1, 1, tzinfo=UTC).timestamp())
# XLC, the newest of the eleven funds, has no observations before 2018.
SECTOR_START = int(datetime(2018, 1, 1, tzinfo=UTC).timestamp())
CAPE_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
FEAR_GREED_CSV = "https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/fear-greed.csv"
FEAR_GREED_START = date(2021, 2, 1)
RATINGS = ("extreme fear", "fear", "neutral", "greed", "extreme greed")
CBOE_VIX_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
CBOE_VXN_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VXN_History.csv"
CBOE_HISTORIES = {"VIXCLS": CBOE_VIX_CSV, "VXNCLS": CBOE_VXN_CSV}
VOLATILITY_IDS = {"vix", "vxn"}
NYFED_EFFR_CSV = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.csv"
EFFR_NOTICE = (
    "The EFFR is subject to the Terms of Use posted at newyorkfed.org. "
    "The New York Fed is not responsible for Vane’s publication of the EFFR, "
    "does not endorse any republication and accepts no liability for your use."
)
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
Unit = Literal["usd", "index", "percent", "multiple", "count", "ratio"]
RatedHistory = list[tuple[date, float, str]]


class Candle(NamedTuple):
    # Keep the same first two fields as close-only histories and cached rows.
    day: date
    close: float
    open: float
    high: float
    low: float

    def observation(self) -> Observation:
        return Observation(date=self.day, value=self.close, open=self.open, high=self.high, low=self.low)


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
    rating: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def history_matches_latest(self) -> bool:
        if not self.history:
            return False
        last = self.history[-1]
        return last.date == self.as_of and last.value == self.value

    @property
    def previous_observation(self) -> Observation | None:
        if len(self.history) < 2:
            return None
        if self.id in VOLATILITY_IDS:
            # Keep extra Cboe holiday observations in the chart, but compare
            # against the same previous equity session as the intraday feed.
            return next((p for p in reversed(self.history)
                         if p.date < self.history[-1].date and trading_day(p.date)), None)
        return self.history[-2]

    @property
    def has_prior_gap(self) -> bool:
        if not self.history or self.as_of != self.history[-1].date:
            return False
        if self.id not in VOLATILITY_IDS and (
            self.id not in {"spy", "qqq", "spx", "put_call"} or len(self.history) < 2
        ):
            return False
        prior = self.previous_observation
        return prior is None or prior.date != previous_trading_day(self.as_of)

    @model_validator(mode="after")
    def check_previous_close(self) -> MarketIndicator:
        # Immutable snapshots can predate the daily gap repair. A multi-session
        # move cannot stand in for the missing one-day change.
        if self.has_prior_gap:
            self.change = self.change_pct = None
        elif self.id in VOLATILITY_IDS and self.history_matches_latest:
            prior = self.previous_observation
            if prior is not None:
                self.change = round(self.value - prior.value, 6)
                self.change_pct = _pct(self.value, prior.value)
        return self

    @field_validator("note")
    @classmethod
    def current_attribution(cls, note: str | None, info: ValidationInfo) -> str | None:
        # Hosted snapshots may predate the current publisher name.
        return EFFR_NOTICE if info.data.get("id") == "effr" else note


class SectorReturn(BaseModel):
    ticker: str
    name: str
    as_of: date | None
    previous_session: date | None = None
    day_pct: float | None
    month_pct: float | None
    ytd_pct: float | None
    source_url: str

    @model_validator(mode="after")
    def check_baseline(self) -> SectorReturn:
        # Older saved snapshots persisted only the result, even across gaps.
        if not self.as_of or self.previous_session != previous_trading_day(self.as_of):
            self.day_pct = None
        return self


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
        "yahoo", "fred", "shiller", "finra", "cboe", "treasury", "nyfed", "cnn", "derived"
    ]
    source: str
    source_url: str
    note: str | None = None

    @property
    def monthly(self) -> bool:
        return self.provider in {"shiller", "finra"}

    def expected_month(self, today: date, *, grace: bool = True) -> date:
        """CAPE is dated the first of the month, FINRA the preceding month-end."""
        start = today.replace(day=1)
        # Allow a week for DataHub, and through the third week for FINRA.
        if grace and today.day < (8 if self.provider == "shiller" else 22):
            start = (start - DAY).replace(day=1)
        return start if self.provider == "shiller" else start - DAY

    def can_fallback(self, day: date | None, today: date) -> bool:
        """Limit outage backups separately from the date a new release is due."""
        limit = timedelta(days=70 if self.monthly else 7)
        return day is not None and today - limit <= day <= today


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

PUT_CALL = SeriesInfo(
    "put_call", "TOTALPC", "Put/call ratio", "ratio", "cboe", "Cboe",
    "https://www.cboe.com/markets/us/options/market-statistics/daily",
    "Daily put volume divided by call volume on Cboe. At 1.00, puts and calls traded in equal numbers.",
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

FED_FUNDS = SeriesInfo(
    "fedfunds", "FEDFUNDS", "Monthly federal funds rate", "percent", "fred",
    "Federal Reserve via FRED", "https://fred.stlouisfed.org/series/FEDFUNDS",
)

CAPE = SeriesInfo(
    "cape", "PE10", "Shiller P/E", "multiple", "shiller",
    "Robert Shiller via DataHub", "https://datahub.io/core/s-and-p-500",
    "Monthly observations. The current month's reading is provisional.",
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
MONTHLY_INDICATORS = {info.id: info for info in (CAPE, MARGIN_DEBT)}
OPTIONAL_INDICATORS = {info.id: info for info in (FEAR_GREED, PUT_CALL, SPX, *MONTHLY_INDICATORS.values())}
OPTIONAL_WARNINGS = tuple(info.label + ": " for info in OPTIONAL_INDICATORS.values())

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
    CAPE,
    MARGIN_DEBT,
    SECTOR_BREADTH,
    FEAR_GREED,
    PUT_CALL,
)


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


def valid_price(value: object) -> TypeGuard[int | float]:
    return type(value) in (int, float) and value > 0 and math.isfinite(value)


def valid_ohlc(opening: object, high: object, low: object, close: object) -> bool:
    """Flat candles are valid for short intervals and crypto."""
    return (
        valid_price(opening) and valid_price(high) and valid_price(low) and valid_price(close)
        and low <= opening <= high and low <= close <= high
    )


def _price_row(day: date, close: float, opening, high, low) -> Close | Candle:
    # Older SPX and volatility histories can repeat the close in all four columns.
    # Keep the close even when there's no usable intraday range.
    if low != high and valid_ohlc(opening, high, low, close):
        return Candle(day, close, opening, high, low)
    return day, close


def _volatility_closes(payload: str, today: date) -> PriceHistory:
    closes = {}
    for day, row in official_rows(payload, "DATE", {"CLOSE"}, today):
        close = parse_reading(row["CLOSE"])
        if close is not None and close > 0:
            closes[day] = _price_row(
                day, close, parse_reading(row.get("OPEN")), parse_reading(row.get("HIGH")), parse_reading(row.get("LOW"))
            )
    return sorted(closes.values())


def _effr_rates(payload: str, today: date) -> History:
    rates = {}
    for day, row in official_rows(payload, "Effective Date", {"Rate Type", "Rate (%)"}, today):
        rate = parse_reading(row["Rate (%)"])
        if row["Rate Type"] == "EFFR" and rate is not None:
            rates[day] = rate
    return sorted(rates.items())


def _treasury_curves(payload: str, today: date) -> dict[str, History]:
    yields, spreads = {}, {}
    for day, row in official_rows(payload, "Date", {"2 Yr", "10 Yr"}, today):
        ten, two = parse_reading(row["10 Yr"]), parse_reading(row["2 Yr"])
        if ten is not None:
            yields[day] = ten
            if two is not None:
                spreads[day] = round(ten - two, 6)
    return {"DGS10": sorted(yields.items()), "T10Y2Y": sorted(spreads.items())}


def yahoo_closes(result: dict, now: datetime, *, adjusted: bool = False) -> PriceHistory:
    """Use the same completed sessions for market candles and adjusted backtest prices."""
    meta = result["meta"]
    period = meta.get("currentTradingPeriod")
    regular = period.get("regular") if isinstance(period, dict) else None
    regular_end = regular.get("end") if isinstance(regular, dict) else None
    today = now.astimezone(EASTERN).date()
    close_time = regular_close(today)
    if regular_end:
        exchange_close = datetime.fromtimestamp(regular_end, EASTERN)
        if exchange_close.date() == today:
            close_time = exchange_close
    # A delayed quote can still carry today's partial daily bar after the closing bell.
    last_trade = meta.get("regularMarketTime")
    delayed = last_trade and datetime.fromtimestamp(last_trade, EASTERN) < close_time - timedelta(seconds=1)
    last_day = today - timedelta(days=1) if delayed or now < close_time + CLOSE_GRACE else today

    ohl = None
    if adjusted:
        # Never attach unadjusted highs or lows to a split-adjusted price.
        prices = result["indicators"]["adjclose"][0]["adjclose"]
    else:
        quote = result["indicators"]["quote"][0]
        prices = quote["close"]
        if meta.get("symbol", "").upper() in CHART_SYMBOLS:
            columns = [quote.get(name) for name in ("open", "high", "low")]
            # A shifted column would attach prices to the wrong dates.
            if all(isinstance(col, list) and len(col) == len(prices) for col in columns):
                ohl = columns
    values = {}
    for i, (timestamp, price) in enumerate(zip(result["timestamp"], prices, strict=True)):
        # Windows rejects negative Unix timestamps in datetime.fromtimestamp.
        day = (UNIX_EPOCH + timedelta(seconds=timestamp)).astimezone(EASTERN).date()
        if day <= last_day and valid_price(price):
            values[day] = _price_row(day, price, *(column[i] for column in ohl)) if ohl else (day, float(price))
    return sorted(values.values())


def _equity_history(info: SeriesInfo, client: httpx.Client, now: datetime) -> PriceHistory:
    def fetch(start: int) -> PriceHistory:
        # Yahoo's range=max can silently change the interval to monthly.
        response = client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{info.symbol}",
            params={"period1": start, "period2": int(now.timestamp()), "interval": "1d"},
        )
        result = response.raise_for_status().json()["chart"]["result"][0]
        meta = result["meta"]
        if (not isinstance(meta, dict) or meta.get("currency") != "USD"
                or str(meta.get("symbol", "")).upper() != info.symbol or meta.get("dataGranularity", "1d") != "1d"):
            raise ValueError("Unexpected instrument, currency or interval for a daily U.S. equity quote")
        return yahoo_closes(result, now)

    start = SPX_START if info == SPX else SECTOR_START if info.symbol in SECTORS else 0
    rows = fetch(start)
    # A long history can skip yesterday while already reporting today's close.
    # Retry only a recent gap, and only accept a matching price scale and session.
    if len(rows) < 2 or rows[-1][0] != latest_close_check(now).date():
        return rows
    prior = previous_trading_day(rows[-1][0])
    if rows[-2][0] >= prior or rows[-1][0] - rows[-2][0] > 7 * DAY:
        return rows
    try:
        recent = fetch(int(datetime.combine(prior, OPEN, EASTERN).timestamp()))
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, OverflowError, OSError):
        return rows
    if len(recent) >= 2 and recent[-1][:2] == rows[-1][:2] and recent[-2][0] == prior:
        rows.insert(-1, recent[-2])
    return rows


def _pct(latest: float, baseline: float | None) -> float | None:
    if baseline is None or baseline == 0:
        return None
    return round((latest / baseline - 1) * 100, 5)


def _day_pct(history: History | PriceHistory) -> float | None:
    if len(history) < 2 or history[-2][0] != previous_trading_day(history[-1][0]):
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

    def period_return(start: date) -> float | None:
        # Reject an old baseline when the series has a large gap.
        oldest = start - timedelta(days=7)
        baseline = next(
            (v for day, v in reversed(history) if oldest <= day <= start), None
        )
        return _pct(close, baseline)

    result.as_of = latest_date
    result.day_pct = _day_pct(history)
    if result.day_pct is not None:
        result.previous_session = history[-2][0]
    result.month_pct = period_return(latest_date - relativedelta(months=1))
    result.ytd_pct = period_return(latest_date.replace(month=1, day=1) - DAY)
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
        if not trading_day(day):
            continue
        # A session missing from all eleven feeds never appears in by_day.
        if previous and previous != previous_trading_day(day):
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
    if info.monthly and previous is not None and day is not None:
        prior = day.replace(day=1) - DAY
        if history[-2][0] != (prior.replace(day=1) if info == CAPE else prior):
            previous = None
    points_only = info.unit in {"count", "ratio"} or info.provider == "cnn"
    if points_only and previous is not None and day - history[-2][0] > timedelta(days=7):
        previous = None
    change_pct = None
    if not points_only and value is not None:
        change_pct = _day_pct(history) if info.provider == "yahoo" else _pct(value, previous)
    points = [
        row.observation() if isinstance(row, Candle) else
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
    )


def _has_candle(point: Observation) -> bool:
    return point.low != point.high and valid_ohlc(point.open, point.high, point.low, point.value)


_Price = TypeVar("_Price", Observation, Close | Candle)


def _merge_equity_rows(
    fresh: list[_Price], saved: list[_Price], *, index_revisions: bool = False,
) -> list[_Price] | None:
    """Preserve missing dates on a verified price scale in both disk and hosted snapshots."""
    def close(row: _Price) -> Close:
        return (row.date, row.value) if isinstance(row, Observation) else row[:2]

    def candle(row: _Price) -> bool:
        return _has_candle(row) if isinstance(row, Observation) else isinstance(row, Candle)

    by_day = {close(row)[0]: row for row in fresh}
    if not fresh or len(by_day) != len(fresh):
        return None
    overlap = False
    revised = False
    missing = []
    for prior in saved:
        day, price = close(prior)
        current = by_day.get(day)
        if current is None:
            missing.append(day)
            by_day[day] = prior
        elif close(current)[1] != price:
            revised = True
        else:
            overlap = True
            if not candle(current) and candle(prior):
                by_day[day] = prior
    # A complete replacement can incorporate a split or a correction. A partial
    # one must agree with the saved prices before we splice in older rows.
    if missing and not overlap:
        return None
    if missing and revised:
        # SPX can revise individual closes in a continuous suffix. Require an
        # identical starting close and keep only dates before that anchor.
        first = close(fresh[0])
        if not index_revisions or max(missing) >= first[0] or not any(close(row) == first for row in saved):
            return None
    return [by_day[day] for day in sorted(by_day)]


def merge_equity_history(fresh: MarketIndicator, saved: MarketIndicator) -> MarketIndicator | None:
    if fresh.id != saved.id or not fresh.history_matches_latest or (saved.as_of and fresh.as_of < saved.as_of):
        return None
    history = _merge_equity_rows(fresh.history, saved.history, index_revisions=fresh.id == SPX.id)
    if history is None:
        return None
    updates = {"history": history}
    if len(history) >= 2 and history[-2].date == previous_trading_day(history[-1].date):
        latest, previous = history[-1].value, history[-2].value
        updates.update(change=round(latest - previous, 6), change_pct=_pct(latest, previous))
    return fresh.model_copy(update=updates)


def supplement_spx(series: MarketIndicator, candidates: Iterable[Observation]) -> MarketIndicator:
    """Fill missing ranges without changing the snapshot's dates, closes or price scale."""
    missing = {(p.date, p.value): i for i, p in enumerate(series.history) if not _has_candle(p)}
    if not missing:
        return series
    history = series.history.copy()
    for point in candidates:
        index = missing.get((point.date, point.value))
        if index is not None and _has_candle(point):
            history[index] = point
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
                repaired = supplement_spx(series, (row.observation() for row in rows if isinstance(row, Candle)))
            except OSError:
                repaired = series
            # Cache even a failed repair so a provider outage cannot turn
            # every request into another century-long history download.
            ttl = timedelta(hours=6) if all(_has_candle(p) for p in repaired.history[-252:]) else timedelta(minutes=5)
            self._spx_repair = series, repaired, now + ttl
            return repaired

    def snapshot(
        self, *, now: datetime | None = None, only: set[str] | None = None, previous: MarketSnapshot | None = None,
    ) -> MarketSnapshot:
        """Fetch the full dashboard or retry specific delayed feeds."""
        with self._lock:
            now = now or datetime.now(UTC)
            if (
                only is None and self._snapshot is not None
                and self._valid_until is not None
                and self._snapshot.as_of >= latest_close_check(now)
                and self._snapshot.as_of <= now < self._valid_until
            ):
                return self._snapshot
            selected = [info for info in INDICATORS if only is None or info.id in only]
            sectors = ([_equity(ticker, name) for ticker, name in SECTORS.items()]
                       if SECTOR_BREADTH in selected else [])
            sources = [info for info in selected if info.provider != "derived"] + sectors
            self._curves = None

            def load(info: SeriesInfo):
                if info == PUT_CALL and previous is not None:
                    # A cold worker can reuse every daily report since the bundled archive.
                    prior = next((s.history for s in previous.indicators if s.id == info.id), [])
                    return info, *self._series(info, None, now, prior=prior)
                # The overnight retry can run less than six hours after the first check.
                if only is not None and info.monthly:
                    return info, *self._series(info, None, now, recheck=True)
                return self._published_series(info, None, now)

            with ThreadPoolExecutor(max_workers=6) as workers:
                results = list(workers.map(load, sources))
            histories = {info.id: (info, history) for info, history, _ in results}
            warnings = [warning for _, _, warning in results if warning]
            sentiment = histories[FEAR_GREED.id][1] if FEAR_GREED.id in histories else []
            if sentiment:
                latest = sentiment[-1][0]
                today = now.astimezone(EASTERN).date()
                if today - latest > timedelta(days=4) or any(
                    s in histories and histories[s][1] and histories[s][1][-1][0] > latest for s in ("spy", "qqq")
                ):
                    warnings.append(f"{FEAR_GREED.label}: latest source observation is dated {latest}.")
            if sectors:
                closes = [histories[info.id][1] for info in sectors]
                breadth = _sector_breadth(closes)
                histories[SECTOR_BREADTH.id] = (SECTOR_BREADTH, breadth)
                if not breadth:
                    warnings.append("Sector breadth unavailable. All 11 ETFs need 50 matching sessions.")
                elif any(rows and rows[-1][0] > breadth[-1][0] for rows in closes):
                    warnings.append(f"Sector breadth uses the latest complete 50-session window ending {breadth[-1][0]}.")
            snapshot = MarketSnapshot(
                as_of=now,
                indicators=[_indicator(*histories[info.id]) for info in selected],
                sectors=[_sector(*histories[info.id]) for info in sectors],
                warnings=warnings,
            )
            if only is None:
                self._snapshot = snapshot
                self._valid_until = now + timedelta(seconds=60 if warnings else 300)
            return snapshot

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
        self, info: SeriesInfo, client: httpx.Client | None, now: datetime, *, recheck: bool = False,
        prior: list[Observation] | None = None,
    ) -> tuple[SeriesHistory, str | None]:
        series_key = f"{info.provider}:{info.symbol}"
        equity = info.provider == "yahoo"
        monthly = info.monthly
        candles = ((info.provider == "cboe" and info.symbol in CBOE_HISTORIES)
                   or (equity and info.symbol in CHART_SYMBOLS))
        # A warm close-only cache should not delay fetching the first OHLC series.
        # Keep its closes available if the source is offline during the upgrade.
        version = 3 if candles else 1 if monthly else 2
        keys = [f"v{v}:{series_key}" for v in range(version, 0, -1)]
        today = now.astimezone(EASTERN).date()
        fresh_seconds = 6 * 3600 if monthly else 900
        fallback_seconds = (45 if monthly else 7) * 86400
        close_check = latest_close_check(now)
        session_bound = equity or info.provider in {"cboe", "cnn", "treasury"}

        def cached(max_age: float | None, *, current_window: bool = False, allow_legacy: bool = False) -> SeriesHistory:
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
                return saved if saved and info.can_fallback(saved[-1][0], today) else []
            try:
                if info == PUT_CALL:
                    values = {date.fromisoformat(day): value for day, value in rows if valid_price(value)}
                    return put_call.with_archive(close_check.date(), {
                        day: v for day, v in values.items() if trading_day(day)
                    })
                if candles:
                    restored = []
                    for raw_day, value, *ohl in rows:
                        day, close = date.fromisoformat(raw_day), float(value)
                        if day <= today and valid_price(close):
                            restored.append(_price_row(day, close, *ohl) if len(ohl) == 3 else (day, close))
                    return restored
                return [(date.fromisoformat(day), float(value)) for day, value in rows]
            except (ValueError, TypeError, OverflowError):
                return []

        close_age = (now - close_check).total_seconds()
        if equity and today.weekday() >= 5:
            fresh_seconds = 3600
        history = [] if recheck else cached(fresh_seconds, current_window=session_bound)
        if not recheck and not history and info == MARGIN_DEBT:
            # Once the latest completed month has arrived, no newer month is possible yet.
            saved = cached(fallback_seconds)
            if saved and saved[-1][0] == info.expected_month(today, grace=False):
                return saved, None
        if session_bound and history and history[-1][0] < close_check.date() and 300 < close_age <= 7200:
            # Check a lagging daily feed every five minutes around closing time.
            history = cached(300, current_window=True)
        if not history:
            # Keep older Cboe reports while enforcing freshness on the last reading.
            saved = cached(None if info == PUT_CALL else fallback_seconds, allow_legacy=True)
            through = put_call.archive_end() if info == PUT_CALL else date.min
            known = None
            if info == PUT_CALL:
                known = {p.date: p.value for p in prior or ()
                         if through < p.date <= close_check.date() and trading_day(p.date) and valid_price(p.value)}
                known.update((row[0], row[1]) for row in saved if row[0] > through)
            try:
                history = self._download(info, client, now, known)
                if not history:
                    raise ValueError("No valid observations")
                if info.provider == "cnn" and not info.can_fallback(history[-1][0], today):
                    raise ValueError("Outdated sentiment feed")
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, OverflowError, csv.Error):
                if saved and (not (monthly or info == PUT_CALL) or info.can_fallback(saved[-1][0], today)):
                    return saved, f"{info.label}: source unavailable; showing saved observations."
                return [], f"{info.label}: data unavailable from {info.source}."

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
            if info.symbol in CHART_SYMBOLS and saved:
                merged = _merge_equity_rows(history, saved, index_revisions=info == SPX)
                if merged is None:
                    return saved, f"{info.label}: incomplete history with unverified prices. Showing saved observations."
                history = merged
            elif info.id in OPTIONAL_INDICATORS and info != PUT_CALL and saved:
                # A partial file with a current last row must not truncate prior history.
                by_date = {row[0]: row for row in saved}
                by_date.update((row[0], row) for row in history)
                history = sorted(by_date.values())
            # The immutable prefix is already on disk. Cache only subsequent daily reports.
            to_cache = [row for row in history if row[0] > through] if info == PUT_CALL else history
            rows = [(row[0].isoformat(), *row[1:]) for row in to_cache]
            data = {"close_check": close_check.isoformat(), "rows": rows} if session_bound else rows
            self.cache.put_json("market", keys[0], data)

        if info == PUT_CALL:
            if not info.can_fallback(history[-1][0], today):
                return [], f"{info.label}: data unavailable from {info.source}."
            expected = close_check.date()
        else:
            expected = info.expected_month(today) if monthly else today - 7 * DAY
        if history[-1][0] < expected:
            return history, f"{info.label}: latest source observation is dated {history[-1][0]}."
        return history, None

    def _download(
        self, info: SeriesInfo, client: httpx.Client | None, now: datetime, known: dict[date, float] | None = None,
    ) -> SeriesHistory:
        if client is None:
            client = market_client.get()
        today = now.astimezone(EASTERN).date()

        def csv_text(url: str, **params: str) -> str:
            return client.get(url, params=params).raise_for_status().text

        if info == MARGIN_DEBT:
            return margin_debt(client, today)
        if info.provider == "cnn":
            return _fear_greed(csv_text(FEAR_GREED_CSV), today)
        if info == PUT_CALL:
            return put_call.put_call_history(client, latest_close_check(now).date(), known or {})
        if info.provider == "cboe":
            return _volatility_closes(csv_text(CBOE_HISTORIES[info.symbol]), latest_close_check(now).date())
        if info.provider == "nyfed":
            text = csv_text(NYFED_EFFR_CSV, startDate="2000-01-01", endDate=today.isoformat())
            return _effr_rates(text, today)
        if info.provider == "treasury":
            # Both Treasury indicators come from the same published curve for each day.
            with self._treasury_lock:
                if self._curves is None:
                    text = csv_text(TREASURY_CSV, **TREASURY_PARAMS)
                    self._curves = _treasury_curves(text, today)
                return self._curves[info.symbol]
        if info.provider == "shiller":
            return read_history_csv(csv_text(CAPE_CSV), "Date", "PE10", today)
        if info.provider == "fred":
            if is_serverless():
                return daily_history(client, info.symbol, today)
            return read_history_csv(csv_text(FRED_CSV, id=info.symbol), "observation_date", info.symbol, today)
        return _equity_history(info, client, now)
