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


class DiscoverItem(BaseModel):
    """One issuer/accession/owner/side aggregate from the Discover feed."""

    model_config = ConfigDict(allow_inf_nan=False)

    id: str
    ticker: str
    company_name: str
    cik: str
    exchange: str | None = None
    accession_number: str
    filing_url: str
    form: str
    filing_date: date
    accepted_at: datetime | None = None
    code: Literal["P", "S"]
    side: Literal["purchase", "sale"]
    transaction_date_start: date
    transaction_date_end: date
    insider_name: str
    owner_keys: list[str] = Field(default_factory=list)
    role: str
    security_titles: list[str] = Field(default_factory=list)
    transaction_count: int = Field(ge=1)
    combined_value: float | None = None
    combined_shares: float | None = None
    weighted_price: float | None = None
    ownership: str | None = None
    derivative: bool | None = None
    cluster_size: int = Field(
        ge=0,
        description=("Distinct reporting owners named in the filing's ownership XML."),
    )


class DiscoverResponse(BaseModel):
    fetched_at: datetime
    source: str = "SEC EDGAR Current Filings Atom and Form 4 ownership XML"
    side: Literal["both", "purchase", "sale"]
    official_filing_date: date | None = None
    as_of_accepted_at: datetime | None = None
    feed_pages_loaded: int = Field(ge=0)
    entries_seen: int = Field(ge=0)
    unique_filings_found: int = Field(ge=0)
    filings_considered: int = Field(ge=0)
    filings_loaded: int = Field(ge=0)
    filings_failed: int = Field(ge=0)
    scope_complete: bool
    latest_prefix_complete: bool
    stop_reason: Literal[
        "feed_exhausted",
        "limit_satisfied",
        "safety_limit",
        "feed_failure",
        "malformed_feed",
        "official_date_changed",
        "order_regression",
        "filing_failure",
        "systemic_filing_failure",
        "unresolved_amendment",
    ]
    items_truncated: bool
    warnings: list[str] = Field(default_factory=list)
    items: list[DiscoverItem] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "disclosed-api"
    version: str
    time: datetime
