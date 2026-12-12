from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from quantdesk.cache import DiskCache
from quantdesk.market import MarketIndicator, MarketService, MarketSnapshot, Observation
from quantdesk.settings import Settings

router = APIRouter()


@lru_cache(maxsize=1)
def market_service() -> MarketService:
    return MarketService(DiskCache(Settings.from_env().cache_dir))


def market_snapshot(
    service: Annotated[MarketService, Depends(market_service)],
) -> MarketSnapshot:
    return service.snapshot()


Snapshot = Annotated[MarketSnapshot, Depends(market_snapshot)]


class MarketSummary(MarketSnapshot):
    partial_history: list[str]


@router.get("/api/market", response_model=MarketSnapshot)
def market(snapshot: Snapshot) -> MarketSnapshot:
    return snapshot


@router.get("/api/market/summary")
def summary(snapshot: Snapshot) -> MarketSummary:
    indicators = []
    partial = []
    for series in snapshot.indicators:
        # Drawdown sparklines need 63 sessions, each with a prior 52-week window.
        limit = 340 if series.id in {"spy", "qqq"} else 28
        if len(series.history) <= limit:
            indicators.append(series)
            continue
        partial.append(series.id)
        tail = [Observation(date=p.date, value=p.value, rating=p.rating) for p in series.history[-limit:]]
        indicators.append(series.model_copy(update={"history": tail}))
    return MarketSummary(
        as_of=snapshot.as_of, indicators=indicators, sectors=snapshot.sectors,
        warnings=snapshot.warnings, partial_history=partial,
    )


@router.get("/api/market/history/{indicator_id}")
def history(indicator_id: str, snapshot: Snapshot) -> MarketIndicator:
    for series in snapshot.indicators:
        if series.id == indicator_id:
            return series
    raise HTTPException(status_code=404, detail="Unknown market indicator")
