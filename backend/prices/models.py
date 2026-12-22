from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from backend.market.sessions import regular_close

ChartRange = Literal["1y", "3y", "5y", "max"]


class SecurityMatch(BaseModel):
    ticker: str
    company_name: str
    exchange: str | None = None


class SearchResponse(BaseModel):
    query: str
    results: list[SecurityMatch]
    source: str = "Yahoo Finance"
    fetched_at: datetime


class PriceBar(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int = Field(ge=0)
    # Recompute for existing cached bars too. A short day is valid for price,
    # but its volume cannot be compared directly with a full trading session.
    short_session: bool = Field(
        default_factory=lambda row: regular_close(row["date"]).hour < 16,
        exclude_if=lambda short: not short,
    )


@dataclass(frozen=True, slots=True)
class PriceHistoryResult:
    bars: tuple[PriceBar, ...]
    source: str
    currency: str
    warnings: tuple[str, ...] = ()


class PriceProvider(Protocol):
    def history(self, ticker: str, chart_range: ChartRange) -> PriceHistoryResult: ...


class ChartResponse(BaseModel):
    ticker: str
    company_name: str
    exchange: str | None = None
    currency: str = "USD"
    as_of: date | None = None
    completed_session: date | None = None
    previous_session: date | None = None
    next_session: date | None = None
    refresh_at: datetime | None = None
    fetched_at: datetime
    sources: dict[str, str]
    warnings: list[str]
    prices: list[PriceBar]
