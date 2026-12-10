from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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


class ChartResponse(BaseModel):
    ticker: str
    company_name: str
    exchange: str | None = None
    currency: str = "USD"
    as_of: date | None = None
    fetched_at: datetime
    sources: dict[str, str]
    warnings: list[str]
    prices: list[PriceBar]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "disclosed-api"
    version: str
    time: datetime
