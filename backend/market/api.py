import asyncio
import json
from datetime import date, datetime
from functools import lru_cache, partial
from itertools import islice
from operator import attrgetter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.cache import DiskCache
from backend.health import observe, observe_market
from backend.market.bitcoin import BTC_START, bitcoin
from backend.market.crypto_sentiment import crypto_sentiment
from backend.market.indicators import (
    MONTHLY_INDICATORS,
    VXO,
    MarketIndicator,
    MarketService,
    MarketSnapshot,
    Observation,
    _indicator,
)
from backend.market.intraday import Intraday, TiingoFeed, YahooFeed
from backend.market.macro import MacroSnapshot, macro_snapshot
from backend.market.sessions import EASTERN, latest_close
from backend.market.vxo import vxo_history
from backend.settings import Settings, tiingo_token

router = APIRouter()
# Full histories for these charts are published separately. The CTA preview
# needs a year of prior SPX closes for its 28 daily scores.
CHART_PREVIEWS = {"spy": 63, "qqq": 63, "spx": 252 + 28}


@lru_cache(maxsize=1)
def market_service() -> MarketService:
    return MarketService(DiskCache(Settings.from_env().cache_dir))


def market_snapshot(
    service: Annotated[MarketService, Depends(market_service)],
) -> MarketSnapshot:
    snapshot = service.snapshot()
    observe_market(snapshot)
    return snapshot


Snapshot = Annotated[MarketSnapshot, Depends(market_snapshot)]


class MarketSummary(MarketSnapshot):
    partial_history: list[str]
    prior_highs: dict[str, Observation]
    stale_monthly: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    history_start: dict[str, date] = Field(default_factory=dict, exclude_if=lambda value: not value)
    expected_session: date | None = Field(default=None, exclude_if=lambda value: value is None)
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


async def _quote_events(read):
    """Send each completed part once. Slow clients never hold the shared feed lock."""
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    common = {"configured", "source", "session", "previous_session"}

    def publish(batch: Intraday, symbol: str):
        if symbol == "sectors":
            fields = common | {"sectors", "sector_as_of"}
        else:
            fields = dict.fromkeys(common, True)
            fields.update(bars={symbol}, previous_closes={symbol})
        frame = batch.model_dump_json(include=fields)
        if not loop.is_closed():
            loop.call_soon_threadsafe(events.put_nowait, frame)

    async def refresh():
        try:
            return await asyncio.to_thread(read, publish=publish)
        finally:
            events.put_nowait(None)

    task = asyncio.create_task(refresh())
    try:
        streamed = False
        while (frame := await events.get()) is not None:
            streamed = True
            yield f"data: {frame}\n\n"
        result = await task
        # A cache hit has no incremental frames. Return the entire batch once.
        final = result.model_dump(mode="json", include=common | {"warning"} if streamed else None)
        final["done"] = True
        yield "data: " + json.dumps(final, separators=(",", ":"), allow_nan=False) + "\n\n"
    finally:
        task.cancel()


@router.get("/api/market/intraday", include_in_schema=False, response_model=Intraday)
def intraday(request: Request, response: Response, stream: bool = False) -> Intraday | StreamingResponse:
    response.headers["Cache-Control"] = "private, no-store"
    feed = _feed(request)
    if feed is None:
        raise HTTPException(status_code=404)
    fetch = feed.read if isinstance(feed, YahooFeed) else partial(feed.read, tiingo_token())

    def read(**kwargs):
        batch = fetch(**kwargs)
        for symbol in ("spy", "qqq", "vix", "vxn"):
            bars = batch.bars.get(symbol)
            observe("intraday." + symbol, bars[-1].date if bars else None)
        observe("intraday.sectors", batch.sector_as_of)
        return batch

    if stream:
        return StreamingResponse(_quote_events(read), media_type="text/event-stream",
                                 headers={"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"})
    return read()


