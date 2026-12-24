"""Common U.S. equity and ETF option chain rules for online providers."""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import ClassVar, Generic, Literal, TypeVar

from pydantic import AwareDatetime, BaseModel, Field

from backend.market.sessions import regular_close

MAX_ROWS = 120
YAHOO_SOURCE = "Yahoo Finance via yfinance"
Side = Literal["put", "call"]

# ETF and ETN options with an extra 15 minutes in the regular session.
# https://nasdaqtrader.com/Trader.aspx?id=optionshours
LATE_CLOSE_FUNDS = frozenset((
    "DBA", "DBB", "DBC", "DBO", "DIA", "DRAM", "EEM", "EFA", "EWY", "EWZ",
    "FXI", "GLD", "HYG", "IBIT", "IEF", "IVV", "IWM", "IWN", "IWO", "IYR",
    "KBE", "KRE", "KWEB", "LQD", "MDY", "MOO", "OEF", "QQQ", "RSP", "SLV",
    "SMH", "SOXL", "SOXX", "SPY", "SVIX", "SVXY", "TIP", "TLT", "UNG", "UUP",
    "UVIX", "UVXY", "VIXM", "VIXY", "VOO", "VXX", "VXZ", "XHB", "XLB", "XLC",
    "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "XME",
    "XOP", "XRT",
))


def normalize_ticker(value: str) -> str:
    """Canonicalize share classes before constructing provider URLs and cache paths."""
    symbol = value.strip()
    if not re.fullmatch(r"[A-Za-z]{1,5}(?:[.-][A-Za-z])?", symbol):
        raise ValueError("Enter a U.S. stock or ETF ticker such as AAPL, SPY or BRK.B.")
    return symbol.upper().replace(".", "-")


def occ_prefix(ticker: str, expiry: date, side: Side) -> str:
    return f"{ticker.replace('-', '')}{expiry:%y%m%d}{side[0].upper()}"


def occ_symbol(prefix: str, strike: float) -> str | None:
    """Standard OCC strikes fit eight digits in thousandths of a dollar."""
    if not 0.001 <= strike <= 99_999.999:
        return None
    scaled = strike * 1000
    mills = round(scaled)
    if not math.isclose(scaled, mills, rel_tol=0, abs_tol=1e-6):
        return None
    return f"{prefix}{mills:08d}"


class OptionRow(BaseModel):
    symbol: str
    strike: float
    bid: float | None = None
    ask: float | None = None
    iv: float | None = None
    delta: float | None = None
    volume: int | None = None
    open_interest: int | None = None
    last_price: float | None = None
    last_trade_at: datetime | None = None


class CallRow(OptionRow):
    """Calls use only the provider's IV."""


class PutRow(OptionRow):
    trade_iv_estimate: float | None = None
    trade_spot: float | None = None
    trade_dte: float | None = None
    trade_rate: float | None = None
    trade_dividend: float | None = None


def two_sided(row: OptionRow) -> bool:
    return row.bid is not None and row.ask is not None and 0 < row.bid <= row.ask


class StraddleMove(BaseModel):
    strike: float
    premium: float
    lower: float
    upper: float


class StrikeMetrics(BaseModel):
    strike: float
    call_iv: float | None
    put_iv: float | None
    call_volume: int | None
    put_volume: int | None
    call_oi: int | None
    put_oi: int | None


class ChainAnalytics(BaseModel):
    move: StraddleMove | None
    strikes: list[StrikeMetrics]


RowT = TypeVar("RowT", bound=OptionRow)


class OptionSnapshot(BaseModel, ABC, Generic[RowT]):
    side: ClassVar[Side]
    ticker: str = "QQQ"
    asset_type: Literal["ETF", "EQUITY"] | None = None
    source: str = YAHOO_SOURCE
    fetched_at: AwareDatetime
    spot: float | None = None
    spot_as_of: datetime | None = None
    quote_as_of: AwareDatetime | None = None
    quote_kind: Literal["end_of_day", "delayed"] | None = None
    quote_date: date | None = None
    quote_issue: str | None = None
    quote_setup_required: bool = False
    quote_fallback: bool = False
    quote_cached: bool = False
    refresh_after: AwareDatetime | None = Field(default=None, exclude_if=lambda value: value is None)
    analytics: ChainAnalytics | None = Field(default=None, exclude_if=lambda value: value is None)
    expirations: list[date] = Field(default_factory=list)
    expiry: date | None = None
    dte: int | None = None
    warnings: list[str] = Field(default_factory=list)

    @property
    @abstractmethod
    def rows(self) -> list[RowT]: ...

    def has_quotes(self) -> bool:
        return any(map(two_sided, self.rows))


class PutSnapshot(OptionSnapshot[PutRow]):
    side: ClassVar[Side] = "put"
    puts: list[PutRow] = Field(default_factory=list)

    @property
    def rows(self) -> list[PutRow]:
        return self.puts


class CallSnapshot(OptionSnapshot[CallRow]):
    side: ClassVar[Side] = "call"
    calls: list[CallRow] = Field(default_factory=list)

    @property
    def rows(self) -> list[CallRow]:
        return self.calls


SnapshotT = TypeVar("SnapshotT", PutSnapshot, CallSnapshot)


def quote_number(value: object, *, positive: bool = False) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        return None
    return number


def quote_count(value: object) -> int | None:
    number = quote_number(value)
    return int(number) if number is not None and number.is_integer() and number < 2**53 else None


def options_close(day: date, ticker: str = "QQQ") -> datetime:
    return regular_close(day) + timedelta(minutes=15 if ticker in LATE_CLOSE_FUNDS else 0)


def default_expiry(expirations: list[date], today: date) -> date:
    target = today + timedelta(days=30)
    return min(expirations, key=lambda day: abs(day - target))


def in_strike_range(strike: float, spot: float | None, side: Side = "put") -> bool:
    if spot is None:
        return True
    lower, upper = (0.95, 1.2) if side == "call" else (0.8, 1.05)
    return lower * spot <= strike <= upper * spot


def sorted_strikes(rows: Iterable[RowT]) -> list[RowT]:
    """Space large chains evenly across strikes, keeping both endpoints."""
    ordered = sorted(rows, key=lambda row: row.strike)
    if len(ordered) <= MAX_ROWS:
        return ordered
    last = len(ordered) - 1
    sampled = [ordered[round(i * last / (MAX_ROWS - 1))] for i in range(MAX_ROWS)]
    # Sampling must not turn a quoted chain into an unquoted one.
    if not any(map(two_sided, sampled)):
        quote = next((row for row in ordered if two_sided(row)), None)
        if quote is not None:
            nearest = min(range(1, MAX_ROWS - 1), key=lambda i: abs(sampled[i].strike - quote.strike))
            sampled[nearest] = quote
    return sampled
