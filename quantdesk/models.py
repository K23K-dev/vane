from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SecurityMatch(BaseModel):
    ticker: str
    company_name: str
    cik: str
    exchange: str | None = None


class SearchResponse(BaseModel):
    query: str
    results: list[SecurityMatch]
    source: str = "SEC company_tickers_exchange.json"
    fetched_at: datetime


class PriceBar(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int = Field(ge=0)


class InsiderEvent(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    id: str
    accession_number: str
    filing_url: str
    form: str
    code: Literal["P", "S"]
    side: Literal["purchase", "sale"]
    transaction_date: date
    filing_date: date
    accepted_at: datetime | None = None
    marker_date: date
    insider_name: str
    owner_keys: list[str] = Field(default_factory=list)
    role: str
    security_title: str
    shares: float | None = None
    price: float | None = None
    value: float | None = None
    post_transaction_shares: float | None = None
    ownership: str | None = None
    nature_of_ownership: str | None = None
    derivative: bool


class ChartResponse(BaseModel):
    ticker: str
    company_name: str
    cik: str
    exchange: str | None = None
    currency: str = "USD"
    as_of: date | None = None
    fetched_at: datetime
    sources: dict[str, str]
    warnings: list[str]
    prices: list[PriceBar]
    events: list[InsiderEvent]
    total_event_count: int | None = Field(default=None, ge=0)
    events_truncated: bool = False


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "disclosed-api"
    version: str
    time: datetime
