import asyncio
import json
from bisect import bisect_left
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache, partial
from itertools import islice
from operator import attrgetter
from typing import Annotated

from dateutil.relativedelta import relativedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.cache import DiskCache
from backend.health import observe, observe_market, pending_closes
from backend.market.bitcoin import BTC_START, bitcoin
from backend.market.crypto_sentiment import crypto_sentiment
from backend.market.fed_funds import fed_funds_history
from backend.market.indicators import (
    FED_FUNDS,
    MONTHLY_INDICATORS,
    PUT_CALL,
    VXO,
    MarketIndicator,
    MarketService,
    MarketSnapshot,
    Observation,
    _indicator,
)
from backend.market.intraday import FUNDS, INTERVAL, INTRADAY_SYMBOLS, Intraday, TiingoFeed, YahooFeed
from backend.market.month_bars import MonthBar, month_bars
from backend.market.sessions import CLOSE_GRACE, DAY, EASTERN, latest_close, next_open, session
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
    refresh_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)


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
    common = {"configured", "source", "session", "previous_session", "equity_close"}

    def publish(batch: Intraday, symbol: str):
        if symbol == "sectors":
            fields = common | {"sectors", "sector_as_of", "sector_at_close"}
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
        final = result.model_dump(mode="json", include=common | {"warning", "refresh_at"} if streamed else None)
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
        for symbol in INTRADAY_SYMBOLS:
            bars = batch.bars.get(symbol)
            observe("intraday." + symbol, bars[-1].date if bars else None)
        observe("intraday.sectors", batch.sector_as_of)
        return batch

    if stream:
        return StreamingResponse(_quote_events(read), media_type="text/event-stream",
                                 headers={"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"})
    return read()


@router.get("/api/market/month-bars/{symbol}")
def monthly_candles(symbol: str, response: Response) -> dict[str, list[MonthBar]]:
    response.headers["Cache-Control"] = "private, no-store"
    bars = month_bars(symbol)
    if bars is None:
        raise HTTPException(status_code=404, detail="Unknown market indicator")
    return {"bars": bars}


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
        # Advertise the available range even when the preview only includes recent sessions.
        if series.id in FUNDS or series.id == PUT_CALL.id:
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


def _summary_refresh(brief: MarketSummary, now: datetime, *, hosted: bool) -> datetime:
    """An intraday feed can finish before the daily publication or a monthly release."""
    opening, closing = session(now)
    pending = pending_closes(brief, closing.date())
    if now < closing + CLOSE_GRACE or not brief.indicators or (pending and now < closing + timedelta(hours=2)):
        return now - (now - opening) % INTERVAL + INTERVAL

    # Advance monthly deadlines and sentiment age even on non-trading days.
    midnight = (now + DAY).replace(hour=0, minute=0, second=0, microsecond=0)
    due = min(next_open(now), midnight)
    utc = now.astimezone(UTC)
    if pending:
        due = min(due, utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
    if hosted:
        # Check early and again after each scheduled hour. The weekday 23 UTC
        # publication and its 04 UTC settlement can both add a monthly update.
        for hour in (23, 0, 4, 5):
            check = utc.replace(hour=hour, minute=5, second=0, microsecond=0)
            if check <= utc:
                check += DAY
            publication = check if hour == 23 else check - DAY
            if publication.weekday() < 5:
                due = min(due, check)
    return due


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
        "refresh_at": _summary_refresh(brief, now, hosted=isinstance(feed, YahooFeed)),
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


@router.get("/api/market/history/fedfunds")
def monthly_fed_funds(service: Annotated[MarketService, Depends(market_service)]) -> MarketIndicator:
    rows = fed_funds_history(service.cache, datetime.now(EASTERN).date())
    if not rows:
        raise HTTPException(status_code=503, detail="Fed funds history unavailable")
    return _indicator(FED_FUNDS, rows)


@router.get("/api/market/history/{indicator_id}")
def history(
    indicator_id: str, snapshot: Snapshot, response: Response,
    years: Annotated[int | None, Query(ge=1, le=100)] = None,
) -> MarketIndicator:
    for series in snapshot.indicators:
        if series.id == indicator_id:
            # Match the summary's JSON timestamp, including the UTC "Z" suffix.
            response.headers["X-Market-Snapshot"] = snapshot.model_dump(mode="json", include={"as_of"})["as_of"]
            if years and series.history:
                # Anchor the window to the last close, including its anniversary.
                cutoff = series.history[-1].date - relativedelta(years=years)
                first = bisect_left(series.history, cutoff, key=attrgetter("date"))
                if first:
                    return series.model_copy(update={"history": series.history[first:]})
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
    high_date: date | None = None
    drawdowns: list[float] | None = None


@router.get("/api/crypto/{indicator_id}")
def crypto_preview(series: Annotated[MarketIndicator, Depends(crypto_history)]) -> CryptoPreview:
    # A missing daily high can hide the true peak. Require the full BTC archive.
    points = series.history
    preview = CryptoPreview(series=series.model_copy(update={"history": points[-28:]}))
    if series.id == "btc" and series.history_matches_latest and points[0].date <= BTC_START:
        peak = 0.0
        peak_date = None
        # The overview needs only the last 90 days of drawdown, including both
        # endpoints. Use each day's running high, even for records inside that window.
        start = len(points) - 91
        drawdowns = []
        for i, point in enumerate(points):
            if (point.high is None or point.high < point.value or point.value <= 0
                    or (point.date - points[0].date).days != i):
                return preview
            if point.high >= peak:
                peak, peak_date = point.high, point.date
            if i >= start:
                drawdowns.append(100 * (point.value - peak) / peak)
        preview.high_all = peak
        preview.high_date = peak_date
        preview.drawdowns = drawdowns
    return preview
