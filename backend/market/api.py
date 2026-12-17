from datetime import date
from functools import lru_cache
from itertools import islice
from operator import attrgetter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from backend.cache import DiskCache
from backend.market.bitcoin import bitcoin
from backend.market.crypto_sentiment import crypto_sentiment
from backend.market.indicators import VXO, MarketIndicator, MarketService, MarketSnapshot, Observation, _indicator
from backend.market.intraday import Intraday, TiingoFeed, YahooFeed
from backend.market.macro import MacroSnapshot, macro_snapshot
from backend.market.vxo import vxo_history
from backend.settings import Settings, tiingo_token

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
    prior_highs: dict[str, Observation]
    intraday_enabled: bool = Field(default=False, exclude_if=lambda value: not value)


def _feed(request: Request) -> TiingoFeed | YahooFeed | None:
    feed = getattr(request.app.state, "intraday", None)
    if isinstance(feed, YahooFeed):
        return feed
    # Local Tiingo credentials must never be used on remote requests.
    if (request.client and request.client.host in {"127.0.0.1", "::1"}
            and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
            and request.headers.get("sec-fetch-site") != "cross-site"):
        return feed
    return None


@router.get("/api/market/intraday", include_in_schema=False)
def intraday(request: Request, response: Response) -> Intraday:
    response.headers["Cache-Control"] = "private, no-store"
    feed = _feed(request)
    if feed is None:
        raise HTTPException(status_code=404)
    return feed.read() if isinstance(feed, YahooFeed) else feed.read(tiingo_token())


@router.get("/api/macro")
def macro(service: Annotated[MarketService, Depends(market_service)]) -> MacroSnapshot:
    snapshot = macro_snapshot(service.cache)
    if snapshot is None:
        raise HTTPException(status_code=503, detail="Macro data unavailable", headers={"Retry-After": "300"})
    return snapshot


@router.get("/api/market", response_model=MarketSnapshot)
def market(snapshot: Snapshot) -> MarketSnapshot:
    return snapshot


@router.get("/api/market/summary")
def summary(snapshot: Snapshot, request: Request) -> MarketSummary:
    feed = _feed(request)
    indicators = []
    partial = []
    prior_highs = {}
    for series in snapshot.indicators:
        limit = 63 if series.id in {"spy", "qqq"} else 28
        if len(series.history) <= limit:
            indicators.append(series)
            continue
        partial.append(series.id)
        # Seed the first visible drawdown with only the omitted closes. A record
        # inside the sparkline must not change the drawdowns before it.
        if series.id in {"spy", "qqq", "spx"}:
            # Scan newest first to win ties without copying decades of prices.
            omitted = islice(reversed(series.history), limit, None)
            peak = max(omitted, key=attrgetter("value"))
            prior_highs[series.id] = Observation(date=peak.date, value=peak.value)
        tail = [Observation(date=p.date, value=p.value, rating=p.rating) for p in series.history[-limit:]]
        indicators.append(series.model_copy(update={"history": tail}))
    return MarketSummary(
        as_of=snapshot.as_of, indicators=indicators, sectors=snapshot.sectors,
        warnings=snapshot.warnings, partial_history=partial, prior_highs=prior_highs,
        intraday_enabled=isinstance(feed, YahooFeed) or bool(feed and tiingo_token()),
    )


# Only Signals needs this fixed archive. Keep the live VIX series and its percentiles separate.
@router.get("/api/market/history/vxo")
def historical_volatility(service: Annotated[MarketService, Depends(market_service)]) -> MarketIndicator:
    rows = vxo_history(service.cache)
    if not rows:
        raise HTTPException(status_code=503, detail="VXO history unavailable")
    return _indicator(VXO, rows)


@router.get("/api/market/history/{indicator_id}")
def history(indicator_id: str, snapshot: Snapshot, response: Response) -> MarketIndicator:
    for series in snapshot.indicators:
        if series.id == indicator_id:
            # Match the summary's JSON timestamp, including the UTC "Z" suffix.
            response.headers["X-Market-Snapshot"] = snapshot.model_dump(mode="json", include={"as_of"})["as_of"]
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
    high_all: float | None = None


@router.get("/api/crypto/{indicator_id}")
def crypto_preview(series: Annotated[MarketIndicator, Depends(crypto_history)]) -> CryptoPreview:
    # A missing daily high can hide the true peak. Require the full BTC archive.
    points = series.history
    preview = CryptoPreview(series=series.model_copy(update={"history": points[-28:]}))
    if (series.id == "btc" and series.value is not None and points and points[0].date <= date(2014, 9, 17)
            and points[-1].date == series.as_of and points[-1].value == series.value):
        peak = 0.0
        for i, point in enumerate(points):
            if point.high is None or point.high < point.value or (point.date - points[0].date).days != i:
                return preview
            peak = max(peak, point.high)
        preview.high_all = peak
    return preview
