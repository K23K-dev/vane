"""Common U.S. equity and ETF option chain rules for online providers."""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from typing import ClassVar, Generic, Literal, TypeVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

EASTERN = ZoneInfo("America/New_York")
MAX_ROWS = 120
YAHOO_SOURCE = "Yahoo Finance via yfinance"
Side = Literal["put", "call"]

# ETF and ETN options with an extra 15 minutes in the regular session.
# https://nasdaqtrader.com/Trader.aspx?id=optionshours
LATE_CLOSE_FUNDS = frozenset("""
    DBA DBB DBC DBO DIA DRAM EEM EFA EWY EWZ FXI GLD HYG IBIT IEF IVV IWM IWN IWO
    IYR KBE KRE KWEB LQD MDY MOO OEF QQQ RSP SLV SMH SOXL SOXX SPY SVIX SVXY TIP
    TLT UNG UUP UVIX UVXY VIXM VIXY VOO VXX VXZ XHB XLB XLC XLE XLF XLI XLK XLP
    XLRE XLU XLV XLY XME XOP XRT
""".split())


def normalize_ticker(value: str) -> str:
    """Canonicalize share classes before constructing provider URLs and cache paths."""
    symbol = value.strip()
    if not re.fullmatch(r"[A-Za-z]{1,5}(?:[.-][A-Za-z])?", symbol):
        raise ValueError("Enter a U.S. stock or ETF ticker such as AAPL, SPY or BRK.B.")
    return symbol.upper().replace(".", "-")


def occ_root(ticker: str) -> str:
    return ticker.replace("-", "")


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


RowT = TypeVar("RowT", bound=OptionRow)


class OptionSnapshot(BaseModel, ABC, Generic[RowT]):
    side: ClassVar[Side]
    ticker: str = "QQQ"
    asset_type: Literal["ETF", "EQUITY"] | None = None
    source: str = YAHOO_SOURCE
    fetched_at: datetime
    spot: float | None = None
    spot_as_of: datetime | None = None
    quote_as_of: datetime | None = None
    quote_kind: Literal["end_of_day", "delayed"] | None = None
    quote_date: date | None = None
    quote_issue: str | None = None
    quote_setup_required: bool = False
    quote_fallback: bool = False
    quote_cached: bool = False
    expirations: list[date] = Field(default_factory=list)
    expiry: date | None = None
    dte: int | None = None
    warnings: list[str] = Field(default_factory=list)

    @property
    @abstractmethod
    def rows(self) -> list[RowT]: ...

    def has_quotes(self) -> bool:
        return any(row.bid and row.ask and 0 < row.bid <= row.ask for row in self.rows)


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


def quote_number(value: object, *, positive: bool = False) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        return None
    return number


def quote_count(value: object) -> int | None:
    number = quote_number(value)
    return int(number) if number is not None and number.is_integer() else None


def regular_close(day: date) -> datetime:
    # Listed U.S. expiries omit full holidays. These recurring short sessions
    # close at 1 p.m. ET (eligible ETF options can trade another 15 minutes).
    short = (day.month, day.day) in {(7, 3), (12, 24)} or (
        day.month == 11 and day.weekday() == 4 and 23 <= day.day <= 29
    )
    return datetime.combine(day, time(13 if short else 16), EASTERN)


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
    return [ordered[round(i * last / (MAX_ROWS - 1))] for i in range(MAX_ROWS)]