@router.get("/api/macro")
def macro(service: Annotated[MarketService, Depends(market_service)]) -> MacroSnapshot:
    snapshot = macro_snapshot(service.cache)
    observe("macro", snapshot.as_of if snapshot else None, fallback=bool(snapshot and snapshot.stale))
    if snapshot is None:
        raise HTTPException(status_code=503, detail="Macro data unavailable", headers={"Retry-After": "300"})
    return snapshot


@router.get("/api/market")
def market(snapshot: Snapshot) -> MarketSnapshot:
    return snapshot


def market_summary(snapshot: MarketSnapshot) -> MarketSummary:
    """Project the daily snapshot without any request-specific feed settings."""
    indicators = []
    partial = []
    prior_highs = {}
    history_start = {}
    for series in snapshot.indicators:
        limit = CHART_PREVIEWS.get(series.id, 28)
        if len(series.history) <= limit:
            indicators.append(series)
            continue
        partial.append(series.id)
        # Let the 1D chart offer only supported ranges before downloading the daily candles.
        if series.id in {"spy", "qqq"}:
            history_start[series.id] = series.history[0].date
        # Seed the first visible drawdown with only the omitted closes. A record
        # inside the sparkline must not change the drawdowns before it.
        if series.id in CHART_PREVIEWS:
            # Scan newest first to win ties without copying decades of prices.
            omitted = islice(reversed(series.history), limit, None)
            peak = max(omitted, key=attrgetter("value"))
            prior_highs[series.id] = Observation(date=peak.date, value=peak.value)
        tail = [Observation(date=p.date, value=p.value, rating=p.rating) for p in series.history[-limit:]]
        indicators.append(series.model_copy(update={"history": tail}))
    return MarketSummary(
        as_of=snapshot.as_of, indicators=indicators, sectors=snapshot.sectors,
        warnings=snapshot.warnings, partial_history=partial, prior_highs=prior_highs, history_start=history_start,
    )


@router.get("/api/market/summary")
def summary(snapshot: Snapshot, request: Request) -> MarketSummary:
    brief = snapshot if isinstance(snapshot, MarketSummary) else market_summary(snapshot)
    feed = _feed(request)
    enabled = isinstance(feed, YahooFeed) or bool(feed and tiingo_token())
    now = datetime.now(EASTERN)
    stale_monthly = [
        s.id for s in brief.indicators if s.id in MONTHLY_INDICATORS and s.as_of
        and s.as_of < MONTHLY_INDICATORS[s.id].expected_month(now.date())
    ]
    return brief.model_copy(update={
        "intraday_enabled": enabled,
        "expected_session": latest_close(now).date(),
        "stale_monthly": stale_monthly,
    })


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
    indicator_id: str, request: Request, service: Annotated[MarketService, Depends(market_service)],
) -> MarketIndicator:
    if indicator_id == "btc":
        series = bitcoin(service.cache)
    elif indicator_id == "crypto_fear_greed":
        series = crypto_sentiment(service.cache)
    else:
        raise HTTPException(status_code=404, detail="Unknown crypto indicator")
    fallback = getattr(request.app.state, "crypto_fallback", None)
    result = fallback(series) if fallback else series
    observe(indicator_id, result.as_of, fallback=result is not series or result.value is None)
    return result


class CryptoPreview(BaseModel):
    series: MarketIndicator
    high_all: float | None = None


@router.get("/api/crypto/{indicator_id}")
def crypto_preview(series: Annotated[MarketIndicator, Depends(crypto_history)]) -> CryptoPreview:
    # A missing daily high can hide the true peak. Require the full BTC archive.
    points = series.history
    preview = CryptoPreview(series=series.model_copy(update={"history": points[-28:]}))
    if series.id == "btc" and series.history_matches_latest and points[0].date <= BTC_START:
        peak = 0.0
        for i, point in enumerate(points):
            if point.high is None or point.high < point.value or (point.date - points[0].date).days != i:
                return preview
            peak = max(peak, point.high)
        preview.high_all = peak
    return preview
