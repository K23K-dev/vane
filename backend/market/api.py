from datetime import date
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.cache import DiskCache
from backend.market.bitcoin import bitcoin
from backend.market.crypto_sentiment import crypto_sentiment
from backend.market.indicators import VXO, MarketIndicator, MarketService, MarketSnapshot, Observation, _indicator
from backend.market.vxo import vxo_history
from backend.settings import Settings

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
        limit = 340 if series.id in {"spy", "qqq", "spx"} else 28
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


# Only Signals needs this fixed archive. Keep the live VIX series and its percentiles separate.
@router.get("/api/market/history/vxo")
def historical_volatility(service: Annotated[MarketService, Depends(market_service)]) -> MarketIndicator:
    rows = vxo_history(service.cache)
    if not rows:
        raise HTTPException(status_code=503, detail="VXO history unavailable")
    return _indicator(VXO, rows)


@router.get("/api/market/history/{indicator_id}")
def history(indicator_id: str, snapshot: Snapshot) -> MarketIndicator:
    for series in snapshot.indicators:
        if series.id == indicator_id:
            return series
    raise HTTPException(status_code=404, detail="Unknown market indicator")


# Crypto trades on weekends, so neither route depends on the weekday equity snapshot.
@router.get("/api/crypto/{indicator_id}/history")
def crypto_history(
    indicator_id: str, service: Annotated[MarketService, Depends(market_service)],
) -> MarketIndicator:
    if indicator_id == "btc":
        return bitcoin(service.cache)
    if indicator_id == "crypto_fear_greed":
        return crypto_sentiment(service.cache)
    raise HTTPException(status_code=404, detail="Unknown crypto indicator")


class CryptoPreview(BaseModel):
    series: MarketIndicator
    high_52w: float | None = None
    high_all: float | None = None


@router.get("/api/crypto/{indicator_id}")
def crypto_preview(series: Annotated[MarketIndicator, Depends(crypto_history)]) -> CryptoPreview:
    # Only send sparkline points until a chart is opened. A missing high can hide
    # the real peak, so require uninterrupted daily coverage over each window.
    points = series.history
    preview = CryptoPreview(series=series.model_copy(update={"history": points[-28:]}))
    if series.id == "btc" and series.value is not None and points:
        peak = 0.0
        for i, point in enumerate(reversed(points), 1):
            if point.high is None or (points[-1].date - point.date).days != i - 1:
                break
            peak = max(peak, point.high)
            if i == 52 * 7:
                preview.high_52w = peak
            if point.date <= date(2014, 9, 17):
                preview.high_all = peak
    return preview
